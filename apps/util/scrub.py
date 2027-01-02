import re

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(
    r"(?<![\w/=.-])(?:\+\d[\d\s-]{7,15}\d|(?:65[\s-]?)?[3689]\d{3}[\s-]?\d{4})(?![\w-])"
)


def scrub(text):
    """Take out an email address or phone number an organiser typed into a text."""
    text = _EMAIL.sub("[email removed]", text or "")
    return _PHONE.sub("[phone number removed]", text).strip()
