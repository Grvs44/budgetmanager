'''Tests for UserViewSet (authentication and user lookup)'''
# pylint:disable=no-member
from django.contrib.auth import get_user_model
from django.test import TestCase

from budgetmanager import models

User = get_user_model()

API_PREFIX = '/budgetmanager/api'


class UserAuthViewTestCase(TestCase):
    '''TestCase for user/me, user/login, and user/logout endpoints'''

    @classmethod
    def setUpTestData(cls):
        cls.user1 = User.objects.create_user(
            'auth_user1',
            password='password1',
            first_name='Alice',
            last_name='Smith',
        )
        cls.user2 = User.objects.create_user(
            'auth_user2',
            password='password2',
            first_name='Bob',
            last_name='Jones',
        )

    def test_me_anonymous(self):
        '''Anonymous request to user/me returns 204 No Content'''
        response = self.client.get(f'{API_PREFIX}/user/me/')
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b'')

    def test_me_authenticated(self):
        '''Authenticated request to user/me returns serialized user details'''
        self.client.force_login(self.user1)
        response = self.client.get(f'{API_PREFIX}/user/me/')
        self.assertEqual(response.status_code, 200)
        self.assertDictEqual(response.json(), {
            'id': self.user1.id,
            'username': 'auth_user1',
            'first_name': 'Alice',
            'last_name': 'Smith',
        })

    def test_login_valid(self):
        '''Login succeeds with valid credentials and establishes a session'''
        response = self.client.post(
            f'{API_PREFIX}/user/login/',
            {'username': 'auth_user1', 'password': 'password1'},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertDictEqual(response.json(), {
            'id': self.user1.id,
            'username': 'auth_user1',
            'first_name': 'Alice',
            'last_name': 'Smith',
        })

        me_response = self.client.get(f'{API_PREFIX}/user/me/')
        self.assertEqual(me_response.status_code, 200)
        self.assertEqual(me_response.json()['username'], 'auth_user1')

    def test_login_switch_user(self):
        '''Logging in as another user while logged in switches the session user'''
        self.client.force_login(self.user1)
        response = self.client.post(
            f'{API_PREFIX}/user/login/',
            {'username': 'auth_user2', 'password': 'password2'},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['username'], 'auth_user2')

    def test_login_invalid_credentials(self):
        '''Login returns 401 for missing, blank, or incorrect credentials'''
        invalid_payloads = [
            {},
            {'username': '', 'password': ''},
            {'username': 'wrong_user', 'password': 'password1'},
            {'username': 'auth_user1', 'password': 'wrong_password'},
            {'username': 'wrong_user', 'password': 'wrong_password'},
        ]
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                response = self.client.post(
                    f'{API_PREFIX}/user/login/',
                    payload,
                    content_type='application/json',
                )
                self.assertEqual(response.status_code, 401)
                self.assertDictEqual(
                    response.json(),
                    {'detail': 'Incorrect username or password'},
                )

    def test_logout_authenticated(self):
        '''Logout returns 204 and clears the authenticated session'''
        self.client.force_login(self.user1)
        response = self.client.post(f'{API_PREFIX}/user/logout/')
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b'')

        me_response = self.client.get(f'{API_PREFIX}/user/me/')
        self.assertEqual(me_response.status_code, 204)

    def test_logout_anonymous(self):
        '''Logout when not logged in returns 401'''
        response = self.client.post(f'{API_PREFIX}/user/logout/')
        self.assertEqual(response.status_code, 401)
        self.assertDictEqual(response.json(), {'detail': 'Not logged in'})


class UserVisibilityViewTestCase(TestCase):
    '''TestCase for UserViewSet list and retrieve scoping'''

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('vis_user', password='password')
        cls.shared_with = User.objects.create_user('vis_shared_with', password='password')
        cls.sharer = User.objects.create_user('vis_sharer', password='password')
        cls.stranger = User.objects.create_user('vis_stranger', password='password')

        owned_budget = models.Budget.objects.create(user=cls.user, name='Owned')
        models.BudgetShare.objects.create(budget=owned_budget, user=cls.shared_with)

        incoming_budget = models.Budget.objects.create(user=cls.sharer, name='Incoming')
        models.BudgetShare.objects.create(budget=incoming_budget, user=cls.user)

    def test_anonymous_sees_no_users(self):
        '''Anonymous users receive an empty user list and 404 on detail'''
        list_resp = self.client.get(f'{API_PREFIX}/user/')
        self.assertEqual(list_resp.status_code, 200)
        self.assertEqual(list_resp.json()['count'], 0)
        self.assertEqual(list_resp.json()['results'], [])

        detail_resp = self.client.get(f'{API_PREFIX}/user/{self.user.id}/')
        self.assertEqual(detail_resp.status_code, 404)

    def test_authenticated_sees_self_and_connected_users_only(self):
        '''Authenticated users see themselves and users connected via shared budgets'''
        self.client.force_login(self.user)
        response = self.client.get(f'{API_PREFIX}/user/')
        self.assertEqual(response.status_code, 200)
        usernames = {item['username'] for item in response.json()['results']}
        self.assertEqual(usernames, {'vis_user', 'vis_shared_with', 'vis_sharer'})

        self.assertEqual(
            self.client.get(f'{API_PREFIX}/user/{self.sharer.id}/').status_code, 200
        )
        self.assertEqual(
            self.client.get(f'{API_PREFIX}/user/{self.stranger.id}/').status_code, 404
        )
