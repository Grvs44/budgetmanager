'''Tests for BudgetShareViewSet, ShareCodeViewSet, and JoinBudgetView'''
# pylint:disable=no-member
import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase

from budgetmanager import models

User = get_user_model()

API_PREFIX = '/budgetmanager/api'


class BudgetShareViewSetTestCase(TestCase):
    '''TestCase for BudgetShareViewSet permissions, filtering, and ownership transfer'''

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user('bs_owner', password='password')
        cls.member = User.objects.create_user('bs_member', password='password')
        cls.other_member = User.objects.create_user('bs_other', password='password')
        cls.stranger = User.objects.create_user('bs_stranger', password='password')

    def setUp(self):
        self.budget = models.Budget.objects.create(user=self.owner, name='Household')
        self.share = models.BudgetShare.objects.create(
            budget=self.budget, user=self.member, can_edit=False, added_by=self.owner)
        self.other_share = models.BudgetShare.objects.create(
            budget=self.budget, user=self.other_member, can_edit=True, added_by=self.owner)

    def test_unauthenticated_rejected(self):
        '''Unauthenticated requests to share endpoints return 403'''
        self.assertEqual(self.client.get(f'{API_PREFIX}/share/').status_code, 403)

    def test_list_scoping_and_filtering(self):
        '''Owner sees all shares on owned budget; shared user sees only their own'''
        self.client.force_login(self.owner)
        owner_results = self.client.get(f'{API_PREFIX}/share/').json()['results']
        self.assertEqual(
            {r['id'] for r in owner_results},
            {self.share.id, self.other_share.id},
        )

        filtered = self.client.get(
            f'{API_PREFIX}/share/?budget={self.budget.id}&user={self.member.id}'
        ).json()['results']
        self.assertEqual([r['id'] for r in filtered], [self.share.id])

        self.client.force_login(self.member)
        member_results = self.client.get(f'{API_PREFIX}/share/').json()['results']
        self.assertEqual([r['id'] for r in member_results], [self.share.id])

        self.client.force_login(self.stranger)
        self.assertEqual(
            self.client.get(f'{API_PREFIX}/share/{self.share.id}/').status_code, 404
        )

    def test_update_only_allowed_for_budget_owner(self):
        '''Budget owner can toggle can_edit; shared user receives 403'''
        self.client.force_login(self.member)
        self.assertEqual(
            self.client.patch(
                f'{API_PREFIX}/share/{self.share.id}/',
                {'can_edit': True},
                content_type='application/json',
            ).status_code,
            403,
        )

        self.client.force_login(self.owner)
        response = self.client.patch(
            f'{API_PREFIX}/share/{self.share.id}/',
            {'can_edit': True},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['can_edit'])

    def test_shared_user_and_owner_can_delete(self):
        '''Shared user can leave a budget by deleting their BudgetShare; owner can remove'''
        self.client.force_login(self.member)
        self.assertEqual(
            self.client.delete(f'{API_PREFIX}/share/{self.share.id}/').status_code, 204
        )
        self.assertFalse(models.BudgetShare.objects.filter(pk=self.share.id).exists())

        self.client.force_login(self.owner)
        self.assertEqual(
            self.client.delete(f'{API_PREFIX}/share/{self.other_share.id}/').status_code,
            204,
        )
        self.assertFalse(models.BudgetShare.objects.filter(pk=self.other_share.id).exists())

    def test_transfer_ownership_action(self):
        '''Only the budget owner can transfer ownership to a shared user'''
        self.client.force_login(self.member)
        self.assertEqual(
            self.client.post(f'{API_PREFIX}/share/{self.share.id}/transfer/').status_code,
            403,
        )

        self.client.force_login(self.owner)
        response = self.client.post(f'{API_PREFIX}/share/{self.share.id}/transfer/')
        self.assertEqual(response.status_code, 204)

        self.budget.refresh_from_db()
        self.assertEqual(self.budget.user, self.member)
        owner_share = models.BudgetShare.objects.get(budget=self.budget, user=self.owner)
        self.assertTrue(owner_share.can_edit)


