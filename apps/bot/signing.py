"""Who is asking: requests signed by singaporebirds.com for one person (BOT_API.md)."""

import hashlib
import hmac
import re
import time
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import APIException

from .models import BotNonce

WINDOW = 60  # seconds a signature is good for, either side
MIN_SECRET = 32


class BotError(APIException):
    """Returns ``{"error": code, **more}`` with ``status``."""

    def __init__(self, status, code, **more):
        self.status_code = status
        self.detail = {"error": code, **more}


def signature(secret, method, path, at, nonce, sub, body):
    text = "\n".join(
        ["v1", method.upper(), path, str(at), nonce, sub, hashlib.sha256(body).hexdigest()])
    return hmac.new(secret.encode(), text.encode(), hashlib.sha256).hexdigest()


def person_asking(request):
    """The account the signed request is for. Raises BotError if there is none."""
    secret = settings.BOT_API_SECRET or ""
    if len(secret) < MIN_SECRET:
        raise BotError(503, "not_configured")
    at, nonce, sub, given = (
        request.headers.get(f"X-Bot-{name}", "") for name in ("Time", "Nonce", "User", "Signature"))
    expected = signature(
        secret, request.method, request.get_full_path(), at, nonce, sub, request.body)
    if not hmac.compare_digest(given.encode(), expected.encode()):
        raise BotError(401, "bad_signature")
    if not re.fullmatch(r"\d{1,12}", at) or abs(time.time() - int(at)) > WINDOW:
        raise BotError(401, "expired")
    if not re.fullmatch(r"[\w-]{16,64}", nonce, re.ASCII):
        raise BotError(401, "bad_nonce")
    BotNonce.objects.filter(at__lt=timezone.now() - timedelta(seconds=WINDOW * 5)).delete()
    try:
        with transaction.atomic():
            BotNonce.objects.create(nonce=nonce)
    except IntegrityError:
        raise BotError(401, "replayed")

    user = get_user_model().objects.filter(auth0_account__sub=sub).first() if sub else None
    if user is None:
        raise BotError(403, "not_linked")
    if not (user.is_active and (user.is_staff or user.is_superuser)):
        raise BotError(403, "no_access")
    return user


class ActingFor(BaseAuthentication):
    """Lets a console view called by apps/bot/engine.py know whose request it is.
    ``acting_for`` is set there on the request object; nothing sent over the network
    can set it."""

    def authenticate(self, request):
        user = getattr(request._request, "acting_for", None)
        return (user, None) if user else None
