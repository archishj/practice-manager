"""Billing API (plan §4 Phase 5): invoices, the unbilled picker, packages.

Org scoping + role checks follow the house pattern (org from the session's
profile; billing.view / billing.manage wired through the policy engine —
practitioners and front desk have no billing actions at all, so they see
403s by construction, plan §3 matrix). Money writes happen only through the
service layer; every one is audited in the same transaction.
"""

from __future__ import annotations

from datetime import timedelta

from django.db.models import Count, Exists, OuterRef, Sum
from django.db.models.functions import TruncMonth, TruncWeek
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone as dj_timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.policy import MethodActionPermission, get_org
from clients.models import Client
from core.models import Currency
from core.money import from_cents, to_cents
from scheduling.models import AppointmentStatus

from . import payments as payment_services
from . import services
from .models import (
    BankStatement,
    Invoice,
    InvoiceLineItem,
    InvoiceStatus,
    LedgerEntry,
    MatchStatus,
    PackagePurchase,
    Payment,
    PaymentMethod,
    StatementEntry,
)
from .pdf import render_invoice_pdf
from .serializers import (
    BankStatementSerializer,
    CreateInvoiceSerializer,
    InvoiceDetailSerializer,
    InvoiceListSerializer,
    LedgerEntrySerializer,
    PackageSerializer,
    PaymentSerializer,
    StatementEntrySerializer,
    UnbilledSessionSerializer,
    UpdateInvoiceSerializer,
    VoidInvoiceSerializer,
)
from .statements import import_statement, rescan_open_entries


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


# --------------------------------------------------------------------------- #
# Phase 6 — statements, review queue, payments, ledger, analytics
# --------------------------------------------------------------------------- #


