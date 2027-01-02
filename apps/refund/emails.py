from django.conf import settings
from django.core.mail import EmailMessage
from django.template.loader import render_to_string


def _send(subject, template, context, to, **kwargs):
    email = EmailMessage(
        subject=subject,
        body=render_to_string(template, context),
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[to],
        reply_to=[settings.REPLY_TO_EMAIL],
        **kwargs,
    )
    email.content_subtype = "html"
    email.send(fail_silently=False)


def send_treasurer_email(refund, processed_by):
    """Ask the treasurer to pay out an approved refund."""
    _send(
        f"REFUND DISBURSEMENT REQUEST - {refund.order_number} - ${refund.amount}",
        "oscar/refund/emails/treasurer_notification.html",
        {"refund": refund, "processed_by": processed_by},
        settings.TREASURER_EMAIL,
        cc=[m for m in settings.MANAGER_EMAILS if m != settings.TREASURER_EMAIL],
    )


def send_disbursement_notification(refund, disbursed_by):
    """Tell the customer that their refund has been paid out."""
    _send(
        f"Your Refund Request has been Processed - {refund.order_number}",
        "oscar/refund/emails/customer_disbursement_notification.html",
        {"refund": refund, "disbursed_by": disbursed_by},
        refund.email,
        bcc=[m for m in settings.MANAGER_EMAILS if m != refund.email],
    )
