from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Q
from django.http import Http404, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _, gettext_lazy
from django.views import View
from django.views.generic import CreateView, FormView, ListView, UpdateView

from accounts.mixins import TenantAdminRequiredMixin, TenantAuditFormMixin, TenantQuerysetMixin

from .deletion import (CannotDelete, article_used, category_has_articles, category_used, delete_article,
                       delete_category, delete_element, element_used)
from .export import (article_header, article_rows, element_header, element_rows, export, nominal_header,
                     nominal_rows)
from .forms import ArticleForm, CategoryElementForm, CategoryForm, CsvImportForm, ElementForm
from .importers import InvalidFile, import_articles, import_elements
from .models import Article, ArticleElement, Category, CategoryElement, Element
from .nominal import NominalGrid, article_colours, colour_keys, colours_of, size_sort_key
from .nominal_copy import MODES as COPY_MODES, OVERWRITE, apply_copy, plan_copy, size_key, source_elements
from .nominal_import import NominalFileError, import_nominal_values

# CSV import of a file that is not a text CSV (catalog.importers.InvalidFile)
INVALID_FILE_MESSAGE = gettext_lazy(
    'The file cannot be read as CSV. Save it from Excel as "CSV (semicolon delimited)" or "CSV UTF-8" and try again.')


class SaveMessageMixin:
    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, _('"%(record)s" saved.') % {'record': self.object})
        return response


class ToggleActiveView(TenantAdminRequiredMixin, View):
    """Activates or deactivates a record (used records cannot be deleted, see RecordDeleteView)."""

    model = None
    success_url = None

    def post(self, request, pk):
        record = get_object_or_404(self.model, pk=pk, tenant=request.tenant)
        record.is_active = not record.is_active
        record.updated_at = timezone.now()
        record.updated_by = request.user
        record.save(update_fields=['is_active', 'updated_at', 'updated_by'])
        if record.is_active:
            messages.success(request, _('"%(record)s" activated.') % {'record': record})
        else:
            messages.success(request, _('"%(record)s" deactivated.') % {'record': record})
        return redirect(next_url(request, self.success_url))


class RecordDeleteView(TenantAdminRequiredMixin, View):
    """Deletes a record for good if it was never used in measurements (catalog.deletion)."""

    model = None
    success_url = None
    delete_record = None

    def post(self, request, pk):
        record = get_object_or_404(self.model, pk=pk, tenant=request.tenant)
        name = str(record)
        try:
            self.delete_record(record)
        except CannotDelete as error:
            messages.error(request, str(error))
        except IntegrityError:
            # Used in the meantime (a measurement saved on another device)
            messages.error(request, _('"%(record)s" cannot be deleted because it is used in measurements.')
                           % {'record': name})
        else:
            messages.success(request, _('"%(record)s" deleted.') % {'record': name})
        return redirect(next_url(request, self.success_url))


def next_url(request, default):
    """Back to the list with its filters, but only within this site."""
    url = request.POST.get('next', '')
    return url if url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()}) else default


# Categories

class CategoryListView(TenantAdminRequiredMixin, TenantQuerysetMixin, ListView):
    model = Category

    def get_queryset(self):
        return super().get_queryset().annotate(is_used=category_used(), has_articles=category_has_articles())


class CategoryCreateView(TenantAdminRequiredMixin, TenantAuditFormMixin, SaveMessageMixin, CreateView):
    model = Category
    form_class = CategoryForm
    success_url = reverse_lazy('catalog:category_list')


class CategoryUpdateView(TenantAdminRequiredMixin, TenantQuerysetMixin, TenantAuditFormMixin, SaveMessageMixin,
                      UpdateView):
    model = Category
    form_class = CategoryForm
    success_url = reverse_lazy('catalog:category_list')


class CategoryToggleActiveView(ToggleActiveView):
    model = Category
    success_url = reverse_lazy('catalog:category_list')


class CategoryDeleteView(RecordDeleteView):
    model = Category
    success_url = reverse_lazy('catalog:category_list')
    delete_record = staticmethod(delete_category)


# Elements

def filter_status(records, status_filter):
    """Active (default), inactive or all records."""
    if status_filter == 'active':
        return records.filter(is_active=True)
    if status_filter == 'inactive':
        return records.filter(is_active=False)
    return records


class ElementListView(TenantAdminRequiredMixin, TenantQuerysetMixin, ListView):
    model = Element

    def get_queryset(self):
        elements = super().get_queryset().prefetch_related('category_elements__category').annotate(
            is_used=element_used())
        self.status_filter = self.request.GET.get('status', 'active')
        return filter_status(elements, self.status_filter)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['status_filter'] = self.status_filter
        context['filter_query'] = self.request.GET.urlencode()
        return context


