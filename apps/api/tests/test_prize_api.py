from __future__ import annotations

import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from oscar.core.loading import get_model
from rest_framework.test import APIClient, APITestCase

from apps.api.tests.utils import create_product, create_shipping_method, create_user
from apps.order.cash_remittance import cash_orders
from apps.order.models import PrizeOrder, SalesPeriod
from apps.order.prizes import exclude_prize_orders

Order = get_model("order", "Order")
OrderLine = get_model("order", "Line")
Product = get_model("catalogue", "Product")
ProductClass = get_model("catalogue", "ProductClass")
ProductAttribute = get_model("catalogue", "ProductAttribute")
StockRecord = get_model("partner", "StockRecord")
Partner = get_model("partner", "Partner")

TOKEN = "test-prize-token"
AUTH = {"HTTP_AUTHORIZATION": f"Bearer {TOKEN}"}


def recipient(**overrides):
    data = {
        "name": "Tan Ah Kow",
        "line1": "Blk 123 Bird Street #04-56",
        "line2": "",
        "postcode": "123456",
        "phone": "91234567",
        "email": "winner@example.com",
    }
    data.update(overrides)
    return data


def order_payload(product_id, reference="ebird-challenge:obd-2026:obsr123", **overrides):
    data = {
        "reference": reference,
        "product_id": product_id,
        "recipient": recipient(),
        "note": "OBD 2026 draw",
    }
    data.update(overrides)
    return data


def stock_record(product):
    return StockRecord._default_manager.get(product=product)


def merch_class(name="Socks", requires_shipping=True, track_stock=True):
    pclass, _ = ProductClass._default_manager.get_or_create(
        name=name,
        defaults={"requires_shipping": requires_shipping, "track_stock": track_stock},
    )
    return pclass


def make_product(title, pclass=None, num_in_stock=5, price=Decimal("20.00"), is_public=True):
    product = create_product(title=title, price=price, num_in_stock=num_in_stock)
    product.product_class = pclass or merch_class()
    product.is_public = is_public
    product.save()
    return product


def make_variant_product(parent_title="Kingfisher Shirt", sizes=(("M", 3), ("L", 0))):
    pclass = merch_class("Shirt")
    size_attr, _ = ProductAttribute._default_manager.get_or_create(
        product_class=pclass, code="size", defaults={"name": "Size", "type": "text"}
    )
    parent = Product._default_manager.create(
        title=parent_title,
        slug=parent_title.lower().replace(" ", "-"),
        structure=Product.PARENT,
        product_class=pclass,
        is_public=True,
    )
    partner, _ = Partner._default_manager.get_or_create(name="Default Partner")
    children = {}
    for size, qty in sizes:
        child = Product._default_manager.create(
            title=f"{parent_title} - {size}",
            slug=f"{parent.slug}-{size.lower()}",
            structure=Product.CHILD,
            parent=parent,
        )
        child.attr.size = size
        child.attr.save()
        StockRecord._default_manager.create(
            product=child,
            partner=partner,
            partner_sku=f"SKU-{parent.pk}-{size}",
            price=Decimal("30.00"),
            num_in_stock=qty,
            price_currency="SGD",
        )
        children[size] = child
    return parent, children


