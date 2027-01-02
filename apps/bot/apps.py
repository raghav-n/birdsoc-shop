from django.apps import AppConfig


class BotConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.bot"
    verbose_name = "Telegram bot"

    def ready(self):
        from apps.util import outbox

        outbox.install()
