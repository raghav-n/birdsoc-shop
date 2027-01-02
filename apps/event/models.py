from django.db import models
from django.conf import settings
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _
from decimal import Decimal, InvalidOperation

import json
import jsonschema
import uuid


class EventImage(models.Model):
    file = models.ImageField(upload_to="event_images/")
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at"]


def default_checkpoint_labels():
    return ["Check-in", "At site"]


class EventGroup(models.Model):
    """
    A collection of related events that belong together as one campaign or
    series (e.g. the six "October Big Day 2026" site events).

    A group is an umbrella for presentation (one landing page over many events)
    and for shared registration rules such as reserved allocations
    (see :class:`EventAllocation`) that span every event in the group.
    """

    name = models.CharField(_("Name"), max_length=255)
    slug = models.SlugField(
        _("Slug"),
        max_length=300,
        unique=True,
        help_text=_("URL-friendly identifier used in group landing links."),
    )
    description = models.TextField(_("Description"), blank=True)
    metadata = models.JSONField(
        _("Metadata"),
        blank=True,
        null=True,
        default=dict,
        help_text=_("Free-form presentation data shared across the group."),
    )
    is_active = models.BooleanField(_("Active"), default=True)
    quick_edit_fields = models.JSONField(
        _("Quick-edit fields"),
        blank=True,
        default=list,
        help_text=_(
            "Extra-info keys (e.g. 'driving') shown as editable columns on the "
            "group participant list and its guide link."
        ),
    )
    guide_token = models.UUIDField(
        _("Guide token"),
        default=uuid.uuid4,
        unique=True,
        editable=False,
        help_text=_("Token for no-login magic-link access to the group participant list."),
    )
    checkpoint_labels = models.JSONField(
        _("Checkpoint labels"),
        default=default_checkpoint_labels,
        help_text=_(
            "Names of the two attendance checkpoints. The first is marked on the "
            "group page, the second on each event's own page."
        ),
    )
    created_at = models.DateTimeField(_("Created At"), auto_now_add=True)
    updated_at = models.DateTimeField(_("Updated At"), auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = _("Event Group")
        verbose_name_plural = _("Event Groups")

    def __str__(self):
        return self.name

    def reserved_hold(self):
        """Reserved seats still held back for the public across active allocations."""
        return sum(a.remaining for a in self.allocations.filter(is_active=True))

    def public_capacity_remaining(self):
        """
        Seats still available to the *public* across the whole group, holding
        back reserved allocation slots that have not yet been claimed.

        The hold is dynamic: as volunteers claim reserved slots those slots move
        out of "held" into "occupied", so the public ceiling stays put while
        unclaimed reserved seats shrink. Returns ``None`` when any event in the
        group is uncapped (no meaningful group ceiling to enforce).
        """
        events = list(self.events.all())
        if not events:
            return None
        caps = [e.max_participants for e in events]
        if any(c is None for c in caps):
            return None
        total_cap = sum(caps)
        occupied = sum(e.participant_count + e.pending_count for e in events)
        return max(total_cap - self.reserved_hold() - occupied, 0)


class OrganizedEvent(models.Model):
    """
    Model representing an organized event.
    """

    title = models.CharField(_("Event Title"), max_length=255)
    slug = models.SlugField(
        _("Slug"),
        max_length=300,
        unique=True,
        blank=True,
        help_text=_(
            "URL-friendly identifier used in public event links. Generated once "
            "from the start date and title when the event is first created, and "
            "left unchanged afterwards so existing links keep working."
        ),
    )
    description = models.TextField(_("Description"), blank=True)
    start_date = models.DateTimeField(_("Start Date/Time"))
    end_date = models.DateTimeField(_("End Date/Time"), blank=True, null=True)
    location = models.CharField(_("Location"), max_length=255, blank=True)
    max_participants = models.PositiveIntegerField(
        _("Maximum Participants"), blank=True, null=True
    )
    created_at = models.DateTimeField(_("Created At"), auto_now_add=True)
    updated_at = models.DateTimeField(_("Updated At"), auto_now=True)
    is_active = models.BooleanField(_("Active"), default=True)
    is_listed = models.BooleanField(
        _("Listed"),
        default=True,
        help_text=_(
            "Show on the public events page. When off, an active event is "
            "link-only: reachable and bookable via its URL but not listed."
        ),
    )
    price_incl_tax = models.DecimalField(
        _("Price (incl tax)"), max_digits=12, decimal_places=2, default=0
    )
    currency = models.CharField(_("Currency"), max_length=8, default="SGD")
    json_schema = models.JSONField(
        _("JSON schema"),
        blank=True,
        null=True,
        help_text=_("Optional JSON schema for additional participant data"),
    )
    price_tiers = models.JSONField(
        _("Price Tiers"),
        blank=True,
        null=True,
        help_text=_(
            "Optional list of price tier rules. Example: "
            '[{"code":"student","name":"Under 19","rule":"age:<19","price_incl_tax":10.0}, {"code":"adult","name":"Adult","rule":"*","price_incl_tax":15.0}]'
        ),
    )
    max_qty = models.PositiveIntegerField(
        _("Max quantity per registration"),
        default=5,
        help_text=_("Maximum number of tickets a single registration can book"),
    )
    image = models.ForeignKey(
        "EventImage",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="events",
        verbose_name=_("Image"),
    )
    group = models.ForeignKey(
        "event.EventGroup",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="events",
        verbose_name=_("Event Group"),
        help_text=_(
            "Optional group tying this event to a wider campaign/series. Enables "
            "shared reserved allocations across every event in the group."
        ),
    )
    validate_participant_data = models.BooleanField(
        _("Validate participant data"),
        default=False,
        help_text=_(
            "If true, participant data will be validated against the JSON schema"
        ),
    )
    registration_required = models.BooleanField(
        _("Registration required"),
        default=True,
        help_text=_(
            "If false, the event page shows info only with no registration form"
        ),
    )
    confirmed_email_template = models.TextField(
        _("Payment Confirmation Email Template"),
        blank=True,
        null=True,
        help_text=_(
            "HTML email template sent when payment is confirmed. Available variables: {{first_name}}, {{last_name}}, {{email}}, {{phone_number}}, {{quantity}}, {{event_title}}, {{event_date}}, {{event_location}}, {{amount}}, {{currency}}, {{participant_details}}"
        ),
    )
    post_registration_message = models.TextField(
        _("Post-registration message"),
        blank=True,
        null=True,
        help_text=_(
            "Custom message shown on the confirmation page after a participant registers (plain text or simple HTML)."
        ),
    )
    tags = models.JSONField(
        _("Tags"),
        blank=True,
        null=True,
        default=list,
        help_text=_("List of tag strings for categorising this event"),
    )
    metadata = models.JSONField(
        _("Metadata"),
        blank=True,
        null=True,
        default=dict,
        help_text=_(
            "Free-form JSON for presentation data that lives with the event "
            "(e.g. landing-page site-card fields: order, ebird_url, start, end). "
            "Not used by registration or payment logic."
        ),
    )
    blog_url = models.URLField(
        _("Blog post URL"),
        blank=True,
        null=True,
        help_text=_(
            "Optional URL of a blog post about this event on singaporebirds.com. "
            "Set via the internal blog-link API."
        ),
    )
    registration_open = models.BooleanField(
        _("Registration open"),
        default=True,
        help_text=_(
            "When unchecked, the registration form is closed even if the event is active. "
            "Use this to manually pause registrations for a specific event."
        ),
    )
    waitlist_enabled = models.BooleanField(
        _("Waitlist enabled"),
        default=False,
        help_text=_(
            "When enabled, users can join a waiting list when the event is full."
        ),
    )
    registration_start = models.DateTimeField(
        _("Registration start"),
        blank=True,
        null=True,
        help_text=_(
            "If set, registration opens at this date/time. Before this, registration is closed regardless of the manual toggle."
        ),
    )
    registration_end = models.DateTimeField(
        _("Registration end"),
        blank=True,
        null=True,
        help_text=_(
            "If set, registration closes at this date/time. After this, registration is closed regardless of the manual toggle."
        ),
    )
    SIGNUP_MODE_FIRST_COME = "first_come"
    SIGNUP_MODE_LOTTERY = "lottery"
    SIGNUP_MODE_CHOICES = (
        (SIGNUP_MODE_FIRST_COME, "First-come, first-served"),
        (SIGNUP_MODE_LOTTERY, "Lottery (random draw after signups close)"),
    )
    signup_mode = models.CharField(
        _("Signup mode"),
        max_length=16,
        choices=SIGNUP_MODE_CHOICES,
        default=SIGNUP_MODE_FIRST_COME,
        help_text=_(
            "First-come: registrations confirm immediately. "
            "Lottery: collect entries during the signup window, then run a random draw to pick winners. "
            "Lottery is only supported for free events."
        ),
    )
    lottery_drawn_at = models.DateTimeField(
        _("Lottery drawn at"),
        blank=True,
        null=True,
        editable=False,
        help_text=_("Set when the lottery draw has been run for this event."),
    )
    collect_prior_attendance = models.BooleanField(
        _("Collect prior attendance"),
        default=False,
        help_text=_(
            "When enabled, participants are asked whether they have attended "
            "this event before. In lottery mode, returning participants are "
            "deprioritized in the draw."
        ),
    )
    collect_driving = models.BooleanField(
        _("Collect driving"),
        default=False,
        help_text=_(
            "When enabled, participants are asked whether they will be driving "
            "to the event (Yes / No / Unsure)."
        ),
    )
    lottery_won_email_subject = models.CharField(
        _("Lottery 'won' email subject"),
        max_length=255,
        blank=True,
        null=True,
        help_text=_(
            "Subject line for the email sent to lottery winners. Leave blank to use the default. "
            "Supports {{first_name}}, {{last_name}}, {{event_title}}, {{event_date}}, {{event_location}}, {{quantity}}."
        ),
    )
    lottery_won_email_template = models.TextField(
        _("Lottery 'won' email body"),
        blank=True,
        null=True,
        help_text=_(
            "HTML body for the email sent to lottery winners. Leave blank to use the default. "
            "Available variables: {{first_name}}, {{last_name}}, {{email}}, {{phone_number}}, {{quantity}}, {{event_title}}, {{event_date}}, {{event_location}}"
        ),
    )
    lottery_lost_email_subject = models.CharField(
        _("Lottery 'not selected' email subject"),
        max_length=255,
        blank=True,
        null=True,
        help_text=_(
            "Subject line for the email sent to participants who weren't selected. Leave blank to use the default. "
            "Supports {{first_name}}, {{last_name}}, {{event_title}}, {{event_date}}, {{event_location}}, {{quantity}}."
        ),
    )
    lottery_lost_email_template = models.TextField(
        _("Lottery 'not selected' email body"),
        blank=True,
        null=True,
        help_text=_(
            "HTML body for the email sent to participants who weren't selected. Leave blank to use the default. "
            "Available variables: {{first_name}}, {{last_name}}, {{email}}, {{phone_number}}, {{quantity}}, {{event_title}}, {{event_date}}, {{event_location}}"
        ),
    )
    guide_token = models.UUIDField(
        _("Guide token"),
        default=uuid.uuid4,
        unique=True,
        editable=False,
        help_text=_("Token for no-login magic-link access to the participant list (for guides)."),
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name="+",
    )
    last_edited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name="+",
    )
    last_edited_at = models.DateTimeField(
        _("Last edited at"),
        null=True,
        blank=True,
        editable=False,
        help_text=_(
            "When a person last edited the event. Unlike updated_at, an automatic "
            "save does not move it."
        ),
    )

    class Meta:
        ordering = ["-start_date"]
        verbose_name = _("Organized Event")
        verbose_name_plural = _("Organized Events")

    def __str__(self):
        return self.title

    def _generate_unique_slug(self):
        """Build a unique slug from the start date and title, e.g.
        ``2026-06-14-sentosa-morning-walk``. Appends ``-2``, ``-3`` … on collision."""
        date_part = ""
        if self.start_date:
            dt = self.start_date
            if timezone.is_aware(dt):
                dt = timezone.localtime(dt)
            date_part = dt.strftime("%Y-%m-%d")
        base = slugify(f"{date_part} {self.title}".strip())[:280] or "event"
        slug = base
        n = 2
        manager = type(self)._default_manager
        while manager.filter(slug=slug).exclude(pk=self.pk).exists():
            slug = f"{base}-{n}"
            n += 1
        return slug

    def save(self, *args, **kwargs):
        # Generate the slug once, at creation. Leaving it untouched afterwards
        # keeps previously shared links valid even if the title changes later.
        if not self.slug:
            self.slug = self._generate_unique_slug()
        super().save(*args, **kwargs)

    def mark_edited(self, user):
        """Note that ``user`` is editing the event. The caller saves."""
        self.last_edited_by = user
        self.last_edited_at = timezone.now()

    @property
    def is_registration_open(self):
        if not self.registration_open:
            return False
        now = timezone.now()
        start = self.registration_start
        if start and timezone.is_naive(start):
            start = timezone.make_aware(start)
        end = self.registration_end
        if end and timezone.is_naive(end):
            end = timezone.make_aware(end)
        if start and now < start:
            return False
        if end and now > end:
            return False
        return True

    @property
    def participant_count(self):
        """Returns number of confirmed participants (sum of quantities)."""
        return sum(
            ep.participant.quantity
            for ep in self.eventparticipant_set.select_related("participant")
            .filter(is_confirmed=True, is_cancelled=False)
            .all()
        )

    @property
    def unique_participant_count(self):
        """Returns the number of unique participant records (ignoring quantity)"""
        return self.eventparticipant_set.count()

    @property
    def pending_count(self):
        """Count of reserved (pending payment) participants."""
        # Sum quantities of pending registrations whose EventParticipant is not cancelled
        qs = self.eventregistration_set.select_related("participant").filter(
            status="pending"
        )
        # Exclude participants explicitly cancelled for this event
        qs = qs.exclude(
            participant__eventparticipant__event=self,
            participant__eventparticipant__is_cancelled=True,
        )
        return sum(r.participant.quantity for r in qs)

    @property
    def is_full(self):
        """True if event reached max participants including pending."""
        if self.max_participants is None:
            return False
        return (self.participant_count + self.pending_count) >= self.max_participants

    @property
    def public_slots_left(self):
        """
        Seats a public (non-reserved) registrant can still book, holding back
        any unclaimed reserved allocation slots in this event's group.

        Mirrors the capacity check used by the quote/registration flow: the
        plain per-event remaining, then capped by the group-wide public ceiling
        (:meth:`EventGroup.public_capacity_remaining`). Returns ``None`` when the
        event is uncapped, so callers can treat it as "no limit".
        """
        if self.max_participants is None:
            return None
        remaining = max(
            self.max_participants - self.participant_count - self.pending_count, 0
        )
        if self.group_id:
            group_remaining = self.group.public_capacity_remaining()
            if group_remaining is not None:
                remaining = min(remaining, group_remaining)
        return remaining

    @property
    def public_is_full(self):
        """
        True when no seats remain for the *public*, excluding reserved
        allocation slots still held back for the group. Unlike :attr:`is_full`,
        an event whose only free seats are a reserved hold reads as full here.
        """
        left = self.public_slots_left
        if left is None:
            return False
        return left <= 0

    @property
    def waitlist_count(self):
        """Number of non-cancelled waitlisted entries."""
        return self.eventparticipant_set.filter(is_waitlisted=True, is_cancelled=False).count()

    @property
    def is_lottery(self):
        return self.signup_mode == self.SIGNUP_MODE_LOTTERY

    @property
    def lottery_entry_count(self):
        """Number of EventParticipants currently awaiting the lottery draw (sum of party sizes)."""
        return sum(
            ep.participant.quantity
            for ep in self.eventparticipant_set.select_related("participant")
            .filter(is_lottery_pending=True, is_cancelled=False)
            .all()
        )

    @property
    def lottery_drawn(self):
        return self.lottery_drawn_at is not None

    def add_participant(self, participant, **kwargs):
        """Add a participant to the event"""
        # Check if adding this participant would exceed the limit
        if self.json_schema and self.validate_participant_data:
            extra = kwargs.get("extra_json")
            if not extra:
                raise ValueError("Missing extra_json for participant data validation.")

            try:
                schema = (
                    json.loads(self.json_schema)
                    if isinstance(self.json_schema, str)
                    else self.json_schema
                )
            except json.JSONDecodeError:
                raise ValueError("Invalid JSON schema configured.")

            items = extra if isinstance(extra, list) else [extra]
            for item in items:
                try:
                    jsonschema.validate(instance=item, schema=schema)
                except jsonschema.ValidationError:
                    raise ValueError("Participant data is invalid.")

        if self.max_participants is not None:
            current_count = self.participant_count
            if current_count + participant.quantity > self.max_participants:
                raise ValueError(
                    f"Cannot add participant. Only {self.max_participants - current_count} spots remaining, but participant requires {participant.quantity}."
                )

        # Allow duplicate emails

        return EventParticipant.objects.create(
            event=self, participant=participant, **kwargs
        )

    def remove_participant(self, participant):
        """Remove a participant from the event"""
        return EventParticipant.objects.filter(
            event=self, participant=participant
        ).delete()

    # ----- Pricing helpers: lightweight JSON-configured tiers -----
    def _coerce_decimal(self, value, default: Decimal) -> Decimal:
        try:
            return Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            return default

    def _match_rule(self, rule: str, extra: dict) -> bool:
        """
        Very simple matcher supporting patterns like:
        - "*" → always matches
        - "age:<19"  (operators: <, <=, >, >=, ==)
        Values are compared numerically if possible, else string compare for ==.
        """
        if not rule or rule == "*":
            return True
        if ":" not in rule:
            return False
        field, cond = rule.split(":", 1)
        field = field.strip()
        cond = cond.strip()
        if not isinstance(extra, dict):
            return False
        if field not in extra:
            return False
        val = extra.get(field)

        # Determine operator and threshold
        ops = ["<=", ">=", "<", ">", "=="]
        op = None
        threshold = cond
        for candidate in ops:
            if cond.startswith(candidate):
                op = candidate
                threshold = cond[len(candidate) :].strip()
                break
        # Support legacy style like "<19" (missing == prefix for equality not used)
        if op is None and cond and cond[0] in ("<", ">"):
            op = cond[0]
            threshold = cond[1:].strip()

        # Try numeric comparison when op involves ordering
        if op in ("<", ">", "<=", ">="):
            try:
                val_num = float(val)
                thr_num = float(threshold)
            except Exception:
                return False
            if op == "<":
                return val_num < thr_num
            if op == ">":
                return val_num > thr_num
            if op == "<=":
                return val_num <= thr_num
            if op == ">=":
                return val_num >= thr_num
        elif op == "==":
            return str(val) == threshold
        else:
            # No operator recognized; exact match on string
            return str(val) == threshold

    def get_unit_price_from_tiers(self, extra_json: dict) -> Decimal:
        """
        Resolve unit price using price_tiers rules. Falls back to event.price_incl_tax.
        Tiers are checked in list order; the first matching rule wins.
        """
        fallback = self.price_incl_tax or Decimal("0")
        tiers = self.price_tiers or []
        if not tiers:
            return fallback
        if isinstance(tiers, dict):
            # Allow a map, but prefer list; treat dict as {code: {rule, price_incl_tax}}
            tiers = [
                dict({"code": code}, **cfg)
                for code, cfg in tiers.items()
                if isinstance(cfg, dict)
            ]
        for tier in tiers:
            rule = tier.get("rule")
            if self._match_rule(str(rule or "*"), extra_json or {}):
                return self._coerce_decimal(tier.get("price_incl_tax"), fallback)
        return fallback


