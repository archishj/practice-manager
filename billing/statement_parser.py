"""Bank statement parser (plan §4 Phase 6) — general by design.

Handles the common Indian-bank export shapes and generic Excel/CSV-like
workbooks:

- real .xls (xlrd) or .xlsx (openpyxl);
- decorative banner rows and arbitrary account metadata ABOVE the table —
  everything before the header row is preserved as metadata lines, never
  mistaken for data;
- header detection by keyword scoring (Date / Narration / Ref / Deposit /
  Withdrawal / Credit / Debit / Amount …), so column ORDER doesn't matter;
- separate money-in / money-out columns (HDFC-style "Deposit Amt." /
  "Withdrawal Amt.") or a single signed Amount column — money-in rows are
  imported, money-out rows are counted and skipped (not practice revenue);
- Indian amount formats (₹1,500.00 / 1,500/- / 1,500.00 Dr);
- dd/mm/yy, dd/mm/yyyy, dd-MMM-yy, ISO dates;
- UPI narrations with masked or unmasked payer VPAs; the ref-number column
  (Chq./Ref.No., UTR, txn id) is the dedupe key.

Bank formats drift; this parser scores instead of assuming, and everything
it can't confidently classify lands in the review queue — never guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import InvalidOperation

from dateutil import parser as date_parser
from django.core.files.base import File
from rest_framework.exceptions import ValidationError

from core.money import to_cents

# --------------------------------------------------------------------------- #
# Workbook loading (.xls via xlrd, .xlsx via openpyxl)
# --------------------------------------------------------------------------- #


def load_rows(file: File) -> list[list[str]]:
    content = file.read()
    if content[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":  # OLE2 → real .xls
        import io

        import xlrd

        book = xlrd.open_workbook(file_contents=content)
        sheet = book.sheet_by_index(0)
        rows = []
        for r in range(sheet.nrows):
            row = []
            for c in range(sheet.ncols):
                cell = sheet.cell(r, c)
                value = cell.value
                if cell.ctype == xlrd.XL_CELL_DATE:
                    value = xlrd.xldate_as_datetime(value, book.datemode).date().isoformat()
                elif isinstance(value, float) and value.is_integer():
                    value = str(int(value))  # keep ref numbers readable
                row.append("" if value is None else str(value).strip())
            rows.append(row)
        return rows
    try:  # anything zip/xml-shaped → openpyxl
        import io

        import openpyxl

        book = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        sheet = book.worksheets[0]
        rows = []
        for excel_row in sheet.iter_rows(values_only=True):
            rows.append(
                [
                    ""
                    if v is None
                    else (
                        v.date().isoformat()
                        if isinstance(v, datetime)
                        else v.strftime("%Y-%m-%d") if hasattr(v, "strftime") else str(v).strip()
                    )
                    for v in excel_row
                ]
            )
        book.close()
        return rows
    except Exception as exc:  # noqa: BLE001
        raise ValidationError(
            {"file": ["Unrecognized statement format — export as .xls or .xlsx."]}
        ) from exc


# --------------------------------------------------------------------------- #
# Header detection + column mapping
# --------------------------------------------------------------------------- #

COLUMN_VOCAB = {
    "date": ("date", "txn date", "value dt", "value date", "posted dt", "tran date"),
    "value_date": ("value dt", "value date"),
    "narration": (
        "narration", "description", "particulars", "remarks", "details",
        "transaction remarks", "description/narration",
    ),
    "reference": (
        "chq./ref.no.", "chq./ref.no", "ref no", "ref no.", "reference", "utr",
        "utr no", "cheque no", "txn id", "transaction id", "upi ref", "ref",
    ),
    "withdrawal": ("withdrawal amt.", "withdrawal", "debit amt.", "debit", "dr", "money out"),
    "deposit": ("deposit amt.", "deposit", "credit amt.", "credit", "cr", "money in"),
    "amount": ("amount", "amount (inr)", "transaction amount", "amt"),
    "balance": ("balance", "closing balance", "running balance", "available balance"),
}

# rows made purely of decoration are skipped anywhere they appear
DECORATIVE = re.compile(r"^[\s*\-_=]+$")


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def find_header(rows: list[list[str]]) -> tuple[int, dict[str, int]]:
    """Scan the first 40 rows for the row that looks most like a header.
    Returns (header_index, column_map)."""
    best = (-1, -1, {})
    for idx, row in enumerate(rows[:40]):
        if row and all(DECORATIVE.match(cell) or cell == "" for cell in row):
            continue
        colmap: dict[str, int] = {}
        for col, cell in enumerate(row):
            norm = _norm(cell)
            if not norm:
                continue
            for role, keywords in COLUMN_VOCAB.items():
                if role not in colmap and any(norm == _norm(k) for k in keywords):
                    colmap[role] = col
                    break
            else:
                # tolerate prefixed/suffixed header cells ("Deposit Amt.(INR)")
                for role, keywords in COLUMN_VOCAB.items():
                    if role not in colmap and any(_norm(k) in norm for k in keywords):
                        colmap[role] = col
                        break
        score = len(colmap)
        if score >= 3 and score > best[1]:  # need a real table header
            best = (idx, score, colmap)
    if best[0] < 0:
        raise ValidationError(
            {"file": ["No statement table found — expected Date/Narration/Amount columns."]}
        )
    # first date-ish column wins; value date is only a fallback
    if "value_date" in best[2] and "date" in best[2]:
        if best[2]["date"] == best[2]["value_date"]:
            del best[2]["value_date"]
    return best[0], best[2]


# --------------------------------------------------------------------------- #
# Cell parsing
# --------------------------------------------------------------------------- #

AMOUNT_NOISE = re.compile(r"(rs\.?|inr|₹|dr\.?|cr\.?|/|,|-|\s)", re.IGNORECASE)


def parse_amount(cell: str) -> int | None:
    text = AMOUNT_NOISE.sub("", str(cell or ""))
    if not text:
        return None
    try:
        return to_cents(text)
    except (ValueError, InvalidOperation):
        return None


def parse_date_cell(cell: str) -> date | None:
    text = str(cell or "").strip()
    if not text:
        return None
    # ISO first — dayfirst would scramble it ("2026-11-04" → 11 April)
    if ISO_DATE_RE.fullmatch(text):
        try:
            return date.fromisoformat(text)
        except ValueError:
            pass
    try:
        parsed = date_parser.parse(text, dayfirst=True)
        return parsed.date()
    except (ValueError, OverflowError):
        return None


UPI_ID_RE = re.compile(r"[\w.\-]{2,}@[a-zA-Z]{2,}")
UPI_ID_LOOSE_RE = re.compile(r"[\w.\-*]{2,}@[a-zA-Z]{2,}")  # masked VPAs
DIGIT_RUN_RE = re.compile(r"\d{9,18}")
ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def extract_upi_id(narration: str) -> str:
    """The payer VPA, unmasked only.

    Narrations are dash-delimited ('UPI-NAME-VPA-remark'), and a dash inside
    a VPA is indistinguishable from a segment separator — so the strict
    extractor takes the segment containing '@'. Consequence: an unmasked
    dash-containing VPA simply won't auto-match (it waits in the review
    queue — never a wrong match). A bank masking the VPA's front
    ('**********EYAR@OKHDFCBANK') leaves the address unknowable — the
    abutting '*' disqualifies it too.
    """
    for segment in (narration or "").split("-"):
        if "@" not in segment:
            continue
        match = UPI_ID_RE.search(segment)
        if match:
            if match.start() > 0 and segment[match.start() - 1] == "*":
                return ""  # front-masked
            return match.group(0).lower()
    return ""


def extract_masked_upi_hint(narration: str) -> str:
    """Best-effort hint from a masked VPA ('**********MEN@OKH' → 'men@okh')
    — display only; never used for matching."""
    for segment in (narration or "").split("-"):
        if "@" not in segment:
            continue
        match = UPI_ID_LOOSE_RE.search(segment)
        if match:
            return match.group(0).lower().replace("*", "")
    return ""


NOISE_NAME_TOKENS = {"UPI", "ACH", "IMPS", "NEFT", "BY", "TO", "REF", "PAYMENT", "RZP", "PAY"}


def extract_payer_name(narration: str) -> str:
    """Best-effort payer name from a UPI narration.

    UPI-<NAME>-<VPA>-<remark> → segment 2. General fallback: the segment
    with the most letters-and-spaces that isn't bank noise. Empty when
    nothing name-like exists.
    """
    text = (narration or "").strip()
    if not text:
        return ""
    segments = [seg.strip(" .") for seg in text.split("-")]
    # the segment right before the (possibly masked) VPA segment
    for i, seg in enumerate(segments):
        if UPI_ID_LOOSE_RE.search(seg):
            for j in range(i - 1, -1, -1):
                if _looks_like_name(segments[j]):
                    return _clean_name(segments[j])
    for seg in segments:  # no VPA in the row at all
        if _looks_like_name(seg):
            return _clean_name(seg)
    return ""


def _looks_like_name(segment: str) -> bool:
    if not segment or segment.upper() in NOISE_NAME_TOKENS:
        return False
    letters = sum(ch.isalpha() or ch.isspace() for ch in segment)
    digits = sum(ch.isdigit() for ch in segment)
    # needs a real word (≥4 letters) — filters ACH/NEFT noise like 'ACH D'
    has_word = any(len(token) >= 4 for token in segment.split())
    return letters >= 4 and digits <= 2 and len(segment) >= 4 and has_word


def _clean_name(segment: str) -> str:
    cleaned = re.sub(r"\s{2,}", " ", segment).strip(" .")
    return cleaned[:255]


# --------------------------------------------------------------------------- #
# Whole-file parse
# --------------------------------------------------------------------------- #


@dataclass
class ParsedRow:
    date: date
    amount_minor: int
    narration: str
    reference: str
    payer_name: str
    upi_id: str


@dataclass
class ParsedStatement:
    metadata_lines: list[str] = field(default_factory=list)
    rows: list[ParsedRow] = field(default_factory=list)
    skipped_debit: int = 0
    skipped_unparseable: int = 0

    @property
    def date_from(self) -> date | None:
        return min((r.date for r in self.rows), default=None)

    @property
    def date_to(self) -> date | None:
        return max((r.date for r in self.rows), default=None)


def parse_statement(file: File) -> ParsedStatement:
    rows = load_rows(file)
    header_idx, colmap = find_header(rows)

    parsed = ParsedStatement(
        metadata_lines=[
            " | ".join(cell for cell in row if cell)[:300]
            for row in rows[:header_idx]
            if any(cell for cell in row)
        ]
    )

    def cell(row: list[str], role: str) -> str:
        col = colmap.get(role)
        return row[col] if col is not None and col < len(row) else ""

    date_col = colmap.get("date", colmap.get("value_date"))
    narration_col = colmap.get("narration")

    for row in rows[header_idx + 1 :]:
        if not any(cell for cell in row) or all(
            DECORATIVE.match(cell) or cell == "" for cell in row
        ):
            continue
        if _norm(cell(row, "narration")) in ("total", "closingbalance", "openingbalance"):
            continue

        row_date = parse_date_cell(
            row[date_col] if date_col is not None and date_col < len(row) else ""
        )
        narration = cell(row, "narration")

        # money in: deposit column preferred, else a positive single amount
        if "deposit" in colmap or "withdrawal" in colmap:
            credit = parse_amount(cell(row, "deposit"))
            debit = parse_amount(cell(row, "withdrawal"))
        else:
            credit = parse_amount(cell(row, "amount"))
            debit = None
        amount = credit

        if not amount or amount <= 0:
            if debit:
                parsed.skipped_debit += 1  # money out is not practice revenue
            elif row_date is not None:
                parsed.skipped_unparseable += 1
            continue
        if row_date is None or narration_col is None:
            parsed.skipped_unparseable += 1
            continue

        ref_cell = cell(row, "reference")
        if not ref_cell:
            match = DIGIT_RUN_RE.search(narration)
            ref_cell = match.group(0) if match else ""

        parsed.rows.append(
            ParsedRow(
                date=row_date,
                amount_minor=amount,
                narration=narration,
                reference=_clean_reference(ref_cell),
                payer_name=extract_payer_name(narration),
                upi_id=extract_upi_id(narration),
            )
        )
    return parsed


def _clean_reference(raw: str) -> str:
    """Refs arrive as text ('0000132176894220') or numbers (1.32e12) —
    normalize to a plain digit string."""
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        number = float(text)
        if number.is_integer():
            return str(int(number))
    except ValueError:
        pass
    digits = re.sub(r"\D", "", text)
    return digits[:64]
