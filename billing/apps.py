from django.apps import AppConfig


class BillingConfig(AppConfig):
    name = "billing"
    verbose_name = "Billing & Payments"

    def ready(self) -> None:
        # Billing listens to scheduling events (plan §1 rule 4: modules never
        # import each other — the bus is the only channel). Nothing cascades
        # silently on appointment.canceled: the handler only logs, and the
        # user-facing warning is read-time state on the invoice itself.
        from core import events

        from . import listeners

        events.subscribe("appointment.canceled", listeners.on_appointment_canceled)
