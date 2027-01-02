"""Writes the staff activity log (StaffActivity), from one place.

``install`` wraps the few ORM methods every change goes through (save, update,
bulk_create, delete) and listens for many-to-many changes, so a new page or
endpoint is logged without doing anything. A change and its row are written in
one transaction. ActivityMiddleware says whose request it is, and logs a staff
request that changed nothing in the database, such as a batch of emails.

Who did it goes by the address (``_who``): what customers do for themselves is
not logged, and work nobody at the shop did by hand is the system's.
"""

import functools
import logging
import os
import re
import sys
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime
from decimal import Decimal

from django.apps import apps
from django.contrib.messages import WARNING, get_messages
from django.db import models, router, transaction
from django.db.models.signals import m2m_changed
from django.utils import timezone

from apps.api.permissions import CONSOLE_GROUPS
from apps.util.scrub import scrub

logger = logging.getLogger(__name__)

EVENT = "event.organizedevent"

# --- What is logged -----------------------------------------------------------

# Not anybody's work at the shop: sessions, baskets, counters, sent mail.
IGNORED_APPS = {
    "activity", "admin", "analytics", "basket", "bot", "contenttypes", "sessions", "sites",
    "thumbnail", "wishlists",
}
IGNORED_MODELS = {
    "auth.permission", "checkout.pendingcheckout", "communication.email",
    "communication.notification", "customer.auth0account", "order.communicationevent",
    "partner.stockalert",
}
# Part of a change that has a row of its own.
DETAIL_MODELS = {"event.followupemailrecipient", "order.orderstatuschange"}
# Move by themselves when something else is done.
IGNORED_FIELDS = {
    "last_login", "created_by", "last_edited_by", "last_edited_at",
    "path", "depth", "numchild", "ancestors_are_public",
    "num_allocated", "num_basket_additions", "num_orders", "num_applications", "total_discount",
}
# The field that names a thing. Anything else is logged by its id alone: add a
# model here only if the field can't hold a customer's name or a code.
LABELS = {
    EVENT: "title", "event.eventgroup": "name", "event.eventallocation": "name",
    "catalogue.product": "title", "catalogue.category": "name", "catalogue.productclass": "name",
    "catalogue.attributeoptiongroup": "name", "catalogue.option": "name",
    "partner.partner": "name", "form.form": "name", "form.formfield": "label",
    "faq.faqitem": "question", "flatpages.flatpage": "title", "auth.group": "name",
    "offer.conditionaloffer": "name", "offer.range": "name", "order.salesperiod": "name",
    "shipping.dynamicshippingmethod": "name", "shipping.weightbased": "name",
    "communication.communicationeventtype": "name", "partner.stockrecord": "product",
}
# Public fields whose old and new values are kept.
VALUES = {
    EVENT: {
        "title", "start_date", "end_date", "registration_start", "registration_end",
        "price_incl_tax", "max_participants", "max_qty", "is_active", "is_listed",
        "registration_open", "registration_required", "waitlist_enabled", "signup_mode",
        "collect_prior_attendance", "collect_driving",
    },
    "catalogue.product": {"title", "is_public"},
    "partner.stockrecord": {"price", "crossed_out_price", "num_in_stock"},
}

# --- Who did it ---------------------------------------------------------------