@override_settings(PRIZE_API_TOKEN=TOKEN)
class PrizeAuthTests(APITestCase):
    def test_missing_token_is_401(self):
        r = self.client.get("/api/v1/prizes/stock")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.json(), {"error": "unauthorized"})

    def test_wrong_token_is_401(self):
        r = self.client.get("/api/v1/prizes/stock", HTTP_AUTHORIZATION="Bearer nope")
        self.assertEqual(r.status_code, 401)
        r = self.client.post(
            "/api/v1/prizes/orders", {}, format="json", HTTP_AUTHORIZATION=f"Token {TOKEN}"
        )
        self.assertEqual(r.status_code, 401)
        r = self.client.post("/api/v1/prizes/orders/P12345/dispatched")
        self.assertEqual(r.status_code, 401)

    @override_settings(PRIZE_API_TOKEN="")
    def test_unconfigured_is_503(self):
        r = self.client.get("/api/v1/prizes/stock", **AUTH)
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json(), {"error": "not_configured"})

    def test_valid_token_is_200(self):
        r = self.client.get("/api/v1/prizes/stock", **AUTH)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"items": []})

    def test_jwt_of_a_staff_user_is_not_accepted(self):
        admin = create_user(email="admin@example.com")
        admin.is_staff = admin.is_superuser = True
        admin.save()
        client = APIClient()
        client.force_authenticate(user=admin)
        self.assertEqual(client.get("/api/v1/prizes/stock").status_code, 401)


@override_settings(PRIZE_API_TOKEN=TOKEN)
class PrizeStockTests(APITestCase):
    def test_lists_only_public_in_stock_physical_merch(self):
        socks = make_product("Fairy Pitta Socks", num_in_stock=4)
        make_product("Sold Out Pin", num_in_stock=0)
        make_product("Hidden Keychain", is_public=False)
        make_product(
            "Walk Ticket", pclass=merch_class("Event ticket", requires_shipping=False, track_stock=True)
        )
        make_product("Gift Card", pclass=merch_class("Gift card"))
        make_product("Untracked Thing", pclass=merch_class("Untracked", track_stock=False))
        parent, children = make_variant_product()

        r = self.client.get("/api/v1/prizes/stock", **AUTH)
        self.assertEqual(r.status_code, 200)
        items = {i["product_id"]: i for i in r.json()["items"]}

        self.assertEqual(set(items), {socks.id, children["M"].id})
        self.assertEqual(
            items[socks.id],
            {
                "product_id": socks.id,
                "title": "Fairy Pitta Socks",
                "parent_title": None,
                "variant": None,
                "image_url": None,
                "available": 4,
            },
        )
        shirt = items[children["M"].id]
        self.assertEqual(shirt["title"], "Kingfisher Shirt – M")
        self.assertEqual(shirt["parent_title"], "Kingfisher Shirt")
        self.assertEqual(shirt["variant"], "M")
        self.assertEqual(shirt["available"], 3)

    def test_available_is_net_of_allocations(self):
        socks = make_product("Fairy Pitta Socks", num_in_stock=4)
        sr = stock_record(socks)
        sr.num_allocated = 3
        sr.save()
        items = self.client.get("/api/v1/prizes/stock", **AUTH).json()["items"]
        self.assertEqual(items[0]["available"], 1)

        sr.num_allocated = 4
        sr.save()
        items = self.client.get("/api/v1/prizes/stock", **AUTH).json()["items"]
        self.assertEqual(items, [])

    @patch("apps.catalogue.auto_crop.suggest_crop", side_effect=RuntimeError("no Gemini in tests"))
    def test_child_uses_parent_image_as_absolute_url(self, _suggest_crop):
        ProductImage = get_model("catalogue", "ProductImage")
        media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media_root, ignore_errors=True)
        with override_settings(MEDIA_ROOT=media_root):
            parent, _children = make_variant_product()
            ProductImage._default_manager.create(
                product=parent,
                original=SimpleUploadedFile("shirt.jpg", b"not-a-jpeg", content_type="image/jpeg"),
                display_order=0,
            )
            items = self.client.get("/api/v1/prizes/stock", **AUTH).json()["items"]
        self.assertEqual(len(items), 1)
        self.assertTrue(
            items[0]["image_url"].startswith("https://shop.birdsociety.sg/media/"),
            items[0]["image_url"],
        )

    def test_child_of_hidden_parent_is_not_listed(self):
        parent, _children = make_variant_product()
        parent.is_public = False
        parent.save()
        self.assertEqual(self.client.get("/api/v1/prizes/stock", **AUTH).json()["items"], [])


