'''Tests for BudgetViewSet and IsBudgetOwner permissions'''
# pylint:disable=no-member
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from budgetmanager import models

User = get_user_model()

API_PREFIX = '/budgetmanager/api'


class BudgetViewSetTestCase(TestCase):
    '''TestCase for BudgetViewSet CRUD, filtering, permissions, and custom actions'''

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user('b_owner', password='password')
        cls.editor = User.objects.create_user('b_editor', password='password')
        cls.viewer = User.objects.create_user('b_viewer', password='password')
        cls.stranger = User.objects.create_user('b_stranger', password='password')

    def setUp(self):
        self.budget = models.Budget.objects.create(
            user=self.owner,
            name='Groceries',
            description='Food budget',
            active=True,
        )
        self.inactive_budget = models.Budget.objects.create(
            user=self.owner,
            name='Archived Trip',
            description='Past holiday',
            active=False,
        )
        self.other_budget = models.Budget.objects.create(
            user=self.stranger,
            name='Stranger Budget',
            active=True,
        )
        models.BudgetShare.objects.create(
            budget=self.budget, user=self.editor, can_edit=True)
        models.BudgetShare.objects.create(
            budget=self.budget, user=self.viewer, can_edit=False)

    def test_unauthenticated_rejected(self):
        '''Unauthenticated requests to budget endpoints return 403'''
        self.assertEqual(self.client.get(f'{API_PREFIX}/budget/').status_code, 403)
        self.assertEqual(
            self.client.post(f'{API_PREFIX}/budget/', {'name': 'X'}).status_code, 403
        )
        self.assertEqual(
            self.client.get(f'{API_PREFIX}/budget/{self.budget.id}/').status_code, 403
        )

    def test_list_uses_partial_serializer_and_scopes_queryset(self):
        '''List returns owned and shared budgets with BudgetListSerializer fields'''
        self.client.force_login(self.owner)
        response = self.client.get(f'{API_PREFIX}/budget/')
        self.assertEqual(response.status_code, 200)

        results = response.json()['results']
        self.assertEqual(len(results), 2)
        self.assertEqual({r['name'] for r in results}, {'Groceries', 'Archived Trip'})
        self.assertEqual(set(results[0].keys()), {'id', 'name', 'active', 'user'})

        # Shared user sees only the shared budget
        self.client.force_login(self.viewer)
        shared_results = self.client.get(f'{API_PREFIX}/budget/').json()['results']
        self.assertEqual([r['id'] for r in shared_results], [self.budget.id])

    def test_list_filter_search_and_ordering(self):
        '''List supports active filter, name search, and ordering'''
        self.client.force_login(self.owner)

        active_resp = self.client.get(f'{API_PREFIX}/budget/?active=true').json()
        self.assertEqual([r['id'] for r in active_resp['results']], [self.budget.id])

        inactive_resp = self.client.get(f'{API_PREFIX}/budget/?active=false').json()
        self.assertEqual([r['id'] for r in inactive_resp['results']], [self.inactive_budget.id])

        search_resp = self.client.get(f'{API_PREFIX}/budget/?search=Trip').json()
        self.assertEqual([r['id'] for r in search_resp['results']], [self.inactive_budget.id])

        asc_resp = self.client.get(f'{API_PREFIX}/budget/?ordering=name').json()
        self.assertEqual(
            [r['name'] for r in asc_resp['results']],
            ['Archived Trip', 'Groceries'],
        )
        desc_resp = self.client.get(f'{API_PREFIX}/budget/?ordering=-name').json()
        self.assertEqual(
            [r['name'] for r in desc_resp['results']],
            ['Groceries', 'Archived Trip'],
        )

    def test_create_sets_owner_and_modified_by(self):
        '''Creating a budget assigns user and modified_by to the current user'''
        self.client.force_login(self.owner)
        response = self.client.post(
            f'{API_PREFIX}/budget/',
            {'name': 'Savings', 'description': 'Rainy day fund', 'active': True},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data['name'], 'Savings')
        self.assertEqual(data['description'], 'Rainy day fund')
        self.assertEqual(data['user'], self.owner.id)
        self.assertEqual(data['modified_by'], self.owner.id)

    def test_retrieve_permissions(self):
        '''Owner, editor, and viewer can retrieve; stranger receives 404'''
        for user in (self.owner, self.editor, self.viewer):
            self.client.force_login(user)
            response = self.client.get(f'{API_PREFIX}/budget/{self.budget.id}/')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['description'], 'Food budget')

        self.client.force_login(self.stranger)
        self.assertEqual(
            self.client.get(f'{API_PREFIX}/budget/{self.budget.id}/').status_code, 404
        )

    def test_update_permissions(self):
        '''Owner and editor can update a budget; read-only viewer receives 403'''
        self.client.force_login(self.editor)
        put_resp = self.client.put(
            f'{API_PREFIX}/budget/{self.budget.id}/',
            {
                'name': 'Groceries Updated',
                'description': 'Food budget',
                'active': True,
            },
            content_type='application/json',
        )
        self.assertEqual(put_resp.status_code, 200)
        self.assertEqual(put_resp.json()['name'], 'Groceries Updated')
        self.assertEqual(put_resp.json()['modified_by'], self.editor.id)

        patch_resp = self.client.patch(
            f'{API_PREFIX}/budget/{self.budget.id}/',
            {'active': False},
            content_type='application/json',
        )
        self.assertEqual(patch_resp.status_code, 200)
        self.assertFalse(patch_resp.json()['active'])

        self.client.force_login(self.viewer)
        viewer_resp = self.client.patch(
            f'{API_PREFIX}/budget/{self.budget.id}/',
            {'name': 'Unauthorized Rename'},
            content_type='application/json',
        )
        self.assertEqual(viewer_resp.status_code, 403)

    def test_delete_requires_owner(self):
        '''Only the budget owner can delete a budget; even editors receive 403'''
        self.client.force_login(self.viewer)
        self.assertEqual(
            self.client.delete(f'{API_PREFIX}/budget/{self.budget.id}/').status_code, 403
        )

        self.client.force_login(self.editor)
        self.assertEqual(
            self.client.delete(f'{API_PREFIX}/budget/{self.budget.id}/').status_code, 403
        )

        self.client.force_login(self.owner)
        self.assertEqual(
            self.client.delete(f'{API_PREFIX}/budget/{self.budget.id}/').status_code, 204
        )
        self.assertFalse(models.Budget.objects.filter(pk=self.budget.id).exists())

    def test_total_action(self):
        '''GET budget/{id}/total/ returns formatted non-pending total'''
        payee = models.Payee.objects.create(budget=self.budget, name='Market')
        models.Payment.objects.create(
            payee=payee, amount=Decimal('40.50'), date=date(2025, 3, 1))
        models.Payment.objects.create(
            payee=payee, amount=Decimal('-15.20'), date=date(2025, 3, 2))
        models.Payment.objects.create(
            payee=payee, amount=Decimal('-99.00'), date=date(2025, 3, 3), pending=True)

        self.client.force_login(self.viewer)
        response = self.client.get(f'{API_PREFIX}/budget/{self.budget.id}/total/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), '25.30')

    def test_can_edit_action(self):
        '''GET budget/{id}/edit/ reflects whether current user has write access'''
        expected = [
            (self.owner, True),
            (self.editor, True),
            (self.viewer, False),
        ]
        for user, can_edit in expected:
            self.client.force_login(user)
            response = self.client.get(f'{API_PREFIX}/budget/{self.budget.id}/edit/')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), can_edit)

    def test_csv_import_action_permissions(self):
        '''POST budget/{id}/csv/ imports rows for owner/editor and rejects viewer'''
        csv_body = {'csv': 'Market,-8.50,15/04/2025,Apples'}

        self.client.force_login(self.viewer)
        self.assertEqual(
            self.client.post(
                f'{API_PREFIX}/budget/{self.budget.id}/csv/',
                csv_body,
                content_type='application/json',
            ).status_code,
            403,
        )

        self.client.force_login(self.editor)
        response = self.client.post(
            f'{API_PREFIX}/budget/{self.budget.id}/csv/',
            csv_body,
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.budget.payee_set.filter(name='Market').count(), 1)
        self.assertEqual(self.budget.total, Decimal('-8.50'))
