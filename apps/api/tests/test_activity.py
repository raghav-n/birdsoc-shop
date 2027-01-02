"""The staff activity log: that nothing staff can do is missing from it, who it
says did it, and that it holds nothing about a customer."""
from __future__ import annotations

import json
import re
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.http import HttpResponse, JsonResponse
from django.test import RequestFactory, TestCase, override_settings
from django.urls import get_resolver
from django.utils import timezone
from oscar.core.loading import get_model
from rest_framework.test import APITestCase

from apps.activity import recorder
from apps.activity.describe import entries
from apps.activity.middleware import ActivityMiddleware
from apps.activity.models import StaffActivity
from apps.api.tests.test_workbench_feed import order, personal
from apps.api.tests.utils import (
    auth_client, create_event, create_product, create_shipping_method, create_user,
)
from apps.event.models import EventGroup
from apps.util.workbench_feed import build_feed

OrganizedEvent = get_model("event", "OrganizedEvent")
Participant = get_model("event", "Participant")
EventParticipant = get_model("event", "EventParticipant")
EventRegistration = get_model("event", "EventRegistration")
EventRegistrationGroup = get_model("event", "EventRegistrationGroup")
Form = get_model("form", "Form")

WRITES = ("post", "put", "patch", "delete")
STAFF_AREAS = re.compile(r"/(?:dashboard|admin)/|/api/v1/(?:console|onsite|orders)/")


def write_routes():
    """(address, resolver match) for every route that takes more than a GET."""
    def walk(patterns, route="", spaces=()):
        for p in patterns:
            here = route + str(p.pattern)
            if hasattr(p, "url_patterns"):
                yield from walk(p.url_patterns, here, spaces + ((p.namespace,) if p.namespace else ()))
                continue
            view = getattr(p.callback, "view_class", None) or getattr(p.callback, "cls", None)
            actions = getattr(p.callback, "actions", None)
            if "(?P<format>" in here or view and not any(
                m in actions if actions else hasattr(view, m) for m in WRITES
            ):
                continue
            address = re.sub(r"<[^>]*>", "1", re.sub(r"\(\?P<\w+>(?:[^()]|\([^()]*\))*\)", "1", here))
            address = "/" + re.sub(r"[\^$\\]", "", address)
            yield address, SimpleNamespace(
                route=here, view_name=":".join((*spaces, str(p.name))), func=p.callback, kwargs={})

    return list(walk(get_resolver().url_patterns))


def superuser():
    user = create_user("super@example.com", first_name="Mei", last_name="")
    user.is_staff = user.is_superuser = True
    user.save()
    return user


class EveryRouteTests(TestCase):
    def test_every_write_route_is_known_to_be_staff_work_or_not(self):
        """A new route outside the staff areas has to be put in one of the lists in
        recorder.py: customers' own, the system's, or a guide's."""
        unknown = [
            address for address, _ in write_routes()
            if not STAFF_AREAS.match(address) and not any(
                known.match(address) for known in
                (recorder.PUBLIC_PATHS, recorder.SYSTEM_PATHS, recorder.GUIDE_PATHS))
        ]
        self.assertEqual(unknown, [])

    def test_every_staff_write_route_is_logged_even_if_it_saves_nothing(self):
        user = superuser()
        routes = [
            (a, m) for a, m in write_routes()
            if STAFF_AREAS.match(a) and not recorder.PUBLIC_PATHS.match(a)
        ]
        self.assertGreater(len(routes), 300)
        for address, match in routes:
            request = RequestFactory().post(address)
            request.user, request.resolver_match = user, match
            done = JsonResponse({}) if address.startswith("/api/") else HttpResponse(status=302)
            before = StaffActivity.objects.count()
            ActivityMiddleware(lambda r: done)(request)
            with self.subTest(address):
                self.assertEqual(StaffActivity.objects.count() - before,
                                 0 if match.view_name in recorder.SILENT else 1)

    def test_the_lists_name_things_that_exist(self):
        names = {m.view_name for _, m in write_routes()}
        self.assertEqual(recorder.SILENT - names, set())
        self.assertEqual(set(recorder.ACTIONS) - names, set())
        for label in (recorder.IGNORED_MODELS | recorder.DETAIL_MODELS | set(recorder.LABELS)
                      | set(recorder.VALUES)):
            apps.get_model(label)
        for label, fields in recorder.VALUES.items():
            self.assertLessEqual(
                fields, {f.name for f in apps.get_model(label)._meta.concrete_fields})


