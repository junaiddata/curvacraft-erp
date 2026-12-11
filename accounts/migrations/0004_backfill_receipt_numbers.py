from django.db import migrations
from django.utils import timezone


def number_existing_payments(apps, schema_editor):
    """Give every payment recorded before receipts existed a number, oldest first."""
    Payment = apps.get_model('accounts', 'Payment')
    ReceiptSequence = apps.get_model('accounts', 'ReceiptSequence')
    db = schema_editor.connection.alias

    pending = Payment.objects.using(db).filter(receipt_number__isnull=True).order_by('created_at', 'pk')
    for payment in pending:
        year = timezone.localtime(payment.created_at).year
        sequence, _ = ReceiptSequence.objects.using(db).get_or_create(year=year)
        sequence.last_number += 1
        sequence.save(update_fields=['last_number'])
        payment.receipt_number = f'RCPT-{year}{sequence.last_number:03d}'
        payment.save(update_fields=['receipt_number'])


class Migration(migrations.Migration):

    dependencies = [('accounts', '0003_receiptsequence_payment_receipt_number')]

    operations = [migrations.RunPython(number_existing_payments, migrations.RunPython.noop)]
