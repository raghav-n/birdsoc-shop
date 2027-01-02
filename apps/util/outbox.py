"""Holding back emails, and anything else that can't be taken back, until the
work they are about is certain to stand.

``install`` wraps EmailMessage.send. Outside ``hold`` nothing is different."""

import functools
import logging
from contextlib import contextmanager
from contextvars import ContextVar

from django.core.mail import EmailMessage

logger = logging.getLogger(__name__)

_held = ContextVar("held", default=None)


class Held:
    def __init__(self):
        self.emails = []
        self.rest = []

    @property
    def people(self):
        """Who the emails are to. Copies to the office are not counted."""
        return sorted({address.strip().lower() for email in self.emails for address in email.to if address})

    def release(self):
        """Do it all now. Returns how many emails could not be sent."""
        for action in self.rest:
            action()
        failed = 0
        for email in self.emails:
            try:
                email.send()
            except Exception:
                logger.exception("A held email was not sent")
                failed += 1
        return failed


@contextmanager
def hold():
    held = Held()
    token = _held.set(held)
    try:
        yield held
    finally:
        _held.reset(token)


def later(action):
    """Call ``action`` now, or when what is held is released."""
    held = _held.get()
    if held is None:
        action()
    else:
        held.rest.append(action)


def install():
    send = EmailMessage.send

    @functools.wraps(send)
    def send_or_hold(self, fail_silently=False):
        held = _held.get()
        if held is None:
            return send(self, fail_silently)
        held.emails.append(self)
        return 1

    EmailMessage.send = send_or_hold