class ElementExportView(TenantAdminRequiredMixin, View):
    """Exports the elements matching the list's status filter."""

    def get(self, request, file_format):
        if file_format not in ('xlsx', 'csv'):
            raise Http404
        elements = (Element.objects.filter(tenant=request.tenant)
                    .select_related('created_by', 'updated_by').prefetch_related('category_elements__category'))
        elements = filter_status(elements, request.GET.get('status', 'active'))
        return export(file_format, _('Elements'), element_header(), element_rows(elements),
                      f'elements_{timezone.localdate()}')


class ElementImportView(TenantAdminRequiredMixin, FormView):
    form_class = CsvImportForm
    template_name = 'catalog/element_import.html'

    def form_valid(self, form):
        try:
            result = import_elements(form.cleaned_data['file'].read(), self.request.tenant, self.request.user)
        except InvalidFile:
            form.add_error('file', INVALID_FILE_MESSAGE)
            return self.form_invalid(form)
        return self.render_to_response(self.get_context_data(form=CsvImportForm(), result=result))


class ElementCreateView(TenantAdminRequiredMixin, TenantAuditFormMixin, SaveMessageMixin, CreateView):
    model = Element
    form_class = ElementForm
    success_url = reverse_lazy('catalog:element_list')


class ElementUpdateView(TenantAdminRequiredMixin, TenantQuerysetMixin, TenantAuditFormMixin, SaveMessageMixin,
                        UpdateView):
    model = Element
    form_class = ElementForm
    success_url = reverse_lazy('catalog:element_list')


class ElementToggleActiveView(ToggleActiveView):
    model = Element
    success_url = reverse_lazy('catalog:element_list')


class ElementDeleteView(RecordDeleteView):
    model = Element
    success_url = reverse_lazy('catalog:element_list')
    delete_record = staticmethod(delete_element)


# Elements of a category

class CategoryElementsView(TenantAdminRequiredMixin, View):
    """Elements measured for a category: list, add, change sort order, remove."""

    def get(self, request, pk):
        category = get_object_or_404(Category, pk=pk, tenant=request.tenant)
        form = CategoryElementForm(category=category,
                                   initial={'sort_order': CategoryElement.next_sort_order(category)})
        return self.render(request, category, form)

    def post(self, request, pk):
        category = get_object_or_404(Category, pk=pk, tenant=request.tenant)
        form = CategoryElementForm(request.POST, category=category)
        if not form.is_valid():
            return self.render(request, category, form)
        link = form.save(commit=False)
        link.tenant = request.tenant
        link.category = category
        link.created_by = request.user
        link.save()
        messages.success(request, _('"%(element)s" added.') % {'element': link.element})
        return redirect('catalog:category_elements', pk=category.pk)

    @staticmethod
    def render(request, category, form):
        links = category.category_elements.select_related('element').order_by('sort_order')
        return render(request, 'catalog/category_elements.html', {
            'category': category, 'links': links, 'form': form,
        })


class CategoryElementUpdateView(TenantAdminRequiredMixin, View):
    """Changes the sort order of an element in a category."""

    def post(self, request, pk):
        link = get_object_or_404(CategoryElement, pk=pk, tenant=request.tenant)
        form = CategoryElementForm(request.POST, instance=link, category=link.category)
        if form.is_valid():
            if form.has_changed():
                link.updated_at = timezone.now()
                link.updated_by = request.user
                form.save()
                messages.success(request, _('"%(element)s" saved.') % {'element': link.element})
        else:
            messages.error(request, ' '.join(form.errors['sort_order']))
        return redirect('catalog:category_elements', pk=link.category_id)


class CategoryElementDeleteView(TenantAdminRequiredMixin, View):
    """Removes an element from a category; recorded measurements keep their values."""

    def post(self, request, pk):
        link = get_object_or_404(CategoryElement, pk=pk, tenant=request.tenant)
        link.delete()
        messages.success(request, _('"%(element)s" removed from the category.') % {'element': link.element})
        return redirect('catalog:category_elements', pk=link.category_id)


# Articles

