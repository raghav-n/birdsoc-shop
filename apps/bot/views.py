"""The Telegram bot's way into the shop (see BOT_API.md)."""

import re

from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.activity import recorder

from .actions import ACTIONS, LOOKUPS
from .engine import Shop
from .signing import BotError, person_asking


class BotView(APIView):
    """Only a request signed for a linked member of staff gets further than this."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        request.user = person_asking(request._request)
        self.shop = Shop(request._request, request.user)
        if context := recorder.current.get():
            context.through = "bot"

    def body(self, request, *names):
        if not isinstance(request.data, dict) or set(request.data) - set(names):
            raise BotError(400, "bad_request", detail=f"Send an object with {', '.join(names)}")
        return request.data

    def find(self, calls, name):
        if name not in calls:
            raise BotError(404, "not_found")
        return calls[name]


def _key(data):
    key = data.get("key")
    if not isinstance(key, str) or not re.fullmatch(r"[\w-]{8,64}", key, re.ASCII):
        raise BotError(400, "bad_request", detail="key must be 8 to 64 letters, digits, - or _")
    return key


class CatalogueView(BotView):
    def get(self, request):
        return Response({
            "person": {"name": request.user.get_full_name() or request.user.email},
            "actions": [a.describe(self.shop.allowed(a)) for a in ACTIONS.values()],
            "lookups": [x.describe(self.shop.allowed(x)) for x in LOOKUPS.values()],
        })


class LookupView(BotView):
    def post(self, request, name):
        lookup = self.find(LOOKUPS, name)
        return Response({"found": self.shop.look_up(lookup, self.body(request, "input").get("input", {}))})


class PreviewView(BotView):
    def post(self, request, name):
        action = self.find(ACTIONS, name)
        return Response(self.shop.preview(action, self.body(request, "input").get("input", {})))


class RunView(BotView):
    def post(self, request, name):
        action = self.find(ACTIONS, name)
        data = self.body(request, "input", "stamp", "key")
        if not isinstance(data.get("stamp"), str):
            raise BotError(400, "bad_request", detail="stamp is needed: preview it first")
        return Response(self.shop.run(action, data.get("input", {}), data["stamp"], _key(data)))


class UndoView(BotView):
    def post(self, request):
        return Response(self.shop.undo(_key(self.body(request, "key"))))
