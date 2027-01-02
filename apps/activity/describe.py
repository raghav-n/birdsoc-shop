"""The activity log in plain words, for the console."""

from itertools import groupby

from django.apps import apps
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import StaffActivity
from .recorder import ACTIONS

KINDS = {
    "event.organizedevent": "event",
    "event.eventgroup": "event group",
    "event.eventallocation": "reserved places",
    "event.eventparticipant": "sign-up",
    "event.eventregistration": "sign-up payment",
    "event.eventregistrationgroup": "group payment",
    "event.followupemail": "follow-up email",
    "faq.faqitem": "FAQ item",
    "partner.stockrecord": "stock of",
    "payment.source": "order payment",
    "auth.user": "account",
    "auth.group": "permission group",
    "voucher.voucher": "voucher",
    "voucher.voucherset": "voucher set",
}


def kind_of(object_type):
    if not object_type or object_type in KINDS:
        return KINDS.get(object_type, "")
    try:
        return str(apps.get_model(object_type)._meta.verbose_name).lower()
    except LookupError:  # the model has since been removed
        return object_type


def _value(value):
    if value is None or value == "":
        return "none"
    if isinstance(value, bool):
        return "on" if value else "off"
    when = parse_datetime(value) if isinstance(value, str) and "T" in value else None
    if when:
        return timezone.localtime(when).strftime("%-d %b %Y, %-I:%M%p").replace("AM", "am").replace("PM", "pm")
    return str(value)


def _line(rows, summary):
    """One line for a row, or for several that say the same of unnamed things."""
    row = rows[0]
    kind = kind_of(row.object_type)
    if row.action == "submitted":  # a page with no words of its own in ACTIONS
        text = f"submitted {row.via}"
    elif not row.object_type:
        text = row.action
    elif (row.action, row.object_type) == ("created", "event.followupemail"):
        text = "sent a follow-up email"
    elif len(rows) > 1:
        text = f"{row.action} {len(rows)} {kind}{'es' if kind.endswith('s') else 's'}"
    elif row.action == summary:
        text = f"{kind} {row.label or row.object_id}"
    else:
        join = " " if row.action in ("created", "changed", "deleted") else ": "
        text = f"{row.action}{join}{kind} {row.label or row.object_id}"
    parts = []
    for field in row.fields:
        name = field.replace("_", " ").removeprefix("is ").removesuffix(" incl tax")
        change = row.changes.get(field)
        parts.append(f"{name} from {_value(change[0])} to {_value(change[1])}" if change else name)
    return text + (f": {', '.join(parts)}" if parts else "")


def _who(row):
    if row.by == StaffActivity.GUIDE:
        return "Someone with the guide link"
    if row.by == StaffActivity.SYSTEM:
        return "The system"
    if row.user is None:
        return "Someone no longer on the shop"
    name = row.user.get_full_name() or row.user.email
    return f"{name}, through the bot," if row.through == "bot" else name


def entries(rows):
    """``rows``, newest first, as one entry for each request or command."""
    out = []
    for _, batch in groupby(rows, key=lambda r: r.batch):
        batch = list(batch)[::-1]
        alike = {}
        for row in batch:
            key = (row.action, row.object_type, tuple(row.fields), row.label and row.object_id)
            alike.setdefault(key, []).append(row)
        last = batch[-1]
        summary = ACTIONS.get(last.via, "")
        out.append({
            "id": last.id,
            "at": last.at,
            "who": _who(last),
            "summary": summary,
            "lines": [line for a in alike.values() if (line := _line(a, summary)) != summary],
        })
    return out