@override_settings(PRIZE_API_TOKEN=TOKEN)
class PrizeOrderTests(APITestCase):
    def setUp(self):
        mail.outbox = []
        self.product = make_product("Fairy Pitta Socks", num_in_stock=2, price=Decimal("18.00"))

    def post(self, payload):
        return self.client.post("/api/v1/prizes/orders", payload, format="json", **AUTH)

    def test_creates_zero_order_with_address_and_allocates_stock(self):
        r = self.post(order_payload(self.product.id))
        self.assertEqual(r.status_code, 201, r.json())
        body = r.json()
        self.assertEqual(body["product_title"], "Fairy Pitta Socks")
        self.assertTrue(body["order_number"].startswith("P"))

        order = Order._default_manager.get(number=body["order_number"])
        self.assertEqual(order.total_incl_tax, Decimal("0.00"))
        self.assertEqual(order.shipping_incl_tax, Decimal("0.00"))
        self.assertEqual(order.status, "No payment needed")
        self.assertEqual(order.guest_email, "winner@example.com")
        self.assertIsNone(order.user)
        self.assertEqual(order.shipping_method, "Prize (posted)")

        line = order.lines.get()
        self.assertEqual(line.product_id, self.product.id)
        self.assertEqual(line.quantity, 1)
        self.assertEqual(line.line_price_incl_tax, Decimal("0.00"))
        self.assertEqual(line.num_allocated, 1)

        addr = order.shipping_address
        self.assertEqual(addr.first_name, "Tan Ah Kow")
        self.assertEqual(addr.line1, "Blk 123 Bird Street #04-56")
        self.assertEqual(addr.postcode, "123456")
        self.assertEqual(addr.country.iso_3166_1_a2, "SG")
        self.assertEqual(str(addr.phone_number), "+6591234567")

        source = order.sources.get()
        self.assertEqual(source.source_type.name, "Prize")
        self.assertEqual(source.amount_debited, Decimal("0.00"))
        self.assertIn("eBird challenge prize: OBD 2026 draw", order.notes.get().message)

        claim = PrizeOrder.objects.get(order=order)
        self.assertEqual(claim.reference, "ebird-challenge:obd-2026:obsr123")

        sr = stock_record(self.product)
        self.assertEqual(sr.num_in_stock, 2)
        self.assertEqual(sr.num_allocated, 1)
        self.assertEqual(sr.net_stock_level, 1)
        items = self.client.get("/api/v1/prizes/stock", **AUTH).json()["items"]
        self.assertEqual(items[0]["available"], 1)

    def test_no_emails_are_sent(self):
        r = self.post(order_payload(self.product.id))
        self.assertEqual(r.status_code, 201)
        self.client.post(f"/api/v1/prizes/orders/{r.json()['order_number']}/dispatched", **AUTH)
        self.assertEqual(len(mail.outbox), 0)

    def test_same_reference_returns_existing_order(self):
        first = self.post(order_payload(self.product.id))
        self.assertEqual(first.status_code, 201)
        again = self.post(order_payload(self.product.id))
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json(), first.json())
        self.assertEqual(Order._default_manager.count(), 1)
        self.assertEqual(stock_record(self.product).num_allocated, 1)

    def test_same_reference_returns_existing_even_when_now_out_of_stock(self):
        first = self.post(order_payload(self.product.id))
        sr = stock_record(self.product)
        sr.num_in_stock = 1  # the only unit is the one allocated to this prize
        sr.save()
        again = self.post(order_payload(self.product.id))
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json()["order_number"], first.json()["order_number"])

    def test_concurrent_duplicate_reference_rolls_back_and_returns_existing(self):
        """Simulate the race: the reference is not visible to either check, so
        the second insert hits the unique constraint and must roll back."""
        from apps.order import prizes

        first = self.post(order_payload(self.product.id))
        real_find = prizes.find_prize_order
        calls = {"n": 0}

        def racy_find(reference):
            calls["n"] += 1
            return None if calls["n"] <= 2 else real_find(reference)

        with patch.object(prizes, "find_prize_order", side_effect=racy_find):
            order, created = prizes.place_prize_order(
                "ebird-challenge:obd-2026:obsr123", self.product.id, recipient()
            )
        self.assertFalse(created)
        self.assertEqual(order.number, first.json()["order_number"])
        self.assertEqual(Order._default_manager.count(), 1)
        self.assertEqual(stock_record(self.product).num_allocated, 1)

    def test_out_of_stock_is_409(self):
        self.assertEqual(self.post(order_payload(self.product.id, reference="a")).status_code, 201)
        self.assertEqual(self.post(order_payload(self.product.id, reference="b")).status_code, 201)
        r = self.post(order_payload(self.product.id, reference="c"))
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json(), {"error": "out_of_stock"})
        self.assertEqual(Order._default_manager.count(), 2)
        self.assertFalse(PrizeOrder.objects.filter(reference="c").exists())

    def test_unknown_or_ineligible_product_is_400(self):
        r = self.post(order_payload(999999))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"], "invalid_product")

        hidden = make_product("Hidden Keychain", is_public=False)
        r = self.post(order_payload(hidden.id))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"], "invalid_product")

        parent, _children = make_variant_product()
        r = self.post(order_payload(parent.id))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Order._default_manager.count(), 0)

    def test_bad_payload_is_400_with_field_errors(self):
        payload = order_payload(self.product.id, reference="")
        payload["recipient"] = recipient(postcode="12345", email="not-an-email", phone="12")
        r = self.post(payload)
        self.assertEqual(r.status_code, 400)
        body = r.json()
        self.assertEqual(body["error"], "invalid_request")
        self.assertIn("reference", body["fields"])
        self.assertEqual(
            set(body["fields"]["recipient"]), {"postcode", "email", "phone"}
        )

        r = self.post(order_payload(self.product.id, reference="x" * 65))
        self.assertEqual(r.status_code, 400)
        self.assertIn("reference", r.json()["fields"])
        self.assertEqual(Order._default_manager.count(), 0)

    def test_blank_line2_and_phone_are_accepted(self):
        payload = order_payload(self.product.id)
        payload["recipient"] = recipient(line2="", phone="")
        r = self.post(payload)
        self.assertEqual(r.status_code, 201, r.json())

    def test_variant_order_title(self):
        _parent, children = make_variant_product()
        r = self.post(order_payload(children["M"].id))
        self.assertEqual(r.status_code, 201, r.json())
        self.assertEqual(r.json()["product_title"], "Kingfisher Shirt – M")
        self.assertEqual(stock_record(children["M"]).num_allocated, 1)


