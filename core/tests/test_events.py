"""In-process event bus — handler errors must never break the publisher."""

from core import events


def test_publish_calls_subscriber():
    seen: list[dict] = []
    events.subscribe("test.event", lambda payload: seen.append(payload))
    try:
        events.publish("test.event", appointment_id=1, reason="no-show")
        assert seen == [{"appointment_id": 1, "reason": "no-show"}]
    finally:
        events.reset_for_tests()


def test_handler_errors_do_not_propagate():
    def boom(payload):
        raise RuntimeError("handler bug")

    events.subscribe("test.event", boom)
    try:
        events.publish("test.event")  # must not raise
    finally:
        events.reset_for_tests()


def test_events_without_subscribers_are_noops():
    events.publish("nobody.listening", x=1)
    events.reset_for_tests()
