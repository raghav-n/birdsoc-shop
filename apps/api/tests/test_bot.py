"""The Telegram bot acting for a member of staff (BOT_API.md): who it may act for,
that a preview is what happens and changes nothing, once for each confirmation, and
that undo puts everything back."""
from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import Group
from django.core import mail
from django.db import connection, connections, transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from oscar.core.loading import get_model
from rest_framework.test import APIClient, APITestCase

from apps.activity import recorder
from apps.activity.describe import entries
from apps.activity.models import StaffActivity
from apps.api.tests.test_activity import superuser
from apps.api.tests.test_workbench_feed import order, personal
from apps.api.tests.utils import (
    auth_client, create_event, create_product, create_shipping_method, create_user, plain_senders,
)
from apps.bot.actions import ACTIONS, LOOKUPS
from apps.bot.changes import HISTORY
from apps.bot.models import BotAction, BotNonce
from apps.bot.signing import signature
from apps.customer.models import Auth0Account
from apps.event.models import EventGroup

OrganizedEvent = get_model("event", "OrganizedEvent")
EventParticipant = get_model("event", "EventParticipant")
EventRegistration = get_model("event", "EventRegistration")
EventRegistrationGroup = get_model("event", "EventRegistrationGroup")
FollowupEmail = get_model("event", "FollowupEmail")
Participant = get_model("event", "Participant")
Order = get_model("order", "Order")
Product = get_model("catalogue", "Product")

SECRET = "s" * 40
SUB = "auth0|mei"


class Bot:
    """Signs requests as singaporebirds.com does."""

    def __init__(self, sub=SUB, client=None):
        self.sub = sub
        self.client = client or APIClient()

    def send(self, method, path, data=None, /, **change):
        path = f"/api/v1/bot/{path}"
        body = json.dumps(data).encode() if data is not None else b""
        at, nonce = str(change.get("at", int(time.time()))), change.get("nonce", uuid.uuid4().hex)
        signed = signature(change.get("secret", SECRET), method, path, at, nonce, self.sub, body)
        headers = {"X-Bot-Time": at, "X-Bot-Nonce": nonce, "X-Bot-User": change.get("user", self.sub),
                   "X-Bot-Signature": change.get("signature", signed)}
        return self.client.generic(
            change.get("method", method), change.get("path", path), change.get("body", body),
            content_type="application/json", headers=headers)

    def preview(self, name, given=None):
        return self.send("POST", f"actions/{name}/preview", {"input": given or {}})

    def run(self, name, preview, key=None, **change):
        return self.send("POST", f"actions/{name}/run", {
            "input": preview["input"], "stamp": preview["stamp"], "key": key or uuid.uuid4().hex,
            **change})

    def do(self, name, given=None, key=None):
        shown = self.preview(name, given)
        assert shown.status_code == 200, shown.data
        done = self.run(name, shown.data, key)
        assert done.status_code == 200, done.data
        return done.data

    def undo(self, key):
        return self.send("POST", "undo", {"key": key})


def everything():
    """Every row of everything the shop keeps track of, as it is now."""
    return {
        label: {row["pk"]: row for row in model._base_manager.values(
            "pk", *[f.name for f in model._meta.concrete_fields], *[f.name for f in model._meta.many_to_many])}
        if not model._meta.many_to_many else
        {o.pk: {**{f.name: getattr(o, f.attname) for f in model._meta.concrete_fields},
                **{f.name: sorted(x.pk for x in getattr(o, f.name).all()) for f in model._meta.many_to_many}}
         for o in model._base_manager.all()}
        for model, label in recorder._logged.items()
    }


def lasting(rows):
    """``everything`` but what an undo leaves alone: history, and fields that move by
    themselves."""
    out = {}
    for model, label in recorder._logged.items():
        moving = recorder.IGNORED_FIELDS | {
            f.name for f in model._meta.concrete_fields if getattr(f, "auto_now", False)}
        if label not in HISTORY:
            out[label] = {pk: {f: str(v) for f, v in row.items() if f not in moving}
                          for pk, row in rows[label].items()}
    return out


@plain_senders
@override_settings(BOT_API_SECRET=SECRET, TREASURER_EMAIL="super@example.com",
                   MANAGER_EMAILS=[])
class BotTestCase(APITestCase):
    def setUp(self):
        self.user = superuser()
        Auth0Account.objects.create(user=self.user, sub=SUB)
        self.bot = Bot()
        self.event = create_event(title="Sentosa walk")

    def staff(self, name, *groups):
        user = create_user(f"{name}@example.com", first_name=name, last_name="")
        user.is_staff = True
        user.save()
        user.groups.add(*[Group.objects.get_or_create(name=g)[0] for g in groups])
        Auth0Account.objects.create(user=user, sub=f"auth0|{name}")
        return Bot(f"auth0|{name}")

    def sign_up(self, event=None, email="p@example.com", **flags):
        return EventParticipant.objects.create(
            event=event or self.event, checkpoints=[],
            participant=Participant.objects.create(
                first_name="Ah Kow", last_name="Tan", email=email, phone_number="91234567"),
            **flags)


# --- Every action ---------------------------------------------------------------------


