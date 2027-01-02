"""What a request changed: gathered from the activity recorder, shown to the person,
and put back if they change their mind."""

from datetime import datetime, timedelta

from django.apps import apps
from django.db import IntegrityError, models, transaction
from django.db.models.deletion import Collector, ProtectedError, RestrictedError
from django.utils import timezone

from apps.activity.describe import kind_of
from apps.activity.recorder import DETAIL_MODELS, IGNORED_FIELDS, LABELS

EVENT = "event.organizedevent"
# Rows that only say what happened. They stay when a change is undone.
HISTORY = {"order.orderstatuschange", "order.ordernote"}
# Who and when, and what follows from something else: no news to the person.
UNSAID = {
    "slug", "password", "payment_verified_by", "payment_verified_on", "processed_by",
    "disbursed_by", "disbursed_at", "lottery_drawn_at",
}


def plain(value):
    """A database value as JSON can hold it, without losing anything."""
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if value is None or isinstance(value, (bool, int, float, str, list, dict)):
        return value
    return str(value)


class Change:
    """One thing before and after. ``before`` is None if it was made, ``after`` if
    it was deleted. Many-to-many fields are lists of ids."""

    def __init__(self, label, pk, before, after):
        self.label, self.pk, self.before, self.after = label, pk, before, after

    @property
    def model(self):
        return apps.get_model(self.label) if "." in self.label else None

    @property
    def action(self):
        return "created" if self.before is None else "deleted" if self.after is None else "changed"

    @property
    def row(self):
        return self.after if self.after is not None else self.before

    def fields(self):
        """The fields that differ, leaving out those that move by themselves."""
        if self.action != "changed":
            return []
        return [f for f in self.after if f in self.before and self.before[f] != self.after[f]
                and not _moves_by_itself(self.model, f)]

    def kept(self):
        """What undoing it will need, as JSON."""
        names = self.fields() if self.action == "changed" else list(self.row)
        side = {"before": self.before, "after": self.after}
        return {"label": self.label, "pk": plain(self.pk), **{
            k: None if row is None else {f: plain(row[f]) for f in names} for k, row in side.items()}}


def _moves_by_itself(model, name):
    if name in IGNORED_FIELDS:
        return True
    return model is not None and getattr(model._meta.get_field(name), "auto_now", False)


def collect(capture):
    """The changes a request made, one for each thing it touched."""
    found = {}
    for model, before, after in capture:
        label = model._meta.label_lower if model else ""
        for pk in {**before, **after}:
            old, new = before.get(pk), after.get(pk)
            key = (label or pk, pk)
            change = found.get(key)
            if change is None:
                found[key] = Change(*key, old, new)
                continue
            if change.before is not None and old is not None:
                change.before = {**old, **change.before}
            change.after = None if new is None else {**(change.after or {}), **new}
    return [
        c for c in found.values()
        if c.fields() or (c.action != "changed" and (c.before, c.after) != (None, None))
    ]


def state(changes):
    """What the person agreed to, for the stamp: everything there was to see of the
    things changed, and what they become. Left out is what differs on every run: the
    ids of new things, and "now"."""
    now = timezone.now()

    def settled(c, f):
        value = c.after[f]
        if f == "checkpoints" or c.model and isinstance(c.model._meta.get_field(f), models.UUIDField):
            return False
        return not (isinstance(value, datetime) and abs(value - now) < timedelta(minutes=10))

    out = []
    for c in changes:
        if c.action == "created":
            out.append([c.label, "created"])
            continue
        before = {f: plain(v) for f, v in c.before.items() if not _moves_by_itself(c.model, f)}
        after = {f: plain(c.after[f]) for f in c.fields() if settled(c, f)}
        out.append([c.label, str(c.pk), c.action, before, after])
    return sorted(out, key=str)


# --- Showing it ----------------------------------------------------------------------


