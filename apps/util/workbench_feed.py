"""What the Council workbench may know about the shop, as one plain dict.

Events with their sign-up counts, products with their stock, and totals for
orders, donations and refunds. The ``export_workbench_feed`` command writes it
to a file that singaporebirds.com's workbench job reads.

Never anything about a person: no names, contact details, notes, answers,
references, tokens or access codes, and no row for a single order or sign-up.
Staff appear only as a number, with the Auth0 ``sub`` singaporebirds.com knows
them by, so that it can tell whose event is whose and who did what.
apps/api/tests/test_workbench_feed.py lists every key that may appear.
"""

import re
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal
from html import unescape

from django.conf import settings
from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone
from django.utils.html import strip_tags
from oscar.core.loading import get_model

from apps.activity.models import StaffActivity
from apps.activity.recorder import LABELS
from apps.api.serializers import ProductChildSerializer
from apps.customer.models import Auth0Account
from apps.event.utils import get_global_registration_closed
from apps.home.models import ShopConfig
from apps.order.prizes import exclude_prize_orders
from apps.payment.models import Donation
from apps.refund.models import RefundRequest
from apps.util.scrub import scrub as _scrub

OrganizedEvent = get_model("event", "OrganizedEvent")
EventGroup = get_model("event", "EventGroup")
EventRegistration = get_model("event", "EventRegistration")
EventRegistrationGroup = get_model("event", "EventRegistrationGroup")
Product = get_model("catalogue", "Product")
Order = get_model("order", "Order")
OrderLine = get_model("order", "Line")

VERSION = 1
SITE = settings.OSCAR_STATIC_BASE_URL.rstrip("/")
# How far back the events page goes (EventsViewSet.list).
PAST_EVENTS = timedelta(days=183)
RECENT_ACTIVITY = timedelta(days=90)


# --- Text --------------------------------------------------------------------

_LINK = re.compile(r'<a\b[^>]*\bhref="([^"]*)"[^>]*>(.*?)</a>', re.I | re.S)
_BREAK = re.compile(r"<(?:br|hr)\b[^>]*>|</(?:p|div|h[1-6]|ul|ol|tr)>", re.I)


def _plain(html):
    def link(m):
        words = strip_tags(m.group(2)).strip()
        href = m.group(1).strip()
        if href.startswith("mailto:") or words in href:
            return words if href.startswith("mailto:") else href
        return f"{words} ({href})"

    text = re.sub(r"(?=<h[1-6]\b)", "\n", _LINK.sub(link, html or ""), flags=re.I)
    text = re.sub(r"<li\b[^>]*>", "\n- ", text, flags=re.I)
    text = unescape(strip_tags(_BREAK.sub("\n", text))).replace("\xa0", " ")
    text = re.sub(r"[ \t]+\n", "\n", text)
    return _scrub(re.sub(r"\n{3,}", "\n\n", text))


def _when(value):
    return timezone.localtime(value).isoformat(timespec="seconds") if value else None


def _money(value):
    return str(Decimal(value or 0).quantize(Decimal("0.01")))


# --- Events ------------------------------------------------------------------


def _visibility(event):
    """Who can see the event, as the public API decides it (apps/api/views/events.py):
    an inactive event's page is a 404 for anyone but staff; an active one opens for
    anyone with the link, and is on the events page only if it is also listed."""
    if not event.is_active:
        return "draft"
    return "public" if event.is_listed else "link_only"


def _is_over(event, now):
    end = event.end_date
    if end is None:  # no end given: the end of the day it starts
        day = timezone.localtime(event.start_date).date() + timedelta(days=1)
        end = timezone.make_aware(datetime.combine(day, time.min))
    return end < now


def _signup_state(event, now, all_closed):
    """What someone opening the page would find, in the order the register
    endpoint turns people away."""
    if not event.registration_required:
        return "not_needed"
    if _is_over(event, now):
        return "over"
    if not event.is_active:
        return "hidden"
    if all_closed:
        return "all_closed"
    if not event.is_registration_open:
        start = event.registration_start
        return "opens_later" if event.registration_open and start and start > now else "closed"
    if event.is_lottery:
        return "drawn" if event.lottery_drawn else "open"
    if event.public_is_full:
        return "full_waitlist" if event.waitlist_enabled and not event.price_incl_tax else "full"
    return "open"


