from decimal import Decimal
from importlib import import_module
from unittest import mock

import requests
from django.apps import apps
from django.db import connection
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from enquiries.models import Customer
from invoices.models import Invoice, InvoiceItem
from projects.models import Project
from users.models import User

from .models import CreditNote, Payment
from .receipt_pdf import amount_in_words, build_receipt_pdf, receipt_figures


class ReceiptTests(TestCase):
    def setUp(self):
        # PDFs fetch the logo over the network; keep tests offline.
        patcher = mock.patch('invoices.pdf_utils.requests.get', side_effect=requests.ConnectionError)
        patcher.start()
        self.addCleanup(patcher.stop)

        customer = Customer.objects.create(name='A & B <Co>', email='ab@example.com', address='Line 1\nLine 2')
        project = Project.objects.create(customer=customer, title='Villa & Garden')
        self.invoice = Invoice.objects.create(project=project, tax_percentage=Decimal('5'))
        InvoiceItem.objects.create(invoice=self.invoice, description='Work', quantity=1, unit_price=1000)
        self.year = timezone.localdate().year

    def pay(self, amount, **extra):
        return Payment.objects.create(invoice=self.invoice, amount=Decimal(amount), **extra)

    def login(self, role):
        self.client.force_login(User.objects.create_user(username=role, password='x', role=role))

    def test_numbers_are_sequential_and_never_reused(self):
        first, second = self.pay('100'), self.pay('100')
        self.assertEqual(first.receipt_number, f'RCPT-{self.year}001')
        self.assertEqual(second.receipt_number, f'RCPT-{self.year}002')
        second.delete()
        self.assertEqual(self.pay('100').receipt_number, f'RCPT-{self.year}003')

    def test_saving_again_keeps_the_number(self):
        payment = self.pay('100')
        number = payment.receipt_number
        payment.notes = 'edited'
        payment.save()
        self.assertEqual(payment.receipt_number, number)

    def test_backfill_numbers_old_payments_oldest_first(self):
        old, newer = self.pay('100'), self.pay('100')
        Payment.objects.update(receipt_number=None)
        apps.get_model('accounts', 'ReceiptSequence').objects.all().delete()
        migration = import_module('accounts.migrations.0004_backfill_receipt_numbers')
        migration.number_existing_payments(apps, mock.Mock(connection=connection))
        old.refresh_from_db()
        newer.refresh_from_db()
        self.assertEqual(old.receipt_number, f'RCPT-{self.year}001')
        self.assertEqual(newer.receipt_number, f'RCPT-{self.year}002')
        self.assertEqual(self.pay('100').receipt_number, f'RCPT-{self.year}003')

    def test_old_receipt_ignores_later_payments_and_credits(self):
        first = self.pay('400')
        self.pay('300')
        CreditNote.objects.create(invoice=self.invoice, amount=Decimal('50'), reason='discount')
        figures = receipt_figures(first)
        self.assertEqual(figures['paid'], Decimal('400.00'))
        self.assertEqual(figures['credited'], Decimal('0.00'))
        self.assertEqual(figures['balance'], Decimal('650.00'))

    def test_admin_can_download_receipt(self):
        payment = self.pay('400', notes='x < y', payment_method='Cash & Co')
        self.login('admin')
        response = self.client.get(reverse('accounts:payment_receipt', args=[payment.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertIn(payment.receipt_number, response['Content-Disposition'])
        self.assertTrue(b''.join(response.streaming_content).startswith(b'%PDF'))

    def test_non_admin_is_refused(self):
        payment = self.pay('400')
        self.login('sco')
        response = self.client.get(reverse('accounts:payment_receipt', args=[payment.pk]))
        self.assertEqual(response.status_code, 403)

    def test_recording_a_payment_and_viewing_the_invoice_still_work(self):
        self.login('admin')
        response = self.client.post(
            reverse('accounts:add_payment', args=[self.invoice.pk]),
            {'amount': '1050.00', 'date_paid': timezone.localdate().isoformat()},
        )
        self.assertRedirects(response, reverse('invoices:invoice_detail', args=[self.invoice.pk]))
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, 'PAID')
        payment = self.invoice.payments.get()
        page = self.client.get(reverse('invoices:invoice_detail', args=[self.invoice.pk]))
        self.assertContains(page, reverse('accounts:payment_receipt', args=[payment.pk]))

    def test_amount_in_words(self):
        self.assertEqual(
            amount_in_words(Decimal('28556.12')),
            'UAE Dirhams Twenty Eight Thousand Five Hundred Fifty Six and Twelve Fils Only',
        )
        self.assertEqual(amount_in_words(Decimal('1000000')), 'UAE Dirhams One Million Only')

    def test_long_invoice_description_still_renders(self):
        self.invoice.items.update(description='Joinery delivery and installation\n' * 150)
        self.assertTrue(build_receipt_pdf(self.pay('100')).read().startswith(b'%PDF'))