class StatementListCreateView(APIView):
    """Upload a bank statement (.xls/.xlsx). The parser is layout-general:
    metadata above the table is preserved, columns are found by keyword."""

    parser_classes = [MultiPartParser, FormParser]
    required_actions = {"GET": ("billing.view",), "POST": ("billing.manage",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        queryset = BankStatement.objects.filter(org=get_org(request.user)).select_related(
            "uploaded_by"
        )
        return Response(BankStatementSerializer(queryset, many=True).data)

    def post(self, request):
        uploaded = request.FILES.get("file")
        if uploaded is None:
            return Response({"file": ["Choose a statement file (.xls/.xlsx)."]}, status=400)
        currency = (request.data.get("currency") or "INR").upper()
        if currency not in Currency.values:
            return Response({"currency": ["Unsupported currency."]}, status=400)
        statement, summary = import_statement(
            user=request.user,
            org=get_org(request.user),
            uploaded_file=uploaded,
            currency=currency,
            request=request,
        )
        return Response(
            {
                "statement": BankStatementSerializer(statement).data,
                "summary": summary,
            },
            status=status.HTTP_201_CREATED,
        )


class StatementEntriesView(APIView):
    """The review queue: entries filtered by match status (default: the
    open UNMATCHED + SUGGESTED items needing a decision)."""

    required_actions = {"GET": ("billing.view",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        org = get_org(request.user)
        queryset = StatementEntry.objects.filter(statement__org=org).select_related(
            "suggested_client", "payment__client"
        )
        status_param = (request.query_params.get("status") or "").strip().upper()
        if status_param:
            queryset = queryset.filter(match_status=status_param)
        else:
            queryset = queryset.filter(
                match_status__in=[MatchStatus.UNMATCHED, MatchStatus.SUGGESTED]
            )
        statement_id = (request.query_params.get("statement_id") or "").strip()
        if statement_id.isdigit():
            queryset = queryset.filter(statement_id=int(statement_id))
        return Response(StatementEntrySerializer(queryset, many=True).data)


class EntryLinkView(APIView):
    """POST {client_id} — confirm a suggestion / link an unmatched entry /
    re-link an already-matched one (ledger corrections, audited)."""

    required_actions = {"POST": ("billing.manage",)}
    permission_classes = [MethodActionPermission]

    def post(self, request, pk):
        org = get_org(request.user)
        entry = get_object_or_404(StatementEntry, pk=pk, statement__org=org)
        client = get_object_or_404(Client, pk=request.data.get("client_id"), org=org)

        if entry.payment is not None:
            payment = payment_services.relink_statement_entry(
                user=request.user, entry=entry, client=client, request=request
            )
            return Response(PaymentSerializer(payment).data)

        if entry.amount_minor <= 0:
            return Response({"detail": "Nothing to record on this entry."}, status=400)
        from datetime import datetime
        from datetime import time as dt_time

        received_at = dj_timezone.make_aware(
            datetime.combine(entry.date, dt_time(12, 0))
        )
        payment = payment_services.record_payment(
            user=request.user,
            org=org,
            client=client,
            amount_minor=entry.amount_minor,
            currency=entry.currency,
            method="UPI",
            received_at=received_at,
            reference_no=entry.upi_reference_no,
            statement_entry=entry,
            request=request,
        )
        # the user's decision is the event here, not just "payment recorded"
        from audit.models import Action
        from audit.services import audit as audit_write

        audit_write(
            Action.PAYMENT_LINKED,
            request=request,
            actor=request.user,
            org=org,
            entity_type="statement_entry",
            entity_id=entry.pk,
        )
        return Response(PaymentSerializer(payment).data, status=status.HTTP_201_CREATED)


class EntryIgnoreView(APIView):
    required_actions = {"POST": ("billing.manage",)}
    permission_classes = [MethodActionPermission]

    def post(self, request, pk):
        org = get_org(request.user)
        entry = get_object_or_404(StatementEntry, pk=pk, statement__org=org)
        if entry.payment is not None:
            return Response(
                {"detail": "This entry already has a payment — re-link instead."},
                status=400,
            )
        StatementEntry.objects.filter(pk=entry.pk).update(match_status=MatchStatus.IGNORED)
        from audit.models import Action
        from audit.services import audit as audit_write

        audit_write(
            Action.PAYMENT_IGNORED,
            request=request,
            actor=request.user,
            org=org,
            entity_type="statement_entry",
            entity_id=entry.pk,
        )
        return Response(StatementEntrySerializer(
            StatementEntry.objects.select_related(
                "suggested_client", "payment__client"
            ).get(pk=entry.pk)
        ).data)


class PaymentListCreateView(APIView):
    """GET ?client_id= — the per-client payment index. POST — manual payment
    (cash/card/cheque; also the route for non-statement UPI)."""

    required_actions = {"GET": ("billing.view",), "POST": ("billing.manage",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        queryset = Payment.objects.filter(org=get_org(request.user)).select_related("client")
        client_id = (request.query_params.get("client_id") or "").strip()
        if client_id.isdigit():
            queryset = queryset.filter(client_id=int(client_id))
        queryset = queryset.prefetch_related("allocations__invoice", "refunds")
        return Response(PaymentSerializer(queryset, many=True).data)

    def post(self, request):
        org = get_org(request.user)
        client_id = request.data.get("client_id")
        client = get_object_or_404(Client, pk=client_id, org=org)
        amount_minor = request.data.get("amount_minor")
        method = (request.data.get("method") or "").upper()
        currency = (request.data.get("currency") or client.default_currency).upper()
        received_at = parse_datetime(request.data.get("received_at") or "")
        if (
            not isinstance(amount_minor, int)
            or amount_minor <= 0
            or method not in PaymentMethod.values
            or currency not in Currency.values
            or received_at is None
        ):
            return Response(
                {"detail": "amount_minor, method, currency and received_at are required."},
                status=400,
            )
        payment = payment_services.record_payment(
            user=request.user,
            org=org,
            client=client,
            amount_minor=amount_minor,
            currency=currency,
            method=method,
            received_at=received_at,
            reference_no=str(request.data.get("reference_no") or ""),
            request=request,
        )
        return Response(PaymentSerializer(payment).data, status=status.HTTP_201_CREATED)


class PaymentAllocateView(APIView):
    """POST {allocations: [{invoice_id, amount_minor}]} — settle charges.
    The ₹3,000-across-two-invoices split is just two rows here."""

    required_actions = {"POST": ("billing.manage",)}
    permission_classes = [MethodActionPermission]

    def post(self, request, pk):
        org = get_org(request.user)
        payment = get_object_or_404(Payment, pk=pk, org=org)
        raw = request.data.get("allocations")
        if not isinstance(raw, list) or not raw:
            return Response({"allocations": ["Provide at least one allocation."]}, status=400)
        specs = []
        for row in raw:
            invoice_id, amount = row.get("invoice_id"), row.get("amount_minor")
            if not isinstance(invoice_id, int) or not isinstance(amount, int) or amount <= 0:
                return Response(
                    {"allocations": ["Each row needs invoice_id and a positive amount_minor."]},
                    status=400,
                )
            specs.append((invoice_id, amount))
        payment_services.allocate_payment(
            user=request.user, payment=payment, allocations=specs, request=request
        )
        return Response(
            PaymentSerializer(
                Payment.objects.prefetch_related("allocations__invoice", "refunds").get(pk=pk)
            ).data
        )


class PaymentRefundView(APIView):
    required_actions = {"POST": ("billing.manage",)}
    permission_classes = [MethodActionPermission]

    def post(self, request, pk):
        org = get_org(request.user)
        payment = get_object_or_404(Payment, pk=pk, org=org)
        amount_minor = request.data.get("amount_minor")
        if not isinstance(amount_minor, int) or amount_minor <= 0:
            return Response({"amount_minor": ["A positive amount is required."]}, status=400)
        allocation_id = request.data.get("allocation_id")
        payment_services.refund_payment(
            user=request.user,
            payment=payment,
            amount_minor=amount_minor,
            reason=str(request.data.get("reason") or ""),
            allocation_id=allocation_id if isinstance(allocation_id, int) else None,
            request=request,
        )
        return Response(
            PaymentSerializer(
                Payment.objects.prefetch_related("allocations__invoice", "refunds").get(pk=pk)
            ).data
        )


class LedgerView(APIView):
    """GET ?client_id= — the per-client money statement: append-only entries
    with a running balance per currency, plus the credit/covered summary."""

    required_actions = {"GET": ("billing.view",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        org = get_org(request.user)
        queryset = (
            LedgerEntry.objects.filter(org=org)
            .select_related("client", "invoice")
            .order_by("entry_date", "id")
        )
        client_id = (request.query_params.get("client_id") or "").strip()
        client = None
        if client_id.isdigit():
            client = get_object_or_404(Client, pk=int(client_id), org=org)
            queryset = queryset.filter(client=client)

        entries = list(queryset)
        balances: dict[str, int] = {}
        data = []
        for entry in entries:
            balances[entry.currency] = balances.get(entry.currency, 0) + entry.amount_minor
            serialized = LedgerEntrySerializer(entry).data
            serialized["running_balance_minor"] = balances[entry.currency]
            data.append(serialized)

        summary = None
        if client is not None:
            summary = payment_services.client_money_summary(org, client)
        return Response(
            {
                "entries": data,
                "closing_balances": balances,
                "summary": summary,
            }
        )


class ReconciliationView(APIView):
    """The tie-out: ledger PAYMENT/REFUND sums equal the Payment/Refund
    tables per currency, plus the review-queue size."""

    required_actions = {"GET": ("billing.view",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        return Response(payment_services.reconciliation_summary(get_org(request.user)))


class AnalyticsView(APIView):
    """Money-in series (week/month), outstanding balances, method mix —
    the read-side aggregates behind the Billing → Analytics tab."""

    required_actions = {"GET": ("billing.view",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        org = get_org(request.user)
        months = min(int(request.query_params.get("months") or 12), 60)
        requested = request.query_params.get("group_by") or "month"
        group_by = "week" if requested == "week" else "month"
        cutoff = dj_timezone.now() - timedelta(days=31 * months)

        trunc = TruncWeek if group_by == "week" else TruncMonth
        series: dict[str, dict] = {}
        for row in (
            Payment.objects.filter(org=org, received_at__gte=cutoff)
            .annotate(period=trunc("received_at"))
            .values("period", "currency")
            .annotate(total=Sum("amount_minor"), count=Count("id"))
            .order_by("period")
        ):
            key = row["period"].date().isoformat()
            bucket = series.setdefault(
                key, {"period": key, "inr_minor": 0, "usd_minor": 0, "count": 0}
            )
            if row["currency"] == Currency.USD:
                bucket["usd_minor"] += row["total"] or 0
            else:
                bucket["inr_minor"] += row["total"] or 0
            bucket["count"] += row["count"]

        outstanding: dict[tuple, dict] = {}
        for invoice in Invoice.objects.filter(
            org=org, status__in=[InvoiceStatus.ISSUED, InvoiceStatus.PARTIAL]
        ).select_related("client"):
            balance = invoice.balance_minor
            if balance <= 0:
                continue
            key = (invoice.client_id, invoice.currency)
            bucket = outstanding.setdefault(
                key,
                {
                    "client_id": invoice.client_id,
                    "client_name": invoice.client.display_name,
                    "currency": invoice.currency,
                    "outstanding_minor": 0,
                    "invoice_count": 0,
                },
            )
            bucket["outstanding_minor"] += balance
            bucket["invoice_count"] += 1

        by_method = [
            {
                "method": row["method"],
                "currency": row["currency"],
                "total_minor": row["total"] or 0,
                "count": row["count"],
            }
            for row in Payment.objects.filter(org=org)
            .values("method", "currency")
            .annotate(total=Sum("amount_minor"), count=Count("id"))
            .order_by("-total")
        ]

        review = StatementEntry.objects.filter(
            statement__org=org,
            match_status__in=[MatchStatus.UNMATCHED, MatchStatus.SUGGESTED],
        ).count()

        return Response(
            {
                "group_by": group_by,
                "money_in": list(series.values()),
                "outstanding": sorted(
                    outstanding.values(), key=lambda r: -r["outstanding_minor"]
                ),
                "by_method": by_method,
                "review_queue": review,
            }
        )


class RescanView(APIView):
    """POST — the rescan button: re-run the exact-VPA matcher over open
    entries against every client's CURRENTLY registered UPI ids, so ids added
    after an import still pick their entries up. User-triggered, results
    reported; ignored entries stay ignored."""

    required_actions = {"POST": ("billing.manage",)}
    permission_classes = [MethodActionPermission]

    def post(self, request):
        summary = rescan_open_entries(
            user=request.user, org=get_org(request.user), request=request
        )
        return Response(summary)


class ImportSettingsView(APIView):
    """GET/POST — the statement-import amount band. Out-of-band credits are
    still imported, but land as ignored so the review queue stays clean."""

    required_actions = {"GET": ("billing.view",), "POST": ("billing.manage",)}
    permission_classes = [MethodActionPermission]

    def _payload(self, org) -> dict:
        from decimal import Decimal

        def render(value: int | None) -> str | None:
            if value is None:
                return None
            return str(from_cents(value).quantize(Decimal("0.01")))

        return {
            "min_amount": render(org.import_min_minor),
            "max_amount": render(org.import_max_minor),
        }

    def get(self, request):
        return Response(self._payload(get_org(request.user)))

    def post(self, request):
        org = get_org(request.user)
        values: dict[str, int | None] = {}
        for key in ("min_amount", "max_amount"):
            if key not in request.data:
                continue
            raw = request.data.get(key)
            if raw in (None, ""):
                values[key] = None
                continue
            try:
                values[key] = to_cents(str(raw))
            except ValueError:
                return Response(
                    {key: ["Enter a plain amount like 500.00, or empty to clear."]},
                    status=400,
                )
            if values[key] is not None and values[key] <= 0:
                return Response({key: ["The bound must be above zero."]}, status=400)

        if "min_amount" in values:
            org.import_min_minor = values["min_amount"]
        if "max_amount" in values:
            org.import_max_minor = values["max_amount"]
        if (
            org.import_min_minor is not None
            and org.import_max_minor is not None
            and org.import_min_minor > org.import_max_minor
        ):
            return Response(
                {"max_amount": ["The upper bound can't be below the lower bound."]}, status=400
            )
        org.save(update_fields=["import_min_minor", "import_max_minor"])
        return Response(self._payload(org))
