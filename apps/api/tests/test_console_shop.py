"""Orders, refunds, products, stock and settings through the console API: the same
outcome as the dashboard pages, for the same people."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Group
from django.core import mail
from django.test import override_settings
from django.utils import timezone
from oscar.core.loading import get_model
from rest_framework.test import APITestCase

from apps.api.tests.test_activity import superuser, write_routes
from apps.api.tests.test_workbench_feed import order, personal
from apps.api.tests.utils import (
    auth_client, create_event, create_product, create_shipping_method, create_user, plain_senders,
)

Order = get_model("order", "Order")
PendingCheckout = get_model("checkout", "PendingCheckout")
Product = get_model("catalogue", "Product")
RefundRequest = get_model("refund", "RefundRequest")
ShippingEventType = get_model("order", "ShippingEventType")

CONSOLE = "/api/v1/console"


@plain_senders
class ConsoleShopTests(APITestCase):
    def setUp(self):
        self.user = superuser()
        auth_client(self.client, email=self.user.email)
        self.pin = create_product("Pin", Decimal("8"), num_in_stock=10)

    def call(self, method, path, data=None, expect=200):
        r = getattr(self.client, method)(f"{CONSOLE}/{path}", data, format="json")
        self.assertEqual(r.status_code, expect, getattr(r, "data", r))
        return r.data

    def test_only_superusers(self):
        staff = create_user("staff@example.com")
        staff.is_staff = True
        staff.save()
        staff.groups.add(*[Group.objects.get_or_create(name=n)[0]
                           for n in ("Events", "Merch Sales", "Merch Management")])
        auth_client(self.client, email=staff.email)
        names = ("orders", "orders/email", "pending-checkouts", "refunds", "products", "faqs",
                 "shop-settings", "orders/1", "products/1")
        for name in names:
            self.call("get", name, expect=403)
        for address, match in write_routes():
            if getattr(match.func, "cls", None) and match.func.cls.__module__.endswith("console_shop"):
                r = self.client.post(address, {}, format="json")
                self.assertEqual(r.status_code, 403, address)
        self.call("get", "payments-waiting")

    def test_an_order_status_brings_its_email_and_stock(self):
        o = order("1001", [(self.pin, 2)], status="Payment confirmed")
        stock = self.pin.stockrecords.get()
        stock.allocate(2)
        ShippingEventType.objects.get_or_create(code="collected", defaults={"name": "Collected"})
        self.call("post", f"orders/{o.number}/status", {"status": "Pending payment confirmation"}, 400)
        self.assertEqual(self.call("get", f"orders/{o.number}")["can_become"][-1], "Cancelled")
        self.call("post", f"orders/{o.number}/status", {"status": "Collected"})
        o.refresh_from_db()
        stock.refresh_from_db()
        self.assertEqual((o.status, stock.num_in_stock, stock.num_allocated), ("Collected", 8, 0))
        self.call("delete", f"orders/{o.number}", expect=409)
        note = self.call("post", f"orders/{o.number}/notes", {"message": "Left at the desk"}, 201)
        self.assertIn("Left at the desk",
                      [n["message"] for n in self.call("get", f"orders/{o.number}")["notes"]])
        self.call("delete", f"orders/{o.number}/notes/{note['id']}", expect=204)
        self.assertEqual([x["number"] for x in self.client.get(f"{CONSOLE}/orders?q=100").data], ["1001"])

    def test_bulk_email(self):
        period = get_model("order", "SalesPeriod").objects.create(
            name="Now", start=timezone.now() - timedelta(days=1), end=timezone.now() + timedelta(days=1))
        order("1001", [(self.pin, 1)])
        data = {"sales_periods": [period.id], "subject": "Hi", "message": "Order {{order_number}}"}
        got = self.call("post", "orders/email", {**data, "dry_run": True})
        self.assertEqual((len(got["recipients"]), len(mail.outbox)), (1, 0))
        self.call("post", "orders/email", {**data, "test_email": "nope"}, 400)
        self.call("post", "orders/email", {**data, "test_email": "me@example.com"})
        self.assertEqual(mail.outbox[0].to, ["me@example.com"])
        self.call("post", "orders/email", {**data, "statuses": ["Cancelled"]}, 400)

    @override_settings(TREASURER_EMAIL="treasurer@example.com")
    def test_refunds(self):
        refund = personal(RefundRequest, amount=8, status="pending", email="buyer@example.com")
        self.call("post", f"refunds/{refund.id}/decision", {"status": "disbursed"}, 400)
        self.call("post", f"refunds/{refund.id}/decision", {"status": "approved"})
        self.assertEqual(mail.outbox[-1].to, ["treasurer@example.com"])
        self.call("post", f"refunds/{refund.id}/decision", {"status": "approved"}, 409)
        self.call("post", f"refunds/{refund.id}/paid", {"refund_number": "7"}, 403)
        self.user.email = "treasurer@example.com"
        self.user.save()
        self.call("post", f"refunds/{refund.id}/paid", {"refund_number": "7"})
        refund.refresh_from_db()
        self.assertEqual((refund.status, refund.refund_number, refund.disbursed_by, refund.processed_by),
                         ("disbursed", "7", self.user, self.user))
        self.assertEqual(mail.outbox[-1].to, ["buyer@example.com"])
        self.assertEqual([r["id"] for r in self.client.get(f"{CONSOLE}/refunds?status=disbursed").data],
                         [refund.id])

    def test_products_and_stock(self):
        self.pin.stockrecords.update(num_allocated=3)
        got = self.call("patch", f"products/{self.pin.id}",
                        {"title": "Badge", "left_to_sell": 20, "price": "9.50", "crossed_out_price": "12"})
        self.assertEqual((got["title"], got["left_to_sell"], got["price"], got["crossed_out_price"]),
                         ("Badge", 20, "9.50", "12.00"))
        self.assertEqual(self.pin.stockrecords.get().num_in_stock, 23)
        self.pin.refresh_from_db()
        self.assertTrue(self.pin.is_public)
        for bad in ({"price": -1}, {"price": None}, {"left_to_sell": "many"}, {"colour": "red"},
                    {"title": ""}, {"category_ids": [99]}):
            self.call("patch", f"products/{self.pin.id}", bad, 400)

        get_model("catalogue", "Category").add_root(name="Shirts")
        types = self.call("get", "products")
        new = self.call("post", "products", {
            "product_type_id": types["product_types"][0]["id"], "title": "Shirt",
            "is_public": False, "category_ids": [types["categories"][0]["id"]]}, 201)
        self.assertFalse(new["is_public"])
        size = self.call("post", "products", {
            "parent_id": new["id"], "title": "Shirt - M", "price": "28", "left_to_sell": 5}, 201)
        got = self.call("get", f"products/{new['id']}")
        self.assertEqual((got["structure"], [v["id"] for v in got["variants"]]), ("parent", [size["id"]]))
        self.call("patch", f"products/{new['id']}", {"price": "5"}, 400)
        self.call("patch", f"products/{size['id']}", {"left_to_sell": 6})
        self.assertEqual(Product.objects.get(pk=size["id"]).structure, "child")
        self.call("delete", f"products/{new['id']}", expect=204)

    def test_settings_and_faqs(self):
        self.call("patch", "shop-settings", {"shop_open": False,
                                             "close_datetime": "2027-02-01T18:00:00+08:00",
                                             "banner_text": "Closing soon"})
        got = self.call("get", "shop-settings")
        self.assertEqual((got["shop_open"], got["shop_open_public"], got["banner_text"]),
                         (False, True, "Closing soon"))
        self.assertEqual(timezone.localtime(got["close_datetime"]).hour, 18)
        faq = self.call("post", "faqs", {"question": "When?", "answer": "Soon"}, 201)
        self.assertEqual(self.call("patch", f"faqs/{faq['id']}", {"position": 4})["answer"], "Soon")
        self.call("delete", f"faqs/{faq['id']}", expect=204)

    def test_payments_waiting(self):
        event = create_event(title="Walk")
        person = personal(get_model("event", "Participant"), first_name="A", last_name="B")
        reg = personal(get_model("event", "EventRegistration"), event=event, participant=person,
                       amount=Decimal(20), donation_amount=Decimal(5), status="pending", currency="SGD")
        got = self.call("get", "payments-waiting")
        self.assertEqual([(r["id"], r["name"], r["amount"]) for r in got["registrations"]],
                         [(reg.id, "A B", "25.00")])

    def test_a_pending_checkout_becomes_an_order_only_for_the_right_sum(self):
        create_shipping_method("ONSITE")
        get_model("order", "PaymentEventType").objects.get_or_create(
            code="paynow-auto-verified", defaults={"name": "paynow-auto-verified"})
        self.client.post("/api/v1/onsite/pending",
                         {"products": [{"id": self.pin.id, "quantity": 1}]}, format="json")
        [waiting] = self.call("get", "pending-checkouts")
        orders = Order.objects.count()
        self.call("post", f"pending-checkouts/{waiting['id']}", {"amount": "1"}, 400)
        self.assertEqual((Order.objects.count(), PendingCheckout.objects.count()), (orders, 1))
        made = self.call("post", f"pending-checkouts/{waiting['id']}", {"amount": waiting["total"]}, 201)
        self.assertEqual(Order.objects.get(number=made["order_number"]).status,
                         "Payment automatically confirmed")
