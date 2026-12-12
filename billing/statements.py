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


def upi_index_for_org(org: Organization) -> dict[str, Client]:
    """value (lowercased) → client, across ALL clients of the org — the single
    source of truth for exact-VPA matching at import time AND on rescan."""
    index: dict[str, Client] = {}
    for row in ClientUpiId.objects.filter(client__org=org).select_related("client"):
        index.setdefault(row.value.strip().lower(), row.client)
    return index


def _in_amount_band(org: Organization, amount_minor: int) -> bool:
    if org.import_min_minor is not None and amount_minor < org.import_min_minor:
        return False
    if org.import_max_minor is not None and amount_minor > org.import_max_minor:
        return False
    return True


def _reference_conflicts(org: Organization, reference: str) -> bool:
    """The ref already exists on a recorded payment (e.g. one entered manually
    before the statement arrived) — auto-linking would double-count, so the
    entry waits for a human instead."""
    if not reference:
        return False
    from billing.models import Payment

    return Payment.objects.filter(org=org, reference_no=reference).exists()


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
            "outside_band": 0,
            "reference_conflicts": 0,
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
    upi_index = upi_index_for_org(org)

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
        "outside_band": 0,
        "reference_conflicts": 0,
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

        # the amount band (Settings) keeps out-of-range credits out of the
        # review queue without dropping them from the record
        banded_out = not _in_amount_band(org, row.amount_minor)
        if banded_out:
            match_status = MatchStatus.IGNORED
        elif upi_owner is not None:
            match_status = MatchStatus.MATCHED
        elif suggested is not None:
            match_status = MatchStatus.SUGGESTED
        else:
            match_status = MatchStatus.UNMATCHED

        entry = StatementEntry.objects.create(
            statement=statement,
            date=row.date,
            amount_minor=row.amount_minor,
            currency=currency,
            raw_narration=row.narration[:2000],
            parsed_payer_name=row.payer_name,
            parsed_upi_id=row.upi_id,
            upi_reference_no=row.reference,
            match_status=match_status,
            suggested_client=suggested,
        )
        if row.reference:
            known_refs.add(row.reference)
        summary["imported"] += 1

        if banded_out:
            summary["outside_band"] += 1
            continue

        if upi_owner is not None and _reference_conflicts(org, row.reference):
            # an exact VPA match, but the reference was already recorded on a
            # payment (typically a manual one) — auto-linking would
            # double-count, so it waits for a human instead
            StatementEntry.objects.filter(pk=entry.pk).update(
                match_status=MatchStatus.UNMATCHED
            )
            summary["reference_conflicts"] += 1
            summary["unmatched"] += 1
        elif upi_owner is not None:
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


def rescan_open_entries(*, user, org: Organization, request=None) -> dict:
    """The rescan button: re-run the exact-VPA matcher over open
    (UNMATCHED + SUGGESTED) statement entries against every client's
    CURRENTLY registered UPI ids — covering ids added after an import.

    Same never-blind rule as import time, same limits: ignored entries stay
    ignored (your decision is final), an exact match overrides an old
    suggestion, and a reference already recorded on a manual payment waits
    for a human rather than double-counting. Each link is its own
    transaction, so one bad row can't roll back the others.
    """
    upi_index = upi_index_for_org(org)
    summary: dict = {
        "checked": 0,
        "auto_linked": 0,
        "linked_to": [],
        "still_open": 0,
        "reference_conflicts": 0,
    }

    entries = list(
        StatementEntry.objects.filter(
            statement__org=org,
            match_status__in=[MatchStatus.UNMATCHED, MatchStatus.SUGGESTED],
        ).order_by("date", "id")
    )
    for entry in entries:
        summary["checked"] += 1
        if not entry.parsed_upi_id:
            summary["still_open"] += 1
            continue
        owner = upi_index.get(entry.parsed_upi_id.lower())
        if owner is None:
            summary["still_open"] += 1
            continue
        if _reference_conflicts(org, entry.upi_reference_no):
            summary["reference_conflicts"] += 1
            summary["still_open"] += 1
            continue

        received_at = dj_timezone.make_aware(datetime.combine(entry.date, dt_time(12, 0)))
        record_payment(
            user=user,
            org=org,
            client=owner,
            amount_minor=entry.amount_minor,
            currency=entry.currency,
            method="UPI",
            received_at=received_at,
            reference_no=entry.upi_reference_no,
            statement_entry=entry,
            request=request,
        )
        summary["auto_linked"] += 1
        name = owner.display_name or owner.first_name
        tally = next((row for row in summary["linked_to"] if row["client"] == name), None)
        if tally is None:
            summary["linked_to"].append({"client": name, "count": 1})
        else:
            tally["count"] += 1

    return summary
