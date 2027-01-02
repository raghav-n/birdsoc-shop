"""Doing something in the shop for a member of staff: preview, do it once, undo.

Everything is a request to the console's own endpoint, made here in-process as that
person. A preview makes the real request, in a transaction that is then rolled back
with its emails held, so that what it shows is what will happen."""

import json
from datetime import timedelta
from io import BytesIO
from urllib.parse import urlencode

from django.apps import apps
from django.core.handlers.wsgi import WSGIRequest
from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.urls import resolve, reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.dateparse import parse_datetime

from apps.activity import recorder
from apps.util import outbox

from .actions import ACTIONS
from .changes import HISTORY, CannotUndo, collect, outside_can_see, present, state, undo
from .models import BotAction
from .sending import Refused
from .signing import BotError

KEEP = timedelta(days=7)  # how long something can be undone
CLAIM = timedelta(minutes=2)  # a batch of emails not finished by then was cut off


def _is_whole(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_money(v):
    try:
        return not isinstance(v, bool) and float(v) >= 0
    except (TypeError, ValueError):
        return False


TYPES = {
    "id": (lambda v: _is_whole(v) and v > 0, "an id"),
    "ids": (lambda v: isinstance(v, list) and all(_is_whole(i) for i in v), "a list of ids"),
    "number": (_is_whole, "a whole number"),
    "money": (_is_money, "an amount such as \"12.50\""),
    "text": (lambda v: isinstance(v, str), "text"),
    "long_text": (lambda v: isinstance(v, str), "text"),
    "yes_no": (lambda v: isinstance(v, bool), "true or false"),
    "when": (lambda v: isinstance(v, str) and _when(v), "a date and time, such as 2027-02-01T08:00:00+08:00"),
    "choice": (lambda v: isinstance(v, str), "one of the choices"),
    "list": (lambda v: isinstance(v, list), "a list"),
    "object": (lambda v: isinstance(v, dict), "an object"),
    "any": (lambda v: True, ""),
}
CAN_BE_EMPTY = {"text", "long_text", "number", "money", "when", "list", "object", "any", "id"}


def _when(text):
    try:
        return parse_datetime(text)
    except ValueError:
        return None


def check_input(call, given):
    """``given`` if it is what ``call`` needs. The endpoint does the rest."""
    if not isinstance(given, dict):
        raise BotError(400, "bad_input", fields={"input": "must be an object"})
    needs = {n.name: n for n in call.needs}
    wrong = {k: "is not something this needs" for k in given if k not in needs}
    for name, need in needs.items():
        if name not in given:
            if need.required:
                wrong[name] = "is needed"
            continue
        value = given[name]
        if value is None and not need.required and need.type in CAN_BE_EMPTY:
            continue
        fits, words = TYPES[need.type]
        if not fits(value):
            wrong[name] = f"must be {words}"
        elif need.choices and value not in need.choices:
            wrong[name] = f"must be one of {', '.join(need.choices)}"
    if wrong:
        raise BotError(400, "bad_input", fields=wrong)
    return given


class Shop:
    """The shop as one person, for one signed request."""

    def __init__(self, request, user):
        self.request = request
        self.user = user

    # --- The console, as them ---

    def call(self, method, route, values, data):
        """(status, answer, what the activity recorder saw) of a console endpoint."""
        path = reverse(route, kwargs=values)
        query = urlencode(data) if method == "GET" else ""
        body = b"" if method == "GET" else json.dumps(data).encode()
        private = ("HTTP_AUTHORIZATION", "HTTP_COOKIE", "HTTP_X_BOT_")
        inner = WSGIRequest({
            **{k: v for k, v in self.request.META.items() if not k.startswith(private)},
            "REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query,
            "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(body)),
            "wsgi.input": BytesIO(body), "wsgi.url_scheme": self.request.scheme,
        })
        inner.session = getattr(self.request, "session", None)
        inner.user = inner.acting_for = self.user
        inner.resolver_match = match = resolve(path)
        with recorder.acting(inner, through="bot") as context:
            response = match.func(inner, *match.args, **match.kwargs)
            response.render()
            recorder.note_request(context, response)
        return response.status_code, response.data, context.capture

    def allowed(self, call):
        return call.allows(self.request, self.user)

    def need_permission(self, call):
        if not self.allowed(call):
            raise BotError(403, "not_allowed", permission=call.permission)

    def look_up(self, lookup, given):
        self.need_permission(lookup)
        given = {k: v for k, v in check_input(lookup, given).items() if v is not None}
        values, data = lookup.request(given)
        status, answer, _ = self.call(lookup.method, lookup.route, values, data)
        if status >= 400:
            raise _refused(status, answer)
        return lookup.shape(answer, given)

    # --- Preview ---

    def preview(self, action, given):
        """What the action would do, the input to confirm it with, and its stamp."""
        self.need_permission(action)
        given = check_input(action, given)
        if action.settle:
            given = action.settle(given)
        if action.sending:
            queue = self._plan(action, given)
            return {
                "action": action.name, "title": action.title, "input": given,
                "kinds": ["messages", "permanent"], "changes": [],
                "messages": {"people": len(queue)},
                "undo": {"possible": False, "why": action.undo},
                "stamp": self._stamp(action, given, [], _addresses(queue)),
            }
        with outbox.hold() as held, transaction.atomic():
            changes = self._make(action, given)
            shown = self._shown(action, given, changes, held)
            stamp = self._stamp(action, given, changes, held.people)
            transaction.set_rollback(True)
        return {"action": action.name, "title": action.title, "input": given, **shown, "stamp": stamp}

    def _make(self, action, given):
        """Make the request. Inside a transaction, which Refused has to end."""
        if action.target:
            label, field, need = action.target
            list(apps.get_model(label)._base_manager.select_for_update(of=("self",))
                 .filter(**{field: given[need]}).values_list("pk", flat=True))
        values, data = action.request(given)
        status, self.answer, capture = self.call(action.method, action.route, values, data)
        if status >= 400:
            raise _refused(status, self.answer)
        return collect(capture)

    def _stamp(self, action, given, changes, people):
        about = [action.name, self.user.pk, given, state(changes), people]
        text = json.dumps(about, sort_keys=True, cls=DjangoJSONEncoder)
        return salted_hmac("apps.bot.stamp", text, algorithm="sha256").hexdigest()

    def _shown(self, action, given, changes, held):
        people = len(held.people)
        if action.emails_later:
            people += len(action.emails_later(changes))
        why = self._why_no_undo(action, changes, people)
        kinds = []
        if "public" in action.kinds and outside_can_see(changes):
            kinds.append("public")
        if "money" in action.kinds:
            kinds.append("money")
        if people:
            kinds.append("messages")
        if why and changes:
            kinds.append("permanent")
        asked = {action.rename.get(k, k) for k in given} | set(action.fixed)
        return {
            "kinds": kinds or ["ordinary"],
            "changes": present(changes, asked),
            "messages": {"people": people},
            "undo": {"possible": False, "why": why} if why else {"possible": True, "days": KEEP.days},
        }

    def _why_no_undo(self, action, changes, people):
        if not action.can_undo:
            return action.undo
        if not changes:
            return "Nothing changes."
        if people:
            return "An email goes out, and can't be taken back."
        if {c.label for c in changes} - action.undo - HISTORY:
            return "It also moves stock, or changes something else that can't be put back."
        return None

    def _plan(self, action, given):
        try:
            queue = action.sending.plan(self.call, action, given)
        except Refused as exc:
            raise _refused(exc.status, exc.answer)
        if not queue:
            raise BotError(400, "refused", detail="There is nobody to send this to")
        return queue

    # --- Doing it ---

    def run(self, action, given, stamp, key):
        """Do what a preview showed, once for each ``key``."""
        self.need_permission(action)
        given = check_input(action, given)
        digest = salted_hmac(
            "apps.bot.input", json.dumps([action.name, given], sort_keys=True), algorithm="sha256"
        ).hexdigest()
        BotAction.objects.filter(at__lt=timezone.now() - KEEP, kept__isnull=False).update(kept=None)
        if action.sending:
            return self._run_sending(action, given, stamp, key, digest)
        row = {"user": self.user, "key": key, "action": action.name, "digest": digest}
        try:
            with outbox.hold() as held, transaction.atomic():
                # On Postgres a second tap waits here for the first to finish.
                try:
                    with transaction.atomic():
                        done = BotAction.objects.create(**row)
                except IntegrityError:
                    raise _Again
                changes = self._make(action, given)
                if not constant_time_compare(
                        self._stamp(action, given, changes, held.people), stamp):
                    raise _Changed
                shown = self._shown(action, given, changes, held)
                answer = {
                    "done": True, **shown,
                    "result": {k: f(self.answer) for k, f in action.returns.items()},
                }
                done.done_at = timezone.now()
                done.kept = {
                    "answer": _json(answer),
                    "changes": [c.kept() for c in changes] if shown["undo"]["possible"] else [],
                }
                done.save()
        except _Again:
            return self._repeat(BotAction.objects.get(user=self.user, key=key), digest)
        except _Changed:
            raise self._has_changed(action, given)
        # It stands: now the emails can go.
        if failed := held.release():
            answer["messages"]["not_sent"] = failed
            done.kept["answer"] = _json(answer)
            done.save(update_fields=["kept"])
        return answer

    def _has_changed(self, action, given):
        return BotError(409, "changed", preview=_json(self.preview(action, given)))

    def _repeat(self, done, digest):
        """The answer to a second tap on the same confirmation."""
        if done.digest != digest:
            raise BotError(409, "key_used", detail="This key was used for something else")
        if done.done_at is None:
            raise BotError(409, "in_progress")
        return {"done": True, **((done.kept or {}).get("answer") or {}), "again": True,
                "undone": done.undone_at is not None}

    def _run_sending(self, action, given, stamp, key, digest):
        """Send the next few. ``done`` is false until they have all had a turn: the
        same request then sends the next ones."""
        now = timezone.now()
        row, new = BotAction.objects.get_or_create(
            user=self.user, key=key,
            defaults={"action": action.name, "digest": digest, "at": now, "claimed_at": now})
        if not new:
            if row.digest != digest or row.done_at:
                return self._repeat(row, digest)
            free = Q(claimed_at=None) | Q(claimed_at__lt=now - CLAIM)
            if not BotAction.objects.filter(free, pk=row.pk, done_at=None).update(claimed_at=now):
                raise BotError(409, "in_progress")
            row.refresh_from_db()
        if not row.kept:
            try:
                queue = self._plan(action, given)
                if not constant_time_compare(
                        self._stamp(action, given, [], _addresses(queue)), stamp):
                    raise self._has_changed(action, given)
            except BotError:
                row.delete()
                raise
            row.kept = {"queue": queue, "sent": 0, "failed": 0}
            row.save(update_fields=["kept"])
        try:
            kept = action.sending.step(self.call, action, given, row.kept, self.user, row.at)
        except Refused as exc:
            BotAction.objects.filter(pk=row.pk).update(claimed_at=None)
            raise _refused(exc.status, exc.answer)
        finished = not kept["queue"]
        answer = {
            "done": finished, "kinds": ["messages", "permanent"], "changes": [],
            "messages": {"people": kept["sent"], "not_sent": kept["failed"],
                         "left": len(kept["queue"])},
            "undo": {"possible": False, "why": action.undo}, "result": {},
        }
        row.kept = {"answer": answer} if finished else kept
        row.done_at = timezone.now() if finished else None
        row.claimed_at = None
        row.save()
        return answer

    # --- Undoing it ---

    def undo(self, key):
        """Put back what was done under ``key``, if nobody has changed it since."""
        with transaction.atomic():
            done = BotAction.objects.select_for_update().filter(user=self.user, key=key).first()
            if done is None or done.action not in ACTIONS:
                raise BotError(404, "not_found")
            if done.undone_at:
                return {"undone": True, "again": True}
            action = ACTIONS[done.action]
            self.need_permission(action)
            kept = done.kept or {}
            if not kept.get("changes"):
                why = (kept.get("answer") or {}).get("undo", {}).get("why")
                raise BotError(409, "cannot_undo", why=why or "It was done too long ago.")
            try:
                undo(kept["changes"], self.user)
            except CannotUndo as exc:
                raise BotError(409, "changed_since", fields=exc.fields)
            done.undone_at = timezone.now()
            done.kept = None
            done.save()
        return {"undone": True, "title": action.title}


class _Again(Exception):
    pass


class _Changed(Exception):
    pass


def _addresses(queue):
    return sorted(address.strip().lower() for _, address in queue)


def _json(answer):
    return json.loads(json.dumps(answer, cls=DjangoJSONEncoder))


def _refused(status, answer):
    """The console said no: pass on its words."""
    detail = answer.get("detail") if isinstance(answer, dict) else None
    return BotError(status if status < 500 else 502, "refused", detail=str(detail or "Refused"))