GUIDE_PATHS = re.compile(r"/api/v1/guide/")
# Webhooks, server-to-server calls, and payments matched from the bank's email.
SYSTEM_PATHS = re.compile(
    r"/api/verify-|/api/v1/prizes/|/api/v1/events/[^/]+/blog-link|.*/paynow-email-check$"
)
# Customers' own pages, for staff too when they use them.
PUBLIC_PATHS = re.compile(
    r"/$|/(?:i18n|catalogue|basket|checkout|accounts|search|password-reset|contact|refund|media"
    r"|static)/|/(?:dashboard|admin)/(?:login|logout|callback)/"
    r"|/api/v1/(?:auth|users/me|contact|donations|checkout|forms|baskets|refunds|events"
    r"|event-registrations|event-registration-groups)(?:/|$)"
)
# Staff requests that say nothing by going through: some change nothing, and others
# may turn out to have had nothing to do, and are logged when they did.
SILENT = {
    "onsite-calculate", "console-events-preview-lottery-draw", "dashboard:order-bulk-email-count",
    "dashboard:order-summary",
    "dashboard-event:event-batch-email-preview", "dashboard-event:event-batch-email-count",
    "event-dashboard:event-batch-email-preview", "event-dashboard:event-batch-email-count",
    "console-events-send-followup-email", "console-event-group-followup-email",
    "console-form-invites", "console-registration-toggle", "console-orders-email",
    "console-user-bot-link", "bot-lookup", "bot-preview", "bot-run", "bot-undo",
}
# What a request did, in words, where its changes alone don't say it.
ACTIONS = {
    "console-events-run-lottery-draw": "ran the lottery draw",
    "console-events-promote-from-waitlist": "gave someone on the waitlist a place",
    "console-events-promote-from-lottery": "gave someone not drawn in the lottery a place",
    "console-events-remove-participant": "removed a sign-up",
    "console-events-toggle-attendance": "marked attendance",
    "console-events-regenerate-guide-token": "made a new guide link",
    "console-events-send-test-lottery-emails": "sent test lottery emails",
    "console-event-group-guide-token": "made a new guide link",
    "console-event-group-participants": "added a sign-up",
    "console-event-group-checkpoint": "marked attendance",
    "bot-undo": "undid a change made through the bot",
    "console-verify-registration": "verified a payment",
    "console-verify-group": "verified a payment",
    "console-form-invites": "sent form invites",
    "orders-collect": "marked an order as collected",
    "onsite-pending": "started an onsite sale",
    "onsite-order": "made an onsite sale",
    "onsite-confirm-cash": "took cash for an onsite sale",
    "dashboard:order-bulk-email": "emailed customers about their orders",
    "dashboard:order-bulk-email-test": "sent a test email",
    "dashboard:order-resend-confirmation": "sent an order's confirmation email again",
    "console-order-confirmation": "sent an order's confirmation email again",
    "dashboard:user-password-reset": "sent a password reset email",
    **{
        f"{space}:{name}": action
        for space in ("dashboard-event", "event-dashboard")
        for name, action in {
            "event-batch-email": "emailed an event's participants",
            "event-registration-verify": "verified a payment",
            "event-registration-group-verify": "verified a payment",
        }.items()
    },
}


class Context:
    """One request: who is behind it, and what it has done so far."""

    def __init__(self, request, through=""):
        self.request = request
        self.through = through
        # Where apps/bot wants to know what changes: (model, before, after), each
        # {id: {field: value}}.
        self.capture = None
        self.batch = uuid.uuid4()
        self.made = set()  # (object type, id) created in this request
        self.seen = False  # a logged model was written to, changed or not
        self._staff = {}

    @property
    def via(self):
        match = self.request.resolver_match
        return (match.view_name or "") if match else ""

    def is_staff(self, user):
        if user.pk not in self._staff:
            self._staff[user.pk] = bool(
                user.is_staff or user.is_superuser or _in_console_group(user)
            )
        return self._staff[user.pk]


@contextmanager
def acting(request, through):
    """A request made on behalf of someone from inside another one."""
    context = Context(request, through)
    context.capture = []
    token = current.set(context)
    try:
        yield context
    finally:
        current.reset(token)


def _quietly(f):
    """A fault in the log is reported, and never stops the work being logged.

    Inside a transaction it runs in a savepoint: after a failed query Postgres
    refuses the rest of a transaction, and would undo the work at the end of it."""

    @functools.wraps(f)
    def wrapped(*args, **kwargs):
        try:
            if transaction.get_connection().in_atomic_block:
                with transaction.atomic():
                    return f(*args, **kwargs)
            return f(*args, **kwargs)
        except Exception:
            logger.exception("Staff activity was not logged")
            return None

    return wrapped


