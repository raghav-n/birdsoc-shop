"""Who created an event and who last edited it, and what does not count as an edit."""
from __future__ import annotations

from unittest.mock import patch

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from oscar.core.loading import get_model
from rest_framework.test import APITestCase

from apps.api.tests.utils import auth_client, create_event, create_user
from apps.customer.models import Auth0Account

OrganizedEvent = get_model("event", "OrganizedEvent")
EventParticipant = get_model("event", "EventParticipant")
Participant = get_model("event", "Participant")

URL = "/api/v1/console/events"


class EventEditorTests(APITestCase):
    def sign_in(self, name):
        user = create_user(f"{name}@example.com", first_name=name, last_name="")
        user.groups.add(Group.objects.get_or_create(name="Events")[0])
        auth_client(self.client, email=user.email)
        return user

    def test_create_then_edit_by_someone_else(self):
        jeff = self.sign_in("Jeff")
        made = self.client.post(URL, {"title": "Walk", "start_date": timezone.now().isoformat()},
                                format="json").data
        self.assertEqual((made["created_by"], made["last_edited_by"]), ("Jeff", "Jeff"))
        event = OrganizedEvent.objects.get(pk=made["id"])
        self.assertLess(event.last_edited_at, event.created_at)

        mei = self.sign_in("Mei")
        got = self.client.patch(f"{URL}/{event.id}", {"registration_open": False}, format="json").data
        self.assertEqual((got["created_by"], got["last_edited_by"]), ("Jeff", "Mei"))
        event.refresh_from_db()
        self.assertEqual((event.created_by, event.last_edited_by), (jeff, mei))
        self.assertGreater(event.last_edited_at, event.created_at)

    def test_a_new_guide_link_is_an_edit_and_a_refused_change_is_not(self):
        user = self.sign_in("Mei")
        event = create_event()
        self.client.patch(f"{URL}/{event.id}", {"blog_url": "https://example.com"}, format="json")
        event.refresh_from_db()
        self.assertIsNone(event.last_edited_at)
        self.client.post(f"{URL}/{event.id}/regenerate-guide-token")
        event.refresh_from_db()
        self.assertEqual(event.last_edited_by, user)

    @override_settings(INTERNAL_API_TOKEN="t")
    def test_automatic_saves_and_signup_work_are_not_edits(self):
        self.sign_in("Mei")
        event = create_event(max_participants=1)
        event.signup_mode = "lottery"
        event.save()
        ep = EventParticipant.objects.create(
            event=event, is_lottery_pending=True,
            participant=Participant.objects.create(first_name="A", email="a@example.com"))
        for r in (
            self.client.post(f"{URL}/{event.id}/run-lottery-draw", {}, format="json"),
            self.client.post(f"{URL}/{event.id}/participants/{ep.id}/toggle-attendance"),
            self.client.put(f"/api/v1/events/{event.id}/blog-link",
                            {"url": "https://singaporebirds.com/a"}, format="json",
                            headers={"X-Internal-Token": "t"}),
        ):
            self.assertEqual(r.status_code, 200, r.data)
        call_command("send_lottery_result_emails")
        call_command("release_unpaid_slots")
        event.refresh_from_db()
        self.assertIsNotNone(event.lottery_drawn_at)
        self.assertEqual((event.last_edited_by, event.last_edited_at), (None, None))

    def test_the_event_outlives_the_account(self):
        user = create_user("gone@example.com")
        event = create_event()
        event.created_by = user
        event.save()
        user.delete()
        event.refresh_from_db()
        self.assertIsNone(event.created_by)

    def test_the_old_dashboard_counts_too(self):
        user = create_user("super@example.com")
        user.is_staff = user.is_superuser = True
        user.save()
        self.client.force_login(user)
        form = {"title": "Walk", "start_date": "2027-02-01 08:00", "price_incl_tax": "0",
                "currency": "SGD"}
        r = self.client.post("/dashboard/events/create/", form)
        self.assertEqual(r.status_code, 302)
        event = OrganizedEvent.objects.get(title="Walk")
        self.assertEqual((event.created_by, event.last_edited_by), (user, user))
        before = event.last_edited_at
        self.client.post(f"/dashboard/events/{event.id}/update/", {**form, "title": "Walk 2"})
        event.refresh_from_db()
        self.assertEqual(event.title, "Walk 2")
        self.assertGreater(event.last_edited_at, before)


class Auth0SignInTests(TestCase):
    def sign_in(self, email, sub, verified=True):
        session = self.client.session
        session["auth0_state"] = "s"
        session.save()
        with patch("shop.views.oauth.auth0.authorize_access_token",
                   return_value={"userinfo": {"email": email, "sub": sub, "email_verified": verified}}):
            return self.client.get("/dashboard/callback/?state=s")

    def test_staff_sub_is_kept_and_follows_the_latest_login(self):
        staff = create_user("staff@example.com")
        staff.is_staff = True
        staff.save()
        create_user("buyer@example.com")
        self.sign_in("staff@example.com", "auth0|1")
        self.sign_in("staff@example.com", "google-oauth2|2")
        self.sign_in("buyer@example.com", "auth0|3")
        self.sign_in("staff@example.com", "auth0|4", verified=False)
        self.assertEqual(list(Auth0Account.objects.values_list("user", "sub")),
                         [(staff.id, "google-oauth2|2")])