@override_settings(PRIZE_API_TOKEN=TOKEN)
class PrizeDispatchTests(APITestCase):
    def setUp(self):
        self.product = make_product("Fairy Pitta Socks", num_in_stock=2)
        r = self.client.post(
            "/api/v1/prizes/orders", order_payload(self.product.id), format="json", **AUTH
        )
        self.order_number = r.json()["order_number"]

    def dispatch(self, number=None):
        return self.client.post(
            f"/api/v1/prizes/orders/{number or self.order_number}/dispatched", **AUTH
        )

    def test_dispatch_consumes_allocation(self):
        r = self.dispatch()
        self.assertEqual(r.status_code, 200, r.json())
        self.assertEqual(r.json(), {"order_number": self.order_number, "status": "Collected"})

        sr = stock_record(self.product)
        self.assertEqual(sr.num_in_stock, 1)
        self.assertEqual(sr.num_allocated, 0)
        order = Order._default_manager.get(number=self.order_number)
        self.assertEqual(order.shipping_events.count(), 1)
        self.assertIsNotNone(order.prize_claim.dispatched_at)

    def test_dispatch_is_idempotent(self):
        self.assertEqual(self.dispatch().status_code, 200)
        r = self.dispatch()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "Collected")
        sr = stock_record(self.product)
        self.assertEqual(sr.num_in_stock, 1)
        self.assertEqual(sr.num_allocated, 0)
        order = Order._default_manager.get(number=self.order_number)
        self.assertEqual(order.shipping_events.count(), 1)

    def test_unknown_or_non_prize_order_is_404(self):
        self.assertEqual(self.dispatch("NOPE").status_code, 404)
        claim = PrizeOrder.objects.get()
        order = claim.order
        claim.delete()  # now an ordinary order
        self.assertEqual(self.dispatch(order.number).status_code, 404)

    def test_cancelled_prize_order_is_409(self):
        order = Order._default_manager.get(number=self.order_number)
        order.set_status("Cancelled")
        r = self.dispatch()
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["error"], "invalid_status")


