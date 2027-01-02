from django.conf import settings
from django.db import models
from oscar.apps.customer.models import *


class EmailAlert(models.Model):
    email = models.EmailField(null=False)
    sent_date = models.DateField(null=True)


class Auth0Account(models.Model):
    """The Auth0 login a member of staff last signed in with. singaporebirds.com
    knows its people by the same ``sub``, so this is what ties the two together."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="auth0_account"
    )
    sub = models.CharField(max_length=255)
    updated_at = models.DateTimeField(auto_now=True)
