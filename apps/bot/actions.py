"""What the Telegram bot can do in the shop, and look up.

Each action is a request to one of the console's own endpoints, which decides who
may make it and whether it is valid. Only what the endpoint can't say is here: the
plain words, what to ask for, what can be put back afterwards.
"""

import random
from dataclasses import dataclass, field
from functools import cached_property
from typing import Callable

from django.conf import settings
from django.urls import resolve, reverse

from apps.api import permissions

from . import sending

EVENT = "event.organizedevent"
PERMISSIONS = {
    permissions.IsEventsStaff: "Events",
    permissions.IsMerchSalesStaff: "Merch Sales",
    permissions.IsMerchManagementStaff: "Merch Management",
    permissions.IsSuperuser: "Superuser",
    permissions.IsTreasurer: "Treasurer",
}


@dataclass(frozen=True)
class Need:
    name: str
    type: str  # see TYPES in engine.py
    about: str = ""
    required: bool = False
    choices: tuple = ()

    def describe(self):
        return {
            "name": self.name, "type": self.type, "required": self.required,
            **({"about": self.about} if self.about else {}),
            **({"choices": list(self.choices)} if self.choices else {}),
        }


@dataclass(frozen=True)
class Call:
    """One of the console's endpoints, in plain words."""

    name: str
    title: str
    route: str
    needs: tuple = ()
    method: str = "POST"
    # Which need goes where in the address: {"pk": "event_id"}.
    path: dict = field(default_factory=dict)
    # Needs the endpoint calls something else, and what is always sent along.
    rename: dict = field(default_factory=dict)
    fixed: dict = field(default_factory=dict)

    @cached_property
    def permission_classes(self):
        values = {k: 1 for k in self.path}
        return resolve(reverse(self.route, kwargs=values)).func.cls.permission_classes

    @property
    def permission(self):
        return " and ".join(PERMISSIONS[c] for c in self.permission_classes)

    def allows(self, request, user):
        """What the endpoint itself will say of ``user``."""
        request.user = user
        return all(c().has_permission(request, None) for c in self.permission_classes)

    def request(self, given):
        """(address values, body) for the endpoint."""
        in_path = set(self.path.values())
        body = {self.rename.get(k, k): v for k, v in given.items() if k not in in_path}
        return {k: given[v] for k, v in self.path.items()}, {**body, **self.fixed}


@dataclass(frozen=True)
class Action(Call):
    # What it may turn out to be: "public", "money", "messages".
    kinds: tuple = ()
    # The kinds of things whose old values can be put back, or why none can.
    undo: object = "This can't be undone."
    # The thing to lock while it is done: (model, field, need).
    target: tuple = ()
    # What the answer may carry back: {name: a function of the endpoint's answer}.
    returns: dict = field(default_factory=dict)
    # Settles what would otherwise be left to chance, before the preview.
    settle: Callable = None
    # Emails that go out afterwards, by themselves: a function of the changes.
    emails_later: Callable = None
    # For emails to many, a few at a time (sending.py).
    sending: object = None

    @property
    def can_undo(self):
        return not isinstance(self.undo, str)

    def describe(self, allowed):
        kinds = [*self.kinds, *([] if self.can_undo else ["permanent"])]
        return {
            "name": self.name,
            "title": self.title,
            "needs": [n.describe() for n in self.needs],
            "permission": self.permission,
            "allowed": allowed,
            "kinds": kinds or ["ordinary"],
            **({} if self.can_undo else {"why_no_undo": self.undo}),
        }


@dataclass(frozen=True)
class Lookup(Call):
    method: str = "GET"
    # Picks out of the endpoint's answer what the bot needs.
    shape: Callable = lambda answer, given: answer

    def describe(self, allowed):
        return {
            "name": self.name, "title": self.title, "permission": self.permission,
            "allowed": allowed, "needs": [n.describe() for n in self.needs],
        }


# --- What to ask for ------------------------------------------------------------


def need(name, type="text", about="", choices=()):
    return Need(name, type, about, True, tuple(choices))


def maybe(name, type="text", about="", choices=()):
    return Need(name, type, about, False, tuple(choices))


