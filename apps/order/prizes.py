"""Prize orders: $0 orders for eBird challenge lucky-draw winners.

The singaporebirds.com claim page calls the prize API (apps/api/views/prizes.py)
to list merchandise in stock and to place one order per winner. A prize order
goes through Oscar's OrderCreator like any other order, so its line allocates
stock exactly as a storefront order does, and dispatching it goes through the
normal EventHandler "Collected" path, which consumes the allocation.

What marks an order as a prize:
  - a PrizeOrder row (the caller's idempotency reference),
  - a "Prize" payment source of $0.00,
  - shipping method "Prize (posted)" and an order note,
  - an order number starting with "P" (shown as MER-Pxxxxx).

Revenue and sales reporting leave prize orders out via exclude_prize_orders().
"""

import logging
import re
from decimal import Decimal
from urllib.parse import urljoin

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.crypto import get_random_string
from oscar.apps.order.exceptions import InvalidOrderStatus
from oscar.apps.partner.exceptions import InvalidStockAdjustment
from oscar.apps.partner.prices import FixedPrice, Unavailable as UnavailablePrice
from oscar.apps.shipping.methods import Free
from oscar.core.loading import get_class, get_model

from apps.order.models import PrizeOrder

logger = logging.getLogger(__name__)

Product = get_model("catalogue", "Product")
StockRecord = get_model("partner", "StockRecord")
Basket = get_model("basket", "Basket")
Order = get_model("order", "Order")
OrderNote = get_model("order", "OrderNote")
ShippingAddress = get_model("order", "ShippingAddress")
Country = get_model("address", "Country")
Source = get_model("payment", "Source")
SourceType = get_model("payment", "SourceType")
OrderCreator = get_class("order.utils", "OrderCreator")
OrderTotalCalculator = get_class("checkout.calculators", "OrderTotalCalculator")
EventHandler = get_class("order.processing", "EventHandler")
Selector = get_class("partner.strategy", "Selector")
DefaultStrategy = get_class("partner.strategy", "Default")

PRIZE_SOURCE_TYPE_NAME = "Prize"
PRIZE_ORDER_NUMBER_PREFIX = "P"
NOTE_PREFIX = "eBird challenge prize"

# Product classes that are physical merchandise are the ones Oscar marks as
# requiring shipping and tracking stock. As a second guard, a class whose name
# or slug looks like a ticket, registration, donation, bundle, voucher, gift
# card, membership or digital item is never offered, even if those flags were
# left on by mistake.
NON_MERCH_CLASS_RE = re.compile(
    r"ticket|event|registration|donat|bundle|voucher|gift[\s_-]*card|"
    r"membership|digital|download|subscription",
    re.IGNORECASE,
)