def filter_articles(articles, params):
    """The article list's filters (from the query string), also used by its export."""
    search = params.get('q', '').strip()
    color = params.get('color', '').strip()
    size = params.get('size', '').strip()
    category_filter = params.get('category', '')
    if search:
        articles = articles.filter(Q(code__icontains=search) | Q(barcode__icontains=search))
    # The whole colour or size, as in the measurement list: size S must not find XS
    if color:
        articles = articles.filter(color__iexact=color)
    if size:
        articles = articles.filter(size__iexact=size)
    if category_filter.isascii() and category_filter.isdigit():
        articles = articles.filter(category_id=category_filter)
    return filter_status(articles, params.get('status', 'active'))


class ArticleListView(TenantAdminRequiredMixin, TenantQuerysetMixin, ListView):
    model = Article
    paginate_by = 50

    def get_queryset(self):
        articles = super().get_queryset().select_related('category').annotate(is_used=article_used())
        return filter_articles(articles, self.request.GET)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        params = self.request.GET
        context['categories'] = Category.objects.filter(tenant=self.request.tenant)
        context['search'] = params.get('q', '').strip()
        context['color_filter'] = params.get('color', '').strip()
        context['size_filter'] = params.get('size', '').strip()
        context['category_filter'] = params.get('category', '')
        context['status_filter'] = params.get('status', 'active')
        # Filters without the page number, for the pagination links
        query = self.request.GET.copy()
        query.pop('page', None)
        context['filter_query'] = query.urlencode()
        return context


class ArticleExportView(TenantAdminRequiredMixin, View):
    """Exports all articles matching the list's filters (not only the current page)."""

    def get(self, request, file_format):
        if file_format not in ('xlsx', 'csv'):
            raise Http404
        articles = Article.objects.filter(tenant=request.tenant).select_related('category', 'created_by', 'updated_by')
        articles = filter_articles(articles, request.GET)
        return export(file_format, _('Articles'), article_header(), article_rows(articles),
                      f'articles_{timezone.localdate()}')


class ArticleCreateView(TenantAdminRequiredMixin, TenantAuditFormMixin, SaveMessageMixin, CreateView):
    model = Article
    form_class = ArticleForm
    success_url = reverse_lazy('catalog:article_list')


class ArticleUpdateView(TenantAdminRequiredMixin, TenantQuerysetMixin, TenantAuditFormMixin, SaveMessageMixin,
                        UpdateView):
    model = Article
    form_class = ArticleForm
    success_url = reverse_lazy('catalog:article_list')


class ArticleToggleActiveView(ToggleActiveView):
    model = Article
    success_url = reverse_lazy('catalog:article_list')


class ArticleDeleteView(RecordDeleteView):
    model = Article
    success_url = reverse_lazy('catalog:article_list')
    delete_record = staticmethod(delete_article)


# Nominal values

class NominalValueListView(TenantAdminRequiredMixin, ListView):
    """Article-colours (all sizes of a code and colour together) and whether they have nominal values."""

    template_name = 'catalog/nominal_list.html'
    paginate_by = 50

    def get_queryset(self):
        self.search = self.request.GET.get('q', '').strip()
        self.category_filter = self.request.GET.get('category', '')
        return article_colours(self.request.tenant, self.search, self.category_filter)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # The rows of the page, each with its sizes in their usual order
        rows = list(context['object_list'])
        for row in rows:
            row['sizes'] = sorted(row['sizes'], key=size_sort_key)
        context['object_list'] = rows
        context['categories'] = Category.objects.filter(tenant=self.request.tenant)
        context['search'] = self.search
        context['category_filter'] = self.category_filter
        query = self.request.GET.copy()
        query.pop('page', None)
        context['filter_query'] = query.urlencode()
        return context


class NominalValueExportView(TenantAdminRequiredMixin, View):
    """
    Excel export of the nominal values list: all article-colours, whatever the list's filters, with the
    list's columns. Inactive articles (sizes) are left out.
    """

    def get(self, request):
        colours = article_colours(request.tenant, active_only=True)
        return export('xlsx', _('Nominal values'), nominal_header(), nominal_rows(colours),
                      f'zadane_vrijednosti_{timezone.localdate()}')


class NominalValueImportView(TenantAdminRequiredMixin, View):
    """Imports a file with nominal values (catalog.nominal_import) into the article-colours selected in the list."""

    MAX_SIZE_MB = 5

    def post(self, request):
        back_url = next_url(request, reverse('catalog:nominal_list'))
        keys = [key for key in request.POST.getlist('selected') if key.isascii() and key.isdigit()]
        colours = colours_of(request.tenant, keys)
        upload = request.FILES.get('file')
        error = ''
        if not colours:
            error = _('Select at least one article-colour.')
        elif upload is None:
            error = _('Choose the file to import.')
        elif upload.size > self.MAX_SIZE_MB * 1024 * 1024:
            error = _('The file is larger than %(size)d MB.') % {'size': self.MAX_SIZE_MB}
        if not error:
            try:
                result = import_nominal_values(upload.read(), request.tenant, request.user, colours)
            except NominalFileError as file_error:
                error = str(file_error)
        if error:
            messages.error(request, error)
            return redirect(back_url)
        return render(request, 'catalog/nominal_import_result.html', {
            'result': result, 'file_name': upload.name, 'back_url': back_url,
        })