EVENT_ID = need("event_id", "id")
GROUP_ID = need("group_id", "id", "the event group")
SIGNUP_ID = need("signup_id", "id", "from signups.find")
ORDER = need("order_number")
REFUND_ID = need("refund_id", "id")
PRODUCT_ID = need("product_id", "id", "a product, or one variant of it")
FAQ_ID = need("faq_id", "id")
FORM_ID = need("form_id", "id")
SUBJECT = need("subject", about="of the email")

EVENT_FIELDS = (
    maybe("description", "long_text", "HTML"),
    maybe("end_date", "when"),
    maybe("location"),
    maybe("max_participants", "number", "empty for no limit"),
    maybe("max_qty", "number", "most people in one sign-up"),
    maybe("is_listed", "yes_no", "on the events page, not only by link"),
    maybe("registration_open", "yes_no"),
    maybe("registration_start", "when"),
    maybe("registration_end", "when"),
    maybe("registration_required", "yes_no"),
    maybe("waitlist_enabled", "yes_no"),
    maybe("signup_mode", "choice", choices=("first_come", "lottery")),
    maybe("price_incl_tax", "money"),
    maybe("currency"),
    maybe("price_tiers", "list"),
    maybe("json_schema", "object", "the extra questions, as the console keeps them"),
    maybe("validate_participant_data", "yes_no"),
    maybe("collect_prior_attendance", "yes_no"),
    maybe("collect_driving", "yes_no"),
    maybe("confirmed_email_template", "long_text", "HTML"),
    maybe("lottery_won_email_subject"),
    maybe("lottery_won_email_template", "long_text", "HTML"),
    maybe("lottery_lost_email_subject"),
    maybe("lottery_lost_email_template", "long_text", "HTML"),
    maybe("post_registration_message", "long_text"),
    maybe("tags", "list"),
    maybe("blog_url"),
    maybe("image_id", "id", "a picture already in the console"),
)
FORM_FIELDS = (
    maybe("description", "long_text"),
    maybe("is_active", "yes_no"),
    maybe("accept_submissions", "yes_no"),
    maybe("allow_anonymous", "yes_no"),
    maybe("success_message"),
    maybe("email_subject"),
    maybe("email_body", "long_text", "needs {link}"),
    maybe("slug", about="the end of its address"),
    maybe("event_group_id", "id"),
    maybe("fields", "list", "all its questions, as form.get gives them; any left out is removed"),
)
PRODUCT_FIELDS = (
    maybe("description", "long_text", "HTML"),
    maybe("is_public", "yes_no"),
    maybe("is_discountable", "yes_no"),
    maybe("category_ids", "ids"),
    maybe("attributes", "object", "such as {\"size\": \"M\"}"),
    maybe("price", "money"),
    maybe("crossed_out_price", "money"),
    maybe("cost_price", "money"),
    maybe("left_to_sell", "number", "besides what is set aside for orders"),
)
SALE = (
    need("products", "list", "[{\"id\": product, \"quantity\": 2}]"),
    maybe("voucher_code"),
)


# --- Helpers ----------------------------------------------------------------------


def _pick(*names):
    return {n: (lambda answer, n=n: answer.get(n)) for n in names}


def _link(path):
    return settings.OSCAR_STATIC_BASE_URL.rstrip("/") + path


def _settle_draw(given):
    """A draw is settled by its seed, so that the one confirmed is the one that counts."""
    return {"seed": random.randint(0, 2**31 - 1), **given}


def _one_email(changes):
    """The order's confirmation, sent in the background once it is placed."""
    return [None]


def _event(name, title, needs=(), fixed=None, **kwargs):
    return Action(
        name, title, "console-events-detail", (EVENT_ID, *needs), "PATCH", {"pk": "event_id"},
        fixed=fixed or {}, target=(EVENT, "pk", "event_id"), undo=frozenset({EVENT}),
        kinds=("public",), **kwargs)


def _signup(name, title, route, needs=(), method="POST", **kwargs):
    return Action(
        name, title, route, (EVENT_ID, SIGNUP_ID, *needs), method,
        {"pk": "event_id", "ep_id": "signup_id"},
        target=("event.eventparticipant", "pk", "signup_id"), **kwargs)


def _order(name, title, route, needs=(), method="POST", **kwargs):
    return Action(
        name, title, route, (ORDER, *needs), method, {"number": "order_number"},
        target=("order.order", "number", "order_number"), **kwargs)


