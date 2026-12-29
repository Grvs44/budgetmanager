'''Tests for TotalView, ExportView, Pagination, and Admin classes'''
# pylint:disable=no-member
from datetime import date
from decimal import Decimal

from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase

from budgetmanager import admin, models

User = get_user_model()

API_PREFIX = '/budgetmanager/api'


class TotalAndExportViewTestCase(TestCase):
    '''TestCase for TotalView and ExportView'''

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('misc_user', password='password')
        cls.other = User.objects.create_user('misc_other', password='password')

    def setUp(self):
        self.budget = models.Budget.objects.create(
            user=self.user, name='Personal', description='Mine')
        self.payee = models.Payee.objects.create(
            budget=self.budget, name='Employer', description='Salary')
        models.Payment.objects.create(
            payee=self.payee,
            amount=Decimal('250.00'),
            date=date(2025, 5, 1),
            notes='May pay',
        )

        shared_budget = models.Budget.objects.create(user=self.other, name='Shared')
        models.BudgetShare.objects.create(budget=shared_budget, user=self.user)
        shared_payee = models.Payee.objects.create(budget=shared_budget, name='Dinner')
        models.Payment.objects.create(
            payee=shared_payee,
            amount=Decimal('-30.50'),
            date=date(2025, 5, 2),
        )
        models.Payment.objects.create(
            payee=shared_payee,
            amount=Decimal('-100.00'),
            date=date(2025, 5, 3),
            pending=True,
        )

    def test_total_view(self):
        '''TotalView requires auth and returns formatted sum of owned and shared payments'''
        self.assertEqual(self.client.get(f'{API_PREFIX}/total/').status_code, 403)

        self.client.force_login(self.user)
        response = self.client.get(f'{API_PREFIX}/total/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), '219.50')

    def test_export_view(self):
        '''ExportView requires auth and exports only owned budgets'''
        self.assertEqual(self.client.get(f'{API_PREFIX}/export/').status_code, 403)

        self.client.force_login(self.user)
        response = self.client.get(f'{API_PREFIX}/export/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [
            {
                'name': 'Personal',
                'description': 'Mine',
                'active': True,
                'payees': [
                    {
                        'name': 'Employer',
                        'description': 'Salary',
                        'payments': [
                            {
                                'amount': '250.00',
                                'date': '2025-05-01',
                                'pending': False,
                                'notes': 'May pay',
                            }
                        ],
                    }
                ],
            }
        ])


class PaginationTestCase(TestCase):
    '''TestCase for custom relative-link LimitOffsetPagination'''

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('page_user', password='password')
        for i in range(15):
            models.Budget.objects.create(
                user=cls.user,
                name=f'Budget {i:02d}',
                active=True,
            )

    def test_default_limit_and_relative_next_previous_links(self):
        '''Pagination returns relative query-string links and preserves query params'''
        self.client.force_login(self.user)

        page1 = self.client.get(f'{API_PREFIX}/budget/?ordering=name').json()
        self.assertEqual(page1['count'], 15)
        self.assertEqual(len(page1['results']), 10)
        self.assertIsNone(page1['previous'])
        self.assertEqual(page1['next'], '?offset=10&ordering=name')

        # Middle page with explicit limit tests both next and previous with offset
        mid = self.client.get(
            f'{API_PREFIX}/budget/?limit=5&offset=5&ordering=name'
        ).json()
        self.assertEqual(len(mid['results']), 5)
        self.assertEqual(mid['next'], '?limit=5&offset=10&ordering=name')
        self.assertEqual(mid['previous'], '?limit=5&ordering=name')

        # Third page has previous with offset=5 and no next
        page3 = self.client.get(
            f'{API_PREFIX}/budget/?limit=5&offset=10&ordering=name'
        ).json()
        self.assertEqual(len(page3['results']), 5)
        self.assertIsNone(page3['next'])
        self.assertEqual(page3['previous'], '?limit=5&offset=5&ordering=name')


class AdminTestCase(TestCase):
    '''TestCase for custom Django admin classes'''

    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_superuser(
            'admin_staff', 'admin@example.com', 'password')
        cls.member = User.objects.create_user('admin_member', password='password')

    def setUp(self):
        self.site = AdminSite()
        self.factory = RequestFactory()
        self.budget = models.Budget.objects.create(
            user=self.staff, name='Admin Budget', modified_by=self.staff)
        self.payee = models.Payee.objects.create(
            budget=self.budget, name='Admin Payee')
        self.payment = models.Payment.objects.create(
            payee=self.payee, amount=Decimal('10.00'), date=date(2025, 6, 1))

    def test_base_admin_save_model_clears_modified_by(self):
        '''BaseAdmin.save_model sets modified_by to None when saved via admin'''
        model_admin = admin.BudgetAdmin(models.Budget, self.site)
        request = self.factory.post('/admin/')
        request.user = self.staff

        model_admin.save_model(request, self.budget, form=None, change=True)
        self.budget.refresh_from_db()
        self.assertIsNone(self.budget.modified_by)

    def test_budget_share_admin_readonly_fields(self):
        '''BudgetShareAdmin uses different readonly fields for create vs change'''
        model_admin = admin.BudgetShareAdmin(models.BudgetShare, self.site)
        request = self.factory.get('/admin/')
        request.user = self.staff

        self.assertEqual(
            model_admin.get_readonly_fields(request, obj=None),
            ('added_by',),
        )
        share = models.BudgetShare.objects.create(
            budget=self.budget, user=self.member)
        self.assertEqual(
            model_admin.get_readonly_fields(request, obj=share),
            ('user', 'budget', 'added_by'),
        )

    def test_payment_admin_display_helpers(self):
        '''PaymentAdmin helper methods return the parent budget and payee names'''
        self.assertEqual(
            admin.PaymentAdmin._budget_name(self.payment), 'Admin Budget'
        )
        self.assertEqual(
            admin.PaymentAdmin._payee_name(self.payment), 'Admin Payee'
        )
