"""Billing routes (mounted under /api/)."""

from django.urls import path

from . import views

urlpatterns = [
    path(
        "billing/invoices/",
        views.InvoiceListCreateView.as_view(),
        name="invoice-list",
    ),
    path(
        "billing/invoices/<int:pk>/",
        views.InvoiceDetailView.as_view(),
        name="invoice-detail",
    ),
    path(
        "billing/invoices/<int:pk>/issue/",
        views.InvoiceIssueView.as_view(),
        name="invoice-issue",
    ),
    path(
        "billing/invoices/<int:pk>/void/",
        views.InvoiceVoidView.as_view(),
        name="invoice-void",
    ),
    path(
        "billing/invoices/<int:pk>/pdf/",
        views.InvoicePdfView.as_view(),
        name="invoice-pdf",
    ),
    path(
        "billing/unbilled/",
        views.UnbilledSessionsView.as_view(),
        name="billing-unbilled",
    ),
    path(
        "billing/packages/",
        views.PackageListView.as_view(),
        name="package-list",
    ),
]
