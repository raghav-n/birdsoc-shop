"""The file the Council workbench reads about the shop: what is in it, that it says
who can see an event the way the public API does, and that nobody is in it."""
from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.db import models
from django.utils import timezone
from oscar.core.loading import get_model
from rest_framework.test import APITestCase

from apps.api.tests.utils import create_event, create_product, create_user
from apps.customer.models import Auth0Account
from apps.event.models import EventAllocation, EventGroup
from apps.home.models import ShopConfig
from apps.order.models import PrizeOrder
from apps.payment.models import Donation
from apps.refund.models import RefundRequest
from apps.util.workbench_feed import _plain, build_feed

Participant = get_model("event", "Participant")
EventParticipant = get_model("event", "EventParticipant")
EventRegistration = get_model("event", "EventRegistration")
EventRegistrationGroup = get_model("event", "EventRegistrationGroup")
Order = get_model("order", "Order")
OrderNote = get_model("order", "OrderNote")
Product = get_model("catalogue", "Product")

# Every key the file may have. Adding one here is a decision that it says nothing
# about a person.
#
# The exception is who made and last edited an event and who did what lately, so that
# the daily to-do digest can go to the right person: the shop's own number for a
# member of staff, and in "people" the Auth0 sub that singaporebirds.com knows them
# by. No name or email. "activity" names the fields that changed, never what was in
# them, and has an id and a name only for things like events and products: orders,
# sign-ups and accounts are counted.
# Only the shop and deploy users can read the file, and singaporebirds.com writes
# only the fields it names to the workbench corpus, so these don't get there.
ALLOWED_KEYS = {
    "": {"version", "exported_at", "events_page", "all_signups_closed", "people", "events", "event_groups",
         "store", "products", "orders", "donations", "refunds", "activity"},
    "events": {"id", "slug", "title", "link", "console_link", "visibility", "on_events_page",
               "has_site_card", "starts", "ends", "location", "price", "currency", "price_tiers",
               "capacity", "places_left", "signup", "counts", "attended", "fees_paid",
               "donations_paid", "group", "tags", "blog_link", "updated", "created", "created_by",
               "last_edited", "last_edited_by", "description"},
    "people": {"id", "auth0_sub"},
    "events.price_tiers": {"name", "rule", "price"},
    "events.signup": {"state", "mode", "switched_on", "opens", "closes", "max_per_signup",
                      "waitlist", "lottery_drawn"},
    "events.counts": {"confirmed", "awaiting_payment", "waitlist", "lottery_entered",
                      "lottery_not_selected", "cancelled"},
    **{f"events.counts.{k}": {"signups", "people"}
       for k in ("confirmed", "awaiting_payment", "waitlist", "lottery_entered",
                 "lottery_not_selected", "cancelled")},
    "event_groups": {"name", "reserved"},
    "event_groups.reserved": {"name", "price", "places", "taken", "active"},
    "store": {"open", "closing_time"},
    "products": {"id", "title", "link", "visible", "on_sale", "categories", "updated",
                 "item", "options"},
    "products.item": {"price", "was_price", "currency", "in_hand", "set_aside", "left_to_sell",
                      "in_stock", "updated"},
    "products.options": {"name", "price", "was_price", "currency", "in_hand", "set_aside",
                         "left_to_sell", "in_stock", "updated"},
    "orders": {"total", "by_status", "prize_orders", "by_month", "by_product"},
    "orders.total": {"orders", "units", "sales"},
    "orders.by_status": {"status", "orders"},
    "orders.by_month": {"month", "orders", "units", "sales"},
    "orders.by_product": {"title", "units", "sales", "options"},
    "orders.by_product.options": {"name", "units"},
    "donations": {"donate_page", "with_orders", "with_event_signups"},
    **{f"donations.{k}": {"donations", "amount", "by_month"}
       for k in ("donate_page", "with_orders", "with_event_signups")},
    **{f"donations.{k}.by_month": {"month", "donations", "amount"}
       for k in ("donate_page", "with_orders", "with_event_signups")},
    "refunds": {"by_status", "by_month"},
    "refunds.by_status": {"status", "requests", "total"},
    "refunds.by_month": {"month", "requests", "total"},
    "activity": {"at", "by", "person", "action", "type", "id", "name", "count", "event",
                 "fields", "via"},
}


def keys_by_path(value, path=""):
    if isinstance(value, dict):
        yield path, set(value)
        for k, v in value.items():
            yield from keys_by_path(v, f"{path}.{k}".lstrip("."))
    elif isinstance(value, list):
        for v in value:
            yield from keys_by_path(v, path)