current = ContextVar("staff_activity", default=None)
_command = os.path.basename(sys.argv[0]) in ("manage.py", "django-admin") and " ".join(sys.argv[1:2])
_command_batch = uuid.uuid4()
_logged = {}  # model class: its label


@_quietly
def _in_console_group(user):
    return user.groups.filter(name__in=CONSOLE_GROUPS).exists()


def _who():
    """("staff", user), ("guide", None), ("system", None), or None: not logged."""
    context = current.get()
    if context is None:
        return "system", None
    path = context.request.path_info
    if GUIDE_PATHS.match(path):
        return "guide", None
    if SYSTEM_PATHS.match(path):
        return "system", None
    if PUBLIC_PATHS.match(path):
        return None
    user = getattr(context.request, "user", None)
    if user is not None and user.is_authenticated and context.is_staff(user):
        return "staff", user
    return None


# --- Writing it ---------------------------------------------------------------


def _write(who, rows, using=None):
    from .models import StaffActivity

    by, user = who
    context = current.get()
    shared = {
        "by": by,
        "user": user,
        "via": (context.via if context else _command or "")[:150],
        "through": context.through if context else "",
        "batch": context.batch if context else _command_batch if _command else uuid.uuid4(),
    }
    # A savepoint, so that a failure here leaves the change itself standing.
    with transaction.atomic(using=using):
        StaffActivity.objects.using(using).bulk_create(
            [StaffActivity(**shared, **row) for row in rows], batch_size=500
        )


@_quietly
def record(action, obj=None, changes=None):
    """Log something the database doesn't show, such as an email or a switch
    kept in a file."""
    context = current.get()
    if context:
        context.seen = True
    who = _who()
    if who is None:
        return
    if context and context.capture is not None and changes:
        context.capture.append((None, {action: {k: v[0] for k, v in changes.items()}},
                                {action: {k: v[1] for k, v in changes.items()}}))
    row = {"action": action, "fields": list(changes or {}), "changes": changes or {}}
    if obj is not None:
        model = obj._meta.concrete_model
        before = _read(model, [obj.pk], obj._state.db)
        row = {**_object(model, obj.pk, before[obj.pk]), **row}
    _write(who, [row])


@_quietly
def _read(model, pks, using):
    """{pk: {field: value}} as the database has it."""
    names = [f.name for f in model._meta.concrete_fields]
    rows = model._base_manager.using(using).filter(pk__in=pks).values(*names)
    return {row[model._meta.pk.name]: row for row in rows}


def _label(label, row):
    field = LABELS.get(label)
    if field == "product":  # a stock record goes by its product
        product = apps.get_model("catalogue", "Product").objects.filter(pk=row["product"]).first()
        return scrub(product.get_title())[:255] if product else ""
    return scrub(str(row[field] or ""))[:255] if field else ""


def _object(model, pk, row):
    label = model._meta.label_lower
    return {
        "object_type": label,
        "object_id": str(pk),
        "label": _label(label, row),
        "event_id": pk if label == EVENT else row.get("event"),
    }


