"""Console API for orders, refunds, products, stock and the shop's own settings.

The same work as the superuser-only dashboard pages, through the same forms and
order handling, and for the same people."""

from decimal import Decimal, InvalidOperation

from django import forms
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from oscar.apps.order.exceptions import InvalidOrderStatus
from oscar.apps.payment.exceptions import PaymentError
from oscar.core.loading import get_class, get_model
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.activity.recorder import record
from apps.api.permissions import IsEventsStaff, IsSuperuser, IsTreasurer
from apps.api.views.order_lookup import LINE_PREFETCH, _customer_name, _order_payload
from apps.banner.models import TextBanner
from apps.checkout.models import PendingCheckout
from apps.dashboard.banner.forms import TextBannerForm
from apps.dashboard.faq.forms import FAQItemForm
from apps.faq.models import FAQItem
from apps.home.forms import ShopConfigForm
from apps.home.models import ShopConfig
from apps.order.models import SalesPeriod
from apps.order.utils import OrderDeletionNotAllowed, delete_order_and_release_allocations
from apps.refund.emails import send_disbursement_notification, send_treasurer_email
from apps.refund.forms import RefundApprovalForm, RefundDisbursementForm
from apps.refund.models import RefundRequest

Category = get_model("catalogue", "Category")
EventRegistration = get_model("event", "EventRegistration")
EventRegistrationGroup = get_model("event", "EventRegistrationGroup")
Order = get_model("order", "Order")
Partner = get_model("partner", "Partner")
Product = get_model("catalogue", "Product")
ProductClass = get_model("catalogue", "ProductClass")

PAGE = 50


def _get(queryset, **lookup):
    try:
        return queryset.get(**lookup)
    except (queryset.model.DoesNotExist, ValueError, TypeError):
        raise NotFound("Not found")


def _filled(form_class, instance, changes, *args, **kwargs):
    """A dashboard form holding what ``instance`` has now, with ``changes`` on top.
    Raises for a field the form doesn't have or won't take."""
    blank = form_class(*args, instance=instance, **kwargs)
    unknown = set(changes) - set(blank.fields)
    if unknown:
        raise ValidationError({"detail": f"Unknown field(s): {', '.join(sorted(unknown))}"})
    data = {}
    for name, field in blank.fields.items():
        value = changes[name] if name in changes else blank.get_initial_for_field(field, name)
        if isinstance(field, forms.DateTimeField) and isinstance(value, str) and value:
            value = parse_datetime(value)
            if value is None:
                raise ValidationError({"detail": f"{name} must be a date and time"})
        if value is not None and not isinstance(field, forms.FileField):
            data[name] = getattr(value, "pk", value)
    form = form_class(*args, data=data, instance=instance, **kwargs)
    if not form.is_valid():
        raise ValidationError({
            "detail": " ".join(
                f"{'' if name == '__all__' else name + ': '}{error}"
                for name, errors in form.errors.items() for error in errors
            )
        })
    return form


# --- Orders -------------------------------------------------------------------


class ConsoleOrdersView(APIView):
    """Orders, newest first; ``q`` is the start of an order number or a name."""

    permission_classes = [IsSuperuser]

    def get(self, request):
        orders = (
            Order._default_manager.select_related("user").prefetch_related(*LINE_PREFETCH)
            .order_by("-date_placed")
        )
        if wanted := request.query_params.get("status"):
            orders = orders.filter(status=wanted)
        for word in request.query_params.get("q", "").split():
            orders = orders.filter(
                Q(number__startswith=word) | Q(guest_email__icontains=word)
                | Q(user__first_name__icontains=word) | Q(user__last_name__icontains=word)
            )
        return Response([
            {
                **_order_payload(o),
                "placed": o.date_placed,
                "total": str(o.total_incl_tax_with_donation),
            }
            for o in orders[:PAGE]
        ])