def personal(model, **known):
    """A row of ``model`` with every text, email and JSON field it has filled with
    something that must never come out, whatever fields it gains later."""
    for f in model._meta.fields:
        if f.name in known or f.attname in known or f.primary_key or f.choices:
            continue
        if isinstance(f, models.EmailField):
            known[f.name] = "secret.person@example.com"
        elif isinstance(f, models.JSONField):
            known[f.name] = {"SecretAnswer": "SecretAnswer"}
        elif isinstance(f, models.FileField):
            known[f.name] = "Secret.png"
        elif isinstance(f, (models.CharField, models.TextField)):
            unique = f"{model.__name__}{model.objects.count()}" if f.unique else ""
            known[f.name] = f"Secret{unique}"[: f.max_length]
    return model.objects.create(**known)


def sign_up(event, quantity=1, amount=None, status="paid", group=None, allocation=None,
            donation=0, **flags):
    p = personal(Participant, quantity=quantity)
    personal(EventParticipant, event=event, participant=p, checkpoints=[], **flags)
    if amount is not None:
        personal(EventRegistration, event=event, participant=p, amount=amount, status=status,
                 currency="SGD", group=group, allocation=allocation, donation_amount=donation)


def order(number, lines=(), status="Collected", placed=None, donation=0, shipping=0):
    total = sum(p.stockrecords.first().price * q for p, q in lines)
    o = personal(
        Order, number=number, status=status, currency="SGD", donation_amount=donation,
        total_incl_tax=total + shipping, total_excl_tax=total + shipping,
        date_placed=placed or timezone.now(), user=create_user("secret.buyer@example.com"),
        shipping_code="x",
    )
    personal(OrderNote, order=o)
    for p, q in lines:
        sr = p.stockrecords.first()
        cost = sr.price * q
        o.lines.create(product=p, title=p.title, quantity=q, stockrecord=sr, partner_sku="Secret",
                       num_allocated=0,
                       line_price_incl_tax=cost, line_price_excl_tax=cost,
                       line_price_before_discounts_incl_tax=cost,
                       line_price_before_discounts_excl_tax=cost)
    return o


