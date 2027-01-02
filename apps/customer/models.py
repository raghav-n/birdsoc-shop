from django.conf import settings
from django.db import models, transaction
from oscar.apps.customer.models import *


class EmailAlert(models.Model):
    email = models.EmailField(null=False)
    sent_date = models.DateField(null=True)


class Auth0Account(models.Model):
    """The person at singaporebirds.com that a member of staff is, by the Auth0
    ``sub`` it knows them by. The Telegram bot may act for an account only through
    this (apps/bot).

    Kept at sign-in through Auth0, or set by a superuser in the console. What a
    superuser set (``by_hand``) stays when they sign in, and an empty ``sub`` set by
    hand means that the account is not to be linked.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="auth0_account"
    )
    sub = models.CharField(max_length=255, null=True, unique=True)
    linked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    by_hand = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def signed_in(cls, user, sub):
        """Note the login ``user`` came in with, unless a superuser has said otherwise."""
        mine = cls.objects.filter(user=user).first()
        if mine and (mine.by_hand or mine.sub == sub):
            return
        holder = cls.objects.filter(sub=sub).exclude(user=user)
        if holder.filter(by_hand=True).exists():
            return
        with transaction.atomic():
            holder.delete()
            cls.objects.update_or_create(user=user, defaults={"sub": sub})