class NominalValueEditView(TenantAdminRequiredMixin, View):
    """
    Nominal values and tolerances of one article-colour, entered by hand: a row per element of the
    category, a column per size. The article-colour is given by ?code=&color=&category=.
    """

    def get(self, request):
        return self.render(request, self.get_grid(request))

    def post(self, request):
        grid = self.get_grid(request)
        if not grid.read(request.POST):
            return self.render(request, grid)
        created, changed, deleted = grid.save(request.user)
        name = f'{grid.code} {grid.color}'
        if created or changed or deleted:
            messages.success(request, _('Nominal values of %(article)s saved: %(created)d new, %(changed)d changed, '
                                        '%(deleted)d deleted.')
                             % {'article': name, 'created': created, 'changed': changed, 'deleted': deleted})
        else:
            messages.info(request, _('Nominal values of %(article)s were not changed.') % {'article': name})
        return redirect(self.back_url(request))

    @staticmethod
    def get_grid(request):
        category_id = request.GET.get('category', '')
        if not (category_id.isascii() and category_id.isdigit()):
            raise Http404
        category = get_object_or_404(Category, pk=category_id, tenant=request.tenant)
        grid = NominalGrid(request.tenant, category, request.GET.get('code', ''), request.GET.get('color', ''))
        if not grid.articles:
            raise Http404
        return grid

    @staticmethod
    def back_url(request):
        """The list with its filters and page, if the link came from it."""
        url = request.GET.get('next', '')
        if url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()}):
            return url
        return reverse('catalog:nominal_list')

    def render(self, request, grid):
        return render(request, 'catalog/nominal_edit.html', {'grid': grid, 'back_url': self.back_url(request)})


class NominalCopyMixin:
    """
    Source and choices of the copy of nominal values (catalog.nominal_copy), read from the query or the
    posted form: code, color, category (the source), elements (ids of the elements to copy), selected
    (keys of the target article-colours), s (the selection form was submitted; without it all elements
    are chosen) and next (where "Back" leads).
    """

    def read(self, data):
        category_id = data.get('category', '')
        if not (category_id.isascii() and category_id.isdigit()):
            raise Http404
        self.category = get_object_or_404(Category, pk=category_id, tenant=self.request.tenant)
        self.code = data.get('code', '')
        self.color = data.get('color', '')
        self.source = (self.category, self.code, self.color)
        if not Article.objects.filter(tenant=self.request.tenant, category=self.category, code=self.code,
                                      color=self.color).exists():
            raise Http404
        self.elements = source_elements(self.request.tenant, *self.source)
        if data.get('s'):
            chosen = set(data.getlist('elements'))
            self.chosen = [element for element in self.elements if str(element.pk) in chosen]
        else:
            self.chosen = list(self.elements)
        keys = [key for key in data.getlist('selected') if key.isascii() and key.isdigit()]
        self.targets = {key: colour for key, colour in colour_keys(self.request.tenant, keys).items()
                        if colour[0].pk != self.category.pk or colour[1:] != (self.code, self.color)}
        url = data.get('next', '')
        self.back_url = (url if url_has_allowed_host_and_scheme(url, allowed_hosts={self.request.get_host()})
                         else reverse('catalog:nominal_list'))

    def query(self, **extra):
        """The query string that opens the selection or the preview with the current choices."""
        query = QueryDict(mutable=True)
        query.update({'code': self.code, 'color': self.color, 'category': self.category.pk, 's': 1,
                      'next': self.back_url, **extra})
        query.setlist('elements', [element.pk for element in self.chosen])
        query.setlist('selected', list(self.targets))
        return query.urlencode()