class EveryActionTests(BotTestCase):
    """One example of each action, for real."""

    def world(self):
        group = EventGroup.objects.create(name="Big Day", slug="big-day",
                                          quick_edit_fields=["driving"])
        OrganizedEvent.objects.filter(pk=self.event.pk).update(
            group=group, max_participants=9, collect_driving=True, waitlist_enabled=True)
        lottery = create_event(title="Draw", max_participants=1)
        OrganizedEvent.objects.filter(pk=lottery.pk).update(signup_mode="lottery")
        for n in range(3):
            self.sign_up(lottery, f"l{n}@example.com", is_lottery_pending=True)
        person = self.sign_up(is_confirmed=True)
        waiting = self.sign_up(is_waitlisted=True, email="w@example.com")
        unpaid = self.sign_up(email="u@example.com")
        reg = EventRegistration.objects.create(
            event=self.event, participant=unpaid.participant, amount=5, reference="EV-1")
        payer = EventRegistrationGroup.objects.create(
            event=self.event, amount_total=5, reference="EVG-1", payer_email="g@example.com")
        form = get_model("form", "Form").objects.create(
            name="Feedback", slug="feedback", event_group=group, accept_submissions=True)
        fields = [form.fields.create(key=k, label=k, order=i) for i, k in enumerate("abc")]
        pin = create_product("Pin", Decimal("8"), num_in_stock=10)
        create_shipping_method("ONSITE")
        for kind, code in (("PaymentEventType", "paynow-auto-verified"),
                           ("PaymentEventType", "paynow-verified"), ("ShippingEventType", "collected")):
            get_model("order", kind).objects.get_or_create(code=code, defaults={"name": code})
        category = get_model("catalogue", "Category").add_root(name="Shirts")
        new, sold = (order(n, [(pin, 1)], status="Payment confirmed") for n in ("1001", "1002"))
        period = get_model("order", "SalesPeriod").objects.create(
            name="Now", start=timezone.now() - timedelta(days=1), end=timezone.now() + timedelta(days=1))
        refund, approved = (
            personal(get_model("refund", "RefundRequest"), amount=8, status=s, email="b@example.com")
            for s in ("pending", "approved"))
        faq = get_model("faq", "FAQItem").objects.create(question="When?", answer="Soon")
        cash, pay = (
            self.bot.do("sale.start", {"products": [{"id": pin.id, "quantity": 1}]})["result"]
            for _ in range(2))
        checkout = get_model("checkout", "PendingCheckout").objects.get(reference=pay["reference"])
        other = create_user("other@example.com")
        later = (timezone.now() + timedelta(days=40)).isoformat()
        event, signup = {"event_id": self.event.id}, {"event_id": self.event.id, "signup_id": person.id}
        email = {"subject": "Hello", "body": "<p>Bring water</p>"}
        sale = {"products": [{"id": pin.id, "quantity": 2}]}
        return {
            "event.create": {"title": "New", "start_date": later, "is_active": True},
            "event.update": {**event, "title": "Ubin walk", "start_date": later,
                             "description": "<p>Long</p>" * 500, "tags": ["a"], "price_incl_tax": "5"},
            "event.publish": {"event_id": self.draft().id},
            "event.hide": event,
            "event.open_signups": {"event_id": self.draft(registration_open=False).id},
            "event.close_signups": event,
            "event.delete": event,
            "event.new_guide_link": event,
            "event.draw_lottery": {"event_id": lottery.id},
            "event.email_participants": {**event, **email},
            "event.test_email": {**event, **email, "test_email": "me@example.com"},
            "event.test_lottery_emails": {"event_id": lottery.id, "test_email": "me@example.com"},
            "signups.close_all": {},
            "signups.reopen_all": None,
            "signup.update": {**signup, "notes": "Left early", "attended": True},
            "signup.remove": {**event, "signup_id": unpaid.id},
            "signup.promote_from_waitlist": {**event, "signup_id": waiting.id},
            "signup.promote_from_lottery": {"event_id": lottery.id, "signup_id": self.sign_up(
                lottery, is_lottery_lost=True).id},
            "signup.add": {**event, "group_id": group.id, "name": "Mei Lim", "phone_number": "91234567"},
            "signup.answer": {"group_id": group.id, "signup_id": person.id, "key": "driving",
                              "value": "Yes"},
            "signup.checkpoint": {"group_id": group.id, "signup_id": person.id, "checkpoint": 1},
            "payment.verify": {"registration_id": reg.id},
            "payment.verify_group": {"payment_group_id": payer.id},
            "group.update": {"group_id": group.id, "checkpoint_labels": ["In", "Out"]},
            "group.new_guide_link": {"group_id": group.id},
            "group.email_participants": {"group_id": group.id, **email},
            "group.test_email": {"group_id": group.id, **email, "test_email": "me@example.com"},
            "form.create": {"name": "Another", "is_active": True,
                            "fields": [{"label": "How was it?", "type": "rating"}]},
            "form.update": {"form_id": form.id, "name": "Thoughts", "fields": [
                # Two swap keys, one goes, one is new.
                {"id": fields[0].id, "key": "b", "label": "a"}, {"id": fields[1].id, "key": "a", "label": "b"},
                {"label": "New", "type": "text"}]},
            "form.delete": {"form_id": form.id},
            "form.send_invites": {"form_id": form.id},
            "sale.start": sale,
            "sale.take_cash": {"order_number": cash["order_number"]},
            "sale.order": sale,
            "order.collect": {"order_number": new.number},
            "order.set_status": {"order_number": sold.number, "status": "Cancelled"},
            "order.add_note": {"order_number": new.number, "message": "Left at the desk"},
            "order.delete_note": {"order_number": new.number, "note_id": new.notes.first().id},
            "order.resend_confirmation": {"order_number": new.number},
            "order.delete": {"order_number": new.number},
            "order.confirm_checkout": {"checkout_id": checkout.id, "amount": pay["total"]},
            "orders.email": {"sales_periods": [period.id], "subject": "Hi", "message": "Ready"},
            "orders.test_email": {"sales_periods": [period.id], "subject": "Hi", "message": "Ready",
                                  "test_email": "me@example.com"},
            "refund.approve": {"refund_id": refund.id},
            "refund.reject": {"refund_id": refund.id},
            "refund.paid": {"refund_id": approved.id, "refund_number": "7"},
            "product.create": {"title": "Cap", "is_public": True, "product_type_id": pin.product_class_id,
                               "price": "9", "left_to_sell": 3, "category_ids": [category.id]},
            "product.update": {"product_id": pin.id, "title": "Badge", "price": "9.5",
                               "category_ids": [category.id]},
            "product.delete": {"product_id": pin.id},
            "stock.set": {"product_id": pin.id, "left_to_sell": 4},
            "shop.update": {"shop_open": False, "banner_text": "Closed"},
            "faq.create": {"question": "Where?", "answer": "Here", "is_active": True},
            "faq.update": {"faq_id": faq.id, "answer": "Now"},
            "faq.delete": {"faq_id": faq.id},
            "user.set_groups": {"user_id": other.id, "groups": ["Events"]},
        }

    def draft(self, **fields):
        event = create_event(title="Draft")
        OrganizedEvent.objects.filter(pk=event.pk).update(**(fields or {"is_active": False}))
        return event

    def setUp(self):
        super().setUp()
        self.closed = False
        opened = patch("apps.event.utils.open", create=True)
        reads = patch("apps.event.utils.get_global_registration_closed", lambda: self.closed)
        # Nothing may start a thread: it would work on another connection.
        threads = patch("apps.dashboard.orders.views._send_bulk_emails")
        self.opened = opened.start()
        reads.start()
        threads.start()
        self.addCleanup(patch.stopall)

    def wrote(self):
        """Whether the switch kept in a file was touched."""
        return any("w" in call.args for call in self.opened.call_args_list)

    def each(self, check):
        """``check(action, given)`` for every action, each in the same world."""
        given = self.world()
        self.assertEqual(set(given), set(ACTIONS), "give an example of each action")
        for name, action in ACTIONS.items():
            self.closed = name == "signups.reopen_all"
            mail.outbox.clear()
            self.opened.reset_mock()
            with self.subTest(name), transaction.atomic():
                try:
                    check(action, given[name] or {})
                finally:
                    transaction.set_rollback(True)

    def test_a_preview_changes_nothing_and_says_the_same_twice(self):
        def check(action, given):
            before = everything(), StaffActivity.objects.count()
            shown = self.bot.preview(action.name, given)
            self.assertEqual(shown.status_code, 200, shown.data)
            self.assertEqual((everything(), StaffActivity.objects.count()), before)
            self.assertEqual((mail.outbox, self.wrote(), BotAction.objects.filter(
                action=action.name).exclude(action="sale.start").count()), ([], False, 0))
            shown = shown.data
            self.assertEqual(self.bot.preview(action.name, shown["input"]).data, shown)
            # Something is there to confirm.
            self.assertTrue(shown["changes"] or shown["messages"]["people"]
                            or action.name.startswith("sale."), shown)
            self.assertLessEqual(set(shown["kinds"]),
                                 {*action.kinds, "ordinary", "permanent"}
                                 | ({"messages"} if action.can_undo else set()))

        self.each(check)

    def test_it_is_done_as_shown_once_and_logged_as_through_the_bot(self):
        def check(action, given):
            shown = self.bot.preview(action.name, given).data
            since = getattr(StaffActivity.objects.first(), "id", 0)
            key = uuid.uuid4().hex
            done = self.bot.run(action.name, shown, key)
            self.assertEqual(done.status_code, 200, done.data)
            done = done.data
            self.assertTrue(done["done"])
            self.assertEqual(done["undo"], shown["undo"])
            self.assertEqual([(c["action"], c["kind"], [f["field"] for f in c["fields"]])
                              for c in done["changes"]],
                             [(c["action"], c["kind"], [f["field"] for f in c["fields"]])
                              for c in shown["changes"]])
            rows = StaffActivity.objects.filter(id__gt=since)
            self.assertTrue(rows)
            self.assertEqual({(r.by, r.user, r.through) for r in rows}, {("staff", self.user, "bot")})
            self.assertEqual({r.via for r in rows}, {action.route})
            after, sent = lasting(everything()), len(mail.outbox)
            again = self.bot.run(action.name, shown, key)
            self.assertEqual((again.status_code, again.data["again"]), (200, True), again.data)
            self.assertEqual((lasting(everything()), len(mail.outbox)), (after, sent))

        self.each(check)

    def test_undo_puts_everything_back(self):
        could = set()

        def check(action, given):
            before, key = lasting(everything()), uuid.uuid4().hex
            done = self.bot.do(action.name, given, key)
            undone = self.bot.undo(key)
            if not done["undo"]["possible"]:
                self.assertEqual((undone.status_code, undone.data["error"]), (409, "cannot_undo"))
                self.assertEqual(undone.data["why"], done["undo"]["why"])
                return
            could.add(action.name)
            self.assertNotEqual(before, lasting(everything()) if undone.status_code != 200 else None)
            self.assertEqual(undone.status_code, 200, undone.data)
            self.assertEqual(lasting(everything()), before)
            self.assertEqual(self.bot.undo(key).data, {"undone": True, "again": True})
            row = StaffActivity.objects.first()
            self.assertEqual((row.via, row.through, row.user), ("bot-undo", "bot", self.user))

        self.each(check)
        # Removing this sign-up gives its place to someone waiting, who is emailed.
        # test_a_removed_sign_up_comes_back has one that doesn't.
        self.assertEqual(could, {a.name for a in ACTIONS.values() if a.can_undo} - {"signup.remove"})

    def test_each_is_refused_without_its_permission(self):
        people = {
            "Events": self.staff("events", "Events"),
            "Merch Sales": self.staff("sales", "Merch Sales"),
            "nothing": self.staff("nothing"),
        }

        def check(action, given):
            shown = self.bot.preview(action.name, given).data
            before = everything()
            for holds, bot in people.items():
                allowed = action.permission == holds
                preview = bot.preview(action.name, given)
                self.assertEqual(preview.status_code, 200 if allowed else 403, (holds, preview.data))
                if allowed:
                    continue
                self.assertEqual(preview.data["error"], "not_allowed")
                done = bot.run(action.name, shown)
                self.assertEqual((done.status_code, done.data["error"]), (403, "not_allowed"))
            self.assertEqual(everything(), before)

        self.each(check)
        for holds, bot in people.items():
            listed = bot.send("GET", "actions").data
            for a in listed["actions"] + listed["lookups"]:
                self.assertEqual(a["allowed"], a["permission"] == holds, a["name"])

    def test_only_the_treasurer_pays_refunds(self):
        given = self.world()["refund.paid"]
        with override_settings(TREASURER_EMAIL="someone@example.com"):
            self.assertEqual(self.bot.preview("refund.paid", given).status_code, 403)

    def test_lookups(self):
        world = self.world()
        needs = {"event_id": self.event.id, "form_id": world["form.update"]["form_id"],
                 "order_number": "1001", "products": world["sale.order"]["products"]}
        for lookup in LOOKUPS.values():
            with self.subTest(lookup.name):
                given = {n.name: needs[n.name] for n in lookup.needs if n.required}
                r = self.bot.send("POST", f"lookups/{lookup.name}", {"input": given})
                self.assertEqual(r.status_code, 200, r.data)
                json.loads(r.content)
                r = self.staff(f"no-{lookup.name.replace('.', '-')}").send(
                    "POST", f"lookups/{lookup.name}", {"input": given})
                self.assertEqual(r.status_code, 403)
        found = self.bot.send("POST", "lookups/signups.find", {"input": {"event_id": self.event.id}})
        self.assertIn("Ah Kow Tan", found.content.decode())
        self.assertNotRegex(found.content.decode(), r"example\.com|91234567")
        refunds = self.bot.send("POST", "lookups/refunds.find", {"input": {}}).content.decode()
        self.assertNotIn("b@example.com", refunds)


