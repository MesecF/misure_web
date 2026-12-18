import json
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Tenant, User
from catalog.models import Article, Category, CategoryElement, Element
from measurements.models import Measurement

from .models import ApiKey, LaunchToken, hash_secret
from .session import SESSION_LAUNCH


class LaunchTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = Tenant.objects.create(code='A', name='Company A')
        cls.other_tenant = Tenant.objects.create(code='B', name='Company B')
        cls.user = User.objects.create_user('operator', tenant=cls.tenant, role='user')
        cls.admin = User.objects.create_user('admin', tenant=cls.tenant, role='admin')
        cls.other_user = User.objects.create_user('operator', tenant=cls.other_tenant, role='user')
        category = Category.objects.create(tenant=cls.tenant, code='NIKE', name='Nike', created_by=cls.admin)
        cls.article = Article.objects.create(tenant=cls.tenant, code='A1', color='BLACK', size='M', category=category,
                                             barcode='4006381333931', created_by=cls.admin)
        cls.length = Element.objects.create(tenant=cls.tenant, code='L', name='Length', unit='cm', created_by=cls.admin)
        CategoryElement.objects.create(tenant=cls.tenant, category=category, element=cls.length, sort_order=10,
                                       created_by=cls.admin)
        cls.api_key = ApiKey(tenant=cls.tenant, name='MES')
        cls.raw_key = cls.api_key.set_new_key()
        cls.api_key.save()

    def ask(self, key=None, **data):
        body = {'employee_number': 728, 'barcode': '4006381333931', 'mes_reference': 'SF26090000004664'}
        body.update(data)
        return self.client.post(reverse('mes:launch_api'), json.dumps(body), content_type='application/json',
                                headers={'X-API-Key': self.raw_key if key is None else key})

    def launch_url(self, **data):
        response = self.ask(**data)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()['url']


class LaunchApiTests(LaunchTestCase):
    def test_returns_a_one_time_link(self):
        url = self.launch_url()
        self.assertTrue(url.startswith('http://testserver/launch/'))
        token = LaunchToken.objects.get()
        self.assertEqual((token.tenant, token.employee_number, token.barcode, token.mes_reference),
                         (self.tenant, 728, '4006381333931', 'SF26090000004664'))
        # Only the hash is stored
        self.assertNotIn(token.token_hash, url)
        self.assertEqual(token.token_hash, hash_secret(url.rstrip('/').rsplit('/', 1)[1]))
        self.api_key.refresh_from_db()
        self.assertIsNotNone(self.api_key.last_used_at)

    def test_wrong_missing_or_inactive_key_is_refused(self):
        self.assertEqual(self.ask(key='wrong').status_code, 401)
        self.assertEqual(self.ask(key='').status_code, 401)
        ApiKey.objects.update(is_active=False)
        self.assertEqual(self.ask().status_code, 401)
        self.assertFalse(LaunchToken.objects.exists())

    def test_unknown_barcode_is_refused(self):
        response = self.ask(barcode='5901234123457')
        self.assertEqual(response.status_code, 404)
        self.assertIn('5901234123457', response.json()['error'])

    def test_invalid_request(self):
        self.assertEqual(self.ask(employee_number='abc').status_code, 400)
        self.assertEqual(self.ask(mes_reference='x' * 101).status_code, 400)
        response = self.client.post(reverse('mes:launch_api'), 'not json', content_type='application/json',
                                    headers={'X-API-Key': self.raw_key})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get(reverse('mes:launch_api'), headers={'X-API-Key': self.raw_key}).status_code,
                         405)

    def test_company_without_user_account(self):
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.ask().status_code, 409)


class LaunchLinkTests(LaunchTestCase):
    def test_link_logs_in_the_user_account_and_opens_entry_locked(self):
        response = self.client.get(self.launch_url())
        token = LaunchToken.objects.get()
        self.assertRedirects(response, f"{reverse('measurements:entry')}?launch={token.pk}")
        self.assertEqual(response['Cross-Origin-Opener-Policy'], 'unsafe-none')
        self.assertEqual(int(self.client.session['_auth_user_id']), self.user.pk)
        page = self.client.get(response['Location'])
        self.assertEqual(page['Cross-Origin-Opener-Policy'], 'unsafe-none')
        self.assertContains(page, 'data-launch="%d"' % token.pk)
        self.assertContains(page, 'value="4006381333931" readonly')
        self.assertNotContains(page, 'id="new-article"')

    def test_link_works_only_once(self):
        url = self.launch_url()
        self.client.get(url)
        self.client.logout()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 410)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_expired_link(self):
        url = self.launch_url()
        LaunchToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.client.get(url).status_code, 410)

    def test_user_account_stays_logged_in_anyone_else_is_switched(self):
        self.client.force_login(self.user)
        session_key = self.client.session.session_key
        self.client.get(self.launch_url())
        self.assertEqual(int(self.client.session['_auth_user_id']), self.user.pk)
        self.assertEqual(self.client.session.session_key, session_key)  # no new login
        for other in (self.admin, self.other_user):
            self.client.force_login(other)
            self.client.get(self.launch_url())
            self.assertEqual(int(self.client.session['_auth_user_id']), self.user.pk)

    def test_entry_without_the_launch_is_the_ordinary_page(self):
        self.client.get(self.launch_url())
        page = self.client.get(reverse('measurements:entry'))
        self.assertContains(page, 'id="new-article"')
        self.assertNotContains(page, 'data-launch=')


class LaunchSaveTests(LaunchTestCase):
    def setUp(self):
        self.client.get(self.launch_url())
        self.launch_id = LaunchToken.objects.get().pk

    def save(self, **data):
        body = {'launch': self.launch_id, f'element_{self.length.pk}': '12.5'}
        body.update(data)
        return self.client.post(reverse('measurements:entry'), body)

    def test_saved_with_the_mes_reference_and_the_window_is_told(self):
        # Employee and barcode sent by the page are ignored: the launch's are used
        response = self.save(employee_number='999', barcode='5901234123457')
        self.assertContains(response, 'data-launch-saved="SF26090000004664"')
        measurement = Measurement.objects.get()
        self.assertEqual((measurement.employee_number, measurement.article, measurement.mes_reference),
                         (728, self.article, 'SF26090000004664'))
        self.assertNotIn(SESSION_LAUNCH, self.client.session)

    def test_only_one_measurement_per_launch(self):
        self.save()
        response = self.save()
        self.assertContains(response, 'no longer valid')
        self.assertEqual(Measurement.objects.count(), 1)

    def test_invalid_values_keep_the_launch(self):
        response = self.save(**{f'element_{self.length.pk}': 'abc'})
        self.assertNotContains(response, 'data-launch-saved')
        self.assertIn(SESSION_LAUNCH, self.client.session)
        self.assertContains(self.save(), 'data-launch-saved')

    def test_ordinary_save_has_no_mes_reference(self):
        self.client.post(reverse('measurements:entry'), {
            'employee_number': '5', 'barcode': '4006381333931', f'element_{self.length.pk}': '10'})
        self.assertEqual(Measurement.objects.get().mes_reference, '')
