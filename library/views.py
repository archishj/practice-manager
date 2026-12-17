"""Library API: folders + PDF/video-link items.

House pattern throughout: org scoping from the session (never request input),
role checks via the policy engine (`library.view` / `library.manage`),
files streamed through authenticated views — there is no static route for
library files, same as client documents.
"""

from __future__ import annotations

from urllib.parse import quote

from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.policy import MethodActionPermission, get_org

from .models import ResourceFolder, ResourceItem, ResourceKind
from .serializers import (
    FolderSerializer,
    FolderWriteSerializer,
    ItemSerializer,
    ItemUpdateSerializer,
    LinkItemWriteSerializer,
    PdfUploadSerializer,
)


def _folder(request, pk=None):
    if pk is None:
        return ResourceFolder.objects.filter(org=get_org(request.user))
    return get_object_or_404(ResourceFolder, pk=pk, org=get_org(request.user))


def _item(request, pk):
    return get_object_or_404(ResourceItem, pk=pk, org=get_org(request.user))


class FolderListCreateView(APIView):
    required_actions = {"GET": ("library.view",), "POST": ("library.manage",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        queryset = _folder(request).prefetch_related("items")
        return Response(FolderSerializer(queryset, many=True).data)

    def post(self, request):
        serializer = FolderWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        name = serializer.validated_data["name"]
        if _folder(request).filter(name__iexact=name).exists():
            return Response(
                {"name": ["A folder with this name already exists."]}, status=400
            )
        folder = ResourceFolder.objects.create(
            org=get_org(request.user), name=name, created_by=request.user
        )
        return Response(FolderSerializer(folder).data, status=status.HTTP_201_CREATED)


class FolderDetailView(APIView):
    required_actions = {
        "PATCH": ("library.manage",),
        "DELETE": ("library.manage",),
    }
    permission_classes = [MethodActionPermission]

    def patch(self, request, pk):
        folder = _folder(request, pk)
        serializer = FolderWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        name = serializer.validated_data["name"]
        clash = _folder(request).filter(name__iexact=name).exclude(pk=folder.pk)
        if clash.exists():
            return Response({"name": ["A folder with this name already exists."]}, status=400)
        folder.name = name
        folder.save(update_fields=["name"])
        return Response(FolderSerializer(folder).data)

    def delete(self, request, pk):
        folder = _folder(request, pk)
        if folder.items.exists():
            return Response(
                {
                    "detail": "This folder still has items — move or delete them first "
                    "(nothing vanishes by accident)."
                },
                status=400,
            )
        folder.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ItemListCreateView(APIView):
    """GET ?folder_id= — items in a folder (or all). POST — add a video/web
    link item."""

    required_actions = {"GET": ("library.view",), "POST": ("library.manage",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        queryset = ResourceItem.objects.filter(org=get_org(request.user)).select_related("folder")
        folder_id = (request.query_params.get("folder_id") or "").strip()
        if folder_id.isdigit():
            queryset = queryset.filter(folder_id=int(folder_id))
        return Response(ItemSerializer(queryset, many=True).data)

    def post(self, request):
        serializer = LinkItemWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        folder = _folder(request, data["folder_id"])
        item = ResourceItem.objects.create(
            org=get_org(request.user),
            folder=folder,
            kind=ResourceKind.LINK,
            title=data["title"],
            description=data.get("description", ""),
            url=data["url"],
            created_by=request.user,
        )
        return Response(ItemSerializer(item).data, status=status.HTTP_201_CREATED)


class PdfUploadView(APIView):
    """POST (multipart) — add an uploaded PDF item."""

    parser_classes = [MultiPartParser, FormParser]
    required_actions = {"POST": ("library.manage",)}
    permission_classes = [MethodActionPermission]

    def post(self, request):
        serializer = PdfUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        folder = _folder(request, data["folder_id"])
        upload = data["file"]
        item = ResourceItem.objects.create(
            org=get_org(request.user),
            folder=folder,
            kind=ResourceKind.PDF,
            title=data["title"],
            description=data.get("description", ""),
            file=upload,
            original_filename=upload.name or "document.pdf",
            content_type=(upload.content_type or "")[:128],
            size=upload.size,
            created_by=request.user,
        )
        return Response(ItemSerializer(item).data, status=status.HTTP_201_CREATED)


class ItemDetailView(APIView):
    required_actions = {
        "PATCH": ("library.manage",),
        "DELETE": ("library.manage",),
    }
    permission_classes = [MethodActionPermission]

    def patch(self, request, pk):
        item = _item(request, pk)
        serializer = ItemUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if "folder_id" in data:
            item.folder = _folder(request, data["folder_id"])
        if "title" in data:
            item.title = data["title"]
        if "description" in data:
            item.description = data["description"]
        item.save()
        return Response(ItemSerializer(item).data)

    def delete(self, request, pk):
        item = _item(request, pk)
        if item.file:
            item.file.delete(save=False)  # the stored copy goes with the row
        item.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ItemFileView(APIView):
    """GET — stream a library PDF. Inline disposition opens the browser's
    own PDF viewer; same-origin session cookies ride along, and there is no
    static route — the global nosniff header keeps content honest."""

    required_actions = {"GET": ("library.view",)}
    permission_classes = [MethodActionPermission]

    def get(self, request, pk):
        item = _item(request, pk)
        if not item.file:
            return Response({"detail": "This item has no file."}, status=400)
        response = FileResponse(
            item.file.open("rb"),
            content_type=item.content_type or "application/pdf",
        )
        safe_name = quote((item.original_filename or "document.pdf").replace('"', ""))
        response["Content-Disposition"] = f"inline; filename*=UTF-8''{safe_name}"
        return response