# --- Who may ask -----------------------------------------------------------------------


class SignedRequestTests(BotTestCase):
    def refused(self, status, error, *args, **change):
        r = self.bot.send(*(args or ("GET", "actions")), **change)
        self.assertEqual((r.status_code, r.data.get("error")), (status, error))

    def test_the_example_in_the_document(self):
        text = (settings.PROJECT_DIR / "BOT_API.md").read_text()
        signed = signature(
            "0123456789abcdef" * 2, "POST", "/api/v1/bot/actions/event.publish/preview",
            1798862400, "3f0c2b7e9a414d5c8e21", "auth0|5f7c8ec7c33c6c004bbafe82",
            b'{"input": {"event_id": 41}}')
        self.assertIn(signed, text)

    def test_off_without_a_proper_secret(self):
        for secret in ("", "short"):
            with override_settings(BOT_API_SECRET=secret):
                self.refused(503, "not_configured", secret=secret)

    def test_tampering(self):
        given = {"event_id": self.event.id}
        args = ("POST", "actions/event.hide/preview", {"input": given})
        self.assertEqual(self.bot.send(*args).status_code, 200)
        other = self.staff("other", "Events")
        for change in (
            {"user": other.sub}, {"secret": "x" * 40}, {"signature": ""}, {"signature": "0" * 64},
            {"body": json.dumps({"input": {"event_id": 999}}).encode()},
            {"path": "/api/v1/bot/actions/event.delete/preview"},
            {"path": "/api/v1/bot/actions/event.hide/preview?x=1"}, {"method": "PUT"},
        ):
            with self.subTest(change):
                self.refused(401, "bad_signature", *args, **change)
        r = self.client.get("/api/v1/bot/actions")
        self.assertEqual(r.status_code, 401)
        # Signed in to the console is not enough.
        auth_client(self.client, email=self.user.email)
        self.assertEqual(self.client.get("/api/v1/bot/actions").status_code, 401)

    def test_replay_and_age(self):
        nonce = uuid.uuid4().hex
        self.assertEqual(self.bot.send("GET", "actions", nonce=nonce).status_code, 200)
        self.refused(401, "replayed", nonce=nonce)
        for age in (-120, 120):
            self.refused(401, "expired", at=int(time.time()) + age)
        for bad in ("", "short", "has spaces in it, this one"):
            self.refused(401, "bad_nonce", nonce=bad)
        BotNonce.objects.update(at=timezone.now() - timedelta(hours=1))
        self.bot.send("GET", "actions")
        self.assertEqual(BotNonce.objects.count(), 1)

    def test_only_linked_active_staff(self):
        self.assertEqual(self.bot.send("GET", "actions").data["person"], {"name": "Mei"})
        for field in ("is_active", "is_staff"):
            user = create_user(f"{field}@example.com")
            user.is_staff = True
            user.save()
            Auth0Account.objects.create(user=user, sub=f"auth0|{field}")
            bot = Bot(f"auth0|{field}")
            self.assertEqual(bot.send("GET", "actions").status_code, 200)
            setattr(user, field, False)
            user.save()
            r = bot.send("GET", "actions")
            self.assertEqual((r.status_code, r.data), (403, {"error": "no_access"}))
        Auth0Account.objects.filter(user=self.user).update(sub=None)
        self.refused(403, "not_linked")
        self.bot.sub = ""
        self.refused(403, "not_linked")

    def test_nothing_from_outside_can_act_for_someone(self):
        r = self.client.patch(f"/api/v1/console/events/{self.event.id}", {"title": "X"}, format="json",
                              headers={"Acting-For": str(self.user.id), "X-Bot-User": SUB})
        self.assertEqual(r.status_code, 401)


