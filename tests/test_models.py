'''Tests for budgetmanager.models'''
# pylint:disable=no-member
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.utils import IntegrityError
from django.test import TestCase
from django.utils import timezone

from budgetmanager import models

User = get_user_model()


class BudgetModelTestCase(TestCase):
    '''TestCase for Budget model'''

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user('budget_owner', password='password')
        cls.editor = User.objects.create_user('budget_editor', password='password')
        cls.viewer = User.objects.create_user('budget_viewer', password='password')
        cls.other = User.objects.create_user('budget_other', password='password')

    def setUp(self):
        self.budget = models.Budget.objects.create(
            user=self.owner,
            name='Groceries',
            description='Weekly food shopping',
        )

    def test_str(self):
        '''Budget string representation returns its name'''
        self.assertEqual(str(self.budget), 'Groceries')

    def test_get_user_model(self):
        '''get_user_model returns the configured user model'''
        self.assertIs(models.Budget.get_user_model(), User)

    def test_total_empty(self):
        '''Total is zero when a budget has no payments'''
        self.assertEqual(self.budget.total, 0)

    def test_total_excludes_pending_and_sums_across_payees(self):
        '''Total sums non-pending payments across all payees in the budget'''
        payee1 = models.Payee.objects.create(budget=self.budget, name='Shop A')
        payee2 = models.Payee.objects.create(budget=self.budget, name='Shop B')
        other_budget = models.Budget.objects.create(user=self.owner, name='Other')
        other_payee = models.Payee.objects.create(budget=other_budget, name='Other Shop')

        models.Payment.objects.create(
            payee=payee1, amount=Decimal('100.00'), date=date(2025, 1, 1))
        models.Payment.objects.create(
            payee=payee1, amount=Decimal('-25.50'), date=date(2025, 1, 2))
        models.Payment.objects.create(
            payee=payee2, amount=Decimal('-10.25'), date=date(2025, 1, 3))
        models.Payment.objects.create(
            payee=payee2, amount=Decimal('-50.00'), date=date(2025, 1, 4), pending=True)
        models.Payment.objects.create(
            payee=other_payee, amount=Decimal('500.00'), date=date(2025, 1, 5))

        self.assertEqual(self.budget.total, Decimal('64.25'))

    def test_has_access_permissions(self):
        '''has_access enforces owner, editor, viewer, and non-member rules'''
        models.BudgetShare.objects.create(
            budget=self.budget, user=self.editor, can_edit=True)
        models.BudgetShare.objects.create(
            budget=self.budget, user=self.viewer, can_edit=False)

        self.assertTrue(self.budget.has_access(self.owner, editable=False))
        self.assertTrue(self.budget.has_access(self.owner, editable=True))
        self.assertTrue(self.budget.has_access(self.owner, editable=True, requires_owner=True))

        self.assertTrue(self.budget.has_access(self.editor, editable=False))
        self.assertTrue(self.budget.has_access(self.editor, editable=True))
        self.assertFalse(self.budget.has_access(self.editor, editable=True, requires_owner=True))
        self.assertFalse(self.budget.has_access(self.editor, editable=False, requires_owner=True))

        self.assertTrue(self.budget.has_access(self.viewer, editable=False))
        self.assertFalse(self.budget.has_access(self.viewer, editable=True))
        self.assertFalse(self.budget.has_access(self.viewer, editable=False, requires_owner=True))

        self.assertFalse(self.budget.has_access(self.other, editable=False))
        self.assertFalse(self.budget.has_access(self.other, editable=True))

    def test_add_from_csv(self):
        '''add_from_csv creates payees and payments and reuses existing payees'''
        csv_text = '\n'.join([
            'Supermarket,-12.50,05/03/2025',
            'Supermarket,-7.25,06/03/2025,Milk and bread',
            'Bakery,-4.00,07/03/2025,Croissant,yes',
            'Bakery,20.00,08/03/2025,Refund,',
        ])
        self.budget.add_from_csv(csv_text)

        self.assertEqual(self.budget.payee_set.count(), 2)
        payments = list(
            models.Payment.objects.filter(payee__budget=self.budget).order_by('date')
        )
        self.assertEqual(len(payments), 4)

        self.assertEqual(payments[0].payee.name, 'Supermarket')
        self.assertEqual(payments[0].amount, Decimal('-12.50'))
        self.assertEqual(payments[0].date, date(2025, 3, 5))
        self.assertIsNone(payments[0].notes)
        self.assertFalse(payments[0].pending)

        self.assertEqual(payments[1].notes, 'Milk and bread')
        self.assertFalse(payments[1].pending)

        self.assertEqual(payments[2].payee.name, 'Bakery')
        self.assertEqual(payments[2].notes, 'Croissant')
        self.assertTrue(payments[2].pending)

        self.assertEqual(payments[3].notes, 'Refund')
        self.assertFalse(payments[3].pending)

    def test_add_from_csv_rolls_back_on_error(self):
        '''add_from_csv is atomic and rolls back earlier rows when a later row fails'''
        bad_csv = 'Supermarket,-12.50,05/03/2025\nBakery,-4.00,not-a-date'
        with self.assertRaises(ValueError):
            self.budget.add_from_csv(bad_csv)

        self.assertEqual(self.budget.payee_set.count(), 0)
        self.assertEqual(
            models.Payment.objects.filter(payee__budget=self.budget).count(), 0
        )


