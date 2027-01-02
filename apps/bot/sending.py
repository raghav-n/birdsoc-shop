"""Emails to many people, a few in each request, as the console sends them.

``plan`` says who would get it and ``step`` sends the next few; what has been sent is
logged by the console's own code as it goes, so nobody is emailed twice."""

from django.apps import apps

AT_ONCE = 5


class Refused(Exception):
    """The endpoint turned the request down."""

    def __init__(self, status, answer):
        self.status, self.answer = status, answer


def _ask(call, action, given, **body):
    values, data = action.request(given)
    status, answer, _ = call(action.method, action.route, values, {**data, **body})
    if status >= 400:
        raise Refused(status, answer)
    return answer


class Followup:
    """To an event's or a group's confirmed participants."""

    def __init__(self, about):
        self.about = about

    def plan(self, call, action, given):
        people = _ask(call, action, given, dry_run=True)["recipients"]
        return [[p["ep_id"], p["email"]] for p in people]

    def step(self, call, action, given, kept, user, since):
        now, later = kept["queue"][:AT_ONCE], kept["queue"][AT_ONCE:]
        followup = kept.get("followup_id") or self._begun(action, given, user, since)
        body = {"ep_ids": [ep_id for ep_id, _ in now]}
        if followup:
            body["followup_id"] = followup
        answer = _ask(call, action, given, **body)
        return {**kept, "queue": later, "followup_id": answer["followup_id"],
                "sent": kept["sent"] + answer["sent"],
                "failed": kept["failed"] + len(answer["failed"])}

    def _begun(self, action, given, user, since):
        """The email an earlier try got as far as making, if it was cut off."""
        field = "event_id" if self.about.endswith("event") else "group_id"
        return (
            apps.get_model("event.followupemail").objects
            .filter(**{field: given[field]}, created_by=user, created_at__gte=since,
                    subject=given["subject"].strip(), body=given["body"].strip())
            .values_list("pk", flat=True).first()
        )


class Invites:
    """A form, to participants who haven't been sent it."""

    def plan(self, call, action, given):
        values, _ = action.request(given)
        status, answer, _ = call("GET", action.route, values, {})
        if status >= 400:
            raise Refused(status, answer)
        return [
            [p["ep_id"], p["email"]] for p in answer["participants"]
            if not p["emailed_at"] and (p["attended"] or not given.get("attended_only"))
        ]

    def step(self, call, action, given, kept, user, since):
        answer = _ask(call, action, given, limit=AT_ONCE)
        stuck = not answer["sent"]
        return {**kept, "sent": kept["sent"] + answer["sent"],
                "queue": [] if stuck else kept["queue"][:answer["remaining"]],
                "failed": answer["remaining"] if stuck else 0}


class Orders:
    """To customers, in the background: the answer comes before the emails have gone."""

    def plan(self, call, action, given):
        people = _ask(call, action, given, dry_run=True)["recipients"]
        return [[None, email] for email in people]

    def step(self, call, action, given, kept, user, since):
        answer = _ask(call, action, given)
        return {**kept, "queue": [], "sent": answer["sending"]}
