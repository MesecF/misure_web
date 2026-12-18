from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import get_format
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.views import View

from accounts.mixins import TenantAdminRequiredMixin, TenantRequiredMixin
from catalog.models import Category, CategoryElement
from mes.session import allow_opener, current_launch, end_launch

from .entry import (EntryForm, correction_tolerances, elements_for, find_article, parse_employee_number, save_measurement,
                    todays_measurements, tolerances_for, update_measurement)
from .export import to_csv, to_xlsx
from .listing import MeasurementFilter, attach_values
from .models import Measurement

SESSION_EMPLOYEE_NUMBER = 'employee_number'
MAX_EXPORT_DAYS = 366


class MeasurementEntryView(TenantRequiredMixin, View):
    """
    Entry page. The article panel (elements and today's measurements) is loaded
    with HTMX when a barcode is scanned and replaced after each save.
    """

    def get(self, request):
        # Opened from the MES (mes/views.py): employee and article filled in and locked
        launch = current_launch(request, request.GET.get('launch'))
        if launch:
            return allow_opener(render(request, 'measurements/entry.html', {
                'employee_number': launch['employee_number'],
                'launch': launch,
            }))
        return render(request, 'measurements/entry.html', {
            'employee_number': request.session.get(SESSION_EMPLOYEE_NUMBER, ''),
        })

    def post(self, request):
        launch_id = request.POST.get('launch')
        launch = current_launch(request, launch_id)
        if launch_id and not launch:
            # Saved already, or another launch started in this browser since the page was opened
            return self.render_panel(request, error=_('This measurement window is no longer valid. Close it and '
                                                      'start the measurement again.'))
        # In launch mode the employee and article are those of the launch, whatever the page sent
        data = ({'employee_number': str(launch['employee_number']), 'barcode': launch['barcode']} if launch
                else request.POST)
        employee_number, article, error, error_field = self.check_employee_and_article(request, data)
        if error:
            return self.render_panel(request, error=error, error_field=error_field)
        elements = elements_for(article)
        # Read now: the nominal values saved with the measurement are those valid when it is saved
        tolerances = tolerances_for(article, elements)
        form = EntryForm.from_post(elements, request.POST, tolerances)
        if not form.is_valid:
            return self.render_panel(request, article=article, form=form)
        if launch:
            # One measurement per launch: the window tells the MES and closes (measurement_entry.js)
            save_measurement(article, employee_number, form, request.user, mes_reference=launch['mes_reference'])
            end_launch(request)
            return render(request, 'mes/launch_saved.html', {'mes_reference': launch['mes_reference']})
        measurement = save_measurement(article, employee_number, form, request.user)
        # A new measurement starts right away for the same article and employee
        return self.render_panel(request, article=article, form=EntryForm(elements, tolerances=tolerances),
                                 saved=measurement)

    @staticmethod
    def check_employee_and_article(request, data):
        """
        Returns (employee_number, article, error, error_field); error_field is the input
        the cursor goes back to. A valid employee number is remembered for the session.
        """
        employee_number, error = parse_employee_number(data.get('employee_number'))
        if error:
            return None, None, error, 'employee_number'
        request.session[SESSION_EMPLOYEE_NUMBER] = employee_number
        article, error = find_article(request.tenant, data.get('barcode'))
        return employee_number, article, error, 'barcode' if error else ''

    @staticmethod
    def render_panel(request, article=None, form=None, error='', error_field='', saved=None):
        context = {'article': article, 'form': form, 'error': error, 'error_field': error_field, 'saved': saved}
        if article is not None:
            measurements = todays_measurements(article, form.elements)
            context['todays_measurements'] = measurements
            # The note column only when a measurement has one
            context['todays_notes'] = any(measurement.note for measurement in measurements)
        return render(request, 'measurements/partials/article_panel.html', context)


class ArticlePanelView(MeasurementEntryView):
    """HTMX: panel for the scanned barcode."""

    http_method_names = ['get']

    def get(self, request):
        employee_number, article, error, error_field = self.check_employee_and_article(request, request.GET)
        if error:
            return self.render_panel(request, error=error, error_field=error_field)
        elements = elements_for(article)
        form = EntryForm(elements, tolerances=tolerances_for(article, elements))
        return self.render_panel(request, article=article, form=form)


def safe_next(request, default):
    """The list URL with its filters to go back to, if it points to this site."""
    next_url = request.POST.get('next') or request.GET.get('next') or ''
    if url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return next_url
    return default


class MeasurementListView(TenantRequiredMixin, View):
    paginate_by = 50

    def get(self, request):
        measurement_filter = MeasurementFilter(request)
        measurements = measurement_filter.queryset()
        columns = measurement_filter.columns(measurements)
        page = Paginator(measurements.prefetch_related('values'), self.paginate_by).get_page(request.GET.get('page'))
        attach_values(page.object_list, columns)
        query = request.GET.copy()
        query.pop('page', None)
        return render(request, 'measurements/measurement_list.html', {
            'filter': measurement_filter,
            'columns': columns,
            'page_obj': page,
            'filter_query': query.urlencode(),
            'date_format': get_format('SHORT_DATE_FORMAT'),
        })


