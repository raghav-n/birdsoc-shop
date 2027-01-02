from django.conf import settings
from django.db import models
from django.utils import timezone


class AppendOnly(models.QuerySet):
    def update(self, **kwargs):
        raise TypeError("The activity log is only ever added to.")

    def delete(self):
        raise TypeError("The activity log is only ever added to.")


class StaffActivity(models.Model):
    """One thing that was changed in the shop, and who changed it.

    Written by apps/activity/recorder.py and never changed afterwards. It says
    nothing about a customer: an order or a sign-up is its id and no more, and
    values are kept only for the public fields in ``recorder.VALUES``.
    """

    STAFF, GUIDE, SYSTEM = "staff", "guide", "system"

    at = models.DateTimeField(default=timezone.now, db_index=True)
    by = models.CharField(
        max_length=10,
        choices=(
            (STAFF, "A member of staff"),
            (GUIDE, "Someone with a guide link"),
            (SYSTEM, "A cron job, a webhook or a command"),
        ),
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    action = models.CharField(max_length=100)
    object_type = models.CharField(max_length=100, blank=True)
    object_id = models.CharField(max_length=64, blank=True)
    label = models.CharField(max_length=255, blank=True)
    # Not a foreign key: what happened to an event outlives the event.
    event_id = models.PositiveIntegerField(null=True, db_index=True)
    fields = models.JSONField(default=list)
    changes = models.JSONField(default=dict)  # {field: [old, new]}
    # The page, endpoint or command it was done through.
    via = models.CharField(max_length=150, blank=True)
    # "bot" when the Telegram bot did it for the person (apps/bot).
    through = models.CharField(max_length=20, blank=True)
    # The same for everything one request or command did.
    batch = models.UUIDField()

    objects = AppendOnly.as_manager()

    class Meta:
        ordering = ["-id"]
        indexes = [models.Index(fields=["object_type", "object_id"])]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise TypeError("The activity log is only ever added to.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("The activity log is only ever added to.")