@override_settings(PRIZE_API_TOKEN=TOKEN)
class PrizeReportingTests(APITestCase):
    def _place_paid_order(self, product):
        create_shipping_method(price=0, is_self_collect=True)
        basket_id = self.client.post("/api/v1/baskets").data["cart_id"]
        self.client.post(
            f"/api/v1/baskets/{basket_id}/lines",
            {"product_id": product.id, "quantity": 1},
            format="json",
        )
        img = SimpleUploadedFile("proof.jpg", b"image-bytes", content_type="image/jpeg")
        placed = self.client.post(
            "/api/v1/checkout/place-order", {"basket_id": basket_id, "payment_proof": img}
        )
        self.assertEqual(placed.status_code, 201, placed.data)
        return placed.data["number"]

    def test_prize_orders_are_left_out_of_revenue_and_analytics(self):
        product = make_product("Fairy Pitta Socks", num_in_stock=5, price=Decimal("25.00"))
        product.stockrecords.update(cost_price=Decimal("8.00"))
        paid_number = self._place_paid_order(product)
        self.client.credentials()
        r = self.client.post(
            "/api/v1/prizes/orders", order_payload(product.id), format="json", **AUTH
        )
        self.assertEqual(r.status_code, 201)
        prize_number = r.json()["order_number"]

        admin = create_user(email="admin@example.com")
        admin.is_staff = admin.is_superuser = True
        admin.save()
        staff = APIClient()
        staff.force_authenticate(user=admin)
        data = staff.get("/api/v1/analytics/dashboard").data
        self.assertEqual(data["summary"]["total_orders"], 1)
        self.assertEqual(data["summary"]["total_revenue"], "25.00")
        self.assertEqual(data["summary"]["total_cost"], "8.00")
        self.assertEqual(data["summary"]["total_units"], 1)
        self.assertEqual(data["by_month"][0]["orders"], 1)

        numbers = set(exclude_prize_orders(Order._default_manager.all()).values_list("number", flat=True))
        self.assertEqual(numbers, {paid_number})
        self.assertFalse(
            exclude_prize_orders(OrderLine._default_manager.all(), "order")
            .filter(order__number=prize_number)
            .exists()
        )

        period = SalesPeriod.objects.create(
            name="All", start=timezone.now() - timedelta(days=1), end=timezone.now() + timedelta(days=1)
        )
        self.assertNotIn(prize_number, [o.number for o in cash_orders(period)])

        from apps.dashboard.orders.views import SalesReportView, _orders_for_bulk_email

        rows, _chart = SalesReportView.build_period_rows(SalesPeriod.objects.filter(pk=period.pk))
        self.assertEqual(rows[0]["order_count"], 1)
        self.assertEqual(rows[0]["revenue"], Decimal("25.00"))
        bulk = [o.number for o in _orders_for_bulk_email([period], [])]
        self.assertEqual(bulk, [paid_number])
