from django.apps import AppConfig


class GoogleSyncConfig(AppConfig):
    name = "google_sync"
    verbose_name = "Google Calendar sync"

    def ready(self) -> None:
        from . import signals  # noqa: F401  (registers mirror receivers)
