"""Statement import + the matching engine (plan §4 Phase 6).

Never blind auto-link (plan rule): the ONLY automatic payment creation is an
exact, unmasked UPI-id match against a client's registered VPA — high
confidence by construction. Name similarity only ever produces a SUGGESTION
that needs your OK; everything else waits in the review queue.

Dedupe: file sha256 (re-upload is idempotent) + the globally-unique UPI
reference on each row (overlapping imports skip duplicates, counted).
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from datetime import time as dt_time
from difflib import SequenceMatcher

from django.db import transaction
from django.utils import timezone as dj_timezone
from rest_framework.exceptions import ValidationError

from audit.models import Action
from audit.services import audit
from billing.models import BankStatement, MatchStatus, StatementEntry
from billing.payments import record_payment
from billing.statement_parser import parse_statement
from clients.models import Client, ClientUpiId
from core.models import Organization

NAME_MATCH_THRESHOLD = 0.72


def _normalize_name(text: str) -> str:
    return " ".join(str(text or "").upper().split())


def suggest_client_for_name(payer_name: str, candidates: list[Client]) -> Client | None:
    """Fuzzy name suggestion — never auto-links, only sets suggested_client."""
    if not payer_name:
        return None
    best, best_ratio = None, 0.0
    for client in candidates:
        for candidate_name in {
            _normalize_name(client.display_name),
            _normalize_name(f"{client.first_name} {client.last_name}"),
        }:
            ratio = SequenceMatcher(None, _normalize_name(payer_name), candidate_name).ratio()
            if ratio > best_ratio:
                best, best_ratio = client, ratio
    return best if best_ratio >= NAME_MATCH_THRESHOLD else None


@transaction.atomic
def import_statement(
    *, user, org: Organization, uploaded_file, currency: str = "INR", request=None
):
    """Parse + store + match one statement file. Returns
    (statement, summary); re-uploading the same bytes is idempotent."""
    data = uploaded_file.read()
    sha = hashlib.sha256(data).hexdigest()

    existing = BankStatement.objects.filter(org=org, sha256=sha).first()
    if existing is not None:
        summary = {
            "already_imported": True,
            "statement_id": existing.pk,
            "imported": 0,
            "duplicates": existing.entry_count,
            "auto_matched": 0,
            "suggested": 0,
            "unmatched": 0,
            "skipped_debit": 0,
        }
        return existing, summary

    uploaded_file.seek(0)
    parsed = parse_statement(uploaded_file)
    if not parsed.rows:
        raise ValidationError(
            {"file": ["No money-in rows found in this statement (dates/amounts unparseable?)."]}
        )

    statement = BankStatement(
        org=org,
        uploaded_by=user,
        original_filename=(uploaded_file.name or "statement")[:255],
        sha256=sha,
        currency=currency,
        metadata_lines=parsed.metadata_lines,
        date_from=parsed.date_from,
        date_to=parsed.date_to,
    )
    # PRIVATE_MEDIA_ROOT-backed storage — never statically served
    statement.file.save(statement.original_filename, uploaded_file, save=False)
    statement.save()

    active_clients = list(Client.objects.filter(org=org, archived_at__isnull=True))
    upi_index = {}
    for row in ClientUpiId.objects.filter(client__org=org).select_related("client"):
        upi_index[row.value.strip().lower()] = row.client

    known_refs = set(
        StatementEntry.objects.exclude(upi_reference_no="")
        .values_list("upi_reference_no", flat=True)
    )

    summary = {
        "already_imported": False,
        "statement_id": statement.pk,
        "imported": 0,
        "duplicates": 0,
        "auto_matched": 0,
        "suggested": 0,
        "unmatched": 0,
        "skipped_debit": parsed.skipped_debit,
    }

    for row in parsed.rows:
        if row.reference and row.reference in known_refs:
            summary["duplicates"] += 1
            continue

        upi_owner = None
        if row.upi_id:
            upi_owner = upi_index.get(row.upi_id.lower())
        suggested = (
            None
            if upi_owner is not None
            else suggest_client_for_name(row.payer_name, active_clients)
        )

        entry = StatementEntry.objects.create(
            statement=statement,
            date=row.date,
            amount_minor=row.amount_minor,
            currency=currency,
            raw_narration=row.narration[:2000],
            parsed_payer_name=row.payer_name,
            parsed_upi_id=row.upi_id,
            upi_reference_no=row.reference,
            match_status=(
                MatchStatus.MATCHED if upi_owner else
                MatchStatus.SUGGESTED if suggested else MatchStatus.UNMATCHED
            ),
            suggested_client=suggested,
        )
        if row.reference:
            known_refs.add(row.reference)
        summary["imported"] += 1

        if upi_owner is not None:
            # the one automatic path: an exact VPA match (plan §6 rule).
            # Statements carry a date, not a timestamp — neutral midday UTC
            # keeps the ledger entry_date equal to the statement date.
            received_at = dj_timezone.make_aware(datetime.combine(row.date, dt_time(12, 0)))
            record_payment(
                user=user,
                org=org,
                client=upi_owner,
                amount_minor=row.amount_minor,
                currency=currency,
                method="UPI",
                received_at=received_at,
                reference_no=row.reference,
                statement_entry=entry,
                request=request,
            )
            summary["auto_matched"] += 1
        elif suggested is not None:
            summary["suggested"] += 1
        else:
            summary["unmatched"] += 1

    statement.entry_count = summary["imported"]
    statement.save(update_fields=["entry_count"])
    audit(
        Action.STATEMENT_IMPORTED,
        request=request,
        actor=user,
        org=org,
        entity_type="bank_statement",
        entity_id=statement.pk,
    )
    return statement, summary