class Participant(models.Model):
    """
    Model representing an event participant.
    This is deliberately separate from the User model.
    """

    first_name = models.CharField(_("First Name"), max_length=100)
    last_name = models.CharField(_("Last Name"), max_length=100)
    email = models.EmailField(_("Email"))
    phone_number = models.CharField(_("Phone Number"), max_length=20, blank=True)
    emergency_contact_name = models.CharField(
        _("Emergency Contact Name"), max_length=200, blank=True
    )
    emergency_contact_phone = models.CharField(
        _("Emergency Contact Phone"), max_length=20, blank=True
    )
    quantity = models.PositiveIntegerField(
        _("Party Size"),
        default=1,
        help_text=_("Number of people this participant represents"),
    )
    created_at = models.DateTimeField(_("Created At"), auto_now_add=True)

    class Meta:
        ordering = ["last_name", "first_name"]
        verbose_name = _("Participant")
        verbose_name_plural = _("Participants")

    def __str__(self):
        qty_str = f" (+{self.quantity - 1})" if self.quantity > 1 else ""
        return f"{self.first_name} {self.last_name}{qty_str} ({self.email})"

    @property
    def full_name(self):
        qty_str = f" (+{self.quantity - 1})" if self.quantity > 1 else ""
        return f"{self.first_name} {self.last_name}{qty_str}"

    def get_events(self):
        """Return all events this participant is registered for"""
        return OrganizedEvent.objects.filter(eventparticipant__participant=self)