def _refund(name, title, route, needs=(), **kwargs):
    return Action(
        name, title, route, (REFUND_ID, *needs), path={"refund_id": "refund_id"},
        target=("refund.refundrequest", "pk", "refund_id"), **kwargs)


SIGNUPS = frozenset({"event.eventparticipant", "event.participant"})
EMAILED = "An email that has been sent can't be taken back."
PAID = "A verified payment can't be made unverified in the shop."

ACTIONS = [
    # Events
    Action(
        "event.create", "Create an event", "console-events-list",
        (need("title"), need("start_date", "when"),
         need("is_active", "yes_no", "published at once, not a draft"), *EVENT_FIELDS),
        kinds=("public",), undo=frozenset({EVENT}), returns=_pick("id", "title")),
    _event("event.update", "Change an event",
           (maybe("title"), maybe("start_date", "when"), maybe("is_active", "yes_no", "published"),
            *EVENT_FIELDS)),
    _event("event.publish", "Publish an event",
           (maybe("is_listed", "yes_no", "on the events page, not only by link"),),
           {"is_active": True}),
    _event("event.hide", "Take an event off the site", fixed={"is_active": False}),
    _event("event.open_signups", "Open an event's sign-ups", fixed={"registration_open": True}),
    _event("event.close_signups", "Close an event's sign-ups", fixed={"registration_open": False}),
    Action(
        "event.delete", "Delete an event and all its sign-ups", "console-events-detail",
        (EVENT_ID,), "DELETE", {"pk": "event_id"}, target=(EVENT, "pk", "event_id"),
        kinds=("public",), undo="A deleted event and its sign-ups can't be brought back."),
    Action(
        "event.new_guide_link", "Make a new guide link for an event, ending the old one",
        "console-events-regenerate-guide-token", (EVENT_ID,), path={"pk": "event_id"},
        target=(EVENT, "pk", "event_id"), undo=frozenset({EVENT}),
        returns={"guide_link": lambda a: _link(f"/event/{a['guide_token']}")}),
    Action(
        "event.draw_lottery", "Draw an event's lottery", "console-events-run-lottery-draw",
        (EVENT_ID, maybe("reserved_member_slots", "number", "places kept for members"),
         maybe("seed", "number", "from the preview: gives the same draw again")),
        path={"pk": "event_id"}, target=(EVENT, "pk", "event_id"), kinds=("messages",),
        settle=_settle_draw, returns=_pick("winners", "losers", "entries"),
        emails_later=lambda changes: [
            c for c in changes if c.label == "event.eventparticipant"],
        undo="A lottery can be drawn only once, and everyone who entered is emailed."),
    Action(
        "event.email_participants", "Email an event's confirmed participants",
        "console-events-send-followup-email",
        (EVENT_ID, SUBJECT, need("body", "long_text", "HTML")), path={"pk": "event_id"},
        kinds=("messages",), undo=EMAILED, sending=sending.Followup(EVENT)),
    Action(
        "event.test_email", "Send a test of an email to participants",
        "console-events-send-followup-email",
        (EVENT_ID, SUBJECT, need("body", "long_text", "HTML"), need("test_email")),
        path={"pk": "event_id"}, kinds=("messages",), undo=EMAILED),
    Action(
        "event.test_lottery_emails", "Send a test of an event's lottery emails",
        "console-events-send-test-lottery-emails", (EVENT_ID, need("test_email")),
        path={"pk": "event_id"}, rename={"test_email": "email"}, kinds=("messages",),
        undo=EMAILED),
    Action(
        "signups.close_all", "Close sign-ups for all events", "console-registration-toggle",
        fixed={"registration_closed": True}, kinds=("public",),
        undo="Reopen sign-ups for all events instead."),
    Action(
        "signups.reopen_all", "Reopen sign-ups for all events", "console-registration-toggle",
        fixed={"registration_closed": False}, kinds=("public",),
        undo="Close sign-ups for all events instead."),
    # Sign-ups
    _signup(
        "signup.update", "Change a sign-up", "console-events-update-participant",
        (maybe("notes", "long_text"), maybe("attended", "yes_no"), maybe("is_member", "yes_no"),
         maybe("is_confirmed", "yes_no"), maybe("is_cancelled", "yes_no")),
        "PATCH", undo=SIGNUPS),
    _signup(
        "signup.remove", "Remove a sign-up", "console-events-remove-participant", method="DELETE",
        kinds=("messages",), undo=SIGNUPS | {"event.eventregistration"}),
    _signup(
        "signup.promote_from_waitlist", "Give someone on the waitlist a place",
        "console-events-promote-from-waitlist", kinds=("messages",), undo=EMAILED),
    _signup(
        "signup.promote_from_lottery", "Give someone not drawn in the lottery a place",
        "console-events-promote-from-lottery", kinds=("messages",), undo=EMAILED),
    Action(
        "signup.add", "Add a person to an event in a group", "console-event-group-participants",
        (GROUP_ID, EVENT_ID, need("name"), need("phone_number"), maybe("email"),
         maybe("extra", "object", "answers to the group's quick questions")),
        path={"group_id": "group_id"}, undo=SIGNUPS),
    Action(
        "signup.answer", "Change a person's answer to one of a group's quick questions",
        "console-event-group-extra-field",
        (GROUP_ID, SIGNUP_ID, need("key", about="the question"), need("value", "any"),
         maybe("slot", "number", "which person in the sign-up, from 0")),
        "PATCH", {"group_id": "group_id", "ep_id": "signup_id"},
        target=("event.eventparticipant", "pk", "signup_id"), undo=SIGNUPS),
    Action(
        "signup.checkpoint", "Mark or unmark a person at a group's checkpoint",
        "console-event-group-checkpoint",
        (GROUP_ID, SIGNUP_ID, need("checkpoint", "number", "1 or 2"),
         maybe("slot", "number", "which person in the sign-up, from 0")),
        path={"group_id": "group_id", "ep_id": "signup_id"},
        target=("event.eventparticipant", "pk", "signup_id"), undo=SIGNUPS),
    # Payments for events
    Action(
        "payment.verify", "Verify the payment for a sign-up", "console-verify-registration",
        (need("registration_id", "id", "from payments.waiting"),),
        path={"reg_id": "registration_id"}, kinds=("money", "messages"), undo=PAID,
        target=("event.eventregistration", "pk", "registration_id")),
    Action(
        "payment.verify_group", "Verify one payment for several sign-ups", "console-verify-group",
        (need("payment_group_id", "id", "from payments.waiting"),),
        path={"group_id": "payment_group_id"}, kinds=("money", "messages"), undo=PAID,
        target=("event.eventregistrationgroup", "pk", "payment_group_id")),
    # Event groups
    Action(
        "group.update", "Change an event group's quick questions and checkpoint names",
        "console-event-group-detail",
        (GROUP_ID, maybe("quick_edit_fields", "list"), maybe("checkpoint_labels", "list", "two names")),
        "PATCH", {"group_id": "group_id"}, target=("event.eventgroup", "pk", "group_id"),
        undo=frozenset({"event.eventgroup"})),
    Action(
        "group.new_guide_link", "Make a new guide link for an event group, ending the old one",
        "console-event-group-guide-token", (GROUP_ID,), path={"group_id": "group_id"},
        target=("event.eventgroup", "pk", "group_id"), undo=frozenset({"event.eventgroup"}),
        returns={"guide_link": lambda a: _link(f"/event-group/{a['guide_token']}")}),
    Action(
        "group.email_participants", "Email an event group's confirmed participants",
        "console-event-group-followup-email",
        (GROUP_ID, SUBJECT, need("body", "long_text", "HTML"),
         maybe("event_ids", "ids", "only these events"), maybe("attended_only", "yes_no"),
         maybe("skip_emails", "list")),
        path={"group_id": "group_id"}, kinds=("messages",), undo=EMAILED,
        sending=sending.Followup("event.eventgroup")),
    Action(
        "group.test_email", "Send a test of an email to an event group",
        "console-event-group-followup-email",
        (GROUP_ID, SUBJECT, need("body", "long_text", "HTML"), need("test_email")),
        path={"group_id": "group_id"}, kinds=("messages",), undo=EMAILED),
    # Forms
    Action(
        "form.create", "Create a form", "console-forms",
        (need("name"), need("is_active", "yes_no"), *[f for f in FORM_FIELDS if f.name != "is_active"]),
        kinds=("public",), undo=frozenset({"form.form", "form.formfield"}),
        returns=_pick("id", "public_url")),
    Action(
        "form.update", "Change a form", "console-form-detail",
        (FORM_ID, maybe("name"), *FORM_FIELDS), "PATCH", {"form_id": "form_id"},
        target=("form.form", "pk", "form_id"), kinds=("public",),
        undo=frozenset({"form.form", "form.formfield"})),
    Action(
        "form.delete", "Delete a form and its responses", "console-form-detail", (FORM_ID,),
        "DELETE", {"form_id": "form_id"}, target=("form.form", "pk", "form_id"),
        kinds=("public",), undo="A deleted form and its responses can't be brought back."),
    Action(
        "form.send_invites", "Email a form to participants who haven't had it",
        "console-form-invites", (FORM_ID, maybe("attended_only", "yes_no")),
        path={"form_id": "form_id"}, kinds=("messages",), undo=EMAILED, sending=sending.Invites()),
    # Sales and orders
    Action(
        "sale.start", "Start an onsite sale, to be paid", "onsite-pending", SALE, kinds=("money",),
        returns=_pick("order_number", "reference", "total"),
        undo="A sale nobody pays for lapses by itself."),
    Action(
        "sale.take_cash", "Note that an onsite sale was paid in cash", "onsite-confirm-cash",
        (ORDER,), kinds=("money", "messages"), undo="Only a superuser can take an order back, by deleting it.",
        emails_later=_one_email),
    Action(
        "sale.order", "Place an onsite order, to be paid by PayNow", "onsite-order", SALE,
        kinds=("money",), returns=_pick("order_number", "reference", "total"),
        undo="Only a superuser can take an order back, by deleting it."),
    _order("order.collect", "Mark an order as collected", "orders-collect",
           undo=frozenset({"order.order", "order.line"})),
    _order("order.set_status", "Move an order to another status", "console-order-status",
           (need("status", about="one of can_become in order.get"),),
           kinds=("money", "messages"), undo=frozenset({"order.order", "order.line"})),
    _order("order.add_note", "Add a note to an order", "console-order-notes",
           (need("message", "long_text"),), undo=frozenset({"order.ordernote"})),
    Action("order.delete_note", "Delete a note on an order", "console-order-note",
           (ORDER, need("note_id", "id")), "DELETE",
           {"number": "order_number", "note_id": "note_id"}, undo=frozenset({"order.ordernote"})),
    _order("order.resend_confirmation", "Send an order's confirmation email again",
           "console-order-confirmation", kinds=("messages",), undo=EMAILED),
    _order("order.delete", "Delete an order", "console-order", method="DELETE", kinds=("money",),
           undo="A deleted order can't be brought back."),
    Action(
        "order.confirm_checkout", "Make a paid order of a checkout that was never finished",
        "console-pending-checkout",
        (need("checkout_id", "id", "from checkouts.waiting"), need("amount", "money", "what was paid")),
        path={"pending_id": "checkout_id"}, kinds=("money", "messages"),
        returns=_pick("order_number"), undo="Only a superuser can take an order back, by deleting it.",
        emails_later=_one_email),
    Action(
        "orders.email", "Email everyone who ordered in some sales periods", "console-orders-email",
        (need("sales_periods", "ids", "from order_emails.choices"), maybe("statuses", "list"),
         SUBJECT, need("message", "long_text", "HTML"), maybe("bcc_sales", "yes_no")),
        kinds=("messages",), undo=EMAILED, sending=sending.Orders()),
    Action(
        "orders.test_email", "Send a test of an email about orders", "console-orders-email",
        (need("sales_periods", "ids"), maybe("statuses", "list"), SUBJECT,
         need("message", "long_text", "HTML"), need("test_email")),
        kinds=("messages",), undo=EMAILED),
    # Refunds
    _refund("refund.approve", "Approve a refund and ask the treasurer to pay it",
            "console-refund-decision", fixed={"status": "approved"}, kinds=("money", "messages"),
            undo=EMAILED),
    _refund("refund.reject", "Turn down a refund", "console-refund-decision",
            fixed={"status": "rejected"}, kinds=("money",),
            undo=frozenset({"refund.refundrequest"})),
    _refund("refund.paid", "Note that a refund has been paid, and tell the customer",
            "console-refund-paid", (maybe("refund_number"),), kinds=("money", "messages"),
            undo="A refund that has been paid can't be undone."),
    # Products and stock
    Action(
        "product.create", "Add a product, or a variant of one", "console-products",
        (need("title"), need("is_public", "yes_no"),
         maybe("product_type_id", "id", "for a product, from products.find"),
         maybe("parent_id", "id", "for a variant"),
         *[f for f in PRODUCT_FIELDS if f.name != "is_public"]),
        kinds=("public",), returns=_pick("id", "title"),
        undo=frozenset({"catalogue.product", "catalogue.productcategory", "partner.stockrecord",
                        "catalogue.productattributevalue"})),
    Action(
        "product.update", "Change a product", "console-product",
        (PRODUCT_ID, maybe("title"), *PRODUCT_FIELDS), "PATCH", {"product_id": "product_id"},
        target=("catalogue.product", "pk", "product_id"), kinds=("public",),
        undo=frozenset({"catalogue.product", "catalogue.productcategory", "partner.stockrecord",
                        "catalogue.productattributevalue"})),
    Action(
        "product.delete", "Delete a product", "console-product", (PRODUCT_ID,), "DELETE",
        {"product_id": "product_id"}, target=("catalogue.product", "pk", "product_id"),
        kinds=("public",), undo="A deleted product can't be brought back. Hide it instead."),
    Action(
        "stock.set", "Set how many of a product are left to sell", "console-product",
        (PRODUCT_ID, need("left_to_sell", "number", "besides what is set aside for orders")),
        "PATCH", {"product_id": "product_id"}, target=("catalogue.product", "pk", "product_id"),
        kinds=("public",), undo=frozenset({"partner.stockrecord"})),
    # The shop itself
    Action(
        "shop.update", "Open or close the shop, or change the banner across the top",
        "console-shop-settings",
        (maybe("shop_open", "yes_no"), maybe("shop_open_public", "yes_no"),
         maybe("close_datetime", "when"), maybe("banner_text", "long_text", "HTML"),
         maybe("banner_is_active", "yes_no")),
        "PATCH", kinds=("public",), undo=frozenset({"home.shopconfig", "banner.textbanner"})),
    Action(
        "faq.create", "Add a question to the FAQ", "console-faqs",
        (need("question"), need("answer", "long_text", "HTML"), need("is_active", "yes_no"),
         maybe("position", "number")),
        kinds=("public",), undo=frozenset({"faq.faqitem"}), returns=_pick("id")),
    Action(
        "faq.update", "Change a question in the FAQ", "console-faq",
        (FAQ_ID, maybe("question"), maybe("answer", "long_text", "HTML"),
         maybe("is_active", "yes_no"), maybe("position", "number")),
        "PATCH", {"faq_id": "faq_id"}, target=("faq.faqitem", "pk", "faq_id"), kinds=("public",),
        undo=frozenset({"faq.faqitem"})),
    Action(
        "faq.delete", "Delete a question from the FAQ", "console-faq", (FAQ_ID,), "DELETE",
        {"faq_id": "faq_id"}, target=("faq.faqitem", "pk", "faq_id"), kinds=("public",),
        undo=frozenset({"faq.faqitem"})),
    # Accounts
    Action(
        "user.set_groups", "Change what a member of staff can do in the console",
        "console-users-detail",
        (need("user_id", "id"), need("groups", "list", "all of: " + ", ".join(permissions.CONSOLE_GROUPS))),
        "PATCH", {"pk": "user_id"}, target=("auth.user", "pk", "user_id"),
        undo=frozenset({"auth.user"})),
]


