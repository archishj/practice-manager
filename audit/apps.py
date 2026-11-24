from django.apps import AppConfig


class AuditConfig(AppConfig):
    name = "audit"
    verbose_name = "Audit Trail"

    def ready(self) -> None:
        from . import signals  # noqa: F401  (registers auth event receivers)