# CI's sender address ends in a line break, which no email accepts.
@override_settings(DEFAULT_FROM_EMAIL="shop@example.com", OSCAR_FROM_EMAIL="shop@example.com", REPLY_TO_EMAIL=None)
class LogTestCase(APITestCase):
    def setUp(self):
        self.user = superuser()
        auth_client(self.client, email=self.user.email)
        self.user.refresh_from_db()
        self.client.force_login(self.user)
        self.event = create_event(title="Sentosa walk")
        self.start()

    def start(self):
        """Look only at what is logged from here on."""
        self.since = getattr(StaffActivity.objects.first(), "id", 0)

    def rows(self):
        return list(StaffActivity.objects.filter(id__gt=self.since).order_by("id"))

    def logged(self):
        return [(r.action, r.object_type, r.fields) for r in self.rows()]

    def sign_up(self, **flags):
        ep = personal(EventParticipant, event=self.event, checkpoints=[],
                      participant=personal(Participant, quantity=1), **flags)
        self.start()
        return ep


class ConsoleRequestTests(LogTestCase):
    """Each console endpoint that writes, called for real."""

    def requests(self):
        console = "/api/v1/console"
        event = f"{console}/events/{self.event.id}"
        group = EventGroup.objects.create(name="Big Day", slug="big-day")
        grouped = create_event(title="Ubin")
        OrganizedEvent.objects.filter(pk=grouped.pk).update(group=group)
        in_group = EventParticipant.objects.create(
            event=grouped, is_confirmed=True,
            participant=Participant.objects.create(first_name="A", email="a@example.com"))
        in_group_at = f"{console}/event-groups/{group.id}/participants"
        lottery = create_event(title="Draw")
        OrganizedEvent.objects.filter(pk=lottery.pk).update(signup_mode="lottery")
        draw = f"{console}/events/{lottery.id}"

        def ep(event=self.event, **flags):
            return personal(EventParticipant, event=event, checkpoints=[],
                            participant=personal(Participant, quantity=1), **flags)

        ep(lottery, is_lottery_pending=True)
        lost = ep(lottery, is_lottery_lost=True)
        person = ep(is_confirmed=True)
        at = f"{event}/participants/{person.id}"
        kept = ep(is_confirmed=True)
        reg = personal(EventRegistration, event=self.event, participant=person.participant,
                       amount=5, status="pending", currency="SGD")
        payer = personal(EventRegistrationGroup, event=self.event, amount_total=5,
                         status="pending", currency="SGD")
        form = Form.objects.create(name="Feedback", slug="feedback", event_group=group)
        pin = create_product("Pin", Decimal("8"), num_in_stock=10)
        sold = order("1001", [(pin, 1)], status="Payment confirmed")
        create_shipping_method("ONSITE")
        start = timezone.now().isoformat()
        from django.core.files.uploadedfile import SimpleUploadedFile

        gif = SimpleUploadedFile("a.gif", b"GIF89a\x01\x00\x01\x00\x00\x00\x00;", "image/gif")
        refund = personal(get_model("refund", "RefundRequest"), amount=8, status="pending")
        approved = personal(get_model("refund", "RefundRequest"), amount=8, status="approved")
        faq = get_model("faq", "FAQItem").objects.create(question="When?", answer="Soon")
        mug = create_product("Mug", Decimal("8"), num_in_stock=10)
        new = order("1002", [(pin, 1)], status="Payment confirmed")
        gone = order("1003", [(pin, 1)], status="Payment confirmed")
        note = new.notes.first()
        get_model("order", "SalesPeriod").objects.create(
            id=1, name="2027", start=timezone.now() - timedelta(days=9),
            end=timezone.now() + timedelta(days=9))
        sale = {"products": [{"id": pin.id, "quantity": 1}]}
        return [
            ("console-events-list", "post", f"{console}/events", {"title": "New", "start_date": start}),
            ("console-events-detail", "patch", event, {"title": "Ubin walk"}),
            ("console-events-toggle-attendance", "post", f"{at}/toggle-attendance", {}),
            ("console-events-update-participant", "patch", at, {"notes": "Secret too"}),
            ("console-events-promote-from-waitlist", "post",
             f"{event}/participants/{ep(is_waitlisted=True).id}/promote-from-waitlist", {}),
            ("console-events-remove-participant", "delete", f"{at}/remove", None),
            ("console-events-regenerate-guide-token", "post", f"{event}/regenerate-guide-token", {}),
            ("console-events-send-followup-email", "post", f"{event}/send-followup-email",
             {"subject": "Secret", "body": "Secret", "ep_ids": [kept.id]}),
            ("console-events-send-test-lottery-emails", "post", f"{draw}/send-test-lottery-emails",
             {"email": "secret@example.com"}),
            ("console-events-preview-lottery-draw", "post", f"{draw}/preview-lottery-draw", {}),
            ("console-events-run-lottery-draw", "post", f"{draw}/run-lottery-draw", {}),
            ("console-events-promote-from-lottery", "post",
             f"{draw}/participants/{lost.id}/promote-from-lottery", {}),
            ("console-verify-registration", "post", f"{console}/event-registrations/{reg.id}/verify", {}),
            ("console-verify-group", "post",
             f"{console}/event-registration-groups/{payer.id}/verify", {}),
            ("console-registration-toggle", "post", f"{console}/registration-toggle",
             {"registration_closed": True}),
            ("console-event-images", "post", f"{console}/event-images", {"file": gif}),
            ("console-event-group-detail", "patch", f"{console}/event-groups/{group.id}",
             {"quick_edit_fields": ["_driving"][:0], "checkpoint_labels": ["In", "Out"]}),
            ("console-event-group-participants", "post", in_group_at,
             {"event_id": grouped.id, "name": "Secret Person", "phone_number": "91234567"}),
            ("console-event-group-checkpoint", "post", f"{in_group_at}/{in_group.id}/checkpoint",
             {"checkpoint": 1, "slot": 0}),
            ("console-event-group-guide-token", "post",
             f"{console}/event-groups/{group.id}/regenerate-guide-token", {}),
            ("console-event-group-followup-email", "post",
             f"{console}/event-groups/{group.id}/send-followup-email",
             {"subject": "Secret", "body": "Secret", "ep_ids": [in_group.id]}),
            ("console-forms", "post", f"{console}/forms", {"name": "Another"}),
            ("console-form-detail", "patch", f"{console}/forms/{form.id}", {"name": "Thoughts"}),
            ("console-form-invites", "post", f"{console}/forms/{form.id}/invites", {}),
            ("console-users-detail", "patch", f"{console}/users/{create_user('e@example.com').id}",
             {"groups": ["Events"]}),
            ("onsite-calculate", "post", "/api/v1/onsite/calculate", sale),
            ("onsite-order", "post", "/api/v1/onsite/order", sale),
            ("onsite-pending", "post", "/api/v1/onsite/pending", sale),
            ("console-products", "post", f"{console}/products",
             {"product_type_id": pin.product_class_id, "title": "Cap", "price": "9",
              "left_to_sell": 3}),
            ("console-product", "patch", f"{console}/products/{pin.id}", {"left_to_sell": 4}),
            ("console-product", "delete", f"{console}/products/{mug.id}", None),
            ("console-order-status", "post", f"{console}/orders/{new.number}/status",
             {"status": "Cancelled"}),
            ("console-order-notes", "post", f"{console}/orders/{new.number}/notes",
             {"message": "Secret"}),
            ("console-order-note", "delete", f"{console}/orders/{new.number}/notes/{note.id}", None),
            ("console-order-confirmation", "post", f"{console}/orders/{new.number}/confirmation", {}),
            ("console-order", "delete", f"{console}/orders/{gone.number}", None),
            ("console-orders-email", "post", f"{console}/orders/email",
             {"sales_periods": [1], "subject": "Secret", "message": "Secret",
              "test_email": "secret@example.com"}),
            ("console-refund-decision", "post", f"{console}/refunds/{refund.id}/decision",
             {"status": "rejected"}),
            ("console-refund-paid", "post", f"{console}/refunds/{approved.id}/paid",
             {"refund_number": "Secret"}),
            ("console-faqs", "post", f"{console}/faqs", {"question": "Where?", "answer": "Here"}),
            ("console-faq", "patch", f"{console}/faqs/{faq.id}", {"is_active": False}),
            ("console-shop-settings", "patch", f"{console}/shop-settings",
             {"shop_open": False, "banner_text": "Closed"}),
            ("orders-collect", "post", f"/api/v1/orders/{sold.number}/collect", {}),
        ]

    CHANGES_NOTHING = {"console-events-preview-lottery-draw", "onsite-calculate"}
    # Called for real in test_quick_edit_field, test_cash_sale and test_console_shop.
    ELSEWHERE = {"console-event-group-extra-field", "onsite-confirm-cash",
                 "console-pending-checkout"}

    @override_settings(TREASURER_EMAIL="super@example.com")
    def test_each_one_is_logged(self):
        state = {"closed": False}
        called = set()
        with patch("apps.event.utils.get_global_registration_closed", lambda: state["closed"]), \
                patch("apps.event.utils.open", create=True):
            for name, method, address, data in self.requests():
                called.add(name)
                self.start()
                fmt = "multipart" if name == "console-event-images" else "json"
                r = getattr(self.client, method)(address, data, format=fmt)
                with self.subTest(name):
                    self.assertLess(r.status_code, 300, getattr(r, "data", r))
                    rows = self.rows()
                    self.assertEqual(bool(rows), name not in self.CHANGES_NOTHING)
                    for row in rows:
                        self.assertEqual((row.by, row.user, row.via), ("staff", self.user, name))
                    self.assertNotRegex(
                        json.dumps([[x.action, x.label, x.fields, x.changes] for x in rows]),
                        r"(?i)secret|@|9123")
        api = {m.view_name for a, m in write_routes() if a.startswith("/api/") and STAFF_AREAS.match(a)}
        self.assertEqual(api - called - self.ELSEWHERE, set(), "add a request for it above")