class FeedTests(APITestCase):
    maxDiff = None

    def event(self, **kwargs):
        event = create_event(title=kwargs.pop("title", "Walk"))
        for k, v in kwargs.items():
            setattr(event, k, v)
        event.save()
        return event

    def fed(self, event):
        return next(e for e in build_feed()["events"] if e["id"] == event.id)

    # Nobody is in it

    def test_no_personal_data_and_no_key_nobody_agreed_to(self):
        group = EventGroup.objects.create(name="Big Day", slug="big-day", metadata={"Secret": "Secret"})
        allocation = EventAllocation.objects.create(
            group=group, code="Secret", access_code="SecretCode", name="NParks Volunteer",
            total_slots=15, price_incl_tax=5)
        event = self.event(
            group=group, price_incl_tax=28, metadata={"site_card": {"name": "Secret"}}, tags=["big-day"],
            price_tiers=[{"code": "student", "name": "Student", "rule": "age:<=18", "price_incl_tax": 14,
                          "note": "Secret"}],
            json_schema={"properties": {"Secret": {}}}, post_registration_message="Secret",
            confirmed_email_template="Secret", lottery_won_email_template="Secret",
            description="<p>Write to secret.guide@example.com or call +65 9123 4567.</p>",
            created_by=create_user("secret.officer@example.com", first_name="Secret"))
        payer = personal(EventRegistrationGroup, event=event, amount_total=28, status="paid",
                         currency="SGD", donation_amount=10)
        sign_up(event, amount=28, group=payer, is_confirmed=True, attended=True)
        sign_up(event, amount=5, allocation=allocation, is_confirmed=True)
        sign_up(event, is_waitlisted=True)
        shirt = create_product("Shirt", Decimal("28"))
        size = Product.objects.create(title="Shirt - M", structure="child", parent=shirt)
        shirt.stockrecords.update(product=size)
        shirt.structure = "parent"
        shirt.save()
        pin = create_product("Pin", Decimal("8"))
        placed = order("1001", [(size, 1), (pin, 2)], donation=5)
        personal(PrizeOrder, order=order("P1", [(pin, 1)]))
        personal(Donation, amount=50)
        personal(RefundRequest, amount=8, status="approved")

        feed = json.loads(json.dumps(build_feed()))

        text = json.dumps(feed)
        self.assertNotRegex(text, re.compile("secret", re.I))
        self.assertNotRegex(text, r"[\w.]+@[\w.]+")
        self.assertNotIn("9123", text)
        for token in (event.guide_token, group.guide_token, placed.number):
            self.assertNotIn(str(token), text)
        for path, keys in keys_by_path(feed):
            self.assertEqual(keys - ALLOWED_KEYS[path], set(), f"not agreed, in {path!r}")
        # The rows above did reach every part of the file.
        self.assertEqual({p for p, _ in keys_by_path(feed)}, set(ALLOWED_KEYS))

    def test_contact_details_in_a_text_are_marked_as_removed(self):
        self.assertEqual(
            _plain('<p>Ask <a href="mailto:a.b@x.sg">a.b@x.sg</a>, 9123 4567 or 65-81234567.</p>'),
            "Ask [email removed], [phone number removed] or [phone number removed].")
        kept = ("8 November 2026, 10:00am to 6:30pm, $3000 for 2026-2027, "
                "https://ebird.org/checklist/S91234567 (https://x.sg/d/91234567)")
        self.assertEqual(_plain(f"<p>{kept}</p>"), kept)

    def test_a_description_keeps_its_shape_and_links_as_plain_text(self):
        self.assertEqual(
            _plain('<p>See <a href="https://x.sg/faq">the FAQ</a>.<br>Free&nbsp;entry</p>'
                   "<h2><strong>Bring</strong></h2><ul><li>Water</li><li>Hat &amp; shoes</li></ul>"),
            "See the FAQ (https://x.sg/faq).\nFree entry\n\nBring\n\n- Water\n- Hat & shoes")

    def test_staff_are_a_number_and_an_auth0_sub(self):
        made, edited = (create_user(f"{n}@example.com") for n in ("made", "edited"))
        create_user("neither@example.com")
        Auth0Account.objects.create(user=made, sub="auth0|abc")
        when = datetime(2026, 12, 28, 2, 0, tzinfo=dt_timezone.utc)
        event = self.event(created_by=made, last_edited_by=edited, last_edited_at=when)
        old = self.event()
        got = self.fed(event)
        self.assertEqual((got["created_by"], got["last_edited_by"], got["last_edited"]),
                         (made.id, edited.id, "2026-12-28T10:00:00+08:00"))
        self.assertEqual(build_feed()["people"], [
            {"id": made.id, "auth0_sub": "auth0|abc"}, {"id": edited.id, "auth0_sub": None}])
        self.assertIsNone(self.fed(old)["created_by"])

    # Who can see an event

    def test_visibility_is_what_the_public_api_does(self):
        now = timezone.now()
        for active in (True, False):
            for listed in (True, False):
                for days in (30, -30, -400):
                    event = self.event(is_active=active, is_listed=listed,
                                       start_date=now + timedelta(days=days))
                    got = self.fed(event)
                    path = f"/api/v1/events/{event.slug}"
                    opens = self.client.get(path).status_code == 200
                    on_page = any(
                        e["id"] == event.id
                        for q in ("", "?past=1") for e in self.client.get(f"/api/v1/events{q}").data)
                    with self.subTest(active=active, listed=listed, days=days):
                        self.assertEqual(got["visibility"] != "draft", opens)
                        self.assertEqual(got["on_events_page"], on_page)
                        self.assertEqual(
                            got["visibility"],
                            "draft" if not active else "public" if listed else "link_only")
                        self.assertEqual(got["link"], f"https://shop.birdsociety.sg/events/{event.slug}")

    def test_a_draft_with_a_site_card_says_so(self):
        event = self.event(is_active=False, tags=["obd-2026"], metadata={"site_card": {"name": "Ubin"}})
        cards = self.client.get("/api/v1/events/site-cards?tag=obd-2026").data
        self.assertEqual([c["id"] for c in cards], [event.id])
        self.assertTrue(self.fed(event)["has_site_card"])
        self.assertFalse(self.fed(self.event(is_active=False))["has_site_card"])

    # Sign-ups

    def test_signup_state(self):
        now = timezone.now()
        day = timedelta(days=1)
        cases = {
            "open": {},
            "not_needed": {"registration_required": False},
            "over": {"start_date": now - 3 * day},
            "hidden": {"is_active": False},
            "closed": {"registration_open": False, "registration_start": now + day},
            "opens_later": {"registration_start": now + day / 2},
            "full": {"max_participants": 0},
            "full_waitlist": {"max_participants": 0, "waitlist_enabled": True},
            "drawn": {"signup_mode": "lottery", "lottery_drawn_at": now},
        }
        for state, fields in cases.items():
            with self.subTest(state):
                self.assertEqual(self.fed(self.event(**fields))["signup"]["state"], state)
        closed = self.event(registration_end=now - day)
        self.assertEqual(self.fed(closed)["signup"]["state"], "closed")
        event = self.event()
        with patch("apps.util.workbench_feed.get_global_registration_closed", return_value=True):
            self.assertEqual(self.fed(event)["signup"]["state"], "all_closed")

    def test_counts_money_and_times(self):
        event = self.event(price_incl_tax=20, max_participants=10,
                           start_date=datetime(2026, 10, 9, 23, 30, tzinfo=dt_timezone.utc))
        sign_up(event, quantity=2, amount=40, donation=5, is_confirmed=True, attended=True)
        sign_up(event, amount=20, status="pending")
        sign_up(event, amount=20, status="cancelled", is_cancelled=True, is_waitlisted=True)
        sign_up(event, is_waitlisted=True)
        sign_up(event, is_lottery_pending=True)
        sign_up(event, is_lottery_lost=True)
        got = self.fed(event)
        self.assertEqual(got["starts"], "2026-10-10T07:30:00+08:00")
        self.assertEqual(got["counts"], {
            "confirmed": {"signups": 1, "people": 2},
            **{k: {"signups": 1, "people": 1}
               for k in ("awaiting_payment", "waitlist", "lottery_entered",
                         "lottery_not_selected", "cancelled")}})
        self.assertEqual((got["places_left"], got["attended"]), (7, 2))
        self.assertEqual((got["price"], got["fees_paid"], got["donations_paid"]),
                         ("20.00", "40.00", "5.00"))

    # Products and totals

    def test_products_are_on_sale_only_while_the_store_is_open(self):
        pin = create_product("Pin", Decimal("8"), num_in_stock=10)
        pin.stockrecords.update(num_allocated=4)
        hidden = create_product("Old pin", Decimal("8"))
        Product.objects.filter(pk=hidden.pk).update(is_public=False)
        sold_out = create_product("Bag", Decimal("8"), num_in_stock=0)

        by_id = {p["id"]: p for p in build_feed()["products"]}
        self.assertEqual(ShopConfig.objects.count(), 0)  # reading it makes nothing
        self.assertTrue(by_id[pin.id]["on_sale"])
        item = by_id[pin.id]["item"]
        self.assertEqual((item["price"], item["in_hand"], item["set_aside"], item["left_to_sell"]),
                         ("8.00", 10, 4, 6))
        self.assertFalse(by_id[hidden.id]["visible"] or by_id[hidden.id]["on_sale"])
        self.assertFalse(by_id[sold_out.id]["on_sale"])

        ShopConfig.objects.create(pk=1, shop_open=False)
        feed = build_feed()
        self.assertFalse(feed["store"]["open"])
        self.assertFalse(any(p["on_sale"] for p in feed["products"]))

    def test_totals_by_singapore_month(self):
        pin = create_product("Pin", Decimal("8"))
        # 17:00 UTC on 31 October is 1 November in Singapore.
        nov = datetime(2026, 10, 31, 17, 0, tzinfo=dt_timezone.utc)
        order("1", [(pin, 2)], placed=nov, donation=5, shipping=3)
        order("2", [(pin, 1)], placed=nov + timedelta(days=40))
        order("3", [(pin, 9)], placed=nov, status="Cancelled", donation=7)
        PrizeOrder.objects.create(reference="r", order=order("P4", [(pin, 1)], placed=nov))
        for amount in (20, 30):
            d = personal(Donation, amount=amount)
            Donation.objects.filter(pk=d.pk).update(created_at=nov)
        feed = build_feed()
        self.assertEqual(feed["orders"]["by_month"], [
            {"month": "2026-11", "orders": 1, "sales": "19.00", "units": 2},
            {"month": "2026-12", "orders": 1, "sales": "8.00", "units": 1}])
        self.assertEqual(feed["orders"]["total"], {"orders": 2, "units": 3, "sales": "27.00"})
        self.assertEqual(feed["orders"]["by_product"],
                         [{"title": "Pin", "units": 3, "sales": "24.00", "options": []}])
        self.assertEqual(feed["orders"]["prize_orders"], 1)
        self.assertEqual(feed["donations"]["donate_page"]["by_month"],
                         [{"month": "2026-11", "donations": 2, "amount": "50.00"}])
        self.assertEqual(feed["donations"]["with_orders"]["amount"], "5.00")
        self.assertEqual(feed["refunds"], {"by_status": [], "by_month": []})

    # The command

    def test_the_file_is_replaced_whole_and_kept_when_the_export_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "shop.json"
            call_command("export_workbench_feed", str(path), stdout=open(os.devnull, "w"))
            first = path.read_text()
            self.assertEqual(json.loads(first)["version"], 1)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
            with patch("apps.util.management.commands.export_workbench_feed.json.dump",
                       side_effect=RuntimeError), self.assertRaises(RuntimeError):
                call_command("export_workbench_feed", str(path))
            self.assertEqual(path.read_text(), first)
            self.assertEqual(os.listdir(folder), ["shop.json"])