class PrizeError(Exception):
    """A request the prize API refuses; ``code`` is returned as ``error``."""

    def __init__(self, code, detail=""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


class PrizeShipping(Free):
    """Free shipping: the prize is posted to the winner at no charge."""

    code = "PRIZE-POST"
    name = "Prize (posted)"
    description = "eBird challenge prize, posted to the winner."


class PrizeStrategy(DefaultStrategy):
    """The storefront strategy (same stockrecord and availability rules), but
    every price is zero, so the order lines and totals carry no revenue."""

    def pricing_policy(self, product, stockrecord):
        if not stockrecord:
            return UnavailablePrice()
        return FixedPrice(
            currency=stockrecord.price_currency or settings.OSCAR_DEFAULT_CURRENCY,
            excl_tax=Decimal("0.00"),
            tax=Decimal("0.00"),
        )


# --- Reporting helpers -------------------------------------------------------


def exclude_prize_orders(queryset, order_field=""):
    """Drop prize orders from an Order queryset, or from a queryset of a model
    that points at Order through ``order_field`` (e.g. "order" for lines)."""
    lookup = f"{order_field}__prize_claim__isnull" if order_field else "prize_claim__isnull"
    return queryset.filter(**{lookup: True})


# --- Catalogue ---------------------------------------------------------------


def is_merch_product_class(product_class):
    if product_class is None:
        return False
    if not (product_class.requires_shipping and product_class.track_stock):
        return False
    label = f"{product_class.name} {product_class.slug}"
    return not NON_MERCH_CLASS_RE.search(label)


def is_prize_eligible(product):
    """Public, purchasable physical merchandise (availability checked separately)."""
    if product.structure == Product.PARENT:
        return False
    root = product.parent if product.structure == Product.CHILD else product
    if root is None or not root.is_public:
        return False
    return is_merch_product_class(product.get_product_class())


def variant_label(product):
    """The variant label of a child product (e.g. its size), or None."""
    if product.structure != Product.CHILD:
        return None
    values = [
        (av.value_as_text or "").strip()
        for av in product.attribute_values.all()
    ]
    values = [v for v in values if v]
    if values:
        return ", ".join(values)
    own = (product.title or "").strip()
    parent_title = (product.parent.title or "").strip()
    if own and own != parent_title:
        if parent_title and own.startswith(parent_title):
            rest = own[len(parent_title):].strip(" -–—:/|()")
            return rest or None
        return own
    return None


def display_title(product):
    """Full display name, e.g. "Common Kingfisher Shirt (White Dri-Fit) – M"."""
    if product.structure != Product.CHILD:
        return product.title
    parent_title = product.parent.title
    variant = variant_label(product)
    return f"{parent_title} – {variant}" if variant else parent_title


def primary_image_url(product):
    """Absolute URL of the product's first image, falling back to the parent's."""
    for target in (product, product.parent if product.parent_id else None):
        if target is None:
            continue
        images = sorted(target.images.all(), key=lambda i: (i.display_order or 0, i.id))
        if not images:
            continue
        original = images[0].original
        try:
            from sorl.thumbnail import get_thumbnail

            url = get_thumbnail(original, "648", quality=85).url
        except Exception:
            try:
                url = original.url
            except Exception:
                return None
        return urljoin(settings.OSCAR_STATIC_BASE_URL, url)
    return None


def storefront_availability(product, strategy=None):
    """(stockrecord, available) as the storefront serializers compute them:
    the strategy's purchase info, net of allocations. available is 0 when the
    storefront would not sell the product."""
    strategy = strategy or Selector().strategy()
    info = strategy.fetch_for_product(product)
    sr = info.stockrecord
    if sr is None or sr.num_in_stock is None:
        return sr, 0
    if not (info.price and info.price.exists):
        return sr, 0
    if not info.availability.is_available_to_buy:
        return sr, 0
    return sr, max(sr.net_stock_level, 0)


def prize_stock(request=None):
    """Every eligible product with available > 0, as dicts for the API."""
    strategy = Selector().strategy(request=request)
    products = (
        Product._default_manager.filter(structure__in=[Product.STANDALONE, Product.CHILD])
        .select_related("parent", "parent__product_class", "product_class")
        .prefetch_related(
            "stockrecords",
            "images",
            "parent__images",
            "attribute_values__attribute",
        )
    )
    items = []
    for product in products:
        if not is_prize_eligible(product):
            continue
        _sr, available = storefront_availability(product, strategy)
        if available <= 0:
            continue
        is_child = product.structure == Product.CHILD
        items.append(
            {
                "product_id": product.id,
                "title": display_title(product),
                "parent_title": product.parent.title if is_child else None,
                "variant": variant_label(product) if is_child else None,
                "image_url": primary_image_url(product),
                "available": available,
            }
        )
    items.sort(key=lambda item: (item["title"].lower(), item["product_id"]))
    return items


# --- Orders ------------------------------------------------------------------


def generate_prize_order_number():
    """"P" + 5 random characters, in the style of onsite orders ("2xxxxx")."""
    from apps.checkout.models import PendingCheckout

    for _ in range(20):
        candidate = PRIZE_ORDER_NUMBER_PREFIX + get_random_string(
            length=5, allowed_chars="0123456789ABCDEFGHJKLMNPQRSTUVWXYZ"
        )
        if not Order._default_manager.filter(number=candidate).exists() and not (
            PendingCheckout.objects.filter(
                reference=f"{settings.ORDER_PREFIX}{candidate}"
            ).exists()
        ):
            return candidate
    return PRIZE_ORDER_NUMBER_PREFIX + get_random_string(
        length=8, allowed_chars="0123456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    )


def _singapore():
    country = Country._default_manager.filter(iso_3166_1_a2="SG").first()
    if country is None:
        country = Country._default_manager.create(
            iso_3166_1_a2="SG",
            iso_3166_1_a3="SGP",
            iso_3166_1_numeric="702",
            printable_name="Singapore",
            name="Republic of Singapore",
            is_shipping_country=True,
        )
    return country


def find_prize_order(reference):
    return (
        PrizeOrder.objects.select_related("order")
        .filter(reference=reference)
        .first()
    )


def order_product_title(order):
    line = order.lines.select_related("product", "product__parent").first()
    if line is None:
        return ""
    if line.product is not None:
        return display_title(line.product)
    return line.title


def _note_message(note, reference):
    note = (note or "").strip()
    message = f"{NOTE_PREFIX}: {note}" if note else NOTE_PREFIX
    return f"{message} [ref: {reference}]"


def place_prize_order(reference, product_id, recipient, note=""):
    """Place (or return the existing) prize order for ``reference``.

    Returns (order, created). Raises PrizeError("invalid_product") or
    PrizeError("out_of_stock").
    """
    existing = find_prize_order(reference)
    if existing:
        return existing.order, False

    product = (
        Product._default_manager.select_related("parent", "product_class", "parent__product_class")
        .filter(pk=product_id)
        .first()
    )
    if product is None:
        raise PrizeError("invalid_product", "Unknown product")
    if not is_prize_eligible(product):
        raise PrizeError("invalid_product", "Product is not available as a prize")

    for attempt in range(3):
        try:
            with transaction.atomic():
                return _place_locked(reference, product, recipient, note)
        except IntegrityError:
            # Either the same reference was claimed concurrently (return that
            # order) or the random order number collided (try again).
            existing = find_prize_order(reference)
            if existing:
                return existing.order, False
            if attempt == 2:
                raise
    raise AssertionError("unreachable")


def _place_locked(reference, product, recipient, note):
    """Returns (order, created)."""
    sr, available = storefront_availability(product)
    if sr is None:
        raise PrizeError("out_of_stock")
    # Lock the stock record so concurrent claims for the same item queue up
    # here and each sees the allocation the previous one made.
    StockRecord._default_manager.select_for_update().filter(pk=sr.pk).first()

    # A concurrent call with the same reference may have committed while we
    # waited for the lock.
    existing = find_prize_order(reference)
    if existing:
        return existing.order, False

    _sr, available = storefront_availability(product)
    if available < 1:
        raise PrizeError("out_of_stock")

    strategy = PrizeStrategy()
    basket = Basket._default_manager.create()
    basket.strategy = strategy
    basket.add_product(product, quantity=1)

    shipping_method = PrizeShipping()
    shipping_charge = shipping_method.calculate(basket)
    total = OrderTotalCalculator().calculate(basket, shipping_charge)

    phone = recipient.get("phone") or ""
    shipping_address = ShippingAddress(
        first_name=recipient["name"],
        line1=recipient["line1"],
        line2=recipient.get("line2") or "",
        postcode=recipient["postcode"],
        country=_singapore(),
        phone_number=phone,
    )
    shipping_address.save()

    order_number = generate_prize_order_number()
    order = OrderCreator().place_order(
        basket=basket,
        total=total,
        shipping_method=shipping_method,
        shipping_charge=shipping_charge,
        user=None,
        shipping_address=shipping_address,
        order_number=order_number,
        guest_email=recipient["email"],
    )
    # Same zero-total path as the storefront checkout (cascades to lines).
    order.set_status(settings.NO_PAYMENT_NEEDED_STATUS)
    basket.submit()

    source_type, _ = SourceType._default_manager.get_or_create(name=PRIZE_SOURCE_TYPE_NAME)
    Source._default_manager.create(
        order=order,
        source_type=source_type,
        amount_allocated=Decimal("0.00"),
        amount_debited=Decimal("0.00"),
        reference=reference,
    )
    OrderNote._default_manager.create(
        order=order,
        note_type=OrderNote.SYSTEM,
        message=_note_message(note, reference),
    )
    # Unique on reference: a concurrent claim with the same reference (for a
    # different product, so not serialised by the lock above) fails here and
    # rolls this whole order back.
    PrizeOrder.objects.create(reference=reference, order=order, note=note or "")
    logger.info("Placed prize order %s for %s (product %s)", order.number, reference, product.pk)
    return order, True


def mark_prize_dispatched(order_number):
    """Mark a prize order dispatched: the dashboard's "Collected" status change,
    which records the shipping event and consumes the stock allocation.

    Returns the order, or None if there is no prize order with that number.
    Idempotent. Raises PrizeError("invalid_status") if the order cannot move to
    the dispatched status (e.g. it was cancelled).
    """
    with transaction.atomic():
        claim = (
            PrizeOrder.objects.select_for_update()
            .select_related("order")
            .filter(order__number=order_number)
            .first()
        )
        if claim is None:
            return None
        order = claim.order
        if order.status == settings.COLLECTED_STATUS:
            if claim.dispatched_at is None:
                claim.dispatched_at = timezone.now()
                claim.save(update_fields=["dispatched_at"])
            return order
        try:
            EventHandler().handle_order_status_change(
                order,
                settings.COLLECTED_STATUS,
                note_msg="Prize dispatched by post (prize API)",
            )
        except InvalidOrderStatus as exc:
            raise PrizeError("invalid_status", str(exc))
        except InvalidStockAdjustment as exc:
            raise PrizeError("stock_adjustment_failed", str(exc))
        claim.dispatched_at = timezone.now()
        claim.save(update_fields=["dispatched_at"])
        return order