class EventParticipant(models.Model):
    """
    Through model connecting a participant to an event.
    Allows tracking additional information about participation.
    """

    event = models.ForeignKey(OrganizedEvent, on_delete=models.CASCADE)
    participant = models.ForeignKey(Participant, on_delete=models.CASCADE)
    registered_at = models.DateTimeField(_("Registered At"), auto_now_add=True)
    is_confirmed = models.BooleanField(_("Confirmed"), default=False)
    is_cancelled = models.BooleanField(_("Cancelled"), default=False)
    is_main_contact = models.BooleanField(
        _("Main Contact"),
        default=True,
        help_text=_("Only main contacts receive payment confirmation emails"),
    )
    is_waitlisted = models.BooleanField(_("On waitlist"), default=False)
    is_lottery_pending = models.BooleanField(
        _("Pending lottery draw"),
        default=False,
        help_text=_("Lottery entry awaiting the draw."),
    )
    is_lottery_lost = models.BooleanField(
        _("Not selected in lottery"),
        default=False,
        help_text=_("Lottery entry that wasn't selected in the draw."),
    )
    lottery_result_email_sent_at = models.DateTimeField(
        _("Lottery result email sent at"),
        null=True,
        blank=True,
        help_text=_(
            "When the won/lost result email was sent. NULL means it still "
            "needs sending — the send_lottery_result_emails command picks "
            "these up and is safe to re-run."
        ),
    )
    attended = models.BooleanField(_("Attended"), default=False)
    checkpoints = models.JSONField(
        _("Checkpoints"),
        blank=True,
        default=list,
        help_text=_(
            "Per-person checkpoint marks for grouped events: one dict per person "
            "(slot), mapping checkpoint number ('1'/'2') to when it was marked. "
            "``attended`` mirrors whether anyone is marked at checkpoint 1."
        ),
    )
    is_member = models.BooleanField(_("BirdSoc member"), default=False)
    notes = models.TextField(_("Notes"), blank=True)
    extra_json = models.JSONField(_("Extra data"), blank=True, null=True)

    class Meta:
        verbose_name = _("Event Participant")
        verbose_name_plural = _("Event Participants")
        # Ensure a participant can only be registered once for an event
        unique_together = ["event", "participant"]

    def __str__(self):
        return f"{self.participant.full_name} - {self.event.title}"


