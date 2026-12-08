"""Billing API (plan §4 Phase 5): invoices, the unbilled picker, packages.

Org scoping + role checks follow the house pattern (org from the session's
profile; billing.view / billing.manage wired through the policy engine —
practitioners and front desk have no billing actions at all, so they see
403s by construction, plan §3 matrix). Money writes happen only through the
service layer; every one is audited in the same transaction.
"""

from __future__ import annotations

from django.db.models import Exists, OuterRef
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.policy import MethodActionPermission, get_org
from scheduling.models import AppointmentStatus

from . import services
from .models import Invoice, InvoiceLineItem, PackagePurchase
from .pdf import render_invoice_pdf
from .serializers import (
    CreateInvoiceSerializer,
    InvoiceDetailSerializer,
    InvoiceListSerializer,
    PackageSerializer,
    UnbilledSessionSerializer,
    UpdateInvoiceSerializer,
    VoidInvoiceSerializer,
)


def _invoices(request):
    """Org-scoped invoices with the canceled-session warning flag annotated
    (no N+1 on the list)."""
    canceled_line = InvoiceLineItem.objects.filter(
        invoice=OuterRef("pk"), active=True, appointment__status=AppointmentStatus.CANCELED
    )
    return (
        Invoice.objects.filter(org=get_org(request.user))
        .select_related("client")
        .annotate(has_canceled_sessions=Exists(canceled_line))
    )


def _invoice(request, pk):
    return get_object_or_404(_invoices(request), pk=pk)


class InvoiceListCreateView(APIView):
    required_actions = {"GET": ("billing.view",), "POST": ("billing.manage",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        queryset = _invoices(request)
        client_id = (request.query_params.get("client_id") or "").strip()
        if client_id.isdigit():
            queryset = queryset.filter(client_id=int(client_id))
        status_param = (request.query_params.get("status") or "").strip().upper()
        if status_param:
            queryset = queryset.filter(status=status_param)
        return Response(InvoiceListSerializer(queryset, many=True).data)

    def post(self, request):
        serializer = CreateInvoiceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        invoice = services.create_invoice(
            user=request.user,
            org=get_org(request.user),
            client_id=data["client_id"],
            currency=data["currency"],
            items=data["items"],
            due_date=data["due_date"],
            request=request,
        )
        return Response(
            InvoiceDetailSerializer(_invoice(request, invoice.pk)).data,
            status=status.HTTP_201_CREATED,
        )


class InvoiceDetailView(APIView):
    required_actions = {"GET": ("billing.view",), "PATCH": ("billing.manage",)}
    permission_classes = [MethodActionPermission]

    def get(self, request, pk):
        return Response(InvoiceDetailSerializer(_invoice(request, pk)).data)

    def patch(self, request, pk):
        invoice = _invoice(request, pk)
        serializer = UpdateInvoiceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        updated = services.update_draft(
            user=request.user,
            invoice=invoice,
            items=data.get("items"),
            due_date=data.get("due_date"),
            request=request,
        )
        return Response(InvoiceDetailSerializer(_invoice(request, updated.pk)).data)


class InvoiceIssueView(APIView):
    """POST — DRAFT → ISSUED, minting the gap-free number."""

    required_actions = {"POST": ("billing.manage",)}
    permission_classes = [MethodActionPermission]

    def post(self, request, pk):
        invoice = _invoice(request, pk)
        services.issue_invoice(user=request.user, invoice=invoice, request=request)
        return Response(InvoiceDetailSerializer(_invoice(request, pk)).data)


class InvoiceVoidView(APIView):
    """POST — DRAFT/ISSUED → VOID (reason required, audited)."""

    required_actions = {"POST": ("billing.manage",)}
    permission_classes = [MethodActionPermission]

    def post(self, request, pk):
        invoice = _invoice(request, pk)
        serializer = VoidInvoiceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.void_invoice(
            user=request.user,
            invoice=invoice,
            reason=serializer.validated_data["reason"],
            request=request,
        )
        return Response(InvoiceDetailSerializer(_invoice(request, pk)).data)


class UnbilledSessionsView(APIView):
    """GET — completed/no-show sessions with no active invoice line: the
    picker pool for building an invoice."""

    required_actions = {"GET": ("billing.view",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        client_id = (request.query_params.get("client_id") or "").strip()
        queryset = services.unbilled_sessions(
            get_org(request.user), int(client_id) if client_id.isdigit() else None
        ).prefetch_related("resource_bookings__resource")
        return Response(UnbilledSessionSerializer(queryset, many=True).data)


class PackageListView(APIView):
    required_actions = {"GET": ("billing.view",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        queryset = PackagePurchase.objects.filter(org=get_org(request.user)).select_related(
            "client"
        )
        client_id = (request.query_params.get("client_id") or "").strip()
        if client_id.isdigit():
            queryset = queryset.filter(client_id=int(client_id))
        return Response(PackageSerializer(queryset, many=True).data)


class InvoicePdfView(APIView):
    """GET — render the invoice PDF (WeasyPrint). Rendered synchronously: a
    one-page invoice is sub-second at solo-practice scale, and a direct
    stream beats a job+poll round-trip for the same bytes. If statement PDFs
    ever get heavy, the q2-job route remains additive."""

    required_actions = {"GET": ("billing.view",)}
    permission_classes = [MethodActionPermission]

    def get(self, request, pk):
        invoice = _invoice(request, pk)
        pdf = render_invoice_pdf(invoice)
        response = HttpResponse(pdf, content_type="application/pdf")
        label = invoice.number or "draft"
        response["Content-Disposition"] = f'attachment; filename="invoice-{label}.pdf"'
        return response
