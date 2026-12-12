"""Clients API (plan §4 Phase 2): CRUD + search + soft-archive + documents.

Every route is org-scoped (org comes from the session's profile, never from
request input) and role-checked via the policy engine. Responses go through
role-scoped serializers, so low-privilege roles never even receive fields
they must not see. Sensitive reads (profile detail, document download) write
audit entries.
"""

from __future__ import annotations

from urllib.parse import quote

from django.db.models import Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.policy import MethodActionPermission, can, get_org
from audit.models import Action
from audit.services import audit

from .models import Client, ClientDocument, DocumentKind
from .serializers import (
    ClientBillingSerializer,
    ClientContactSerializer,
    ClientFullSerializer,
    ClientWriteSerializer,
    DocumentSerializer,
    DocumentUploadSerializer,
)

# Any role that may look at clients in some form (plan §3 matrix)
CLIENT_VIEW_ACTIONS = ("clients.view", "clients.view_billing", "clients.view_profile")


def serializer_for_role(user):
    """Pick the response serializer for this user's role (plan §3)."""
    if can(user, "clients.manage"):
        return ClientFullSerializer
    if can(user, "clients.view_billing"):
        return ClientBillingSerializer
    return ClientContactSerializer


def _client(request, **filters):
    return get_object_or_404(Client, org=get_org(request.user), **filters)


class ClientListCreateView(APIView):
    required_actions = {
        "GET": CLIENT_VIEW_ACTIONS,
        "POST": ("clients.manage",),
    }
    permission_classes = [MethodActionPermission]

    def get(self, request):
        queryset = Client.objects.for_org(get_org(request.user))

        search = (request.query_params.get("q") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(first_name__icontains=search)
                | Q(last_name__icontains=search)
                | Q(phone__icontains=search)
                | Q(email__icontains=search)
            )

        archived = (request.query_params.get("archived") or "").strip().lower()
        if archived == "only":
            queryset = queryset.filter(archived_at__isnull=False)
        elif archived != "include":
            queryset = queryset.filter(archived_at__isnull=True)

        serializer = serializer_for_role(request.user)
        return Response(serializer(queryset, many=True).data)

    def post(self, request):
        serializer = ClientWriteSerializer(
            data=request.data, context={"org": get_org(request.user)}
        )
        serializer.is_valid(raise_exception=True)
        client = serializer.save(org=get_org(request.user))
        audit(
            Action.CLIENT_CREATED,
            request=request,
            actor=request.user,
            org=client.org,
            entity_type="client",
            entity_id=client.pk,
        )
        return Response(ClientFullSerializer(client).data, status=status.HTTP_201_CREATED)


class ClientDetailView(APIView):
    required_actions = {
        "GET": CLIENT_VIEW_ACTIONS,
        "PATCH": ("clients.manage",),
        "PUT": ("clients.manage",),
    }
    permission_classes = [MethodActionPermission]

    def get(self, request, pk):
        client = _client(request, pk=pk)
        # PII read — audited (plan §3)
        audit(
            Action.CLIENT_PROFILE_VIEWED,
            request=request,
            actor=request.user,
            org=client.org,
            entity_type="client",
            entity_id=client.pk,
        )
        return Response(serializer_for_role(request.user)(client).data)

    def patch(self, request, pk):
        client = _client(request, pk=pk)
        serializer = ClientWriteSerializer(
            client, data=request.data, partial=True, context={"org": get_org(request.user)}
        )
        serializer.is_valid(raise_exception=True)
        client = serializer.save()
        audit(
            Action.CLIENT_UPDATED,
            request=request,
            actor=request.user,
            org=client.org,
            entity_type="client",
            entity_id=client.pk,
        )
        return Response(ClientFullSerializer(client).data)


class ClientArchiveView(APIView):
    required_actions = {"POST": ("clients.manage",)}
    permission_classes = [MethodActionPermission]

    def post(self, request, pk):
        client = _client(request, pk=pk)
        if client.archived_at:
            return Response({"detail": "Client is already archived."}, status=400)
        client.archived_at = timezone.now()
        client.save(update_fields=["archived_at", "updated_at"])
        audit(
            Action.CLIENT_ARCHIVED,
            request=request,
            actor=request.user,
            org=client.org,
            entity_type="client",
            entity_id=client.pk,
        )
        return Response(ClientFullSerializer(client).data)


class ClientUnarchiveView(APIView):
    required_actions = {"POST": ("clients.manage",)}
    permission_classes = [MethodActionPermission]

    def post(self, request, pk):
        client = _client(request, pk=pk)
        if not client.archived_at:
            return Response({"detail": "Client is not archived."}, status=400)
        client.archived_at = None
        client.save(update_fields=["archived_at", "updated_at"])
        audit(
            Action.CLIENT_UNARCHIVED,
            request=request,
            actor=request.user,
            org=client.org,
            entity_type="client",
            entity_id=client.pk,
        )
        return Response(ClientFullSerializer(client).data)


class DocumentListCreateView(APIView):
    parser_classes = [MultiPartParser, FormParser]
    required_actions = {
        "GET": ("documents.view",),
        "POST": ("documents.manage",),
    }
    permission_classes = [MethodActionPermission]

    def get(self, request, client_pk):
        client = _client(request, pk=client_pk)
        return Response(DocumentSerializer(client.documents.all(), many=True).data)

    def post(self, request, client_pk):
        client = _client(request, pk=client_pk)
        serializer = DocumentUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        upload = serializer.validated_data["file"]
        document = ClientDocument.objects.create(
            client=client,
            kind=serializer.validated_data.get("kind", DocumentKind.OTHER),
            file=upload,
            original_filename=upload.name or "unnamed",
            content_type=(upload.content_type or "")[:128],
            size=upload.size,
            uploaded_by=request.user,
        )
        audit(
            Action.DOC_UPLOADED,
            request=request,
            actor=request.user,
            org=client.org,
            entity_type="client_document",
            entity_id=document.pk,
        )
        return Response(DocumentSerializer(document).data, status=status.HTTP_201_CREATED)


class DocumentDownloadView(APIView):
    """Streams a file through Django — there is no static URL for it (plan §3).

    Every download is authenticated, role-checked, and audited with the
    requester's IP. Content-Disposition forces a download and the global
    nosniff header keeps an upload from ever executing in the browser.
    """

    required_actions = {"GET": ("documents.view",)}
    permission_classes = [MethodActionPermission]

    def get(self, request, client_pk, pk):
        client = _client(request, pk=client_pk)
        document = get_object_or_404(ClientDocument, pk=pk, client=client)
        audit(
            Action.DOC_VIEWED,
            request=request,
            actor=request.user,
            org=client.org,
            entity_type="client_document",
            entity_id=document.pk,
        )
        response = FileResponse(
            document.file.open("rb"),
            content_type=document.content_type or "application/octet-stream",
        )
        safe_name = quote((document.original_filename or "document").replace('"', ""))
        response["Content-Disposition"] = f"attachment; filename*=UTF-8''{safe_name}"
        return response