class EventRegistration(models.Model):
    """
    Paid registration record for events, separate from Oscar orders/basket.
    """

    STATUS_CHOICES = (
        ("pending", "Pending payment"),
        ("paid", "Paid"),
        ("cancelled", "Cancelled"),
    )

    event = models.ForeignKey(OrganizedEvent, on_delete=models.CASCADE)
    participant = models.ForeignKey(Participant, on_delete=models.CASCADE)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="pending")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    # Optional donation top-up for this single registration
    donation_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    currency = models.CharField(max_length=8, default="SGD")
    reference = models.CharField(max_length=64, unique=True)
    emergency_contact_name = models.CharField(
        _("Emergency Contact Name"), max_length=200, blank=True
    )
    emergency_contact_phone = models.CharField(
        _("Emergency Contact Phone"), max_length=20, blank=True
    )
    # Optional link to a group registration
    group = models.ForeignKey(
        "event.EventRegistrationGroup",
        on_delete=models.CASCADE,
        related_name="registrations",
        null=True,
        blank=True,
    )
    # Optional link to a reserved allocation (e.g. NParks volunteer pool) that
    # was consumed by this registration. Used to count usage against the
    # allocation's group-wide cap.
    allocation = models.ForeignKey(
        "event.EventAllocation",
        on_delete=models.SET_NULL,
        related_name="registrations",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    payment_verified = models.BooleanField(default=False)
    payment_verified_by = models.ForeignKey(
        to=settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    payment_verified_on = models.DateTimeField(null=True, blank=True)
    from apps.payment.models import get_payment_proof_path

    payment_proof = models.ImageField(null=True, upload_to=get_payment_proof_path)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"EVREG-{self.id} {self.event.title} ({self.status})"

    def verify(self, user=None):
        """Mark payment as verified and confirm the participant's slot."""
        from django.utils import timezone

        if self.payment_verified:
            return True
        self.payment_verified = True
        self.status = "paid"
        self.payment_verified_by = user
        self.payment_verified_on = timezone.now()
        self.save()

        # Confirm the EventParticipant and ensure it's not cancelled
        EventParticipant.objects.filter(
            event=self.event, participant=self.participant
        ).update(is_confirmed=True, is_cancelled=False)

        # Only send individual payment confirmation email if this is NOT part of a group
        # Group payments are handled separately by the group's verify() method
        if not self.group:
            from .utils import send_payment_confirmation_email

            send_payment_confirmation_email(self)

        return True


class EventRegistrationGroup(models.Model):
    """
    A group registration/payment that covers multiple EventRegistration rows.
    Allows one payer to register and pay for multiple participants in one shot.
    """

    STATUS_CHOICES = (
        ("pending", "Pending payment"),
        ("paid", "Paid"),
        ("cancelled", "Cancelled"),
    )

    event = models.ForeignKey(OrganizedEvent, on_delete=models.CASCADE)
    payer_name = models.CharField(_("Payer Name"), max_length=255, blank=True)
    payer_email = models.EmailField(_("Payer Email"), blank=True)
    payer_phone = models.CharField(_("Payer Phone"), max_length=32, blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="pending")
    amount_total = models.DecimalField(max_digits=12, decimal_places=2)
    # Optional donation top-up that applies to the whole group
    donation_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    currency = models.CharField(max_length=8, default="SGD")
    reference = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    payment_verified = models.BooleanField(default=False)
    payment_verified_by = models.ForeignKey(
        to=settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    payment_verified_on = models.DateTimeField(null=True, blank=True)
    from apps.payment.models import get_payment_proof_path as _grp_payment_path

    payment_proof = models.ImageField(null=True, upload_to=_grp_payment_path)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"EVG-{self.id} {self.event.title} ({self.status})"

    def verify(self, user=None):
        """Mark group payment as verified and confirm all linked registrations/participants."""
        from django.utils import timezone

        if self.payment_verified:
            return True

        # Verify all child registrations (without sending individual emails)
        for reg in self.registrations.select_related("event", "participant").all():
            if not reg.payment_verified:
                reg.payment_verified = True
                reg.status = "paid"
                reg.payment_verified_by = user
                reg.payment_verified_on = timezone.now()
                reg.save()

                # Confirm the EventParticipant (clear cancelled bit)
                EventParticipant.objects.filter(
                    event=reg.event, participant=reg.participant
                ).update(is_confirmed=True, is_cancelled=False)

        self.payment_verified = True
        self.status = "paid"
        self.payment_verified_by = user
        self.payment_verified_on = timezone.now()
        self.save()

        # Send single group confirmation email to the payer
        from .utils import send_group_payment_confirmation_emails

        send_group_payment_confirmation_emails(self)

        return True

    @property
    def paid_for(self):
        """Return all Participants linked to this payment group."""
        return self.registrations.select_related("participant").values_list(
            "participant__first_name", "participant__last_name"
        )


class EventAllocation(models.Model):
    """
    A reserved pool of slots shared across every event in an :class:`EventGroup`,
    with its own price, per-registration cap and access gate.

    Example: 15 slots reserved for NParks volunteers across the six October Big
    Day sites, at $5 each, one ticket per registration, unlocked by an access
    code embedded in the group landing link.

    The pool is drained globally: a registration at *any* event in the group
    that quotes the access code consumes one slot, until ``total_slots`` is
    reached. This is the one constraint per-event capacity cannot express.
    """

    group = models.ForeignKey(
        EventGroup,
        on_delete=models.CASCADE,
        related_name="allocations",
        verbose_name=_("Event Group"),
    )
    code = models.SlugField(
        _("Code"),
        max_length=50,
        help_text=_("Machine slug for this allocation, e.g. 'nparks'."),
    )
    name = models.CharField(
        _("Name"),
        max_length=255,
        help_text=_("Human label shown to eligible registrants, e.g. 'NParks Volunteer'."),
    )
    total_slots = models.PositiveIntegerField(
        _("Total slots"),
        help_text=_("Size of the reserved pool, shared across the whole group."),
    )
    price_incl_tax = models.DecimalField(
        _("Price (incl tax)"), max_digits=12, decimal_places=2, default=0
    )
    max_qty_per_registration = models.PositiveIntegerField(
        _("Max quantity per registration"),
        default=1,
        help_text=_("Cap on tickets a single registration may book from this pool."),
    )
    access_code = models.CharField(
        _("Access code"),
        max_length=64,
        blank=True,
        help_text=_(
            "Code that unlocks this allocation (matched case-insensitively). "
            "Delivered via the group landing link; leave blank to disable the gate."
        ),
    )
    is_active = models.BooleanField(_("Active"), default=True)
    created_at = models.DateTimeField(_("Created At"), auto_now_add=True)
    updated_at = models.DateTimeField(_("Updated At"), auto_now=True)

    class Meta:
        ordering = ["group", "name"]
        unique_together = [("group", "code")]
        verbose_name = _("Event Allocation")
        verbose_name_plural = _("Event Allocations")

    def __str__(self):
        return f"{self.name} ({self.claimed}/{self.total_slots}) — {self.group.name}"

    @property
    def claimed(self):
        """Slots consumed so far: non-cancelled registrations across the group."""
        from django.db.models import Sum

        total = (
            self.registrations.exclude(status="cancelled")
            .aggregate(n=Sum("participant__quantity"))
            .get("n")
        )
        return int(total or 0)

    @property
    def remaining(self):
        return max(self.total_slots - self.claimed, 0)

    @classmethod
    def resolve(cls, event, access_code):
        """
        Return the active allocation on ``event``'s group matching ``access_code``,
        or ``None`` if the event has no group, the code is blank, or nothing matches.
        """
        code = (access_code or "").strip()
        group_id = getattr(event, "group_id", None)
        if not code or not group_id:
            return None
        return (
            cls.objects.filter(group_id=group_id, is_active=True)
            .filter(access_code__iexact=code)
            .first()
        )


class FollowupEmail(models.Model):
    """
    A one-off email composed in the console for an event group or a single
    event (exactly one of ``group`` / ``event`` is set). Each recipient is
    logged the moment their copy is sent, so a send that is cut off part way
    can be seen and resumed without emailing anyone twice.
    """

    group = models.ForeignKey(
        EventGroup, on_delete=models.CASCADE, related_name="followup_emails",
        null=True, blank=True,
    )
    event = models.ForeignKey(
        OrganizedEvent, on_delete=models.CASCADE, related_name="followup_emails",
        null=True, blank=True,
    )
    subject = models.CharField(_("Subject"), max_length=255)
    body = models.TextField(_("Body"))
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    created_at = models.DateTimeField(_("Created At"), auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.subject} ({self.group or self.event})"


class FollowupEmailRecipient(models.Model):
    followup = models.ForeignKey(
        FollowupEmail, on_delete=models.CASCADE, related_name="recipients"
    )
    event_participant = models.ForeignKey(
        EventParticipant, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    # Lower-cased; one copy per address per email.
    email = models.EmailField()
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sent_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["followup", "email"], name="unique_followup_recipient"),
        ]