def _signup_counts(event):
    """Entries and people (a sign-up can be for several) by where they stand."""
    counts = {
        key: {"signups": 0, "people": 0}
        for key in ("confirmed", "awaiting_payment", "waitlist",
                    "lottery_entered", "lottery_not_selected", "cancelled")
    }
    rows = event.eventparticipant_set.values(
        "is_confirmed", "is_cancelled", "is_waitlisted", "is_lottery_pending", "is_lottery_lost"
    ).annotate(n=Count("id"), people=Sum("participant__quantity")).order_by()
    for r in rows:
        if r["is_cancelled"]:
            key = "cancelled"
        elif r["is_confirmed"]:
            key = "confirmed"
        elif r["is_waitlisted"]:
            key = "waitlist"
        elif r["is_lottery_pending"]:
            key = "lottery_entered"
        elif r["is_lottery_lost"]:
            key = "lottery_not_selected"
        else:
            key = "awaiting_payment"
        counts[key]["signups"] += r["n"]
        counts[key]["people"] += r["people"] or 0
    return counts


def _tiers(event):
    tiers = event.price_tiers or []
    if isinstance(tiers, dict):
        tiers = [{"code": c, **cfg} for c, cfg in tiers.items() if isinstance(cfg, dict)]
    return [
        {
            "name": _scrub(str(t.get("name") or t.get("code") or "")),
            "rule": str(t.get("rule") or "*"),
            "price": _money(event._coerce_decimal(t.get("price_incl_tax"), event.price_incl_tax)),
        }
        for t in tiers
    ]


def _event(event, now, all_closed):
    visibility = _visibility(event)
    paid = EventRegistration.objects.filter(event=event, status="paid")
    paid_groups = EventRegistrationGroup.objects.filter(event=event, status="paid")
    donated = (paid.aggregate(n=Sum("donation_amount"))["n"] or 0) + (
        paid_groups.aggregate(n=Sum("donation_amount"))["n"] or 0
    )
    metadata = event.metadata if isinstance(event.metadata, dict) else {}
    return {
        "id": event.id,
        "slug": event.slug,
        "title": _scrub(event.title),
        "link": f"{SITE}/events/{event.slug}",
        "console_link": f"{SITE}/console/events/{event.id}",
        "visibility": visibility,
        "on_events_page": visibility == "public" and event.start_date >= now - PAST_EVENTS,
        # A draft's name and place are public all the same if it has a card on an
        # event's own site (EventsViewSet.site_cards, e.g. obd26.birdsociety.sg).
        "has_site_card": bool(metadata.get("site_card") and event.tags),
        "starts": _when(event.start_date),
        "ends": _when(event.end_date),
        "location": _scrub(event.location),
        "price": _money(event.price_incl_tax),
        "currency": event.currency,
        "price_tiers": _tiers(event),
        "capacity": event.max_participants,
        "places_left": event.public_slots_left,
        "signup": {
            "state": _signup_state(event, now, all_closed),
            "mode": event.signup_mode,
            "switched_on": event.registration_open,
            "opens": _when(event.registration_start),
            "closes": _when(event.registration_end),
            "max_per_signup": event.max_qty,
            "waitlist": event.waitlist_enabled,
            "lottery_drawn": _when(event.lottery_drawn_at),
        },
        "counts": _signup_counts(event),
        "attended": event.eventparticipant_set.filter(attended=True, is_cancelled=False).aggregate(
            n=Sum("participant__quantity"))["n"] or 0,
        "fees_paid": _money(paid.aggregate(n=Sum("amount"))["n"]),
        "donations_paid": _money(donated),
        "group": _scrub(event.group.name) if event.group_id else None,
        "tags": [_scrub(str(t)) for t in event.tags or []],
        "blog_link": event.blog_url or None,
        "updated": _when(event.updated_at),
        "created": _when(event.created_at),
        "created_by": event.created_by_id,
        "last_edited": _when(event.last_edited_at),
        "last_edited_by": event.last_edited_by_id,
        "description": _plain(event.description),
    }