class NominalCopyView(TenantAdminRequiredMixin, NominalCopyMixin, View):
    """
    Copying the nominal values of an article-colour, step 1: the elements to copy and the target
    article-colours, found by code and category. The choices are kept in the (GET) form, so they stay
    when searching or moving between pages.
    """

    PAGE_SIZE = 50

    def get(self, request):
        self.read(request.GET)
        search = request.GET.get('q', '').strip()
        # The first time the targets are looked for in the source's category
        category_filter = request.GET.get('filter_category', '') if request.GET.get('s') else str(self.category.pk)
        source_sizes = {size_key(size) for size in ArticleElement.objects.filter(
            article__in=Article.objects.filter(tenant=request.tenant, category=self.category, code=self.code,
                                               color=self.color)).values_list('article__size', flat=True)}
        if request.GET.get('same_code'):
            # All other colours (and categories) of the source's code that have a common size
            same = [row['key'] for row in article_colours(request.tenant, self.code).filter(code=self.code)
                    if any(size_key(size) in source_sizes for size in row['sizes'])]
            self.targets.update(colour_keys(request.tenant, same))
            self.targets = {key: colour for key, colour in self.targets.items()
                            if colour[0].pk != self.category.pk or colour[1:] != (self.code, self.color)}
            search, category_filter = self.code, ''
        candidates = article_colours(request.tenant, search, category_filter).exclude(
            code=self.code, color=self.color, category=self.category)
        page = Paginator(candidates, self.PAGE_SIZE).get_page(request.GET.get('page'))
        rows = list(page.object_list)
        for row in rows:
            row['sizes'] = sorted(row['sizes'], key=size_sort_key)
            row['common'] = sum(size_key(size) in source_sizes for size in row['sizes'])
            row['checked'] = row['key'] in self.targets
        on_page = {row['key'] for row in rows}
        return render(request, 'catalog/nominal_copy.html', {
            'view': self, 'rows': rows, 'page_obj': page, 'search': search, 'category_filter': category_filter,
            'categories': Category.objects.filter(tenant=request.tenant),
            'source_sizes': sorted(source_sizes, key=size_sort_key),
            'chosen_ids': {element.pk for element in self.chosen},
            'hidden_targets': [(key, colour) for key, colour in self.targets.items() if key not in on_page],
        })


class NominalCopyPreviewView(TenantAdminRequiredMixin, NominalCopyMixin, View):
    """Step 2: what the copy would do, nothing is saved yet. Existing different values must be confirmed."""

    def get(self, request):
        self.read(request.GET)
        error = self.check()
        if error:
            messages.error(request, error)
            return redirect(f"{reverse('catalog:nominal_copy')}?{request.GET.urlencode()}")
        plan = plan_copy(request.tenant, self.source, self.targets, self.chosen)
        return render(request, 'catalog/nominal_copy_preview.html', {
            'view': self, 'plan': plan, 'selection_url': f"{reverse('catalog:nominal_copy')}?{request.GET.urlencode()}",
        })

    def check(self):
        if not self.chosen:
            return _('Select at least one element.')
        if not self.targets:
            return _('Select at least one article-colour to copy to.')
        return ''


class NominalCopyRunView(NominalCopyPreviewView):
    """Step 3: the copy itself, if the data did not change since the preview, then the report."""

    def get(self, request):
        return redirect('catalog:nominal_list')

    def post(self, request):
        self.read(request.POST)
        preview_url = f"{reverse('catalog:nominal_copy_preview')}?{self.query()}"
        error = self.check()
        if error:
            messages.error(request, error)
            return redirect(preview_url)
        mode = request.POST.get('mode', '')
        if mode not in COPY_MODES:
            raise Http404
        plan = plan_copy(request.tenant, self.source, self.targets, self.chosen)
        if plan.fingerprint != request.POST.get('fingerprint'):
            messages.warning(request, _('The nominal values changed after the preview was shown. Check the preview '
                                        'again; nothing was copied.'))
            return redirect(preview_url)
        if mode == OVERWRITE and plan.conflict_count and not request.POST.get('confirmed'):
            messages.error(request, _('Confirm that the existing nominal values will be overwritten.'))
            return redirect(preview_url)
        created, updated = apply_copy(plan, request.tenant, request.user, mode)
        return render(request, 'catalog/nominal_copy_result.html', {
            'view': self, 'plan': plan, 'mode': mode, 'created': created, 'updated': updated,
            'kept': 0 if mode == OVERWRITE else plan.conflict_count,
        })


class ArticleImportView(TenantAdminRequiredMixin, FormView):
    form_class = CsvImportForm
    template_name = 'catalog/article_import.html'

    def form_valid(self, form):
        try:
            result = import_articles(form.cleaned_data['file'].read(), self.request.tenant, self.request.user)
        except InvalidFile:
            form.add_error('file', INVALID_FILE_MESSAGE)
            return self.form_invalid(form)
        return self.render_to_response(self.get_context_data(form=CsvImportForm(), result=result))