class ConsoleOrderView(APIView):
    permission_classes = [IsSuperuser]

    def get(self, request, number):
        order = _get(Order._default_manager.select_related("user"), number=number)
        return Response({
            **_order_payload(order),
            "email": order.user.email if order.user else order.guest_email,
            "placed": order.date_placed,
            "total": str(order.total_incl_tax_with_donation),
            "donation": str(order.donation_amount),
            "can_become": order.available_statuses(),
            "payments": [
                {
                    "type": s.source_type.name,
                    "reference": s.reference,
                    "amount": str(s.amount_debited),
                    "verified": s.payment_verified,
                    "proof_url": s.payment_proof.url if s.payment_proof else None,
                }
                for s in order.sources.select_related("source_type")
            ],
            "notes": [
                {"id": n.id, "message": n.message, "type": n.note_type, "at": n.date_created}
                for n in order.notes.order_by("date_created")
            ],
        })

    def delete(self, request, number):
        order = _get(Order._default_manager, number=number)
        try:
            delete_order_and_release_allocations(order)
        except OrderDeletionNotAllowed as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ConsoleOrderStatusView(APIView):
    """Move an order on, as the dashboard does: with its emails, payment and stock."""

    permission_classes = [IsSuperuser]

    def post(self, request, number):
        EventHandler = get_class("order.processing", "EventHandler")
        with transaction.atomic():
            order = _get(Order._default_manager.select_for_update(of=("self",)), number=number)
            old, new = order.status, request.data.get("status")
            if new not in order.available_statuses():
                return Response(
                    {"detail": f"An order that is “{old}” can't become “{new}”"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            try:
                EventHandler(request.user).handle_order_status_change(
                    order, new, user=request.user,
                    note_msg=f"Order status changed from '{old}' to '{new}'",
                )
            except (InvalidOrderStatus, PaymentError) as exc:
                transaction.set_rollback(True)
                return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"number": order.number, "status": order.status})


class ConsoleOrderNotesView(APIView):
    permission_classes = [IsSuperuser]

    def post(self, request, number):
        order = _get(Order._default_manager, number=number)
        message = str(request.data.get("message") or "").strip()
        if not message:
            raise ValidationError({"detail": "A note can't be empty"})
        note = order.notes.create(user=request.user, message=message)
        return Response({"id": note.id}, status=status.HTTP_201_CREATED)


class ConsoleOrderNoteView(APIView):
    permission_classes = [IsSuperuser]

    def delete(self, request, number, note_id):
        _get(_get(Order._default_manager, number=number).notes, pk=note_id).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ConsoleOrderConfirmationView(APIView):
    """Send an order's confirmation email again."""

    permission_classes = [IsSuperuser]

    def post(self, request, number):
        OrderDispatcher = get_class("order.utils", "OrderDispatcher")
        order = _get(Order._default_manager, number=number)
        OrderDispatcher().send_payment_confirmed_email_for_user(order, {"order": order})
        return Response({"sent": True})


class ConsoleOrdersEmailView(APIView):
    """One email to everyone who ordered in the chosen sales periods.

    ``{"sales_periods": [id], "statuses": [str]?, "subject": str, "message": str}``
    and optionally ``"dry_run": true`` (how many would get it) or ``"test_email"``.
    """

    permission_classes = [IsSuperuser]

    def get(self, request):
        return Response({
            "sales_periods": [
                {"id": p.id, "name": p.name, "start": p.start, "end": p.end}
                for p in SalesPeriod.objects.order_by("-start")
            ],
            "statuses": list(settings.OSCAR_ORDER_STATUS_PIPELINE),
        })

    def post(self, request):
        from apps.dashboard.orders import views as dashboard

        keys = ("sales_periods", "statuses", "subject", "message", "bcc_sales")
        form = dashboard.OrderBulkEmailForm({k: request.data[k] for k in keys if k in request.data})
        if not form.is_valid():
            raise ValidationError({
                "detail": " ".join(f"{k}: {e}" for k, v in form.errors.items() for e in v)})
        data = form.cleaned_data
        orders = list(dashboard._deduplicated_orders(
            dashboard._orders_for_bulk_email(data["sales_periods"], data["statuses"])).values())
        if not orders:
            raise ValidationError({"detail": "Nobody matches these sales periods and statuses"})
        if request.data.get("dry_run"):
            return Response({"recipients": [dashboard._order_recipient_email(o) for o in orders]})
        if test_email := str(request.data.get("test_email") or "").strip():
            try:
                test_email = forms.EmailField().clean(test_email)
            except forms.ValidationError as exc:
                raise ValidationError({"detail": " ".join(exc.messages)})
            dashboard._render_and_send_bulk_email(
                data["subject"], data["message"], orders[0], test_email, [], [])
            record("sent a test email")
            return Response({"sent": 1})
        record("emailed customers about their orders")
        dashboard.start_bulk_emails(data["subject"], data["message"], orders, data["bcc_sales"], [])
        return Response({"sending": len(orders)}, status=status.HTTP_202_ACCEPTED)


