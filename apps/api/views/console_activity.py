from django.db.models import Q
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.activity.describe import entries
from apps.activity.models import StaffActivity
from apps.api.permissions import IsSuperuser

PAGE = 200


def event_activity(event):
    """What was done to an event, its sign-ups and the group it is in."""
    about = Q(event_id=event.id)
    if event.group_id:
        about |= Q(object_type="event.eventgroup", object_id=str(event.group_id))
    return entries(StaffActivity.objects.filter(about).select_related("user")[:PAGE])


class ConsoleActivityView(APIView):
    """Everything staff changed in the shop, newest first. ``before`` is the
    ``next`` of the page above; ``system=1`` adds what ran by itself."""

    permission_classes = [IsSuperuser]

    def get(self, request):
        rows = StaffActivity.objects.select_related("user")
        if request.query_params.get("system") != "1":
            rows = rows.exclude(by=StaffActivity.SYSTEM)
        before = request.query_params.get("before", "")
        if before.isdigit():
            rows = rows.filter(id__lt=int(before))
        rows = list(rows[:PAGE])
        return Response({
            "results": entries(rows),
            "next": rows[-1].id if len(rows) == PAGE else None,
        })