class BudgetShareModelTestCase(TestCase):
    '''TestCase for BudgetShare model'''

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user('share_owner', password='password')
        cls.member = User.objects.create_user('share_member', password='password')

    def setUp(self):
        self.budget = models.Budget.objects.create(user=self.owner, name='Holiday')

    def test_str(self):
        '''BudgetShare string reflects read vs edit access'''
        read_share = models.BudgetShare.objects.create(
            budget=self.budget, user=self.member, can_edit=False)
        self.assertEqual(str(read_share), 'share_member access Holiday')

        read_share.can_edit = True
        self.assertEqual(str(read_share), 'share_member edit Holiday')

    def test_clean_rejects_budget_owner(self):
        '''clean raises ValidationError when sharing a budget with its own owner'''
        share = models.BudgetShare(budget=self.budget, user=self.owner)
        with self.assertRaisesMessage(
            ValidationError, 'Budget owner cannot be a shared user'
        ):
            share.clean()

    def test_clean_allows_non_owner(self):
        '''clean succeeds when sharing a budget with a non-owner'''
        share = models.BudgetShare(budget=self.budget, user=self.member)
        share.clean()

    def test_unique_constraint_prevents_duplicate_share(self):
        '''A user cannot have more than one BudgetShare for the same budget'''
        models.BudgetShare.objects.create(budget=self.budget, user=self.member)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                models.BudgetShare.objects.create(
                    budget=self.budget, user=self.member, can_edit=True)

    def test_transfer_budget(self):
        '''transfer_budget reassigns ownership and grants previous owner edit access'''
        share = models.BudgetShare.objects.create(
            budget=self.budget, user=self.member, can_edit=False)
        share_pk = share.pk

        share.transfer_budget()

        self.budget.refresh_from_db()
        self.assertEqual(self.budget.user, self.member)
        self.assertFalse(models.BudgetShare.objects.filter(pk=share_pk).exists())

        new_share = models.BudgetShare.objects.get(budget=self.budget, user=self.owner)
        self.assertTrue(new_share.can_edit)


class PayeeAndPaymentModelTestCase(TestCase):
    '''TestCase for Payee and Payment models'''

    @classmethod
    def setUpTestData(cls):
        cls.user1 = User.objects.create_user('pay_user1', password='password')
        cls.user2 = User.objects.create_user('pay_user2', password='password')
        cls.user3 = User.objects.create_user('pay_user3', password='password')

    def setUp(self):
        self.budget = models.Budget.objects.create(user=self.user1, name='Bills')
        self.payee = models.Payee.objects.create(budget=self.budget, name='Electric Co')

    def test_payee_str_and_total(self):
        '''Payee string and total exclude pending payments'''
        self.assertEqual(str(self.payee), 'Electric Co (Bills)')
        self.assertEqual(self.payee.total, 0)

        models.Payment.objects.create(
            payee=self.payee, amount=Decimal('-45.50'), date=date(2025, 2, 1))
        models.Payment.objects.create(
            payee=self.payee, amount=Decimal('10.00'), date=date(2025, 2, 2))
        models.Payment.objects.create(
            payee=self.payee, amount=Decimal('-99.00'), date=date(2025, 2, 3), pending=True)

        self.assertEqual(self.payee.total, Decimal('-35.50'))

    def test_payment_str_positive_and_negative(self):
        '''Payment string distinguishes positive inflows from negative outflows'''
        positive = models.Payment.objects.create(
            payee=self.payee, amount=Decimal('12.50'), date=date(2025, 2, 1))
        negative = models.Payment.objects.create(
            payee=self.payee, amount=Decimal('-7.20'), date=date(2025, 2, 2))

        self.assertEqual(str(positive), 'Electric Co: 12.50 to Bills')
        self.assertEqual(str(negative), 'Electric Co: 7.20 from Bills')

    def test_payment_save_cascades_last_modified(self):
        '''Saving a payment updates its payee and parent budget timestamps'''
        old_time = timezone.now() - timedelta(days=5)
        models.Budget.objects.filter(pk=self.budget.pk).update(last_modified=old_time)
        models.Payee.objects.filter(pk=self.payee.pk).update(last_modified=old_time)

        models.Payment.objects.create(
            payee=self.payee, amount=Decimal('5.00'), date=date(2025, 2, 1))

        self.payee.refresh_from_db()
        self.budget.refresh_from_db()
        self.assertGreater(self.payee.last_modified, old_time)
        self.assertGreater(self.budget.last_modified, old_time)

    def test_payment_get_total_includes_owned_and_shared_only(self):
        '''Payment.get_total sums owned and shared non-pending payments only'''
        shared_budget = models.Budget.objects.create(user=self.user2, name='Shared')
        models.BudgetShare.objects.create(budget=shared_budget, user=self.user1)
        shared_payee = models.Payee.objects.create(budget=shared_budget, name='Shared Payee')

        private_budget = models.Budget.objects.create(user=self.user3, name='Private')
        private_payee = models.Payee.objects.create(budget=private_budget, name='Private Payee')

        models.Payment.objects.create(
            payee=self.payee, amount=Decimal('50.00'), date=date(2025, 2, 1))
        models.Payment.objects.create(
            payee=shared_payee, amount=Decimal('-12.75'), date=date(2025, 2, 2))
        models.Payment.objects.create(
            payee=shared_payee, amount=Decimal('-100.00'), date=date(2025, 2, 3), pending=True)
        models.Payment.objects.create(
            payee=private_payee, amount=Decimal('999.00'), date=date(2025, 2, 4))

        self.assertEqual(models.Payment.get_total(self.user1), Decimal('37.25'))
        self.assertEqual(models.Payment.get_total(self.user2), Decimal('-12.75'))