class MeasurementExportView(TenantRequiredMixin, View):
    """Exports all measurements matching the filters (not only the current page)."""

    def get(self, request, file_format):
        if file_format not in ('xlsx', 'csv'):
            raise Http404
        measurement_filter = MeasurementFilter(request)
        # A very long range would keep a server worker busy for minutes (and could exhaust memory).
        # Back to the list with a message; the page's download script follows the redirect.
        if (measurement_filter.date_to - measurement_filter.date_from).days >= MAX_EXPORT_DAYS:
            messages.error(request, _('An export can cover at most %(days)d days. Choose a shorter date range.')
                           % {'days': MAX_EXPORT_DAYS})
            params = request.GET.copy()
            params.pop('labels', None)
            return redirect(f"{reverse('measurements:list')}?{params.urlencode()}")
        measurements = measurement_filter.queryset()
        columns = measurement_filter.columns(measurements)
        measurements = attach_values(list(measurements.prefetch_related('values')), columns)
        if measurement_filter.all_categories:
            category = 'all'
        else:
            category = slugify(measurement_filter.category.code) if measurement_filter.category else 'none'
        filename = f'measurements_{category}_{measurement_filter.date_from}_{measurement_filter.date_to}'
        export = to_xlsx if file_format == 'xlsx' else to_csv
        # Element columns as shown on the list page ("show element names" switch); codes by default
        element_names = request.GET.get('labels') == 'names'
        return export(measurements, columns, measurement_filter.include_deleted, element_names, filename)


class MeasurementDetailView(TenantRequiredMixin, View):
    """Details of a measurement; the admin can correct the employee number and values here."""

    def get(self, request, pk):
        measurement = self.get_measurement(request, pk)
        elements = self.elements_for(measurement)
        raw = {value.element_id: str(value.value) for value in measurement.values.all()}
        form = EntryForm(elements, raw=raw, tolerances=correction_tolerances(measurement, elements),
                         note=measurement.note)
        return self.render(request, measurement, form, str(measurement.employee_number))

    def post(self, request, pk):
        if not request.user.is_tenant_admin:
            raise PermissionDenied
        measurement = self.get_measurement(request, pk)
        if measurement.deleted_at:
            raise PermissionDenied
        elements = self.elements_for(measurement)
        form = EntryForm.from_post(elements, request.POST, correction_tolerances(measurement, elements))
        employee_number, employee_error = parse_employee_number(request.POST.get('employee_number'))
        if employee_error or not form.is_valid:
            return self.render(request, measurement, form, request.POST.get('employee_number', ''), employee_error)
        if update_measurement(measurement, employee_number, form, request.user):
            messages.success(request, _('Measurement corrected.'))
        return redirect(safe_next(request, reverse('measurements:list')))

    @staticmethod
    def get_measurement(request, pk):
        measurements = Measurement.objects.select_related('created_by', 'updated_by', 'deleted_by')
        # Deleted measurements are only shown to the admin, as in the list
        if not request.user.is_tenant_admin:
            measurements = measurements.filter(deleted_at__isnull=True)
        return get_object_or_404(measurements.prefetch_related('values'), pk=pk, tenant=request.tenant)

    @staticmethod
    def elements_for(measurement):
        """The category's active elements in their order, plus elements that have a value in the measurement."""
        category = Category.objects.filter(tenant=measurement.tenant, code__iexact=measurement.category_code).first()
        elements = CategoryElement.active_elements(category) if category else []
        shown = {element.pk for element in elements}
        with_values = [value.element for value in measurement.values.select_related('element')
                       if value.element_id not in shown]
        return elements + sorted(with_values, key=lambda element: element.code)

    @staticmethod
    def render(request, measurement, form, employee_number, employee_error=''):
        # Read-only view: values in the order of the elements (category order, then removed elements)
        position = {element.pk: index for index, element in enumerate(form.elements)}
        values = sorted(measurement.values.all(),
                        key=lambda value: (position.get(value.element_id, len(position)), value.element_code))
        return render(request, 'measurements/measurement_detail.html', {
            'measurement': measurement,
            'values': values,
            # Columns for the nominal value and tolerance only when a value was measured against one
            'has_tolerances': any(value.tolerance for value in values),
            'form': form,
            'employee_number': employee_number,
            'employee_error': employee_error,
            'can_edit': request.user.is_tenant_admin and not measurement.deleted_at,
            'next': safe_next(request, reverse('measurements:list')),
        })


class MeasurementDeleteView(TenantAdminRequiredMixin, View):
    """Marks the measurement as deleted; it can be restored."""

    def post(self, request, pk):
        measurement = get_object_or_404(Measurement, pk=pk, tenant=request.tenant, deleted_at__isnull=True)
        measurement.deleted_at = timezone.now()
        measurement.deleted_by = request.user
        measurement.save(update_fields=['deleted_at', 'deleted_by'])
        messages.success(request, _('Measurement deleted.'))
        return redirect(safe_next(request, reverse('measurements:list')))


class MeasurementRestoreView(TenantAdminRequiredMixin, View):
    def post(self, request, pk):
        measurement = get_object_or_404(Measurement, pk=pk, tenant=request.tenant, deleted_at__isnull=False)
        measurement.deleted_at = None
        measurement.deleted_by = None
        measurement.updated_at = timezone.now()
        measurement.updated_by = request.user
        measurement.save(update_fields=['deleted_at', 'deleted_by', 'updated_at', 'updated_by'])
        messages.success(request, _('Measurement restored.'))
        return redirect(safe_next(request, reverse('measurements:list')))
