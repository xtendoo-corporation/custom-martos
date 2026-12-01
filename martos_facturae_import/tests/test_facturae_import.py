import base64
from datetime import date

from odoo.tests import TransactionCase, tagged

XML = """<?xml version="1.0" encoding="WINDOWS-1252" standalone="yes"?>
<fe:Facturae xmlns:fe="http://www.facturae.es/Facturae/2009/v3.2/Facturae"
             xmlns:ds="http://www.w3.org/2000/09/xmldsig#">
<FileHeader><SchemaVersion>3.2</SchemaVersion></FileHeader>
<Parties>
<SellerParty>
<TaxIdentification><TaxIdentificationNumber>B00000000</TaxIdentificationNumber></TaxIdentification>
<LegalEntity><CorporateName>PROVEEDOR PRUEBA, S.L.</CorporateName>
<AddressInSpain><Address>C/ Falsa 1</Address><PostCode>41005</PostCode><Town>SEVILLA</Town>
<CountryCode>ESP</CountryCode></AddressInSpain></LegalEntity>
</SellerParty>
<BuyerParty><TaxIdentification><TaxIdentificationNumber>X</TaxIdentificationNumber></TaxIdentification></BuyerParty>
</Parties>
<Invoices><Invoice>
<InvoiceHeader><InvoiceNumber>7</InvoiceNumber><InvoiceSeriesCode>26</InvoiceSeriesCode></InvoiceHeader>
<InvoiceIssueData><IssueDate>2026-11-30</IssueDate><InvoiceCurrencyCode>EUR</InvoiceCurrencyCode></InvoiceIssueData>
<InvoiceTotals><TotalGrossAmountBeforeTaxes>100.00</TotalGrossAmountBeforeTaxes>
<InvoiceTotal>126.20</InvoiceTotal></InvoiceTotals>
<Items>
<InvoiceLine><SequenceNumber>1</SequenceNumber><ItemDescription>RELOJ MAREA</ItemDescription>
<Quantity>2</Quantity><UnitPriceWithoutTax>20.000000</UnitPriceWithoutTax>
<TaxesOutputs><Tax><TaxTypeCode>01</TaxTypeCode><TaxRate>21.00</TaxRate>
<EquivalenceSurcharge>5.20</EquivalenceSurcharge></Tax></TaxesOutputs>
<ArticleCode>B99001/1</ArticleCode></InvoiceLine>
<InvoiceLine><SequenceNumber>2</SequenceNumber><ItemDescription>RELOJ PULSERA</ItemDescription>
<Quantity>1</Quantity><UnitPriceWithoutTax>60.000000</UnitPriceWithoutTax>
<TaxesOutputs><Tax><TaxTypeCode>01</TaxTypeCode><TaxRate>21.00</TaxRate>
<EquivalenceSurcharge>5.20</EquivalenceSurcharge></Tax></TaxesOutputs>
<ArticleCode>ZZ.77.1B</ArticleCode></InvoiceLine>
<InvoiceLine><SequenceNumber>3</SequenceNumber><ItemDescription>RELOJ NUEVO</ItemDescription>
<Quantity>1</Quantity><UnitPriceWithoutTax>0.000000</UnitPriceWithoutTax>
<TaxesOutputs><Tax><TaxTypeCode>01</TaxTypeCode><TaxRate>21.00</TaxRate></Tax></TaxesOutputs>
<ArticleCode>QQ123</ArticleCode></InvoiceLine>
</Items>
<PaymentDetails>
<Installment><InstallmentDueDate>2026-12-30</InstallmentDueDate><InstallmentAmount>63.10</InstallmentAmount></Installment>
<Installment><InstallmentDueDate>2027-01-29</InstallmentDueDate><InstallmentAmount>63.10</InstallmentAmount></Installment>
</PaymentDetails>
</Invoice></Invoices>
<Extensions xmlns=""><JewelryExtensions><JewelryItemExtensions><TwinJoyaInvoiceLines>
<InvoiceLine><ItemEAN13Code>4971850  43931  8</ItemEAN13Code><SaleUnitPriceWithTax>39.900000</SaleUnitPriceWithTax></InvoiceLine>
<InvoiceLine><ItemEAN13Code></ItemEAN13Code><SaleUnitPriceWithTax>99.900000</SaleUnitPriceWithTax></InvoiceLine>
<InvoiceLine><ItemEAN13Code></ItemEAN13Code><SaleUnitPriceWithTax>0.000000</SaleUnitPriceWithTax></InvoiceLine>
</TwinJoyaInvoiceLines></JewelryItemExtensions></JewelryExtensions></Extensions>
</fe:Facturae>""".encode('cp1252')