def _people(ids):
    """The staff a number in the file stands for. ``auth0_sub`` is null for
    someone who has not signed in through Auth0 since the shop began keeping it."""
    subs = dict(Auth0Account.objects.filter(user__in=ids).values_list("user_id", "sub"))
    return [{"id": i, "auth0_sub": subs.get(i)} for i in sorted(ids)]


def _event_group(group):
    return {
        "name": _scrub(group.name),
        "reserved": [
            {
                "name": _scrub(a.name),
                "price": _money(a.price_incl_tax),
                "places": a.total_slots,
                "taken": a.claimed,
                "active": a.is_active,
            }
            for a in group.allocations.all()
        ],
    }


# --- Products ----------------------------------------------------------------


def _item(product):
    """Price and stock as the storefront shows them."""
    shown = ProductChildSerializer(product, context={}).data
    price = shown["price"] or {}
    stock = product.stockrecords.first()
    was = price.get("crossed_out_price")
    return {
        "price": _money(price["incl_tax"]) if price else None,
        "was_price": _money(was) if was else None,
        "currency": price.get("currency"),
        "in_hand": stock.num_in_stock if stock else None,
        "set_aside": (stock.num_allocated or 0) if stock else None,
        "left_to_sell": shown["stock"]["num_in_stock"],
        "in_stock": shown["stock"]["is_available"],
        # When the price or the stock was last set by hand: a sale does not move it.
        "updated": _when(stock.date_updated) if stock else None,
    }


def _option_name(child, parent):
    title = child.title or ""
    return title.removeprefix(f"{parent.title} - ") or ", ".join(
        v.value_as_text for v in child.attribute_values.all()
    )


def _product(product, store_open):
    options = [
        {"name": _option_name(c, product), **_item(c)}
        for c in product.children.order_by("id")
    ] if product.is_parent else []
    item = _item(product) if not options else None
    in_stock = any(o["in_stock"] for o in options) if options else item["in_stock"]
    return {
        "id": product.id,
        "title": _scrub(product.title),
        "link": f"{SITE}/products/{product.id}",
        "visible": product.is_public,
        "on_sale": bool(product.is_public and store_open and in_stock),
        "categories": [c.name for c in product.categories.all()],
        "updated": _when(product.date_updated),
        "item": item,
        "options": options,
    }


# --- Totals ------------------------------------------------------------------


def _months(queryset, field, **sums):
    """Rows by calendar month, Singapore time."""
    return [
        {"month": timezone.localtime(r.pop("m")).strftime("%Y-%m"), **r}
        for r in queryset.annotate(m=TruncMonth(field)).values("m").annotate(**sums).order_by("m")
    ]


def _with_money(rows, *keys):
    return [{**r, **{k: _money(r[k]) for k in keys}} for r in rows]


def _orders():
    """Sales leave out cancelled orders and the $0 eBird challenge prizes."""
    sold = exclude_prize_orders(Order.objects.exclude(status=settings.CANCELLED_STATUS))
    lines = exclude_prize_orders(
        OrderLine.objects.exclude(order__status=settings.CANCELLED_STATUS), "order"
    )
    units = {r["month"]: r["n"] for r in _months(lines, "order__date_placed", n=Sum("quantity"))}
    by_month = _with_money(
        _months(sold, "date_placed", orders=Count("id"), sales=Sum("total_incl_tax")), "sales"
    )
    for row in by_month:
        row["units"] = units.get(row["month"], 0)

    products = {p.id: p for p in Product.objects.select_related("parent")}
    totals = defaultdict(lambda: {"units": 0, "sales": Decimal(0), "options": defaultdict(int)})
    for r in lines.values("product_id", "title").annotate(
        units=Sum("quantity"), sales=Sum("line_price_incl_tax")
    ).order_by("product_id"):
        product = products.get(r["product_id"])
        root = (product.parent or product) if product else None
        row = totals[root.title if root else r["title"]]
        row["units"] += r["units"]
        row["sales"] += r["sales"] or 0
        if root is not product:
            row["options"][_option_name(product, root)] += r["units"]
    return {
        "total": {
            "orders": sold.count(),
            "units": sum(units.values()),
            "sales": _money(sold.aggregate(n=Sum("total_incl_tax"))["n"]),
        },
        "by_status": list(
            Order.objects.values("status").annotate(orders=Count("id")).order_by("status")
        ),
        "prize_orders": Order.objects.filter(prize_claim__isnull=False).count(),
        "by_month": by_month,
        "by_product": [
            {
                "title": _scrub(title),
                "units": t["units"],
                "sales": _money(t["sales"]),
                "options": [{"name": n, "units": u} for n, u in t["options"].items()],
            }
            for title, t in sorted(totals.items(), key=lambda kv: -kv[1]["units"])
        ],
    }


