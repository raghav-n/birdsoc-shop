from . import recorder


class ActivityMiddleware:
    """Tell the activity log whose request this is (see recorder.py)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        context = recorder.Context(request)
        token = recorder.current.set(context)
        try:
            response = self.get_response(request)
            recorder.note_request(context, response)
            return response
        finally:
            recorder.current.reset(token)