def _name(c):
    row = c.row
    if c.label in ("event.eventparticipant", "event.eventregistration"):
        person = apps.get_model("event.participant").objects.filter(pk=row["participant"]).first()
        return person.full_name if person else ""
    if c.label == "event.participant":
        return f"{row['first_name']} {row['last_name']}".strip()
    if c.label == "event.eventregistrationgroup":
        return row["payer_name"]
    if c.label == "auth.user":
        user = c.model.objects.get(pk=c.pk)
        return user.get_full_name() or user.email
    if c.label == "order.order":  # a new one gets its number when it is placed
        return "" if c.before is None else row["number"]
    if c.label == "refund.refundrequest":
        return f"{row['name']}, {row['amount']} for order {row['order_number']}"
    name = LABELS.get(c.label)
    if name == "product":
        product = apps.get_model("catalogue.product").objects.filter(pk=row["product"]).first()
        return product.get_title() if product else ""
    if c.label == "catalogue.product" and not row["title"] and row["parent"]:
        return c.model.objects.get(pk=row["parent"]).title
    return str(row[name] or "") if name else ""


def _shown(c, field, value):
    """A value as the person can read it; None for a secret."""
    f = c.model._meta.get_field(field) if c.model else None
    if isinstance(f, models.UUIDField):
        return None
    if field == "checkpoints":  # for each person, the ones they have been marked at
        return [sorted(k for k, at in marks.items() if at) for marks in value or []]
    if isinstance(f, models.ManyToManyField):
        return [str(o) for o in f.related_model.objects.filter(pk__in=value).order_by("pk")]
    if isinstance(f, models.DateTimeField) and value:
        return timezone.localtime(value).isoformat(timespec="seconds")
    return plain(value)


def present(changes, asked=()):
    """The changes in words and values. Of something new, only what was ``asked`` for."""
    made = {(c.label, c.pk) for c in changes if c.action == "created"}
    out = []
    for c in changes:
        if c.label in DETAIL_MODELS or c.label in HISTORY and len(changes) > 1:
            continue
        if c.action == "created" and any(
            f.is_relation and (f.related_model._meta.label_lower, c.row.get(f.name)) in made
            for f in c.model._meta.concrete_fields
        ) and c.label != "event.eventparticipant":
            continue
        names = c.fields() if c.action == "changed" else [
            f for f in c.row if c.action == "created" and f in asked]
        out.append({
            "action": c.action,
            "kind": kind_of(c.label) if c.model else c.label,
            "type": c.label if c.model else None,
            "id": c.pk if c.model and c.action != "created" else None,
            "name": _name(c) if c.model else "",
            "fields": [
                {
                    "field": f,
                    "before": None if c.before is None else _shown(c, f, c.before[f]),
                    "after": None if c.after is None else _shown(c, f, c.after[f]),
                }
                for f in names if f not in UNSAID
            ],
        })
    return out


def outside_can_see(changes):
    """Whether people who aren't staff see any of it, before or after."""
    return any(_visible(c, row) for c in changes for row in (c.before, c.after) if row)


def _visible(c, row):
    if c.model is None or c.label == "home.shopconfig":
        return True
    if c.label in (EVENT, "form.form", "faq.faqitem", "banner.textbanner"):
        return row.get("is_active", False)
    if c.label == "form.formfield":
        return apps.get_model("form.form").objects.filter(pk=row["form"], is_active=True).exists()
    if c.label.startswith(("catalogue.product", "partner.stockrecord")):
        product = row if c.label == "catalogue.product" else None
        if product is None:
            product = apps.get_model("catalogue.product").objects.filter(
                pk=row["product"]).values("parent", "is_public").first()
        if product and product.get("parent"):
            product = apps.get_model("catalogue.product").objects.filter(
                pk=product["parent"]).values("is_public").first()
        return bool(product and product.get("is_public"))
    return False


# --- Putting it back -------------------------------------------------------------------


