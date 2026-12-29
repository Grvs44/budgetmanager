'''Tests for PaymentViewSet and IsPaymentOwner permissions'''
# pylint:disable=no-member
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from budgetmanager import models

User = get_user_model()

API_PREFIX = '/budgetmanager/api'


class PaymentViewSetTestCase(TestCase):
    '''TestCase for PaymentViewSet CRUD, filtering, ordering, and permissions'''

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user('pm_owner', password='password')
        cls.editor = User.objects.create_user('pm_editor', password='password')
        cls.viewer = User.objects.create_user('pm_viewer', password='password')
        cls.stranger = User.objects.create_user('pm_stranger', password='password')

    def setUp(self):
        self.budget1 = models.Budget.objects.create(user=self.owner, name='Daily')
        budget2 = models.Budget.objects.create(user=self.owner, name='Travel')
        stranger_budget = models.Budget.objects.create(
            user=self.stranger, name='Private')

        models.BudgetShare.objects.create(
            budget=self.budget1, user=self.editor, can_edit=True)
        models.BudgetShare.objects.create(
            budget=self.budget1, user=self.viewer, can_edit=False)

        self.payee1 = models.Payee.objects.create(budget=self.budget1, name='Cafe')
        self.payee2 = models.Payee.objects.create(budget=budget2, name='Rail')
        stranger_payee = models.Payee.objects.create(
            budget=stranger_budget, name='Secret')

        self.p1 = models.Payment.objects.create(
            payee=self.payee1,
            amount=Decimal('-5.00'),
            date=date(2025, 1, 10),
            pending=False,
            notes='Coffee',
        )
        self.p2 = models.Payment.objects.create(
            payee=self.payee1,
            amount=Decimal('20.00'),
            date=date(2025, 1, 20),
            pending=True,
            notes='Refund',
        )
        self.p3 = models.Payment.objects.create(
            payee=self.payee2,
            amount=Decimal('-50.00'),
            date=date(2025, 2, 1),
            pending=False,
            notes='Ticket',
        )
        models.Payment.objects.create(
            payee=stranger_payee,
            amount=Decimal('100.00'),
            date=date(2025, 2, 5),
        )

    def test_unauthenticated_rejected(self):
        '''Unauthenticated requests to payment endpoints return 403'''
        self.assertEqual(self.client.get(f'{API_PREFIX}/payment/').status_code, 403)
        self.assertEqual(
            self.client.get(f'{API_PREFIX}/payment/{self.p1.id}/').status_code, 403
        )

    def test_list_uses_partial_serializer_and_scopes_queryset(self):
        '''List uses PaymentListSerializer and excludes unshared budgets'''
        self.client.force_login(self.owner)
        results = self.client.get(f'{API_PREFIX}/payment/').json()['results']
        self.assertEqual({r['id'] for r in results}, {self.p1.id, self.p2.id, self.p3.id})
        self.assertEqual(set(results[0].keys()), {'id', 'payee', 'amount', 'date'})

        self.client.force_login(self.viewer)
        shared_results = self.client.get(f'{API_PREFIX}/payment/').json()['results']
        self.assertEqual({r['id'] for r in shared_results}, {self.p1.id, self.p2.id})

    def test_list_filters_and_ordering(self):
        '''List filters by payee, budget, pending, amount range, date range, and orders'''
        self.client.force_login(self.owner)

        by_payee = self.client.get(
            f'{API_PREFIX}/payment/?payee={self.payee2.id}'
        ).json()['results']
        self.assertEqual([r['id'] for r in by_payee], [self.p3.id])

        by_budget = self.client.get(
            f'{API_PREFIX}/payment/?payee__budget={self.budget1.id}'
        ).json()['results']
        self.assertEqual({r['id'] for r in by_budget}, {self.p1.id, self.p2.id})

        by_pending = self.client.get(
            f'{API_PREFIX}/payment/?pending=true'
        ).json()['results']
        self.assertEqual([r['id'] for r in by_pending], [self.p2.id])

        by_amount_gt = self.client.get(
            f'{API_PREFIX}/payment/?amount__gt=0'
        ).json()['results']
        self.assertEqual([r['id'] for r in by_amount_gt], [self.p2.id])

        by_amount_lt = self.client.get(
            f'{API_PREFIX}/payment/?amount__lt=-10'
        ).json()['results']
        self.assertEqual([r['id'] for r in by_amount_lt], [self.p3.id])

        by_date_gt = self.client.get(
            f'{API_PREFIX}/payment/?date__gt=2025-01-15'
        ).json()['results']
        self.assertEqual({r['id'] for r in by_date_gt}, {self.p2.id, self.p3.id})

        ordered = self.client.get(
            f'{API_PREFIX}/payment/?ordering=amount'
        ).json()['results']
        self.assertEqual([r['id'] for r in ordered], [self.p3.id, self.p1.id, self.p2.id])

    def test_create_payment(self):
        '''Owner can create a payment with modified_by set automatically'''
        self.client.force_login(self.owner)
        response = self.client.post(
            f'{API_PREFIX}/payment/',
            {
                'payee': self.payee1.id,
                'amount': '-12.34',
                'date': '2025-03-01',
                'pending': False,
                'notes': 'Lunch',
            },
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data['amount'], '-12.34')
        self.assertEqual(data['notes'], 'Lunch')
        self.assertEqual(data['modified_by'], self.owner.id)

    def test_retrieve_update_delete_and_edit_permissions(self):
        '''Viewer can read only; editor can edit/delete; stranger gets 404'''
        self.client.force_login(self.stranger)
        self.assertEqual(
            self.client.get(f'{API_PREFIX}/payment/{self.p1.id}/').status_code, 404
        )

        self.client.force_login(self.viewer)
        self.assertEqual(
            self.client.get(f'{API_PREFIX}/payment/{self.p1.id}/').status_code, 200
        )
        self.assertEqual(
            self.client.get(f'{API_PREFIX}/payment/{self.p1.id}/edit/').json(), False
        )
        self.assertEqual(
            self.client.patch(
                f'{API_PREFIX}/payment/{self.p1.id}/',
                {'amount': '-9.99'},
                content_type='application/json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(f'{API_PREFIX}/payment/{self.p1.id}/').status_code, 403
        )

        self.client.force_login(self.editor)
        self.assertEqual(
            self.client.get(f'{API_PREFIX}/payment/{self.p1.id}/edit/').json(), True
        )
        put_resp = self.client.put(
            f'{API_PREFIX}/payment/{self.p1.id}/',
            {
                'payee': self.payee1.id,
                'amount': '-5.00',
                'date': '2025-01-10',
                'pending': False,
                'notes': 'Updated coffee',
            },
            content_type='application/json',
        )
        self.assertEqual(put_resp.status_code, 200)
        self.assertEqual(put_resp.json()['notes'], 'Updated coffee')
        self.assertEqual(put_resp.json()['modified_by'], self.editor.id)

        patch_resp = self.client.patch(
            f'{API_PREFIX}/payment/{self.p1.id}/',
            {'pending': True},
            content_type='application/json',
        )
        self.assertEqual(patch_resp.status_code, 200)
        self.assertTrue(patch_resp.json()['pending'])

        self.assertEqual(
            self.client.delete(f'{API_PREFIX}/payment/{self.p1.id}/').status_code, 204
        )
        self.assertFalse(models.Payment.objects.filter(pk=self.p1.id).exists())