class ConsolePendingCheckoutsView(APIView):
    """Checkouts that got as far as the payment screen and no further."""

    permission_classes = [IsSuperuser]

    def get(self, request):
        out = []
        for p in PendingCheckout.objects.order_by("-created_at")[:PAGE]:
            snapshot = p.basket_snapshot or {}
            total = snapshot.get("total")
            out.append({
                "id": p.id,
                "reference": p.reference,
                "email": p.email,
                "at": p.created_at,
                "total": str(Decimal(total) + Decimal(p.donation or 0)) if total is not None else None,
                "items": snapshot.get("lines", []),
            })
        return Response(out)


class ConsolePendingCheckoutView(APIView):
    """Turn a checkout into a paid order, once its payment has been seen."""

    permission_classes = [IsSuperuser]

    def post(self, request, pending_id):
        from apps.util.payments import PaymentConfirmationError, confirm_paynow_payment
        from apps.util.views import _place_order_from_pending

        try:
            amount = Decimal(str(request.data.get("amount")))
        except InvalidOperation:
            raise ValidationError({"detail": "amount must be the sum that was paid"})
        with transaction.atomic():
            pending = _get(PendingCheckout.objects.select_for_update(), pk=pending_id)
            result = _place_order_from_pending(pending, amount)
            error = result["error"]
            if not error:
                try:
                    confirm_paynow_payment(result["order"], amount)
                except PaymentConfirmationError as exc:
                    error = str(exc)
            if error:
                transaction.set_rollback(True)
                return Response({"detail": error}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"order_number": result["order"].number}, status=status.HTTP_201_CREATED)


# --- Payments for events --------------------------------------------------------


class ConsolePaymentsWaitingView(APIView):
    """Event sign-up payments nobody has verified yet, across all events."""

    permission_classes = [IsEventsStaff]

    def get(self, request):
        def row(r, name, amount):
            return {
                "id": r.id,
                "event": {"id": r.event_id, "title": r.event.title, "start_date": r.event.start_date},
                "name": name,
                "reference": r.reference,
                "amount": str(amount + r.donation_amount),
                "currency": r.currency,
                "at": r.created_at,
                "proof_url": r.payment_proof.url if r.payment_proof else None,
            }

        waiting = {"status": "pending", "payment_verified": False}
        singles = EventRegistration.objects.filter(group=None, **waiting)
        groups = EventRegistrationGroup.objects.filter(**waiting)
        return Response({
            "registrations": [
                row(r, r.participant.full_name, r.amount)
                for r in singles.select_related("event", "participant").order_by("-created_at")
            ],
            "groups": [
                row(g, g.payer_name, g.amount_total)
                for g in groups.select_related("event").order_by("-created_at")
            ],
        })


# --- Refunds --------------------------------------------------------------------


def _refund(r):
    return {
        "id": r.id,
        "order_number": r.order_number,
        "name": r.name,
        "email": r.email,
        "paynow_phone": r.paynow_phone,
        "amount": str(r.amount),
        "reason": r.reason,
        "status": r.status,
        "refund_number": r.refund_number,
        "at": r.created_at,
    }


class ConsoleRefundsView(APIView):
    permission_classes = [IsSuperuser]

    def get(self, request):
        refunds = RefundRequest.objects.all()
        if wanted := request.query_params.get("status"):
            refunds = refunds.filter(status=wanted)
        return Response([_refund(r) for r in refunds[:PAGE]])


