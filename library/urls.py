"""Library routes (mounted under /api/)."""

from django.urls import path

from . import views

urlpatterns = [
    path(
        "library/folders/",
        views.FolderListCreateView.as_view(),
        name="library-folders",
    ),
    path(
        "library/folders/<int:pk>/",
        views.FolderDetailView.as_view(),
        name="library-folder-detail",
    ),
    path(
        "library/items/",
        views.ItemListCreateView.as_view(),
        name="library-items",
    ),
    path(
        "library/items/upload/",
        views.PdfUploadView.as_view(),
        name="library-item-upload",
    ),
    path(
        "library/items/<int:pk>/",
        views.ItemDetailView.as_view(),
        name="library-item-detail",
    ),
    path(
        "library/items/<int:pk>/file/",
        views.ItemFileView.as_view(),
        name="library-item-file",
    ),
]