class ShareCodeModelTestCase(TestCase):
    '''TestCase for ShareCode model'''

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user('code_owner', password='password')
        cls.joiner = User.objects.create_user('code_joiner', password='password')

    def setUp(self):
        self.budget = models.Budget.objects.create(user=self.owner, name='Rent')

    def test_str_and_default_expiry(self):
        '''ShareCode string matches its UUID and defaults to a 10-day expiry'''
        before = timezone.now()
        code = models.ShareCode.objects.create(
            budget=self.budget, can_edit=True, added_by=self.owner)
        after = timezone.now()

        self.assertEqual(str(code), str(code.id))
        self.assertGreaterEqual(code.expiry, before + timedelta(days=10) - timedelta(seconds=1))
        self.assertLessEqual(code.expiry, after + timedelta(days=10) + timedelta(seconds=1))

    def test_add_user_creates_share_and_deletes_code(self):
        '''add_user creates a BudgetShare and consumes the ShareCode'''
        code = models.ShareCode.objects.create(
            budget=self.budget, can_edit=True, added_by=self.owner)
        code_id = code.id

        code.add_user(self.joiner)

        self.assertFalse(models.ShareCode.objects.filter(pk=code_id).exists())
        share = models.BudgetShare.objects.get(budget=self.budget, user=self.joiner)
        self.assertTrue(share.can_edit)
        self.assertEqual(share.added_by, self.owner)

    def test_add_user_rejects_owner_and_preserves_code(self):
        '''Owner cannot redeem their own ShareCode and the code remains intact'''
        code = models.ShareCode.objects.create(
            budget=self.budget, can_edit=False, added_by=self.owner)

        with self.assertRaises(ValidationError):
            code.add_user(self.owner)

        self.assertTrue(models.ShareCode.objects.filter(pk=code.pk).exists())

    def test_add_user_rejects_duplicate_member_and_preserves_code(self):
        '''Already-shared user cannot redeem a ShareCode again'''
        models.BudgetShare.objects.create(budget=self.budget, user=self.joiner)
        code = models.ShareCode.objects.create(
            budget=self.budget, can_edit=True, added_by=self.owner)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                code.add_user(self.joiner)

        self.assertTrue(models.ShareCode.objects.filter(pk=code.pk).exists())


class ExportDataTestCase(TestCase):
    '''TestCase for models.export_data'''

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('export_user', password='password')
        cls.other = User.objects.create_user('export_other', password='password')

    def test_export_data_structure_and_scoping(self):
        '''export_data exports only owned budgets with nested payees and payments'''
        budget = models.Budget.objects.create(
            user=self.user, name='Main', description='Primary budget', active=True)
        payee = models.Payee.objects.create(
            budget=budget, name='Cafe', description='Coffee shop')
        models.Payment.objects.create(
            payee=payee,
            amount=Decimal('-3.50'),
            date=date(2025, 4, 10),
            pending=False,
            notes='Latte',
        )

        # Shared budget owned by another user should not be included
        other_budget = models.Budget.objects.create(user=self.other, name='Other')
        models.BudgetShare.objects.create(budget=other_budget, user=self.user, can_edit=True)

        exported = models.export_data(self.user)
        self.assertEqual(exported, [
            {
                'name': 'Main',
                'description': 'Primary budget',
                'active': True,
                'payees': [
                    {
                        'name': 'Cafe',
                        'description': 'Coffee shop',
                        'payments': [
                            {
                                'amount': '-3.50',
                                'date': '2025-04-10',
                                'pending': False,
                                'notes': 'Latte',
                            }
                        ],
                    }
                ],
            }
        ])