@tagged('post_install', '-at_install')
class TestFacturaeImport(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        Product = cls.env['product.product']
        cls.marea = Product.create({'name': 'RELOJ MAREA', 'default_code': '99001/1'})
        cls.casio = Product.create({'name': 'RELOJ CASIO', 'default_code': 'ZZ77'})
        cls.wizard = cls.env['martos.facturae.import.wizard'].create({
            'file': base64.b64encode(XML), 'filename': 'prueba.xml'})

    def _lines(self, wizard):
        return {l.article_code: l for l in wizard.line_ids}

    def test_01_analyze_matches(self):
        self.wizard.action_analyze()
        lines = self._lines(self.wizard)
        # Letra de familia del proveedor quitada -> coincidencia probable preseleccionada
        self.assertEqual(lines['B99001/1'].match_type, 'probable')
        self.assertEqual(lines['B99001/1'].product_id, self.marea)
        # Código con puntos y color -> solo sugerencia, sin preseleccionar
        self.assertEqual(lines['ZZ.77.1B'].match_type, 'suggested')
        self.assertFalse(lines['ZZ.77.1B'].product_id)
        self.assertEqual(lines['ZZ.77.1B'].candidate_ids, self.casio)
        # Sin parecidos -> crear
        self.assertEqual(lines['QQ123'].match_type, 'none')
        self.assertEqual(lines['QQ123'].action, 'create')
        # Las líneas a revisar van primero
        ordered = self.env['martos.facturae.import.wizard.line'].search(
            [('wizard_id', '=', self.wizard.id)])
        self.assertEqual(ordered[0].article_code, 'QQ123')
        # EAN limpio y PVP de la extensión, por posición
        self.assertEqual(lines['B99001/1'].ean, '4971850439318')
        self.assertEqual(lines['ZZ.77.1B'].sale_price, 99.9)

    def test_02_import_creates_bill_products_and_remembers(self):
        self.wizard.action_analyze()
        self.wizard.action_accept_all_suggestions()
        self.assertEqual(self._lines(self.wizard)['ZZ.77.1B'].product_id, self.casio)
        self.wizard.action_create_all_missing()
        before = self.env['product.product'].search_count([])
        move = self.env['account.move'].browse(self.wizard.action_import()['res_id'])

        self.assertEqual(move.move_type, 'in_invoice')
        self.assertEqual(move.state, 'draft')
        self.assertEqual(move.partner_id.name, 'PROVEEDOR PRUEBA, S.L.')
        self.assertEqual(move.ref, '26/7')
        self.assertEqual(move.invoice_date, date(2026, 11, 30))
        self.assertEqual(len(move.invoice_line_ids), 3)
        self.assertTrue(move.martos_round_taxes_globally)
        self.assertEqual(self.env['product.product'].search_count([]), before + 1)
        new = move.invoice_line_ids.filtered(lambda l: 'QQ123' in l.name).product_id
        self.assertEqual(new.default_code, 'QQ123')
        self.assertEqual(new.seller_ids.product_code, 'QQ123')
        # Dos vencimientos al 50 %
        dues = sorted(move.line_ids.filtered(
            lambda l: l.display_type == 'payment_term').mapped('date_maturity'))
        self.assertEqual(dues, [date(2026, 12, 30), date(2027, 1, 29)])
        self.assertTrue(move.attachment_ids if 'attachment_ids' in move._fields else True)

        # Segunda importación: todo se reconoce por el código del proveedor
        again = self.env['martos.facturae.import.wizard'].create({
            'file': base64.b64encode(XML), 'filename': 'prueba.xml'})
        again.action_analyze()
        self.assertEqual(set(again.line_ids.mapped('match_type')), {'strong'})
        self.assertEqual(again.count_create, 0)

    def test_03_use_without_product_is_rejected(self):
        self.wizard.action_analyze()
        line = self._lines(self.wizard)['QQ123']
        line.action = 'use'
        with self.assertRaises(Exception):
            self.wizard.action_import()

    def test_04_round_globally_per_move_only(self):
        """Con redondeo por línea en la compañía, solo las facturas marcadas redondean en global."""
        self.company.tax_calculation_rounding_method = 'round_per_line'
        tax = self.env['account.tax'].create({
            'name': 'IVA 21 test', 'amount': 21, 'type_tax_use': 'purchase',
            'company_id': self.company.id})
        partner = self.env['res.partner'].create({'name': 'Prov. redondeo'})

        def bill(globally):
            return self.env['account.move'].create({
                'move_type': 'in_invoice', 'partner_id': partner.id,
                'invoice_date': '2026-11-30',
                'martos_round_taxes_globally': globally,
                'invoice_line_ids': [(0, 0, {
                    'name': 'x', 'quantity': 1, 'price_unit': 0.05, 'tax_ids': [(6, 0, tax.ids)],
                }) for _i in range(10)],
            })
        # 10 líneas de 0,05 con IVA 21 %: por línea 10 x 0,01 = 0,10; global 0,105 -> 0,11
        self.assertEqual(bill(False).amount_tax, 0.10)
        self.assertEqual(bill(True).amount_tax, 0.11)
