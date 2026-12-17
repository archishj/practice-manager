"""Library serializers. Same shape rules as client documents: size cap and
PDF-only validation live on the upload field, so nothing oversized or
non-PDF ever reaches storage."""

from __future__ import annotations

from rest_framework import serializers

from .models import ResourceFolder, ResourceItem

MAX_PDF_BYTES = 20 * 1024 * 1024


class FolderSerializer(serializers.ModelSerializer):
    item_count = serializers.SerializerMethodField()

    class Meta:
        model = ResourceFolder
        fields = ("id", "name", "item_count", "created_at")

    def get_item_count(self, obj) -> int:
        # views prefetch items, so this walks the cache, not the database
        return len(obj.items.all())


class FolderWriteSerializer(serializers.Serializer):
    name = serializers.CharField(required=True, allow_blank=False, max_length=100)


class ItemSerializer(serializers.ModelSerializer):
    folder_id = serializers.IntegerField(read_only=True)
    folder_name = serializers.CharField(source="folder.name", read_only=True)

    class Meta:
        model = ResourceItem
        fields = (
            "id",
            "folder_id",
            "folder_name",
            "kind",
            "title",
            "description",
            "url",
            "original_filename",
            "content_type",
            "size",
            "created_at",
        )


class LinkItemWriteSerializer(serializers.Serializer):
    folder_id = serializers.IntegerField()
    title = serializers.CharField(required=True, allow_blank=False, max_length=255)
    description = serializers.CharField(required=False, allow_blank=True, max_length=500)
    url = serializers.URLField(required=True)


class ItemUpdateSerializer(serializers.Serializer):
    """Move between folders or edit metadata (files never change)."""

    title = serializers.CharField(required=False, allow_blank=False, max_length=255)
    description = serializers.CharField(required=False, allow_blank=True, max_length=500)
    folder_id = serializers.IntegerField(required=False)


class PdfUploadSerializer(serializers.Serializer):
    folder_id = serializers.IntegerField()
    title = serializers.CharField(required=True, allow_blank=False, max_length=255)
    description = serializers.CharField(required=False, allow_blank=True, max_length=500)
    file = serializers.FileField(required=True)

    def validate_file(self, file):
        if file.size > MAX_PDF_BYTES:
            raise serializers.ValidationError("File exceeds the 20 MB limit.")
        name = (file.name or "").lower()
        if not name.endswith(".pdf"):
            raise serializers.ValidationError("Only PDF files are accepted in the library.")
        return file