class ConsoleRefundDecisionView(APIView):
    """``{"status": "approved"}`` asks the treasurer to pay; or ``"rejected"``."""

    permission_classes = [IsSuperuser]

    def post(self, request, refund_id):
        with transaction.atomic():
            refund = _get(RefundRequest.objects.select_for_update(), pk=refund_id)
            decision = request.data.get("status")
            if decision not in (RefundRequest.STATUS_APPROVED, RefundRequest.STATUS_REJECTED):
                raise ValidationError({"detail": "status must be approved or rejected"})
            if refund.status == RefundRequest.STATUS_DISBURSED or refund.status == decision:
                return Response(
                    {"detail": f"This refund is already {refund.status}"},
                    status=status.HTTP_409_CONFLICT,
                )
            refund = _filled(RefundApprovalForm, refund, {"status": decision}).save(commit=False)
            refund.processed_by = request.user
            refund.save()
            if decision == RefundRequest.STATUS_APPROVED:
                send_treasurer_email(refund, request.user)
        return Response(_refund(refund))


class ConsoleRefundPaidView(APIView):
    """The treasurer has paid a refund: note it, and tell the customer."""

    permission_classes = [IsTreasurer]

    def post(self, request, refund_id):
        with transaction.atomic():
            refund = _get(RefundRequest.objects.select_for_update(), pk=refund_id)
            if refund.status != RefundRequest.STATUS_APPROVED:
                return Response(
                    {"detail": f"This refund is {refund.status}, not approved"},
                    status=status.HTTP_409_CONFLICT,
                )
            changes = {
                "status": RefundRequest.STATUS_DISBURSED,
                "refund_number": request.data.get("refund_number") or "",
            }
            refund = _filled(RefundDisbursementForm, refund, changes, user=request.user).save(commit=False)
            refund.disbursed_at = timezone.now()
            refund.disbursed_by = request.user
            refund.save()
            send_disbursement_notification(refund, request.user)
        return Response(_refund(refund))


# --- Products and stock -----------------------------------------------------------

STOCK_FIELDS = ("price", "crossed_out_price", "cost_price", "left_to_sell")


def _product(p):
    sr = p.stockrecords.first()
    return {
        "id": p.id,
        "title": p.get_title(),
        "structure": p.structure,
        "parent_id": p.parent_id,
        "is_public": p.is_public,
        "description": p.description,
        "categories": [c.name for c in p.get_categories().all()],
        "price": str(sr.price) if sr and sr.price is not None else None,
        "crossed_out_price": str(sr.crossed_out_price) if sr and sr.crossed_out_price else None,
        "cost_price": str(sr.cost_price) if sr and sr.cost_price is not None else None,
        "left_to_sell": sr.net_stock_level if sr and sr.num_in_stock is not None else None,
        "variants": [_product(c) for c in p.children.order_by("id")] if p.is_parent else [],
    }


def _save_stock(sr, changes):
    """Set prices and stock. Stock is what is left to sell, as on the stock page:
    what is set aside for orders not yet collected comes on top."""
    for name in STOCK_FIELDS:
        if name not in changes:
            continue
        column = "num_in_stock" if name == "left_to_sell" else name
        field = sr._meta.get_field(column)
        value = changes[name]
        try:
            value = field.clean(value, sr) if value not in (None, "") else None
        except forms.ValidationError as exc:
            raise ValidationError({"detail": f"{name}: {' '.join(exc.messages)}"})
        if value is None and name == "price" or value is not None and value < 0:
            raise ValidationError({"detail": f"{name} must be 0 or more"})
        if name == "left_to_sell" and value is not None:
            value += sr.num_allocated or 0
        setattr(sr, column, value)
    sr.save()


def _save_product(product, product_class, changes, parent=None):
    """Save ``changes`` through the dashboard's own product form."""
    ProductForm = get_class("dashboard.catalogue.forms", "ProductForm")
    changes = dict(changes)
    stock = {k: changes.pop(k) for k in STOCK_FIELDS if k in changes}
    categories = changes.pop("category_ids", None)
    for code, value in (changes.pop("attributes", None) or {}).items():
        changes[f"attr_{code}"] = value
    if product is None or changes:
        product = _filled(ProductForm, product, changes, product_class, parent=parent).save()
    if categories is not None:
        found = list(Category.objects.filter(pk__in=categories))
        if len(found) != len(set(categories)):
            raise ValidationError({"detail": "Unknown category"})
        product.categories.set(found)
    if stock:
        sr = product.stockrecords.select_for_update().first()
        if product.is_parent:
            raise ValidationError({"detail": "Set prices and stock on its variants"})
        if sr is None:
            partner = Partner.objects.order_by("id").first()
            if partner is None or "price" not in stock:
                raise ValidationError({"detail": "A price is needed"})
            sr = product.stockrecords.model(
                product=product, partner=partner, partner_sku=f"P{product.pk}")
        _save_stock(sr, stock)
    return product


