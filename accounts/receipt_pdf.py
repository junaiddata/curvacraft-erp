# accounts/receipt_pdf.py
import io
from decimal import Decimal, ROUND_HALF_UP
from xml.sax.saxutils import escape

from django.conf import settings
from django.db.models import Sum
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image, KeepTogether

from invoices.pdf_utils import NumberedCanvas, LineSeparator

# Kept in the project: the website sometimes refuses the download (HTTP 520).
LOGO_PATH = settings.BASE_DIR / 'static' / 'images' / 'curvacraft-logo.png'

ONES = ('', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten',
        'Eleven', 'Twelve', 'Thirteen', 'Fourteen', 'Fifteen', 'Sixteen', 'Seventeen',
        'Eighteen', 'Nineteen')
TENS = ('', '', 'Twenty', 'Thirty', 'Forty', 'Fifty', 'Sixty', 'Seventy', 'Eighty', 'Ninety')


def _money(value):
    return Decimal(value).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def _words(number):
    """Whole number (below one billion) in English words."""
    for size, name in ((10**6, 'Million'), (1000, 'Thousand'), (100, 'Hundred')):
        if number >= size:
            high, rest = divmod(number, size)
            return f"{_words(high)} {name} {_words(rest)}".strip()
    if number >= 20:
        return f"{TENS[number // 10]} {ONES[number % 10]}".strip()
    return ONES[number]


def amount_in_words(amount):
    dirhams, fils = divmod(int(_money(amount) * 100), 100)
    text = f"UAE Dirhams {_words(dirhams) or 'Zero'}"
    if fils:
        text += f" and {_words(fils)} Fils"
    return f"{text} Only"


def receipt_figures(payment):
    """
    Totals as they stood when this payment was recorded, so reprinting an old
    receipt does not pick up payments or credit notes added afterwards.
    """
    invoice = payment.invoice
    paid = invoice.payments.filter(pk__lte=payment.pk).aggregate(t=Sum('amount'))['t'] or Decimal(0)
    credited = invoice.credit_notes.filter(
        created_at__lte=payment.created_at
    ).aggregate(t=Sum('amount'))['t'] or Decimal(0)
    grand_total = _money(invoice.grand_total)
    return {
        'subtotal': _money(invoice.subtotal),
        'vat': _money(invoice.tax_amount),
        'grand_total': grand_total,
        'paid': _money(paid),
        'credited': _money(credited),
        'balance': max(grand_total - _money(paid) - _money(credited), Decimal('0.00')),
    }


