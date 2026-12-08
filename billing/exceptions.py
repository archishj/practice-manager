"""Invoice state-machine errors surfaced as HTTP 409 (house pattern)."""

from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import APIException


class BillingConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "Billing conflict."
    default_code = "billing_conflict"