class LinkingTests(BotTestCase):
    def setUp(self):
        super().setUp()
        self.other = create_user("jeff@example.com")
        self.other.is_staff = True
        self.other.save()
        auth_client(self.client, email=self.user.email)

    def link(self, sub, expect=200):
        r = self.client.put(f"/api/v1/console/users/{self.other.id}/bot-link", {"sub": sub}, format="json")
        self.assertEqual(r.status_code, expect, r.data)
        return r.data

    def test_by_hand(self):
        jeff = Bot("google-oauth2|7")
        self.assertEqual(jeff.send("GET", "actions").status_code, 403)
        self.assertEqual(self.link(jeff.sub)["bot_link"], jeff.sub)
        self.assertEqual(jeff.send("GET", "actions").status_code, 200)
        row = StaffActivity.objects.first()
        self.assertEqual((row.action, row.object_id, row.label), ("linked to the bot", str(self.other.id), ""))
        listed = {u["id"]: u["bot_link"] for u in self.client.get("/api/v1/console/users").data}
        self.assertEqual(listed, {self.user.id: SUB, self.other.id: jeff.sub})
        self.link(SUB, 409)
        for bad in ("jeff", "a b|c", 7, {"x": 1}):
            self.link(bad, 400)
        self.link(None)
        self.assertEqual(jeff.send("GET", "actions").status_code, 403)
        # Signing in doesn't bring back what a superuser took away.
        Auth0Account.signed_in(self.other, jeff.sub)
        self.assertEqual(jeff.send("GET", "actions").status_code, 403)

    def test_only_superusers_and_only_staff_accounts(self):
        self.other.is_staff = False
        self.other.save()
        self.link("auth0|7", 400)
        auth_client(self.client, email="jeff@example.com")
        self.link("auth0|7", 403)

    def test_at_sign_in(self):
        Auth0Account.signed_in(self.other, "auth0|7")
        Auth0Account.signed_in(self.other, "auth0|8")
        self.assertEqual(Auth0Account.objects.get(user=self.other).sub, "auth0|8")
        # The same person with another account now: it follows them.
        third = create_user("third@example.com")
        Auth0Account.signed_in(third, "auth0|8")
        self.assertEqual(Auth0Account.objects.get(sub="auth0|8").user, third)
        Auth0Account.objects.filter(user=third).update(by_hand=True)
        Auth0Account.signed_in(self.other, "auth0|8")
        self.assertEqual(Auth0Account.objects.get(sub="auth0|8").user, third)


