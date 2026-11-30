"""Role-scoped note serializers (plan §3): NOTE CONTENT IS A FIELD ON THE
DETAIL SERIALIZER ONLY. The meta serializer has no content field at all, so an
auditor payload can never carry clinical text — not hidden in the UI, absent
from the data. Which serializer a response uses is decided by the object-level
read rules in services/views, never by the client.
"""

from __future__ import annotations

from rest_framework import serializers

from .models import NoteTemplate, SessionNote

MAX_NOTE_CHARS = 50_000


class NoteMetaSerializer(serializers.ModelSerializer):
    """Auditor-safe metadata: exists / status / who / when — no content."""

    author_name = serializers.CharField(source="author.username", read_only=True)
    signed_by_name = serializers.CharField(source="signed_by.username", read_only=True)
    addendum_count = serializers.SerializerMethodField()

    class Meta:
        model = SessionNote
        fields = (
            "id",
            "appointment_id",
            "client_id",
            "author_name",
            "status",
            "template",
            "version",
            "signed_at",
            "signed_by_name",
            "addendum_count",
            "created_at",
            "updated_at",
        )

    def get_addendum_count(self, obj) -> int:
        # views prefetch addenda, so this walks the cache, not the database
        return len(obj.addenda.all())


class NoteDetailSerializer(NoteMetaSerializer):
    """Author / break-glass view: metadata plus decrypted content and addenda."""

    content = serializers.SerializerMethodField()
    addenda = serializers.SerializerMethodField()

    class Meta(NoteMetaSerializer.Meta):
        fields = NoteMetaSerializer.Meta.fields + ("content", "addenda")

    def get_content(self, obj) -> str:
        return obj.content

    def get_addenda(self, obj) -> list[dict]:
        return [
            {
                "id": addendum.pk,
                "author_name": addendum.author.username,
                "content": addendum.content,
                "created_at": addendum.created_at,
            }
            for addendum in obj.addenda.all()
        ]


class NoteListSerializer(serializers.ModelSerializer):
    """Worklist rows for the Session Notes tab: metadata plus appointment
    context (client, session time). Content is NEVER part of list payloads —
    opening a note goes through the audited appointment-scoped read."""

    author_name = serializers.CharField(source="author.username", read_only=True)
    client_name = serializers.CharField(source="client.display_name", read_only=True)
    appointment_start_at = serializers.DateTimeField(
        source="appointment.start_at", read_only=True
    )
    appointment_status = serializers.CharField(
        source="appointment.status", read_only=True
    )
    addendum_count = serializers.SerializerMethodField()

    class Meta:
        model = SessionNote
        fields = (
            "id",
            "appointment_id",
            "client_id",
            "client_name",
            "appointment_start_at",
            "appointment_status",
            "author_name",
            "status",
            "template",
            "version",
            "addendum_count",
            "created_at",
            "updated_at",
        )

    def get_addendum_count(self, obj) -> int:
        return len(obj.addenda.all())


class NoteCreateSerializer(serializers.Serializer):
    template = serializers.ChoiceField(
        choices=NoteTemplate.choices, required=False, default=NoteTemplate.SOAP
    )
    # content is opaque to the backend (SOAP = JSON the UI composes; free-form
    # = plain text) — it is only ever stored encrypted, never validated further
    content = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=MAX_NOTE_CHARS
    )


class NoteUpdateSerializer(serializers.Serializer):
    version = serializers.IntegerField(min_value=0)
    content = serializers.CharField(allow_blank=True, max_length=MAX_NOTE_CHARS)
    template = serializers.ChoiceField(
        choices=NoteTemplate.choices, required=False, default=None, allow_null=True
    )


class AddendumCreateSerializer(serializers.Serializer):
    content = serializers.CharField(allow_blank=False, max_length=MAX_NOTE_CHARS)
