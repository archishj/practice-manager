"""PHI file storage seam (plan §2/§3).

Local filesystem now; swap to django-storages S3 (private bucket, SSE-KMS)
at AWS time via settings only. ``base_url`` is deliberately ``None`` so no
code path can ever generate a public URL for these files — reads go through
authenticated, audited views (Phase 2 wires those for client documents).
"""

from __future__ import annotations

from django.conf import settings
from django.core.files.storage import FileSystemStorage


class PrivateMediaStorage(FileSystemStorage):
    def __init__(self, *args, **kwargs) -> None:
        kwargs.setdefault("location", str(settings.PRIVATE_MEDIA_ROOT))
        kwargs.setdefault("base_url", None)
        super().__init__(*args, **kwargs)