class CannotUndo(Exception):
    def __init__(self, fields):
        self.fields = fields


def _now(model, pk, names):
    """``names`` of one thing as they are now, as ``kept`` has them; None if it's gone."""
    instance = model._base_manager.select_for_update(of=("self",)).filter(pk=pk).first()
    if instance is None:
        return None
    out = {}
    for name in names:
        f = model._meta.get_field(name)
        if isinstance(f, models.ManyToManyField):
            out[name] = sorted(getattr(instance, name).values_list("pk", flat=True))
        else:
            out[name] = model._base_manager.filter(pk=pk).values_list(name, flat=True).get()
            out[name] = plain(out[name])
    return out


def _as_column(model, name, value):
    f = model._meta.get_field(name)
    target = f.target_field if f.is_relation else f
    return f.attname, target.to_python(value)


def undo(kept, user):
    """Put things back as they were, all of them or none: CannotUndo if any of it has
    been changed by somebody since."""
    changes = [Change(k["label"], k["pk"], k["before"], k["after"]) for k in kept
               if k["label"] not in HISTORY or len(kept) == 1]
    made = {(c.label, str(c.pk)) for c in changes if c.action == "created"}
    clashes = []
    for c in changes:
        c.names = [f for f in c.row if not _moves_by_itself(c.model, f)]
        now = _now(c.model, c.pk, c.names)
        what = {"kind": kind_of(c.label), "id": c.pk}
        if c.action == "deleted":
            if now is not None:
                clashes.append({**what, "field": None})
        elif now is None:
            clashes.append({**what, "field": None})
        else:
            clashes += [{**what, "field": f} for f in c.names if now[f] != c.after[f]]
            if c.action == "created" and _others_need(c, made):
                clashes.append({**what, "field": None})
    if clashes:
        raise CannotUndo(clashes)
    try:
        with transaction.atomic():
            for c in reversed(changes):
                if c.action == "created":
                    # It may have gone with something it was part of.
                    for thing in c.model._base_manager.filter(pk=c.pk):
                        thing.delete()
            changed = [c for c in changes if c.action == "changed"]
            for c in changed:
                if c.label == "form.formfield" and "key" in c.names:
                    # Keys are unique in a form: out of the way first, as the builder does.
                    c.model.objects.filter(pk=c.pk).update(key=f"__tmp_{c.pk}")
            for c in changed:
                _restore(c, user)
            for c in changes:
                if c.action == "deleted":
                    values = dict(_as_column(c.model, f, v) for f, v in c.before.items())
                    c.model(**values).save(force_insert=True)
                    c.model._base_manager.filter(pk=c.pk).update(
                        **{k: v for k, v in values.items() if k != c.model._meta.pk.attname})
    except (IntegrityError, ProtectedError, RestrictedError):
        raise CannotUndo([])


def _restore(c, user):
    columns = {}
    for name in c.names:
        if isinstance(c.model._meta.get_field(name), models.ManyToManyField):
            getattr(c.model._base_manager.get(pk=c.pk), name).set(c.before[name])
        else:
            attname, value = _as_column(c.model, name, c.before[name])
            columns[attname] = value
    if not columns:
        return
    now = timezone.now()
    columns |= {f.name: now for f in c.model._meta.concrete_fields if getattr(f, "auto_now", False)}
    if c.label == EVENT:
        columns |= {"last_edited_by": user, "last_edited_at": now}
    c.model._base_manager.filter(pk=c.pk).update(**columns)


def _others_need(c, made):
    """Whether deleting something new would take along what has come to hang on it."""
    collector = Collector(using="default", origin=c.model)
    collector.collect(c.model._base_manager.filter(pk=c.pk))
    along = [o for objects in collector.data.values() for o in objects]
    along += [o for found in collector.fast_deletes for o in found]
    return any(
        (o._meta.label_lower, str(o.pk)) not in made
        for o in along if not o._meta.auto_created
    )