def _plain(value):
    if isinstance(value, datetime):
        return timezone.localtime(value).isoformat(timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return scrub(value) if isinstance(value, str) else value


def _differs(model, before, after):
    for f in model._meta.concrete_fields:
        if f.name in IGNORED_FIELDS or getattr(f, "auto_now", False):
            continue
        if before[f.name] != after[f.name]:
            yield f.name


@_quietly
def _log(who, model, before, after, using):
    """Rows for what is in only one of ``before`` and ``after``, or differs."""
    if before is None or after is None:
        return
    label = model._meta.label_lower
    context = current.get()
    made = context.made if context else set()
    if context:
        context.seen = True
        if context.capture is not None:
            context.capture.append((model, before, after))
    if label in DETAIL_MODELS:
        return
    rows = []
    for pk in {**before, **after}:
        old, new = before.get(pk), after.get(pk)
        row = new or old
        if old is None:
            part = any(
                f.is_relation and (f.related_model._meta.label_lower, row[f.name]) in made
                for f in model._meta.concrete_fields
            )
            # A sign-up is made together with its participant, and is no part of it.
            if label != "event.participant":
                made.add((label, pk))
            if part:
                continue
            rows.append({"action": "created", **_object(model, pk, row)})
        elif new is None:
            rows.append({"action": "deleted", **_object(model, pk, row)})
        elif (label, pk) not in made and (fields := list(_differs(model, old, new))):
            rows.append({
                "action": "changed",
                **_object(model, pk, row),
                "fields": fields,
                "changes": {
                    f: [_plain(old[f]), _plain(new[f])]
                    for f in fields if f in VALUES.get(label, ())
                },
            })
    if rows:
        _write(who, rows, using)


def _on_m2m(sender, instance, action, reverse, model, pk_set, using, **kwargs):
    # What is removed has to be looked up before it goes: pk_set is what was asked for.
    if action not in ("post_add", "pre_remove", "pre_clear") or (
        action != "pre_clear" and not pk_set
    ):
        return
    owner = type(instance)._meta.concrete_model
    who = _who() if owner in _logged else None
    if who is None:
        return
    leaving = {"pre_remove": {"pk__in": pk_set}, "pre_clear": {}}.get(action)
    _log_m2m(who, owner, instance, sender, reverse, model, leaving, using, added=pk_set or set())


@_quietly
def _log_m2m(who, owner, instance, through, reverse, other, leaving, using, added):
    context = current.get()
    side = other if reverse else owner
    field = next(f for f in side._meta.many_to_many if f.remote_field.through is through)
    name = field.remote_field.get_accessor_name() if reverse else field.name
    if context:
        context.seen = True
        if context.capture is not None and name:
            now = set(getattr(instance, name).values_list("pk", flat=True))
            # Called before anything is taken out, and after anything is put in.
            if leaving is None:
                before, after = now - added, now
            else:
                before, after = now, now - set(
                    getattr(instance, name).filter(**leaving).values_list("pk", flat=True))
            context.capture.append((owner, {instance.pk: {name: sorted(before)}},
                                    {instance.pk: {name: sorted(after)}}))
        if (owner._meta.label_lower, instance.pk) in context.made:
            return
    if leaving is not None and not (name and getattr(instance, name).filter(**leaving).exists()):
        return
    row = _read(owner, [instance.pk], using)[instance.pk]
    _write(who, [{
        "action": "changed", **_object(owner, instance.pk, row),
        "fields": [name or other._meta.model_name],
    }], using)


@_quietly
def note_request(context, response):
    """Log a staff request that went through and left no trace in the database."""
    request = context.request
    match = request.resolver_match
    if context.seen or match is None or request.method in ("GET", "HEAD", "OPTIONS", "TRACE"):
        return
    if context.via in SILENT or not _succeeded(request, response):
        return
    _note(context, match)


def _succeeded(request, response):
    """A page that took the form redirects; one that refused it shows it again."""
    if any(m.level >= WARNING for m in getattr(get_messages(request), "_queued_messages", ())):
        return False
    status = response.status_code
    if 200 <= status < 300:
        return status == 204 or (
            response.get("Content-Type", "").startswith("application/json")
            and not re.match(rb'\{"success": ?false', response.content)
        )
    return 300 <= status < 400


@_quietly
def _note(context, match):
    who = _who()
    if who is None:
        return
    row = {"action": ACTIONS.get(context.via, "submitted")}
    model, pk = _object_of(match)
    if pk and (found := _read(model, [pk], None)):
        row = {**_object(model, *next(iter(found.items()))), **row}
    _write(who, [row])


def _object_of(match):
    """The object a request was about, where its address says so."""
    view = getattr(match.func, "view_class", None) or getattr(match.func, "cls", None)
    kwargs = match.kwargs
    if match.view_name.startswith("console-events-"):
        return apps.get_model(EVENT), kwargs.get("pk")
    if "form_id" in kwargs:
        return apps.get_model("form.form"), kwargs["form_id"]
    if "number" in kwargs:
        order = apps.get_model("order.order")
        return order, order.objects.filter(number=kwargs["number"]).values_list("pk", flat=True).first()
    if match.view_name.startswith("console-event-group-"):
        return apps.get_model("event.eventgroup"), kwargs.get("group_id")
    model = getattr(view, "model", None)
    return (model, kwargs.get("pk")) if model in _logged else (None, None)


# --- Installing it ------------------------------------------------------------


def _save_base(original):
    @functools.wraps(original)
    def save_base(self, raw=False, force_insert=False, force_update=False, using=None,
                  update_fields=None):
        model = self._meta.concrete_model
        who = _who() if model in _logged and not raw else None
        if who is None:
            return original(self, raw, force_insert, force_update, using, update_fields)
        using = using or router.db_for_write(type(self), instance=self)
        with transaction.atomic(using=using, savepoint=False):
            before = _read(model, [self.pk], using) if self.pk is not None else {}
            original(self, raw, force_insert, force_update, using, update_fields)
            _log(who, model, before, _read(model, [self.pk], using), using)

    return save_base


def _delete(original):
    @functools.wraps(original)
    def delete(self, using=None, keep_parents=False):
        model = self._meta.concrete_model
        who = _who() if model in _logged and self.pk is not None else None
        if who is None:
            return original(self, using, keep_parents)
        using = using or router.db_for_write(type(self), instance=self)
        pk = self.pk
        with transaction.atomic(using=using, savepoint=False):
            before = _read(model, [pk], using)
            result = original(self, using, keep_parents)
            _log(who, model, before, {}, using)
        return result

    return delete


@_quietly
def _pks(queryset):
    return list(queryset.order_by().values_list("pk", flat=True))


def _queryset_write(original, leaves_rows):
    """For ``update`` and ``delete``: the same, on every row the queryset finds."""

    @functools.wraps(original)
    def write(self, *args, **kwargs):
        model = self.model._meta.concrete_model
        who = _who() if model in _logged else None
        if who is None or self.query.is_sliced or self.query.combinator:
            return original(self, *args, **kwargs)
        self._for_write = True
        using = self.db
        with transaction.atomic(using=using, savepoint=False):
            pks = _pks(self)
            before = _read(model, pks, using) if pks is not None else None
            result = original(self, *args, **kwargs)
            _log(who, model, before, _read(model, pks or [], using) if leaves_rows else {}, using)
        return result

    return write


def _bulk_create(original):
    @functools.wraps(original)
    def bulk_create(self, objs, *args, **kwargs):
        model = self.model._meta.concrete_model
        who = _who() if model in _logged else None
        if who is None:
            return original(self, objs, *args, **kwargs)
        self._for_write = True
        using = self.db
        with transaction.atomic(using=using, savepoint=False):
            made = original(self, objs, *args, **kwargs)
            pks = [o.pk for o in made if o.pk is not None]
            if pks:
                _log(who, model, {}, _read(model, pks, using), using)
        return made

    return bulk_create


def install():
    for model in apps.get_models():
        label = model._meta.label_lower
        if (
            model._meta.managed and not model._meta.proxy
            and model._meta.app_label not in IGNORED_APPS and label not in IGNORED_MODELS
        ):
            _logged[model] = label
    for model in _logged:
        for f in model._meta.many_to_many:
            if f.remote_field.through._meta.auto_created:
                m2m_changed.connect(_on_m2m, sender=f.remote_field.through)
    models.Model.save_base = _save_base(models.Model.save_base)
    models.Model.delete = _delete(models.Model.delete)
    models.QuerySet.update = _queryset_write(models.QuerySet.update, leaves_rows=True)
    models.QuerySet.delete = _queryset_write(models.QuerySet.delete, leaves_rows=False)
    models.QuerySet.bulk_create = _bulk_create(models.QuerySet.bulk_create)
