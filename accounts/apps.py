from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "accounts"
    verbose_name = "Accounts & Staff"

    def ready(self) -> None:
        from . import signals  # noqa: F401  (registers profile signal receivers)
