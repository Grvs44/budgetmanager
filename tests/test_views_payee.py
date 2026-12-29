'''Tests for PayeeViewSet and IsPayeeOwner permissions'''
# pylint:disable=no-member
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from budgetmanager import models

User = get_user_model()

API_PREFIX = '/budgetmanager/api'


class PayeeViewSetTestCase(TestCase):
    '''TestCase for PayeeViewSet CRUD, filtering, permissions, and custom actions'''

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user('p_owner', password='password')
        cls.editor = User.objects.create_user('p_editor', password='password')
        cls.viewer = User.objects.create_user('p_viewer', password='password')
        cls.stranger = User.objects.create_user('p_stranger', password='password')

    def setUp(self):
        self.budget1 = models.Budget.objects.create(user=self.owner, name='Budget 1')
        self.budget2 = models.Budget.objects.create(user=self.owner, name='Budget 2')
        self.stranger_budget = models.Budget.objects.create(
            user=self.stranger, name='Stranger Budget')

        models.BudgetShare.objects.create(
            budget=self.budget1, user=self.editor, can_edit=True)
        models.BudgetShare.objects.create(
            budget=self.budget1, user=self.viewer, can_edit=False)

        self.payee1 = models.Payee.objects.create(
            budget=self.budget1, name='Alpha Store', description='First shop')
        self.payee2 = models.Payee.objects.create(
            budget=self.budget2, name='Beta Store', description='Second shop')
        self.stranger_payee = models.Payee.objects.create(
            budget=self.stranger_budget, name='Hidden Store')

    def test_unauthenticated_rejected(self):
        '''Unauthenticated requests to payee endpoints return 403'''
        self.assertEqual(self.client.get(f'{API_PREFIX}/payee/').status_code, 403)
        self.assertEqual(
            self.client.get(f'{API_PREFIX}/payee/{self.payee1.id}/').status_code, 403
        )

    def test_list_scoping_filtering_search_and_ordering(self):
        '''List uses PayeeListSerializer and supports budget filter, search, and ordering'''
        self.client.force_login(self.owner)
        response = self.client.get(f'{API_PREFIX}/payee/')
        self.assertEqual(response.status_code, 200)
        results = response.json()['results']
        self.assertEqual({r['name'] for r in results}, {'Alpha Store', 'Beta Store'})
        self.assertEqual(set(results[0].keys()), {'id', 'name', 'budget'})

        by_budget = self.client.get(
            f'{API_PREFIX}/payee/?budget={self.budget1.id}'
        ).json()['results']
        self.assertEqual([r['id'] for r in by_budget], [self.payee1.id])

        by_search = self.client.get(
            f'{API_PREFIX}/payee/?search=Beta'
        ).json()['results']
        self.assertEqual([r['id'] for r in by_search], [self.payee2.id])

        ordered = self.client.get(
            f'{API_PREFIX}/payee/?ordering=-name'
        ).json()['results']
        self.assertEqual([r['name'] for r in ordered], ['Beta Store', 'Alpha Store'])

    def test_create_payee(self):
        '''Owner can create a payee and modified_by is set automatically'''
        self.client.force_login(self.owner)
        response = self.client.post(
            f'{API_PREFIX}/payee/',
            {
                'name': 'Gamma Store',
                'description': 'Third shop',
                'budget': self.budget1.id,
            },
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data['name'], 'Gamma Store')
        self.assertEqual(data['budget'], self.budget1.id)
        self.assertEqual(data['modified_by'], self.owner.id)

    def test_retrieve_update_delete_permissions(self):
        '''Viewer can read only; editor and owner can update and delete; stranger gets 404'''
        self.client.force_login(self.stranger)
        self.assertEqual(
            self.client.get(f'{API_PREFIX}/payee/{self.payee1.id}/').status_code, 404
        )

        self.client.force_login(self.viewer)
        self.assertEqual(
            self.client.get(f'{API_PREFIX}/payee/{self.payee1.id}/').status_code, 200
        )
        self.assertEqual(
            self.client.patch(
                f'{API_PREFIX}/payee/{self.payee1.id}/',
                {'name': 'Blocked'},
                content_type='application/json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(f'{API_PREFIX}/payee/{self.payee1.id}/').status_code, 403
        )

        self.client.force_login(self.editor)
        put_resp = self.client.put(
            f'{API_PREFIX}/payee/{self.payee1.id}/',
            {
                'name': 'Alpha Renamed',
                'description': 'First shop',
                'budget': self.budget1.id,
            },
            content_type='application/json',
        )
        self.assertEqual(put_resp.status_code, 200)
        self.assertEqual(put_resp.json()['name'], 'Alpha Renamed')
        self.assertEqual(put_resp.json()['modified_by'], self.editor.id)

        patch_resp = self.client.patch(
            f'{API_PREFIX}/payee/{self.payee1.id}/',
            {'description': 'Updated description'},
            content_type='application/json',
        )
        self.assertEqual(patch_resp.status_code, 200)
        self.assertEqual(patch_resp.json()['description'], 'Updated description')

        self.assertEqual(
            self.client.delete(f'{API_PREFIX}/payee/{self.payee1.id}/').status_code, 204
        )
        self.assertFalse(models.Payee.objects.filter(pk=self.payee1.id).exists())

    def test_total_and_edit_actions(self):
        '''Payee total and edit actions return expected values'''
        models.Payment.objects.create(
            payee=self.payee1, amount=Decimal('-14.50'), date=date(2025, 1, 10))
        models.Payment.objects.create(
            payee=self.payee1, amount=Decimal('-5.00'), date=date(2025, 1, 11), pending=True)

        self.client.force_login(self.viewer)
        total_resp = self.client.get(f'{API_PREFIX}/payee/{self.payee1.id}/total/')
        self.assertEqual(total_resp.status_code, 200)
        self.assertEqual(total_resp.json(), '-14.50')

        self.assertEqual(
            self.client.get(f'{API_PREFIX}/payee/{self.payee1.id}/edit/').json(), False
        )

        self.client.force_login(self.editor)
        self.assertEqual(
            self.client.get(f'{API_PREFIX}/payee/{self.payee1.id}/edit/').json(), True
        )
