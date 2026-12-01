"""Lectura de un fichero Facturae a estructuras python simples.

Es independiente del ORM para poder probarlo aparte. Soporta cualquier versión
3.2.x: los nodos hijos de ``Facturae`` no llevan namespace, así que solo se
comprueba que la raíz sea ``Facturae``.
"""
import re
from datetime import date

from lxml import etree

from odoo import _
from odoo.exceptions import UserError

# Facturae usa códigos ISO 3166 alfa-3; solo los que nos interesan.
COUNTRY_ALPHA3 = {'ESP': 'ES', 'PRT': 'PT', 'FRA': 'FR', 'DEU': 'DE', 'ITA': 'IT',
                  'GBR': 'GB', 'AND': 'AD', 'NLD': 'NL', 'BEL': 'BE', 'CHN': 'CN'}


def _text(node, path):
    found = node.xpath(path)
    if not found:
        return None
    value = (found[0].text or '').strip()
    return value or None


def _float(node, path, default=0.0):
    value = _text(node, path)
    try:
        return float(value) if value is not None else default
    except ValueError:
        return default


def clean_ean(value):
    """'4971850  43931  8' -> '4971850439318'. Devuelve False si no parece un EAN."""
    digits = re.sub(r'\D', '', value or '')
    return digits if len(digits) in (8, 12, 13, 14) else False


def parse_facturae(content):
    """Devuelve un dict con cabecera, proveedor, líneas y vencimientos."""
    try:
        root = etree.fromstring(content)
    except etree.XMLSyntaxError as e:
        raise UserError(_("El fichero no es un XML válido: %s", e)) from e
    if etree.QName(root).localname != 'Facturae':
        raise UserError(_("El fichero no es una factura Facturae."))

    invoices = root.xpath('//Invoices/Invoice')
    if not invoices:
        raise UserError(_("El fichero Facturae no contiene facturas."))
    if len(invoices) > 1:
        raise UserError(_("El fichero contiene %s facturas; solo se admite una por fichero.",
                          len(invoices)))
    inv = invoices[0]

    seller = root.xpath('//Parties/SellerParty')[0]
    country = _text(seller, './/CountryCode')
    partner = {
        'vat': _text(seller, './TaxIdentification/TaxIdentificationNumber'),
        'name': _text(seller, './/CorporateName') or ' '.join(filter(None, [
            _text(seller, './/Individual/Name'),
            _text(seller, './/Individual/FirstSurname'),
            _text(seller, './/Individual/SecondSurname')])),
        'email': _text(seller, './/ElectronicMail'),
        'phone': _text(seller, './/Telephone'),
        'street': _text(seller, './/Address'),
        'zip': _text(seller, './/PostCode'),
        'city': _text(seller, './/Town'),
        'country_code': COUNTRY_ALPHA3.get(country, country),
    }

    # Extensión de joyería/relojería (EAN y PVP): se empareja por posición.
    ext = root.xpath('//Extensions//TwinJoyaInvoiceLines/InvoiceLine')

    lines = []
    for idx, line in enumerate(inv.xpath('./Items/InvoiceLine')):
        taxes = line.xpath('./TaxesOutputs/Tax')
        withheld = line.xpath('./TaxesWithheld/Tax')
        discount = sum(float(d.text) for d in line.xpath('.//DiscountRate') if d.text)
        discount -= sum(float(c.text) for c in line.xpath('.//ChargeRate') if c.text)
        ext_line = ext[idx] if len(ext) == len(inv.xpath('./Items/InvoiceLine')) else None
        lines.append({
            'sequence': int(_float(line, './SequenceNumber', idx + 1)),
            'article_code': _text(line, './ArticleCode'),
            'description': _text(line, './ItemDescription') or '',
            'quantity': _float(line, './Quantity', 1.0),
            'price_unit': _float(line, './UnitPriceWithoutTax'),
            'discount': discount,
            'vat_rate': _float(taxes[0], './TaxRate') if taxes else 0.0,
            'surcharge_rate': _float(taxes[0], './EquivalenceSurcharge') if taxes else 0.0,
            'withheld_rate': _float(withheld[0], './TaxRate') if withheld else 0.0,
            'ean': clean_ean(_text(ext_line, './ItemEAN13Code')) if ext_line is not None else False,
            'sale_price': _float(ext_line, './SaleUnitPriceWithTax') if ext_line is not None else 0.0,
            'brand': _text(ext_line, './ProductBrand') if ext_line is not None else False,
        })

    issue = _text(inv, './InvoiceIssueData/IssueDate')
    series = _text(inv, './InvoiceHeader/InvoiceSeriesCode')
    number = _text(inv, './InvoiceHeader/InvoiceNumber')
    total = _float(inv, './InvoiceTotals/InvoiceTotal')
    installments = [{
        'due_date': date.fromisoformat(_text(i, './InstallmentDueDate')),
        'amount': _float(i, './InstallmentAmount'),
    } for i in inv.xpath('./PaymentDetails/Installment') if _text(i, './InstallmentDueDate')]

    return {
        'version': _text(root, './FileHeader/SchemaVersion'),
        'partner': partner,
        'number': number,
        'series': series,
        'ref': '%s/%s' % (series, number) if series and number else (number or series),
        'issue_date': date.fromisoformat(issue) if issue else False,
        'currency': _text(inv, './InvoiceIssueData/InvoiceCurrencyCode') or 'EUR',
        'total': total,
        'total_untaxed': _float(inv, './InvoiceTotals/TotalGrossAmountBeforeTaxes'),
        'is_refund': total < 0,
        'lines': lines,
        'installments': installments,
        'delivery_notes': sorted({d.text for d in inv.xpath('.//DeliveryNoteNumber') if d.text}),
    }