# --- Looking things up ---------------------------------------------------------------


def _some(row, *names):
    return {n: row.get(n) for n in names}


def _events(answer, given):
    from django.utils import timezone

    when, now = given.get("when") or "upcoming", timezone.now()
    return [
        {**_some(e, "id", "title", "start_date", "is_active", "is_listed", "registration_open",
                 "is_registration_open", "max_participants", "stats"),
         "group_id": (e["group"] or {}).get("id")}
        for e in answer
        if when == "all" or ((e["end_date"] or e["start_date"]) >= now) == (when == "upcoming")
    ]


def _one_event(answer, given):
    event = {k: v for k, v in answer.items() if k not in ("bookings", "guide_token")}
    return {**event, "guide_link": _link(f"/event/{answer['guide_token']}")}


def _standing(b):
    for flag, word in (("is_cancelled", "cancelled"), ("is_waitlisted", "waitlist"),
                       ("is_lottery_pending", "lottery"), ("is_lottery_lost", "not drawn"),
                       ("is_confirmed", "confirmed")):
        if b[flag]:
            return word
    return "awaiting payment"


def _signups(answer, given):
    """Who has signed up, without how to reach them."""
    q = (given.get("q") or "").lower()
    return [
        {
            "signup_id": b["ep_id"],
            "name": f"{b['first_name']} {b['last_name']}".strip(),
            "people": b["quantity"],
            "standing": _standing(b),
            **_some(b, "attended", "is_member", "notes"),
            "payment": b["payment"] and {
                **_some(b["payment"], "status", "amount_total", "currency", "reference"),
                **({"payment_group_id": b["payment"]["group_id"]} if b["payment"]["is_group"]
                   else {"registration_id": b["payment"]["id"]}),
            },
        }
        for b in answer["bookings"]
        if q in f"{b['first_name']} {b['last_name']}".lower()
    ]


