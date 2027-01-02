from django.conf import settings
from django.db import models
from django.utils import timezone


class BotNonce(models.Model):
    """A signed request that has been used, until it is too old to be used again."""

    nonce = models.CharField(max_length=64, primary_key=True)
    at = models.DateTimeField(default=timezone.now, db_index=True)


class BotAction(models.Model):
    """Something the Telegram bot did for a member of staff, once for each ``key``.

    ``kept`` holds the answer that was given and the values from before, which may
    be long or about a customer: that is why they are here, for a week, and not in
    the activity log. Nothing reads this table but apps/bot.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    key = models.CharField(max_length=64)
    action = models.CharField(max_length=60)
    digest = models.CharField(max_length=64)  # of the action and its input
    at = models.DateTimeField(default=timezone.now, db_index=True)
    # For emails that go out a few at a time: when a batch was begun, and the end.
    claimed_at = models.DateTimeField(null=True)
    done_at = models.DateTimeField(null=True)
    undone_at = models.DateTimeField(null=True)
    kept = models.JSONField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "key"], name="bot_action_once")]
