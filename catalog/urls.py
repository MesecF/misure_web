from django.urls import path

from . import views

app_name = 'catalog'

urlpatterns = [
    path('categories/', views.CategoryListView.as_view(), name='category_list'),
    path('categories/new/', views.CategoryCreateView.as_view(), name='category_create'),
    path('categories/<int:pk>/', views.CategoryUpdateView.as_view(), name='category_update'),
    path('categories/<int:pk>/toggle-active/', views.CategoryToggleActiveView.as_view(), name='category_toggle_active'),
    path('categories/<int:pk>/delete/', views.CategoryDeleteView.as_view(), name='category_delete'),
    path('categories/<int:pk>/elements/', views.CategoryElementsView.as_view(), name='category_elements'),
    path('category-elements/<int:pk>/', views.CategoryElementUpdateView.as_view(), name='category_element_update'),
    path('category-elements/<int:pk>/delete/', views.CategoryElementDeleteView.as_view(),
         name='category_element_delete'),
    path('elements/', views.ElementListView.as_view(), name='element_list'),
    path('elements/new/', views.ElementCreateView.as_view(), name='element_create'),
    path('elements/import/', views.ElementImportView.as_view(), name='element_import'),
    path('elements/export/<str:file_format>/', views.ElementExportView.as_view(), name='element_export'),
    path('elements/<int:pk>/', views.ElementUpdateView.as_view(), name='element_update'),
    path('elements/<int:pk>/toggle-active/', views.ElementToggleActiveView.as_view(), name='element_toggle_active'),
    path('elements/<int:pk>/delete/', views.ElementDeleteView.as_view(), name='element_delete'),
    path('articles/', views.ArticleListView.as_view(), name='article_list'),
    path('articles/new/', views.ArticleCreateView.as_view(), name='article_create'),
    path('articles/import/', views.ArticleImportView.as_view(), name='article_import'),
    path('articles/export/<str:file_format>/', views.ArticleExportView.as_view(), name='article_export'),
    path('articles/<int:pk>/', views.ArticleUpdateView.as_view(), name='article_update'),
    path('articles/<int:pk>/toggle-active/', views.ArticleToggleActiveView.as_view(), name='article_toggle_active'),
    path('articles/<int:pk>/delete/', views.ArticleDeleteView.as_view(), name='article_delete'),
    path('nominal-values/', views.NominalValueListView.as_view(), name='nominal_list'),
    path('nominal-values/export/', views.NominalValueExportView.as_view(), name='nominal_export'),
    path('nominal-values/import/', views.NominalValueImportView.as_view(), name='nominal_import'),
    path('nominal-values/edit/', views.NominalValueEditView.as_view(), name='nominal_edit'),
    path('nominal-values/copy/', views.NominalCopyView.as_view(), name='nominal_copy'),
    path('nominal-values/copy/preview/', views.NominalCopyPreviewView.as_view(), name='nominal_copy_preview'),
    path('nominal-values/copy/run/', views.NominalCopyRunView.as_view(), name='nominal_copy_run'),
]