class ConsoleProductsView(APIView):
    permission_classes = [IsSuperuser]

    def get(self, request):
        products = Product.objects.exclude(structure="child").order_by("title")
        if q := request.query_params.get("q", "").strip():
            products = products.filter(title__icontains=q)
        return Response({
            "products": [_product(p) for p in products],
            "product_types": [{"id": c.id, "name": c.name} for c in ProductClass.objects.all()],
            "categories": [{"id": c.id, "name": c.name} for c in Category.objects.all()],
        })

    def post(self, request):
        """A new product, or with ``parent_id`` a variant of one."""
        changes = dict(request.data)
        parent = type_id = None
        if changes.get("parent_id"):
            parent = _get(Product.objects.exclude(structure="child"), pk=changes.pop("parent_id"))
            possible, reason = parent.can_be_parent(give_reason=True)
            if not possible:
                raise ValidationError({"detail": str(reason)})
            changes["structure"] = "child"
        else:
            changes.pop("parent_id", None)
            changes["structure"] = "standalone"
        type_id = changes.pop("product_type_id", None)
        product_class = (
            parent.get_product_class() if parent else _get(ProductClass.objects, pk=type_id)
        )
        with transaction.atomic():
            product = _save_product(None, product_class, changes, parent=parent)
            if parent:
                parent.structure = Product.PARENT
                parent.save()
        return Response(_product(product), status=status.HTTP_201_CREATED)


class ConsoleProductView(APIView):
    permission_classes = [IsSuperuser]

    def get(self, request, product_id):
        return Response(_product(_get(Product.objects, pk=product_id)))

    def patch(self, request, product_id):
        with transaction.atomic():
            product = _get(Product.objects.select_for_update(of=("self",)), pk=product_id)
            product = _save_product(
                product, product.get_product_class(), request.data, parent=product.parent)
        return Response(_product(Product.objects.get(pk=product.pk)))

    def delete(self, request, product_id):
        _get(Product.objects, pk=product_id).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- FAQ, the banner across the top, opening and closing ----------------------------


def _faq(item):
    return {"id": item.id, "question": item.question, "answer": item.answer,
            "position": item.position, "is_active": item.is_active}


class ConsoleFAQsView(APIView):
    permission_classes = [IsSuperuser]

    def get(self, request):
        return Response([_faq(i) for i in FAQItem.objects.all()])

    def post(self, request):
        item = _filled(FAQItemForm, None, request.data).save()
        return Response(_faq(item), status=status.HTTP_201_CREATED)


class ConsoleFAQView(APIView):
    permission_classes = [IsSuperuser]

    def patch(self, request, faq_id):
        return Response(_faq(_filled(FAQItemForm, _get(FAQItem.objects, pk=faq_id), request.data).save()))

    def delete(self, request, faq_id):
        _get(FAQItem.objects, pk=faq_id).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ConsoleShopSettingsView(APIView):
    """Whether the shop is open, when it closes, and the banner across the top."""

    permission_classes = [IsSuperuser]

    def get(self, request):
        config = ShopConfig.objects.filter(pk=1).first() or ShopConfig()
        banner = TextBanner.objects.filter(pk=1).first() or TextBanner(is_active=False)
        return Response({
            "shop_open": config.shop_open,
            "shop_open_public": config.shop_open_public,
            "close_datetime": config.close_datetime,
            "banner_text": banner.text,
            "banner_is_active": banner.is_active,
        })

    def patch(self, request):
        banner = {k.removeprefix("banner_"): v for k, v in request.data.items()
                  if k.startswith("banner_")}
        config = {k: v for k, v in request.data.items() if not k.startswith("banner_")}
        with transaction.atomic():
            if config:
                _filled(ShopConfigForm, ShopConfig.get(), config).save()
            if banner:
                item = TextBanner.objects.filter(pk=1).first() or TextBanner(pk=1)
                _filled(TextBannerForm, item, banner).save()
        return self.get(request)