def build_receipt_pdf(payment):
    """Return an in-memory PDF receipt for one payment."""
    invoice = payment.invoice
    project = invoice.project
    customer = project.customer
    figures = receipt_figures(payment)

    primary = colors.HexColor("#2C3E50")
    accent = colors.HexColor("#9d9084")
    border = colors.HexColor("#D5D8DC")

    text = ParagraphStyle('Text', fontName='Helvetica', fontSize=9, textColor=primary, leading=13)
    right = ParagraphStyle('Right', parent=text, alignment=TA_RIGHT)
    label = ParagraphStyle('Label', parent=text, fontName='Helvetica-Bold', fontSize=8, textColor=accent)
    th = ParagraphStyle('Th', parent=text, fontName='Helvetica-Bold', fontSize=8, textColor=colors.white)
    th_right = ParagraphStyle('ThRight', parent=th, alignment=TA_RIGHT)

    def para(value, style=text):
        """User-entered text: escape it and keep its line breaks."""
        return Paragraph(escape(str(value)).replace('\n', '<br/>'), style)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=letter,
        rightMargin=0.6*inch, leftMargin=0.6*inch,
        topMargin=0.6*inch, bottomMargin=1.25*inch,
        title=f"Payment Receipt {payment.receipt_number}",
        author="Curvacraft Decoration Design LLC",
    )
    width = doc.width - 12  # the page frame pads 6pt on each side

    def table(rows, col_widths, *style, **kwargs):
        result = Table(rows, colWidths=col_widths, **kwargs)
        result.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 8),
            ('RIGHTPADDING', (0, 0), (-1, -1), 8),
            ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
            *style,
        ]))
        return result

    # Header: logo and company on the left, document title on the right.
    if LOGO_PATH.exists():
        logo = Image(str(LOGO_PATH), width=2.2*inch, height=0.55*inch)
        logo.hAlign = 'LEFT'
    else:
        logo = Paragraph("<font size='18'><b>CURVACRAFT</b></font>", text)
    company = Paragraph(
        "<b>Curvacraft Decoration Design LLC</b><br/>Dubai, United Arab Emirates<br/>"
        "reachout@curvacraft.com | www.curvacraft.com<br/>TRN: 105227203400003",
        text,
    )
    title = [
        Paragraph("<b>PAYMENT RECEIPT</b>",
                  ParagraphStyle('Title', parent=right, fontSize=18, leading=22, textColor=accent)),
        Paragraph(f"<b>{payment.receipt_number}</b>",
                  ParagraphStyle('Number', parent=right, fontSize=11, leading=16)),
    ]
    header = table([[[logo, Spacer(1, 6), company], title]], [width - 2.9*inch, 2.9*inch],
                   ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0))

    key_facts = [
        ('INVOICE NO.', invoice.invoice_number),
        ('INVOICE DATE', f"{invoice.date:%d %b %Y}"),
        ('PAYMENT RECEIVED', f"{payment.date_paid:%d %b %Y}"),
        ('PAYMENT METHOD', payment.payment_method or '-'),
    ]
    facts = table(
        [[Paragraph(name, label) for name, _ in key_facts],
         [para(value, ParagraphStyle('Fact', parent=text, fontName='Helvetica-Bold', fontSize=10))
          for _, value in key_facts]],
        [width / 4] * 4,
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
    )

    received_from = [Paragraph("RECEIVED FROM", label), para(customer.name)]
    received_from += [para(v) for v in (customer.address, customer.email, customer.phone_number) if v]
    if customer.trn_number:
        received_from.append(para(f"TRN: {customer.trn_number}"))
    project_info = [Paragraph("PROJECT", label), para(project.title)]
    if invoice.due_date:
        project_info.append(para(f"Invoice due date: {invoice.due_date:%d %b %Y}"))
    parties = table([[received_from, project_info]], [width / 2, width / 2],
                    ('LEFTPADDING', (0, 0), (-1, -1), 0))

    amount = table(
        [[[Paragraph("AMOUNT RECEIVED", label), para(amount_in_words(payment.amount))],
          Paragraph(f"<b>AED {payment.amount:,.2f}</b>",
                    ParagraphStyle('Amount', parent=right, fontSize=18, leading=24))]],
        [width - 2.1*inch, 2.1*inch],
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (0, -1), 0),
        ('RIGHTPADDING', (-1, 0), (-1, -1), 0),
    )

    item_rows = [[
        Paragraph('S/N', th), Paragraph('DESCRIPTION', th), Paragraph('QTY / %', th_right),
        Paragraph('TYPE', th), Paragraph('UNIT PRICE / PROJECT TOTAL', th_right),
        Paragraph('LINE TOTAL', th_right),
    ]]
    for number, item in enumerate(invoice.items.all(), 1):
        item_rows.append([
            para(number), para(item.description), para(f"{item.quantity:,.2f}", right),
            para(item.get_quantity_type_display()), para(f"{item.unit_price:,.2f}", right),
            para(f"{_money(item.total_amount):,.2f}", right),
        ])
    fixed = [0.5*inch, 0.65*inch, 0.8*inch, 1.15*inch, 1.0*inch]
    items = table(
        item_rows, [fixed[0], width - sum(fixed), *fixed[1:]],
        ('BACKGROUND', (0, 0), (-1, 0), primary),
        ('LINEBELOW', (0, 1), (-1, -1), 0.5, border),
        repeatRows=1, splitInRow=1,
    )

    def totals_table(rows, highlight):
        result = table(
            [[Paragraph(f"<b>{name}</b>" if i in highlight else name, right),
              Paragraph(f"<b>{value:,.2f}</b>" if i in highlight else f"{value:,.2f}", right)]
             for i, (name, value) in enumerate(rows)],
            [1.9*inch, 1.2*inch],
            ('LINEBELOW', (0, 0), (-1, -1), 0.5, border),
        )
        result.hAlign = 'RIGHT'
        return result

    totals = totals_table([
        ('Subtotal', figures['subtotal']),
        (f"VAT ({invoice.tax_percentage}%)", figures['vat']),
        ('Invoice total (AED)', figures['grand_total']),
    ], highlight={2})

    summary_rows = [('Total paid to date', figures['paid'])]
    if figures['credited']:
        summary_rows.append(('Credit notes', figures['credited']))
    summary_rows.append(('Balance due (AED)', figures['balance']))
    summary = totals_table(summary_rows, highlight={len(summary_rows) - 1})

    status = 'PARTIALLY PAID' if figures['balance'] else 'PAID IN FULL'
    status_box = [Paragraph("PAYMENT STATUS", label),
                  Paragraph(f"<font size='13'><b>{status}</b></font>", text)]
    if payment.notes:
        status_box += [Spacer(1, 6), Paragraph("NOTES", label), para(payment.notes)]
    if invoice.status == 'VOID':
        status_box += [Spacer(1, 6), Paragraph("<b>The related invoice has been voided.</b>", text)]
    closing = table([[status_box, summary]], [width - 3.1*inch, 3.1*inch],
                    ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0))

    story = [
        header, Spacer(1, 8), LineSeparator(width, 2, accent), Spacer(1, 14),
        facts, Spacer(1, 10),
        parties, Spacer(1, 10),
        amount, Spacer(1, 16),
        Paragraph("INVOICE DETAILS", label), Spacer(1, 6),
        items, Spacer(1, 8),
        totals, Spacer(1, 12),
        KeepTogether(closing),
    ]

    doc.build(story, canvasmaker=NumberedCanvas)
    buf.seek(0)
    return buf