# --- Doing it ---------------------------------------------------------------------------


class RunTests(BotTestCase):
    def rename(self, title="Ubin walk", **more):
        return self.bot.preview("event.update", {"event_id": self.event.id, "title": title, **more}).data

    def unpaid(self):
        OrganizedEvent.objects.update(confirmed_email_template="<p>Paid</p>")
        ep = self.sign_up(is_main_contact=True)
        return EventRegistration.objects.create(
            event=self.event, participant=ep.participant, amount=5, reference="EV-1")

    def title(self):
        self.event.refresh_from_db()
        return self.event.title

    def test_what_a_preview_says(self):
        shown = self.rename(description="New words")
        self.assertEqual(shown["changes"], [{
            "action": "changed", "kind": "event", "type": "event.organizedevent",
            "id": self.event.id, "name": "Ubin walk", "fields": [
                {"field": "title", "before": "Sentosa walk", "after": "Ubin walk"},
                {"field": "description", "before": "Test event", "after": "New words"}]}])
        self.assertEqual((shown["kinds"], shown["messages"], shown["undo"]["possible"]),
                         (["public"], {"people": 0}, True))
        OrganizedEvent.objects.update(is_active=False)
        self.assertEqual(self.rename()["kinds"], ["ordinary"])

    def test_a_stale_preview_is_refused_and_the_new_one_comes_back(self):
        shown = self.rename()
        OrganizedEvent.objects.filter(pk=self.event.pk).update(location="Elsewhere")
        r = self.bot.run("event.update", shown)
        self.assertEqual((r.status_code, r.data["error"]), (409, "changed"))
        self.assertEqual(self.title(), "Sentosa walk")
        self.assertEqual(BotAction.objects.count(), 0)
        self.assertEqual(self.bot.run("event.update", r.data["preview"]).status_code, 200)
        self.assertEqual(self.title(), "Ubin walk")

    def test_a_sign_up_in_between_does_not_make_it_stale(self):
        shown = self.rename()
        self.sign_up(is_confirmed=True)
        self.assertEqual(self.bot.run("event.update", shown).status_code, 200)

    def test_a_stamp_is_for_one_person_one_action_and_one_input(self):
        shown = self.rename()
        other = self.staff("other", "Events")
        self.assertEqual(other.run("event.update", shown).data["error"], "changed")
        for change in ({"input": {**shown["input"], "title": "Other"}}, {"stamp": "0" * 64}):
            self.assertEqual(self.bot.run("event.update", shown, **change).data["error"], "changed")
        self.assertEqual(self.bot.run("event.hide", {"input": {"event_id": self.event.id},
                                                     "stamp": shown["stamp"]}).data["error"], "changed")
        self.assertEqual(self.title(), "Sentosa walk")

    def test_stock_sold_in_between(self):
        pin = create_product("Pin", Decimal("8"), num_in_stock=10)
        shown = self.bot.preview("stock.set", {"product_id": pin.id, "left_to_sell": 4}).data
        pin.stockrecords.update(num_allocated=2)
        self.assertEqual(self.bot.run("stock.set", shown).data["error"], "changed")

    def test_a_key_is_for_one_confirmation(self):
        key = uuid.uuid4().hex
        self.bot.run("event.update", self.rename(), key)
        r = self.bot.run("event.update", self.rename("Third"), key)
        self.assertEqual((r.status_code, r.data["error"]), (409, "key_used"))
        self.assertEqual(self.title(), "Ubin walk")
        self.assertEqual(self.bot.run("event.update", self.rename("X"), "short").status_code, 400)

    def test_input_is_checked(self):
        for given, field in (
            ({"event_id": self.event.id, "colour": "red"}, "colour"), ({}, "event_id"),
            ({"event_id": "1"}, "event_id"), ({"event_id": True}, "event_id"),
            ({"event_id": self.event.id, "is_active": "false"}, "is_active"),
            ({"event_id": self.event.id, "is_active": None}, "is_active"),
            ({"event_id": self.event.id, "start_date": "soon"}, "start_date"),
            ({"event_id": self.event.id, "signup_mode": "raffle"}, "signup_mode"),
        ):
            r = self.bot.preview("event.update", given)
            self.assertEqual((r.status_code, r.data["error"]), (400, "bad_input"), given)
            self.assertIn(field, r.data["fields"])
        r = self.bot.preview("event.update", {"event_id": self.event.id, "blog_url": "https://example.com"})
        self.assertEqual((r.status_code, r.data["error"]), (400, "refused"))
        self.assertIn("singaporebirds.com", r.data["detail"])
        self.assertEqual(self.bot.preview("event.update", {"event_id": 9999}).status_code, 404)
        self.assertEqual(self.bot.preview("event.explode").status_code, 404)

    def test_an_email_that_fails_is_reported_and_the_change_stands(self):
        reg = self.unpaid()
        shown = self.bot.preview("payment.verify", {"registration_id": reg.id}).data
        self.assertEqual((shown["messages"], shown["kinds"]),
                         ({"people": 1}, ["money", "messages", "permanent"]))
        with patch("django.core.mail.backends.locmem.EmailBackend.send_messages", side_effect=OSError), \
                self.assertLogs("apps.util.outbox", "ERROR"):
            done = self.bot.run("payment.verify", shown).data
        self.assertEqual(done["messages"], {"people": 1, "not_sent": 1})
        reg.refresh_from_db()
        self.assertEqual((reg.status, reg.payment_verified_by), ("paid", self.user))

    def test_emails_wait_for_the_change_to_stand(self):
        reg = self.unpaid()
        shown = self.bot.preview("payment.verify", {"registration_id": reg.id}).data
        with patch("apps.bot.engine.present", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.bot.run("payment.verify", shown)
        reg.refresh_from_db()
        self.assertEqual((reg.status, mail.outbox), ("pending", []))

    def test_the_log_says_through_the_bot_and_keeps_no_long_text(self):
        self.bot.do("event.update", {"event_id": self.event.id, "description": "Secret words"})
        row = StaffActivity.objects.first()
        self.assertNotIn("Secret", json.dumps([row.label, row.fields, row.changes]))
        self.assertEqual(entries([row])[0]["who"], "Mei, through the bot,")
        self.event.refresh_from_db()
        self.assertEqual(self.event.last_edited_by, self.user)
        self.assertIn("Test event", json.dumps(BotAction.objects.get().kept))


class EmailToManyTests(BotTestCase):
    def setUp(self):
        super().setUp()
        self.people = [self.sign_up(email=f"p{n}@example.com", is_confirmed=True) for n in range(12)]
        self.given = {"event_id": self.event.id, "subject": "Hello", "body": "Bring water"}

    def sent(self):
        return sorted(m.to[0] for m in mail.outbox)

    def test_a_few_at_a_time_until_done(self):
        shown = self.bot.preview("event.email_participants", self.given).data
        self.assertEqual((shown["messages"], mail.outbox), ({"people": 12}, []))
        key, answers = uuid.uuid4().hex, []
        while not answers or not answers[-1]["done"]:
            answers.append(self.bot.run("event.email_participants", shown, key).data)
        self.assertEqual([a["messages"]["left"] for a in answers], [7, 2, 0])
        self.assertEqual(answers[-1]["messages"], {"people": 12, "not_sent": 0, "left": 0})
        self.assertEqual(self.sent(), sorted(p.participant.email for p in self.people))
        self.assertEqual(FollowupEmail.objects.get().created_by, self.user)
        self.assertTrue(self.bot.run("event.email_participants", shown, key).data["again"])
        self.assertEqual(len(mail.outbox), 12)

    def test_someone_who_signed_up_since_makes_it_stale(self):
        shown = self.bot.preview("event.email_participants", self.given).data
        self.sign_up(email="new@example.com", is_confirmed=True)
        r = self.bot.run("event.email_participants", shown)
        self.assertEqual((r.data["error"], r.data["preview"]["messages"]), ("changed", {"people": 13}))
        self.assertEqual((mail.outbox, BotAction.objects.count()), ([], 0))

    def test_a_send_cut_off_goes_on_without_emailing_twice(self):
        shown = self.bot.preview("event.email_participants", self.given).data
        key = uuid.uuid4().hex
        # Cut off after the first few went out, before that was noted.
        real = BotAction.save

        def cut_off(row, *args, **kwargs):
            if mail.outbox:
                raise SystemExit
            return real(row, *args, **kwargs)

        with patch.object(BotAction, "save", cut_off), self.assertRaises(SystemExit):
            self.bot.run("event.email_participants", shown, key)
        self.assertEqual(len(mail.outbox), 5)
        self.assertEqual(self.bot.run("event.email_participants", shown, key).data["error"], "in_progress")
        BotAction.objects.update(claimed_at=timezone.now() - timedelta(minutes=5))
        while not self.bot.run("event.email_participants", shown, key).data["done"]:
            pass
        self.assertEqual(self.sent(), sorted(p.participant.email for p in self.people))
        self.assertEqual(FollowupEmail.objects.count(), 1)

    def test_one_that_cannot_be_sent_does_not_hold_up_the_rest(self):
        from django.core.mail.backends.locmem import EmailBackend

        real = EmailBackend.send_messages

        def some(backend, messages):
            if messages[0].to == ["p3@example.com"]:
                raise OSError
            return real(backend, messages)

        shown, key = self.bot.preview("event.email_participants", self.given).data, uuid.uuid4().hex
        with patch.object(EmailBackend, "send_messages", some):
            while not (done := self.bot.run("event.email_participants", shown, key).data)["done"]:
                pass
        self.assertEqual(done["messages"], {"people": 11, "not_sent": 1, "left": 0})


# --- Undoing it ----------------------------------------------------------------------------


class UndoTests(BotTestCase):
    def setUp(self):
        super().setUp()
        self.key = uuid.uuid4().hex

    def test_refused_if_the_same_field_has_changed_since(self):
        self.bot.do("event.update", {"event_id": self.event.id, "title": "Ubin walk", "location": "Ubin"},
                    self.key)
        OrganizedEvent.objects.filter(pk=self.event.pk).update(title="Third")
        r = self.bot.undo(self.key)
        self.assertEqual((r.status_code, r.data), (409, {"error": "changed_since", "fields": [
            {"kind": "event", "id": self.event.id, "field": "title"}]}))
        self.event.refresh_from_db()
        self.assertEqual((self.event.title, self.event.location), ("Third", "Ubin"))

    def test_another_field_changed_since_is_left_alone(self):
        self.bot.do("event.update", {"event_id": self.event.id, "title": "Ubin walk"}, self.key)
        OrganizedEvent.objects.filter(pk=self.event.pk).update(location="Ubin")
        self.assertEqual(self.bot.undo(self.key).status_code, 200)
        self.event.refresh_from_db()
        self.assertEqual((self.event.title, self.event.location), ("Sentosa walk", "Ubin"))

    def test_a_removed_sign_up_comes_back(self):
        ep = self.sign_up(is_confirmed=True)
        reg = EventRegistration.objects.create(
            event=self.event, participant=ep.participant, amount=5, reference="EV-1")
        self.bot.do("signup.remove", {"event_id": self.event.id, "signup_id": ep.id}, self.key)
        reg.refresh_from_db()
        self.assertEqual(reg.status, "cancelled")
        self.assertEqual(self.bot.undo(self.key).status_code, 200)
        reg.refresh_from_db()
        ep.refresh_from_db()
        self.assertEqual((reg.status, ep.is_confirmed, ep.is_cancelled), ("pending", True, False))

    def test_a_new_event_people_have_signed_up_for_stays(self):
        made = self.bot.do("event.create", {"title": "New", "is_active": True,
                                            "start_date": "2027-03-01T08:00:00+08:00"}, self.key)
        event = OrganizedEvent.objects.get(pk=made["result"]["id"])
        ep = self.sign_up(event)
        self.assertEqual(self.bot.undo(self.key).data["error"], "changed_since")
        ep.delete()
        self.assertEqual(self.bot.undo(self.key).status_code, 200)
        self.assertFalse(OrganizedEvent.objects.filter(pk=event.pk).exists())

    def test_a_collected_order_that_moved_stock_cannot_be_undone(self):
        pin = create_product("Pin", Decimal("8"), num_in_stock=10)
        pin.stockrecords.get().allocate(1)
        order("1001", [(pin, 1)], status="Payment confirmed")
        get_model("order", "ShippingEventType").objects.get_or_create(
            code="collected", defaults={"name": "Collected"})
        shown = self.bot.preview("order.set_status", {"order_number": "1001", "status": "Collected"}).data
        self.assertEqual((shown["undo"]["possible"], "permanent" in shown["kinds"]), (False, True))
        self.assertIn("stock", shown["undo"]["why"])

    def test_only_by_the_person_who_did_it_while_they_still_may(self):
        other = self.staff("other", "Events")
        self.bot.do("event.update", {"event_id": self.event.id, "title": "Ubin walk"}, self.key)
        self.assertEqual(other.undo(self.key).status_code, 404)
        theirs = uuid.uuid4().hex
        other.do("event.update", {"event_id": self.event.id, "location": "Ubin"}, theirs)
        Group.objects.get(name="Events").user_set.clear()
        self.assertEqual(other.undo(theirs).data["error"], "not_allowed")

    def test_old_values_go_after_a_week(self):
        self.bot.do("event.update", {"event_id": self.event.id, "title": "Ubin walk"}, self.key)
        BotAction.objects.update(at=timezone.now() - timedelta(days=8))
        self.bot.do("event.update", {"event_id": self.event.id, "title": "Third"})
        self.assertIsNone(BotAction.objects.get(key=self.key).kept)
        r = self.bot.undo(self.key)
        self.assertEqual((r.status_code, r.data["error"]), (409, "cannot_undo"))


# --- At the same time --------------------------------------------------------------------------


@skipUnless(connection.vendor == "postgresql", "SQLite does one thing at a time")
@plain_senders
@override_settings(BOT_API_SECRET=SECRET)
class AtTheSameTimeTests(TransactionTestCase):
    def setUp(self):
        self.user = superuser()
        Auth0Account.objects.create(user=self.user, sub=SUB)
        self.event = create_event(title="Sentosa walk")

    def together(self, *calls):
        ready, answers = threading.Barrier(len(calls)), [None] * len(calls)

        def work(i, call):
            try:
                ready.wait()
                answers[i] = call()
            finally:
                connections.close_all()

        threads = [threading.Thread(target=work, args=c) for c in enumerate(calls)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return answers

    def test_a_double_tap_does_it_once(self):
        given = {"title": "New", "start_date": "2027-03-01T08:00:00+08:00", "is_active": False}
        shown, key = Bot().preview("event.create", given).data, uuid.uuid4().hex
        answers = self.together(*[lambda: Bot().run("event.create", shown, key)] * 4)
        self.assertEqual([a.status_code for a in answers], [200] * 4)
        self.assertEqual(sorted(a.data.get("again", False) for a in answers), [False, True, True, True])
        self.assertEqual(len({a.data["result"]["id"] for a in answers}), 1)
        self.assertEqual(OrganizedEvent.objects.filter(title="New").count(), 1)

    def test_two_confirmations_of_the_same_thing(self):
        """The second finds the event no longer as it was shown."""
        shown = [Bot().preview("event.update", {"event_id": self.event.id, "title": t}).data
                 for t in ("One", "Two")]
        answers = self.together(*[lambda s=s: Bot().run("event.update", s) for s in shown])
        self.assertEqual(sorted(a.status_code for a in answers), [200, 409])

    def test_one_batch_of_emails_at_a_time(self):
        for n in range(4):
            EventParticipant.objects.create(
                event=self.event, is_confirmed=True,
                participant=Participant.objects.create(first_name="A", email=f"p{n}@example.com"))
        given = {"event_id": self.event.id, "subject": "Hello", "body": "Bring water"}
        shown, key = Bot().preview("event.email_participants", given).data, uuid.uuid4().hex
        answers = self.together(*[lambda: Bot().run("event.email_participants", shown, key)] * 3)
        self.assertEqual(len(mail.outbox), 4)
        self.assertEqual(sorted(a.status_code for a in answers)[0], 200)

    def test_a_request_used_twice(self):
        nonce = uuid.uuid4().hex
        answers = self.together(*[lambda: Bot().send("GET", "actions", nonce=nonce)] * 3)
        self.assertEqual(sorted(a.status_code for a in answers), [200, 401, 401])

    def test_an_email_sent_in_the_background_after_the_change_is_not_held(self):
        pin = create_product("Pin", Decimal("8"), num_in_stock=10)
        create_shipping_method("ONSITE")
        sale = Bot().do("sale.start", {"products": [{"id": pin.id, "quantity": 1}]})["result"]
        given = {"order_number": sale["order_number"]}
        sent = threading.Event()
        with patch("apps.order.utils.OrderDispatcher.send_payment_confirmed_email_for_user",
                   lambda *a: (mail.EmailMessage("Paid", "", None, ["p@example.com"]).send(), sent.set())):
            shown = Bot().preview("sale.take_cash", given).data
            self.assertEqual((shown["messages"], mail.outbox), ({"people": 1}, []))
            self.assertEqual(Bot().run("sale.take_cash", shown).status_code, 200)
            self.assertTrue(sent.wait(10))
        self.assertEqual(len(mail.outbox), 1)

    def test_undone_once(self):
        key = uuid.uuid4().hex
        Bot().do("event.update", {"event_id": self.event.id, "title": "Ubin walk"}, key)
        answers = self.together(*[lambda: Bot().undo(key)] * 3)
        self.assertEqual([a.status_code for a in answers], [200] * 3)
        self.event.refresh_from_db()
        self.assertEqual(self.event.title, "Sentosa walk")
        self.assertEqual(StaffActivity.objects.filter(via="bot-undo").count(), 1)