class WhatIsLoggedTests(LogTestCase):
    def patch_event(self, **data):
        return self.client.patch(f"/api/v1/console/events/{self.event.id}", data, format="json")

    def test_an_event_change_has_its_fields_and_public_values(self):
        self.patch_event(title="Ubin walk", max_participants=20, description="Write to me",
                         confirmed_email_template="Secret")
        [row] = self.rows()
        self.assertEqual((row.action, row.object_type, row.object_id, row.label, row.event_id),
                         ("changed", "event.organizedevent", str(self.event.id), "Ubin walk",
                          self.event.id))
        self.assertEqual(set(row.fields), {"title", "max_participants", "description",
                                           "confirmed_email_template"})
        self.assertEqual(row.changes["title"], ["Sentosa walk", "Ubin walk"])
        self.assertEqual(set(row.changes), {"title", "max_participants"})

    def test_what_changed_nothing_or_was_refused_is_not_logged(self):
        self.assertEqual(self.patch_event(title="Sentosa walk").status_code, 200)
        self.assertEqual(self.patch_event(title="X", blog_url="https://example.com").status_code, 400)
        self.assertEqual(self.client.delete("/api/v1/console/events/9999").status_code, 404)
        auth_client(self.client, email="nobody@example.com")
        self.start()
        self.assertEqual(self.patch_event(title="X").status_code, 403)
        self.assertEqual(self.rows(), [])

    def test_a_deleted_event_keeps_its_name_and_takes_one_row(self):
        self.sign_up(is_confirmed=True)
        pk = self.event.id
        self.client.delete(f"/api/v1/console/events/{pk}")
        [row] = self.rows()
        self.assertEqual((row.action, row.label, row.event_id), ("deleted", "Sentosa walk", pk))

    def test_a_queryset_update_is_logged_row_by_row(self):
        ep = self.sign_up(is_confirmed=True)
        EventRegistration.objects.create(event=self.event, participant=ep.participant, amount=5,
                                         reference="Secret")
        self.start()
        self.client.delete(f"/api/v1/console/events/{self.event.id}/participants/{ep.id}/remove")
        self.assertEqual(self.logged(), [
            ("changed", "event.eventregistration", ["status"]),
            ("changed", "event.eventparticipant", ["is_confirmed", "is_cancelled"]),
        ])
        self.assertEqual({r.label for r in self.rows()}, {""})
        self.assertEqual({r.event_id for r in self.rows()}, {self.event.id})

    def test_quick_edit_field(self):
        group = EventGroup.objects.create(name="Big Day", slug="big-day",
                                          quick_edit_fields=["driving"])
        OrganizedEvent.objects.filter(pk=self.event.pk).update(group=group)
        ep = self.sign_up()
        options = {"driving": {"key": "driving", "type": "string", "enum": None}}
        with patch("apps.api.views.console_events._quick_edit_options", return_value=options):
            r = self.client.patch(
                f"/api/v1/console/event-groups/{group.id}/participants/{ep.id}/extra",
                {"key": "driving", "value": "Secret"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self.logged(), [("changed", "event.eventparticipant", ["extra_json"])])

    def test_cash_sale(self):
        pin = create_product("Pin", Decimal("8"), num_in_stock=10)
        create_shipping_method("ONSITE")
        pending = self.client.post("/api/v1/onsite/pending", {
            "products": [{"id": pin.id, "quantity": 2}]}, format="json").data
        self.start()
        r = self.client.post("/api/v1/onsite/confirm-cash",
                             {"order_number": pending["order_number"]}, format="json")
        self.assertLess(r.status_code, 300, r.data)
        # An order's lines, payment and so on are part of making it.
        made = [r for r in self.rows() if r.action == "created"]
        self.assertIn("order.order", {r.object_type for r in made})
        self.assertNotIn("order.line", {r.object_type for r in made})
        self.assertEqual({r.via for r in made}, {"onsite-confirm-cash"})

    def test_dashboard_and_admin_changes(self):
        pin = create_product("Pin", Decimal("8"), num_in_stock=10)
        stock = pin.stockrecords.get()
        refund = personal(get_model("refund", "RefundRequest"), amount=8, status="pending")
        other = create_user("other@example.com")
        faq = get_model("faq", "FAQItem").objects.create(question="When?", answer="Soon")
        voucher = personal(get_model("voucher", "Voucher"), start_datetime=timezone.now(),
                           end_datetime=timezone.now())
        form = {"title": "Walk", "start_date": "2027-02-01 08:00", "price_incl_tax": "0",
                "currency": "SGD"}
        from apps.dashboard.catalogue.views import _build_stock_groups

        [field] = [r["field"] for s in _build_stock_groups() for g in s["groups"] for r in g["rows"]]
        cases = [
            ("/dashboard/events/create/", form, ("created", "event.organizedevent")),
            ("/dashboard/catalogue/stock-levels/", {field: "7"}, ("changed", "partner.stockrecord")),
            (f"/dashboard/faq/{faq.id}/delete/", {}, ("deleted", "faq.faqitem")),
            (f"/admin/auth/group/{Group.objects.get(name='Events').id}/change/",
             {"name": "Events", "permissions": ["1"]}, ("changed", "auth.group")),
            ("/admin/auth/user/", {"action": "delete_selected", "_selected_action": [other.id],
                                   "post": "yes"}, ("deleted", "auth.user")),
            (f"/admin/voucher/voucher/{voucher.id}/delete/", {"post": "yes"},
             ("deleted", "voucher.voucher")),
            (f"/dashboard/refund/{refund.id}/", {"status": "rejected"},
             ("changed", "refund.refundrequest")),
        ]
        for address, data, expected in cases:
            self.start()
            r = self.client.post(address, data)
            with self.subTest(address):
                self.assertEqual(r.status_code, 302, address)
                rows = self.rows()
                self.assertIn(expected, [(x.action, x.object_type) for x in rows])
                self.assertEqual({(x.by, x.user) for x in rows}, {("staff", self.user)})
                self.assertNotRegex(json.dumps([[x.label, x.changes] for x in rows]), r"(?i)secret|@")
        row = StaffActivity.objects.get(object_type="partner.stockrecord", object_id=str(stock.id),
                                        action="changed")
        self.assertEqual((row.label, row.changes), ("Pin", {"num_in_stock": [10, 7]}))

    def test_a_change_of_permissions(self):
        other = create_user("other@example.com")
        self.start()
        self.client.patch(f"/api/v1/console/users/{other.id}", {"groups": ["Events"]}, format="json")
        self.assertEqual(self.logged(), [("changed", "auth.user", ["groups"]),
                                         ("changed", "auth.user", ["is_staff"])])
        self.assertEqual({(r.object_id, r.label) for r in self.rows()}, {(str(other.id), "")})
        self.start()
        other.groups.remove(Group.objects.get(name="Events"))
        self.assertEqual(self.logged(), [("changed", "auth.user", ["groups"])])

    def test_a_category_deleted_from_the_tree(self):
        category = get_model("catalogue", "Category").add_root(name="Shirts")
        self.start()
        category.delete()
        self.assertEqual([(r.action, r.label) for r in self.rows()], [("deleted", "Shirts")])


class WhoDidItTests(LogTestCase):
    def test_a_guide_link(self):
        ep = self.sign_up(is_confirmed=True)
        self.client.logout()
        self.client.credentials()
        self.client.post(f"/api/v1/guide/{self.event.guide_token}/participants/{ep.id}/toggle-attendance")
        [row] = self.rows()
        self.assertEqual((row.by, row.user, row.fields), ("guide", None, ["attended"]))
        self.assertNotIn(str(self.event.guide_token), json.dumps([row.via, row.label, row.object_id]))

    @override_settings(INTERNAL_API_TOKEN="t")
    def test_commands_and_server_calls_are_the_system(self):
        self.client.put(f"/api/v1/events/{self.event.id}/blog-link",
                        {"url": "https://singaporebirds.com/a"}, format="json",
                        headers={"X-Internal-Token": "t"})
        self.sign_up(is_lottery_lost=True)
        OrganizedEvent.objects.filter(pk=self.event.pk).update(
            signup_mode="lottery", lottery_drawn_at=timezone.now())
        call_command("send_lottery_result_emails")
        rows = list(StaffActivity.objects.filter(event_id=self.event.id))
        self.assertIn(["blog_url"], [r.fields for r in rows])
        self.assertIn(["lottery_result_email_sent_at"], [r.fields for r in rows])
        self.assertEqual({(r.by, r.user) for r in rows}, {("system", None)})
        self.event.refresh_from_db()
        self.assertIsNone(self.event.last_edited_by)

    def test_customers_are_not_logged_nor_are_staff_as_customers(self):
        sign_up = {"first_name": "P", "last_name": "L", "email": "p@example.com",
                   "phone_number": "+6512345678", "emergency_contact_name": "E",
                   "emergency_contact_phone": "+6500000000", "quantity": 1}
        for _ in range(2):
            r = self.client.post(f"/api/v1/events/{self.event.id}/register", sign_up, format="json")
            self.assertLess(r.status_code, 300, r.data)
            self.client.patch("/api/v1/users/me/", {"first_name": "New"}, format="json")
            self.client.logout()
            self.client.credentials()
            sign_up["email"] = "q@example.com"
        self.assertEqual(EventParticipant.objects.count(), 2)
        self.assertEqual(self.rows(), [])


class TogetherTests(LogTestCase):
    def test_a_change_undone_takes_its_row_with_it(self):
        with self.assertRaises(RuntimeError), transaction.atomic():
            self.event.title = "Gone"
            self.event.save()
            self.assertEqual(len(self.rows()), 1)
            raise RuntimeError
        self.assertEqual(self.rows(), [])

    def test_a_failed_lookup_does_not_undo_the_work(self):
        """SQLite carries on after a failed query. Postgres, which the shop runs on,
        refuses the rest of the transaction unless the query had its own savepoint."""
        savepoints = []

        def broken(*args):
            savepoints.append(len(connection.savepoint_ids))
            raise DatabaseError("no")

        outside = len(connection.savepoint_ids)
        with patch.object(recorder, "_read", recorder._quietly(broken)), self.assertLogs("apps.activity.recorder"):
            OrganizedEvent.objects.filter(pk=self.event.pk).update(title="Still saved")
        self.event.refresh_from_db()
        self.assertEqual(self.event.title, "Still saved")
        self.assertTrue(savepoints and all(n > outside for n in savepoints))

    def test_a_fault_in_the_log_does_not_stop_the_work(self):
        for broken in ("_object", "_differs"):
            with patch(f"apps.activity.recorder.{broken}", side_effect=RuntimeError), \
                    self.assertLogs("apps.activity.recorder", "ERROR"):
                r = self.client.patch(f"/api/v1/console/events/{self.event.id}",
                                      {"title": broken}, format="json")
            self.assertEqual((r.status_code, r.data["title"]), (200, broken))
        with patch("apps.activity.recorder._command", "x" * 999), \
                patch("apps.activity.models.StaffActivity.objects.using", side_effect=RuntimeError), \
                self.assertLogs("apps.activity.recorder", "ERROR"):
            self.event.save()
            OrganizedEvent.objects.filter(pk=self.event.pk).update(title="Still saved")
        self.event.refresh_from_db()
        self.assertEqual(self.event.title, "Still saved")

    def test_an_account_that_did_things_can_be_deleted(self):
        self.client.patch(f"/api/v1/console/events/{self.event.id}", {"title": "X"}, format="json")
        self.user.delete()
        self.assertEqual([(r.by, r.user) for r in self.rows()][0], ("staff", None))

    def test_it_is_only_added_to(self):
        self.event.delete()
        row = self.rows()[0]
        for change in (row.save, row.delete, StaffActivity.objects.all().delete,
                       lambda: StaffActivity.objects.update(action="x")):
            self.assertRaises(TypeError, change)


class ReadingItTests(LogTestCase):
    def edit(self, **data):
        self.client.patch(f"/api/v1/console/events/{self.event.id}", data, format="json")

    def test_the_event_page(self):
        other = create_event(title="Elsewhere")
        self.edit(title="Ubin walk", is_active=False)
        self.client.patch(f"/api/v1/console/events/{other.id}", {"title": "X"}, format="json")
        ep = self.sign_up(is_confirmed=True)
        self.client.post(f"/api/v1/console/events/{self.event.id}/participants/{ep.id}/toggle-attendance")
        mine = [e for e in self.client.get(f"/api/v1/console/events/{self.event.id}/activity").data
                if e["who"] == "Mei"]
        self.assertEqual([(e["summary"], e["lines"]) for e in mine], [
            ("marked attendance", [f"changed sign-up {ep.id}: attended"]),
            ("", ["changed event Ubin walk: title from Sentosa walk to Ubin walk, active from on to off"]),
        ])

    def test_a_follow_up_email_is_logged_only_when_sent(self):
        ep = self.sign_up(is_confirmed=True)
        email = {"subject": "Secret", "body": "Secret"}
        for data, expected in (
            ({"dry_run": True}, []),
            ({"test_email": "me@example.com"}, ["sent a test follow-up email: event Sentosa walk"]),
            ({"ep_ids": [ep.id]}, ["sent a follow-up email"]),
        ):
            self.start()
            r = self.client.post(f"/api/v1/console/events/{self.event.id}/send-followup-email",
                                 {**email, **data}, format="json")
            self.assertEqual(r.status_code, 200, r.data)
            self.assertEqual([line for e in entries(self.rows()) for line in e["lines"]], expected)
        self.start()
        self.client.post(f"/api/v1/console/events/{self.event.id}/send-followup-email",
                         {"followup_id": r.data["followup_id"], "dry_run": True}, format="json")
        self.assertEqual(self.rows(), [])

    def test_things_without_a_name_share_a_line(self):
        pins = [create_product(n, Decimal("8"), num_in_stock=10) for n in ("Pin", "Mug")]
        eps = [self.sign_up(is_confirmed=True) for _ in range(3)]
        self.start()
        EventParticipant.objects.filter(pk__in=[e.pk for e in eps]).update(attended=True)
        for p in pins:
            p.stockrecords.update(num_in_stock=4)
        rows = StaffActivity.objects.filter(id__gt=self.since).select_related("user")
        [entry] = entries(rows)
        self.assertEqual(entry["lines"], [
            "changed 3 sign-ups: attended",
            "changed stock of Pin: num in stock from 10 to 4",
            "changed stock of Mug: num in stock from 10 to 4",
        ])

    def test_emails_are_listed_once(self):
        self.client.post(f"/api/v1/console/events/{self.event.id}/send-test-lottery-emails")
        OrganizedEvent.objects.filter(pk=self.event.pk).update(signup_mode="lottery")
        self.sign_up(is_lottery_pending=True)
        r = self.client.post(f"/api/v1/console/events/{self.event.id}/send-test-lottery-emails",
                             {"email": "me@example.com"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        [entry] = entries(self.rows())
        self.assertEqual((entry["summary"], entry["lines"]),
                         ("sent test lottery emails", ["event Sentosa walk"]))

    def test_the_whole_list_is_for_superusers(self):
        self.edit(title="Ubin walk")
        got = self.client.get("/api/v1/console/activity").data
        self.assertEqual([e["who"] for e in got["results"]], ["Mei"])
        self.assertIsNone(got["next"])
        got = self.client.get("/api/v1/console/activity?system=1").data
        self.assertIn("The system", [e["who"] for e in got["results"]])
        staff = create_user("events@example.com")
        staff.groups.add(Group.objects.get(name="Events"))
        auth_client(self.client, email=staff.email)
        self.assertEqual(self.client.get("/api/v1/console/activity").status_code, 403)

    def test_the_export(self):
        self.edit(title="Ubin walk")
        eps = [self.sign_up(is_confirmed=True) for _ in range(2)]
        EventParticipant.objects.filter(pk__in=[e.pk for e in eps]).update(attended=True)
        old = StaffActivity(by="staff", action="changed", batch=eps and self.rows()[0].batch,
                            at=timezone.now() - timedelta(days=91), via="old")
        old.save()
        feed = build_feed()
        [edit] = [a for a in feed["activity"] if a["person"] == self.user.id]
        self.assertEqual(
            {k: edit[k] for k in ("by", "action", "type", "id", "name", "event", "fields", "via")},
            {"by": "staff", "action": "changed", "type": "event.organizedevent",
             "id": str(self.event.id), "name": "Ubin walk", "event": self.event.id,
             "fields": ["title"], "via": "console-events-detail"})
        self.assertIn({"id": self.user.id, "auth0_sub": None}, feed["people"])
        attended = next(a for a in feed["activity"] if a["fields"] == ["attended"])
        self.assertEqual((attended["count"], attended["id"], attended["name"]), (2, None, None))
        self.assertNotIn("old", {a["via"] for a in feed["activity"]})
