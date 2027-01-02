"""Superuser-only API for managing console group membership.

Lets a superuser assign users to the console access groups (Merch Sales,
Merch Management, Events). Superuser status itself is not editable here — it
stays managed via the Django admin.
"""
import re

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db.models import Q
from rest_framework import status, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.activity.recorder import record
from apps.api.permissions import CONSOLE_GROUPS, IsSuperuser
from apps.api.serializers import UserSerializer
from apps.customer.models import Auth0Account

User = get_user_model()


def _serialize_user(user):
    link = getattr(user, "auth0_account", None)
    return {**UserSerializer(user).data, "bot_link": link.sub if link else None}


class ConsoleUsersViewSet(viewsets.ViewSet):
    """List console users and edit their console group membership."""

    permission_classes = [IsSuperuser]

    def list(self, request):
        search = (request.query_params.get("search") or "").strip()
        qs = User.objects.all().select_related("auth0_account").prefetch_related("groups").order_by("email")
        if search:
            qs = qs.filter(
                Q(email__icontains=search)
                | Q(first_name__icontains=search)
                | Q(last_name__icontains=search)
            )
        else:
            # Default view: current console members only (anyone with a console
            # group or staff access), so the list is useful without searching.
            qs = qs.filter(
                Q(groups__name__in=CONSOLE_GROUPS) | Q(is_staff=True)
            ).distinct()
        return Response([_serialize_user(u) for u in qs[:100]])

    def partial_update(self, request, pk=None):
        try:
            user = User.objects.get(pk=pk)
        except User.DoesNotExist:
            return Response(
                {"detail": "User not found"}, status=status.HTTP_404_NOT_FOUND
            )

        requested = request.data.get("groups")
        if not isinstance(requested, list):
            return Response(
                {"detail": "groups must be a list of group names"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        invalid = [name for name in requested if name not in CONSOLE_GROUPS]
        if invalid:
            return Response(
                {"detail": f"Unknown group(s): {', '.join(map(str, invalid))}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Reconcile only the managed console groups; leave other groups alone.
        for name in CONSOLE_GROUPS:
            group, _ = Group.objects.get_or_create(name=name)
            if name in requested:
                user.groups.add(group)
            else:
                user.groups.remove(group)

        # Auto-manage console access: any console group implies is_staff.
        # Never downgrade a superuser.
        has_console_group = user.groups.filter(name__in=CONSOLE_GROUPS).exists()
        desired_staff = bool(has_console_group or user.is_superuser)
        if user.is_staff != desired_staff:
            user.is_staff = desired_staff
            user.save(update_fields=["is_staff"])

        return Response(_serialize_user(user))


class ConsoleUserBotLinkView(APIView):
    """Which person at singaporebirds.com a staff account belongs to, so that the
    Telegram bot can act for it. ``{"sub": "auth0|..."}``, or null for nobody.

    Not among the bot's own actions: it has to be done signed in to the console."""

    permission_classes = [IsSuperuser]

    def put(self, request, user_id):
        user = User.objects.filter(pk=user_id).first()
        if user is None:
            return Response({"detail": "User not found"}, status=status.HTTP_404_NOT_FOUND)
        sub = request.data.get("sub") or None
        if sub is not None and not (
            isinstance(sub, str) and re.fullmatch(r"[\w-]+\|[\w.|-]{1,200}", sub)
        ):
            return Response(
                {"detail": "That isn't an Auth0 id, such as auth0|5f7c8ec7c33c6c004bbafe82"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if sub and not (user.is_active and user.is_staff):
            return Response(
                {"detail": "Only an active staff account can be linked"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        held = Auth0Account.objects.filter(sub=sub).exclude(user=user).select_related("user").first()
        if sub and held:
            return Response(
                {"detail": f"This person is already linked to {held.user.email}"},
                status=status.HTTP_409_CONFLICT,
            )
        before = Auth0Account.objects.filter(user=user).values_list("sub", flat=True).first()
        link, _ = Auth0Account.objects.update_or_create(
            user=user, defaults={"sub": sub, "linked_by": request.user, "by_hand": True})
        if before != sub:
            record("linked to the bot" if sub else "unlinked from the bot", user)
        user.auth0_account = link
        return Response(_serialize_user(user))