def _group(g):
    return {
        **_some(g, "id", "name", "is_active", "quick_edit_fields", "checkpoint_labels",
                "field_options", "allocations"),
        "events": [_some(e, "id", "title", "start_date", "is_active", "stats") for e in g["events"]],
    }


LOOKUPS = [
    Lookup("events.find", "Find events", "console-events-list",
           (maybe("q", about="part of its name"),
            maybe("when", "choice", choices=("upcoming", "past", "all"))), shape=_events),
    Lookup("event.get", "Everything about an event", "console-events-detail", (EVENT_ID,),
           path={"pk": "event_id"}, shape=_one_event),
    Lookup("signups.find", "Who has signed up for an event", "console-events-detail",
           (EVENT_ID, maybe("q", about="part of a name")), path={"pk": "event_id"}, shape=_signups),
    Lookup("groups.list", "Event groups", "console-event-groups",
           shape=lambda a, g: [_group(x) for x in a]),
    Lookup("event.pictures", "Pictures an event can use", "console-event-images"),
    Lookup("payments.waiting", "Event payments waiting to be verified", "console-payments-waiting"),
    Lookup("forms.list", "Forms", "console-forms",
           shape=lambda a, g: [_some(f, "id", "name", "is_active", "accept_submissions",
                                     "event_group", "public_url", "response_count") for f in a["forms"]]),
    Lookup("form.get", "Everything about a form but its responses", "console-form-detail",
           (FORM_ID,), path={"form_id": "form_id"}),
    Lookup("sale.total", "What an onsite sale would come to", "onsite-calculate", SALE, "POST"),
    Lookup("orders.collecting", "Find orders to hand over", "orders-search",
           (maybe("number", about="the start of the order number"), maybe("name"))),
    Lookup("orders.find", "Find orders", "console-orders",
           (maybe("q", about="the start of the number, or a name"), maybe("status"))),
    Lookup("order.get", "Everything about an order", "console-order", (ORDER,),
           path={"number": "order_number"},
           shape=lambda a, g: {k: v for k, v in a.items() if k != "email"}),
    Lookup("order_emails.choices", "Sales periods and statuses to email about",
           "console-orders-email"),
    Lookup("checkouts.waiting", "Checkouts that were never finished", "console-pending-checkouts"),
    Lookup("refunds.find", "Refund requests", "console-refunds",
           (maybe("status", "choice", choices=("pending", "approved", "rejected", "disbursed")),),
           shape=lambda a, g: [{k: v for k, v in r.items() if k not in ("email", "paynow_phone")}
                               for r in a]),
    Lookup("products.find", "Products, prices and stock", "console-products",
           (maybe("q", about="part of its name"),)),
    Lookup("faqs.list", "The FAQ", "console-faqs"),
    Lookup("shop.get", "Whether the shop is open, and its banner", "console-shop-settings"),
    Lookup("users.find", "Accounts and what they can do", "console-users-list",
           (maybe("q", about="a name or email; empty for all staff"),), rename={"q": "search"},
           shape=lambda a, g: [_some(u, "id", "email", "first_name", "last_name", "is_superuser",
                                     "groups") for u in a]),
]

ACTIONS = {a.name: a for a in ACTIONS}
LOOKUPS = {x.name: x for x in LOOKUPS}