def _donations():
    """The three places a donation can be made. They don't overlap."""
    sold = Order.objects.exclude(status=settings.CANCELLED_STATUS)
    sources = {
        "donate_page": [(Donation.objects.all(), "amount")],
        "with_orders": [(sold.filter(donation_amount__gt=0), "donation_amount")],
        "with_event_signups": [
            (model.objects.filter(status="paid", donation_amount__gt=0), "donation_amount")
            for model in (EventRegistration, EventRegistrationGroup)
        ],
    }
    out = {}
    for name, parts in sources.items():
        months = defaultdict(lambda: {"donations": 0, "amount": Decimal(0)})
        for queryset, field in parts:
            placed = "date_placed" if queryset.model is Order else "created_at"
            for r in _months(queryset, placed, donations=Count("id"), total=Sum(field)):
                months[r["month"]]["donations"] += r["donations"]
                months[r["month"]]["amount"] += Decimal(r["total"])
        out[name] = {
            "donations": sum(m["donations"] for m in months.values()),
            "amount": _money(sum(m["amount"] for m in months.values())),
            "by_month": [
                {"month": k, "donations": m["donations"], "amount": _money(m["amount"])}
                for k, m in sorted(months.items())
            ],
        }
    return out


def _refunds():
    requests = RefundRequest.objects.order_by()
    return {
        "by_status": _with_money(
            requests.values("status").annotate(requests=Count("id"), total=Sum("amount"))
            .order_by("status"), "total"
        ),
        "by_month": _with_money(
            _months(requests, "created_at", requests=Count("id"), total=Sum("amount")), "total"
        ),
    }


# --- Activity ----------------------------------------------------------------


def _activity(now):
    """What was changed in the shop lately, oldest first. Things that go by a name
    of their own are listed one by one. Orders, sign-ups, accounts and the like
    are only counted, for each request: no id, as no row here is about one of them."""
    out = {}
    for r in StaffActivity.objects.filter(at__gte=now - RECENT_ACTIVITY).order_by("id"):
        named = r.object_type in LABELS
        thing = (r.object_id, r.label) if named else (None, None)
        key = (r.batch, r.action, r.object_type, r.event_id, tuple(r.fields), thing)
        if key in out:
            out[key]["count"] += 1
            continue
        out[key] = {
            "at": _when(r.at),
            "by": r.by,
            "person": r.user_id,
            "action": r.action,
            "type": r.object_type or None,
            "id": thing[0],
            "name": _scrub(thing[1]) if named else None,
            "count": 1,
            "event": r.event_id,
            "fields": r.fields,
            "via": r.via,
        }
    return list(out.values())


def build_feed():
    now = timezone.now()
    all_closed = get_global_registration_closed()
    # Not ShopConfig.get(), which makes the row when there is none.
    config = ShopConfig.objects.filter(pk=1).first() or ShopConfig()
    events = [
        _event(e, now, all_closed)
        for e in OrganizedEvent.objects.select_related("group").order_by("start_date", "id")
    ]
    activity = _activity(now)
    staff = {e[k] for e in events for k in ("created_by", "last_edited_by")}
    staff |= {a["person"] for a in activity}
    return {
        "version": VERSION,
        "exported_at": _when(now),
        "events_page": f"{SITE}/events",
        "all_signups_closed": all_closed,
        "people": _people(staff - {None}),
        "events": events,
        "event_groups": [
            _event_group(g) for g in EventGroup.objects.prefetch_related("allocations")
        ],
        # What the cart and checkout pages go by (frontend ShopConfigContext).
        "store": {"open": config.shop_open, "closing_time": _when(config.close_datetime)},
        "products": [
            _product(p, config.shop_open)
            for p in Product.objects.exclude(structure="child").order_by("title")
        ],
        "orders": _orders(),
        "donations": _donations(),
        "refunds": _refunds(),
        "activity": activity,
    }