class ShareCodeAndJoinViewTestCase(TestCase):
    '''TestCase for ShareCodeViewSet and JoinBudgetView'''

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user('sc_owner', password='password')
        cls.joiner = User.objects.create_user('sc_joiner', password='password')
        cls.stranger = User.objects.create_user('sc_stranger', password='password')

    def setUp(self):
        self.budget = models.Budget.objects.create(user=self.owner, name='Flatshare')

    def test_share_code_crud_and_scoping(self):
        '''Owner can create, list, retrieve, and delete share codes; strangers get 404'''
        self.assertEqual(self.client.get(f'{API_PREFIX}/code/').status_code, 403)

        self.client.force_login(self.owner)
        create_resp = self.client.post(
            f'{API_PREFIX}/code/',
            {'budget': self.budget.id, 'can_edit': True},
            content_type='application/json',
        )
        self.assertEqual(create_resp.status_code, 201)
        code_id = create_resp.json()['id']
        self.assertEqual(create_resp.json()['added_by'], self.owner.id)
        self.assertTrue(create_resp.json()['can_edit'])

        list_resp = self.client.get(f'{API_PREFIX}/code/')
        self.assertEqual([r['id'] for r in list_resp.json()['results']], [code_id])

        self.client.force_login(self.stranger)
        self.assertEqual(
            self.client.get(f'{API_PREFIX}/code/{code_id}/').status_code, 404
        )

        self.client.force_login(self.owner)
        self.assertEqual(
            self.client.delete(f'{API_PREFIX}/code/{code_id}/').status_code, 204
        )

    def test_join_budget_success(self):
        '''Redeeming a valid share code adds the user and deletes the code'''
        code = models.ShareCode.objects.create(
            budget=self.budget, can_edit=True, added_by=self.owner)

        self.assertEqual(
            self.client.post(
                f'{API_PREFIX}/join/',
                {'id': str(code.id)},
                content_type='application/json',
            ).status_code,
            403,
        )

        self.client.force_login(self.joiner)
        response = self.client.post(
            f'{API_PREFIX}/join/',
            {'id': str(code.id)},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 204)
        self.assertFalse(models.ShareCode.objects.filter(pk=code.id).exists())
        share = models.BudgetShare.objects.get(budget=self.budget, user=self.joiner)
        self.assertTrue(share.can_edit)
        self.assertEqual(share.added_by, self.owner)

    def test_join_budget_error_cases(self):
        '''JoinBudgetView returns appropriate 404/400 responses for invalid joins'''
        code = models.ShareCode.objects.create(
            budget=self.budget, can_edit=False, added_by=self.owner)

        # Unknown UUID returns 404
        self.client.force_login(self.joiner)
        missing_resp = self.client.post(
            f'{API_PREFIX}/join/',
            {'id': str(uuid.uuid4())},
            content_type='application/json',
        )
        self.assertEqual(missing_resp.status_code, 404)

        # Malformed UUID returns 400
        bad_uuid_resp = self.client.post(
            f'{API_PREFIX}/join/',
            {'id': 'not-a-uuid'},
            content_type='application/json',
        )
        self.assertEqual(bad_uuid_resp.status_code, 400)

        # Owner trying to join own budget returns 400
        self.client.force_login(self.owner)
        owner_resp = self.client.post(
            f'{API_PREFIX}/join/',
            {'id': str(code.id)},
            content_type='application/json',
        )
        self.assertEqual(owner_resp.status_code, 400)
        self.assertEqual(
            owner_resp.json(),
            {'detail': 'Budget owner cannot be a shared user'},
        )

        # Already-joined user trying to join again returns 400
        models.BudgetShare.objects.create(budget=self.budget, user=self.joiner)
        self.client.force_login(self.joiner)
        dup_resp = self.client.post(
            f'{API_PREFIX}/join/',
            {'id': str(code.id)},
            content_type='application/json',
        )
        self.assertEqual(dup_resp.status_code, 400)
        self.assertEqual(
            dup_resp.json(),
            {'detail': 'You have already joined this budget'},
        )

    def test_join_budget_options_metadata(self):
        '''OPTIONS on join/ exposes JoinBudgetMetadata schema for the id field'''
        self.client.force_login(self.joiner)
        response = self.client.options(f'{API_PREFIX}/join/')
        self.assertEqual(response.status_code, 200)
        self.assertDictEqual(response.json()['actions'], {
            'POST': {
                'id': {
                    'type': 'UUID',
                    'required': True,
                    'read_only': False,
                }
            }
        })
