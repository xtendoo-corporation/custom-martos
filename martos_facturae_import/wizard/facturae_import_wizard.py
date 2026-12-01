import base64
from collections import OrderedDict

from markupsafe import Markup, escape

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare

from ..models.facturae_parser import parse_facturae
from ..models.product_matcher import PRIORITY, STRONG


class FacturaeImportWizard(models.TransientModel):
    _name = 'martos.facturae.import.wizard'
    _description = 'Importar factura de proveedor Facturae'

    state = fields.Selection([('upload', 'Subir'), ('review', 'Revisar')], default='upload')
    file = fields.Binary(string='Fichero Facturae (.xml)', attachment=False)
    filename = fields.Char()
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    # Datos de cabecera (solo informativos en la revisión)
    partner_id = fields.Many2one('res.partner', string='Proveedor')
    partner_name = fields.Char(string='Proveedor en el XML')
    partner_vat = fields.Char(string='NIF en el XML')
    invoice_ref = fields.Char(string='Nº de factura')
    invoice_date = fields.Date(string='Fecha')
    xml_total = fields.Monetary(string='Total según el XML', currency_field='currency_id')
    currency_id = fields.Many2one('res.currency')
    remember_supplier_code = fields.Boolean(
        string='Recordar el código del proveedor',
        default=True,
        help="En los productos elegidos o creados se guarda el código del proveedor "
             "para que la próxima factura se reconozca sola.")

    line_ids = fields.One2many('martos.facturae.import.wizard.line', 'wizard_id', string='Líneas')
    count_strong = fields.Integer(compute='_compute_counts')
    count_probable = fields.Integer(compute='_compute_counts')
    count_suggested = fields.Integer(compute='_compute_counts')
    count_none = fields.Integer(compute='_compute_counts')
    count_create = fields.Integer(compute='_compute_counts')

    @api.depends('line_ids.match_type', 'line_ids.action', 'line_ids.product_id')
    def _compute_counts(self):
        for wiz in self:
            lines = wiz.line_ids
            wiz.count_strong = len(lines.filtered(lambda l: l.match_type == 'strong'))
            wiz.count_probable = len(lines.filtered(lambda l: l.match_type == 'probable'))
            wiz.count_suggested = len(lines.filtered(lambda l: l.match_type == 'suggested'))
            wiz.count_none = len(lines.filtered(lambda l: l.match_type == 'none'))
            wiz.count_create = len(lines.filtered(lambda l: l.action == 'create'))

    # ------------------------------------------------------------------
    # Paso 1: analizar
    # ------------------------------------------------------------------
    def _reopen(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    @api.model
    def _find_partner(self, pdata):
        vat = (pdata.get('vat') or '').replace(' ', '').upper()
        if vat:
            variants = {vat}
            if pdata.get('country_code') and not vat.startswith(pdata['country_code']):
                variants.add(pdata['country_code'] + vat)
            partner = self.env['res.partner'].search(
                [('vat', 'in', list(variants))], order='supplier_rank desc, id', limit=1)
            if partner:
                return partner
        if pdata.get('name'):
            return self.env['res.partner'].search(
                [('name', '=ilike', pdata['name'])], order='supplier_rank desc, id', limit=1)
        return self.env['res.partner']

    def action_analyze(self):
        self.ensure_one()
        if not self.file:
            raise UserError(_("Selecciona el fichero Facturae (.xml)."))
        data = parse_facturae(base64.b64decode(self.file))
        partner = self._find_partner(data['partner'])
        matcher = self.env['martos.facturae.product.matcher']
        index = matcher._build_index(partner)

        line_vals = []
        for line in data['lines']:
            match_type, product_id, candidates = matcher.match(
                index, line['article_code'], line['ean'])
            line_vals.append(Command.create({
                'sequence': line['sequence'],
                'article_code': line['article_code'],
                'description': line['description'],
                'quantity': line['quantity'],
                'price_unit': line['price_unit'],
                'discount': line['discount'],
                'vat_rate': line['vat_rate'],
                'surcharge_rate': line['surcharge_rate'],
                'withheld_rate': line['withheld_rate'],
                'ean': line['ean'],
                'sale_price': line['sale_price'],
                'match_type': match_type,
                'priority': PRIORITY[match_type],
                'product_id': product_id,
                'candidate_ids': [Command.set(candidates)],
                'action': 'use' if product_id else 'create',
            }))
        currency = self.env['res.currency'].search([('name', '=', data['currency'])], limit=1)
        self.write({
            'state': 'review',
            'partner_id': partner.id,
            'partner_name': data['partner']['name'],
            'partner_vat': data['partner']['vat'],
            'invoice_ref': data['ref'],
            'invoice_date': data['issue_date'],
            'xml_total': data['total'],
            'currency_id': currency.id or self.env.company.currency_id.id,
            'line_ids': [Command.clear()] + line_vals,
        })
        return self._reopen()

    def action_back(self):
        self.write({'state': 'upload', 'line_ids': [Command.clear()]})
        return self._reopen()

    def action_accept_all_suggestions(self):
        for line in self.line_ids.filtered(lambda l: not l.product_id and l.candidate_ids):
            line.action_accept_suggestion()
        return self._reopen()

    def action_create_all_missing(self):
        self.line_ids.filtered(lambda l: not l.product_id).write({'action': 'create'})
        return self._reopen()

    # ------------------------------------------------------------------
    # Paso 2: importar
    # ------------------------------------------------------------------
    def _find_tax(self, partner, amount):
        """Impuesto de compra con ese porcentaje. Se prefiere el que ya se usó en las
        facturas de este proveedor (hay varios "21 %" con distinta fiscalidad)."""
        company = self.company_id
        self.env.cr.execute("""
            SELECT t.id
              FROM account_move_line l
              JOIN account_move m ON m.id = l.move_id
              JOIN account_move_line_account_tax_rel r ON r.account_move_line_id = l.id
              JOIN account_tax t ON t.id = r.account_tax_id
             WHERE m.partner_id = %s AND m.move_type IN ('in_invoice', 'in_refund')
               AND m.company_id = %s AND t.company_id = %s AND t.active
               AND t.type_tax_use = 'purchase' AND t.amount_type = 'percent'
               AND t.amount = %s
             GROUP BY t.id ORDER BY count(*) DESC LIMIT 1
        """, (partner.id, company.id, company.id, amount))
        row = self.env.cr.fetchone()
        if row:
            return self.env['account.tax'].browse(row[0])
        return self.env['account.tax'].search([
            ('company_id', '=', company.id), ('type_tax_use', '=', 'purchase'),
            ('amount_type', '=', 'percent'), ('amount', '=', amount),
            ('price_include', '=', False)], limit=1)

    def _line_taxes(self, partner, line, cache, logs):
        taxes = self.env['account.tax']
        wanted = [(line.vat_rate, line.vat_rate), (line.surcharge_rate, line.surcharge_rate),
                  (-line.withheld_rate, -line.withheld_rate)]
        for key, amount in wanted:
            if not amount:
                continue
            if key not in cache:
                cache[key] = self._find_tax(partner, amount)
                if not cache[key]:
                    logs.append(_("No se encontró ningún impuesto de compra del %s %%.", amount))
            taxes |= cache[key]
        return taxes

    def _get_or_create_partner(self, data):
        if self.partner_id:
            return self.partner_id
        pdata = data['partner']
        country = self.env['res.country'].search(
            [('code', '=', pdata.get('country_code') or 'ES')], limit=1)
        partner = self.env['res.partner'].create({
            'name': pdata['name'], 'email': pdata['email'], 'phone': pdata['phone'],
            'street': pdata['street'], 'zip': pdata['zip'], 'city': pdata['city'],
            'country_id': country.id, 'company_type': 'company',
        })
        vat = (pdata.get('vat') or '').replace(' ', '').upper()
        if vat:
            try:
                with self.env.cr.savepoint():
                    partner.vat = vat if vat[:2].isalpha() and vat[2:3].isalnum() and country.code \
                        and vat.startswith(country.code) else (country.code or '') + vat
            except ValidationError:
                partner.comment = _("NIF según Facturae: %s", vat)
        return partner

    def _get_payment_term(self, data):
        """Plazo equivalente a los vencimientos del XML (se reutiliza si ya existe)."""
        installments = data['installments']
        if len(installments) < 2 or not data['issue_date']:
            return self.env['account.payment.term']
        days = [(i['due_date'] - data['issue_date']).days for i in installments]
        if days != sorted(days) or days[0] < 0:
            return self.env['account.payment.term']
        total = sum(i['amount'] for i in installments)
        percents = [round(i['amount'] * 100 / total, 2) for i in installments] if total else []
        if not percents or abs(sum(percents) - 100) > 0.05:
            return self.env['account.payment.term']
        percents[-1] = round(100 - sum(percents[:-1]), 2)
        name = _("Facturae: %(days)s días (%(parts)s pagos)",
                 days='/'.join(str(d) for d in days), parts=len(days))
        term = self.env['account.payment.term'].search([('name', '=', name)], limit=1)
        if not term:
            term = self.env['account.payment.term'].create({
                'name': name,
                'line_ids': [Command.clear()] + [Command.create({
                    'value': 'percent', 'value_amount': pct,
                    'delay_type': 'days_after', 'nb_days': nb,
                }) for pct, nb in zip(percents, days)],
            })
        return term

    def _create_product(self, partner, line, taxes):
        vals = {
            'name': line.description or line.article_code,
            'default_code': line.article_code,
            'type': 'consu',
            'is_storable': True,
            'standard_price': line.price_unit * (1 - line.discount / 100.0),
            'seller_ids': [Command.create({
                'partner_id': partner.id,
                'product_code': line.article_code,
                'product_name': line.description,
                'price': line.price_unit * (1 - line.discount / 100.0),
            })],
        }
        purchase_taxes = taxes.filtered(lambda t: t.type_tax_use == 'purchase')
        if purchase_taxes:
            vals['supplier_taxes_id'] = [Command.set(purchase_taxes.ids)]
        if line.sale_price:
            # Los impuestos de venta de Martos llevan el IVA incluido: el PVP del XML
            # (con IVA) es directamente el precio de venta.
            vals['list_price'] = line.sale_price
        if line.ean and not self.env['product.product'].search_count([('barcode', '=', line.ean)]):
            vals['barcode'] = line.ean
        return self.env['product.product'].create(vals)

    def _remember_supplier_code(self, partner, line, product):
        if not (self.remember_supplier_code and line.article_code):
            return
        exists = self.env['product.supplierinfo'].search_count([
            ('partner_id', '=', partner.id), ('product_tmpl_id', '=', product.product_tmpl_id.id),
            ('product_code', '=', line.article_code)])
        if not exists:
            self.env['product.supplierinfo'].create({
                'partner_id': partner.id,
                'product_tmpl_id': product.product_tmpl_id.id,
                'product_code': line.article_code,
                'product_name': line.description,
                'price': line.price_unit * (1 - line.discount / 100.0),
            })

    def action_import(self):
        self.ensure_one()
        missing = self.line_ids.filtered(lambda l: l.action == 'use' and not l.product_id)
        if missing:
            raise UserError(_(
                "Estas líneas están marcadas para usar un producto existente pero no tienen "
                "producto: %s", ', '.join(missing.mapped('article_code'))))

        data = parse_facturae(base64.b64decode(self.file))
        partner = self._get_or_create_partner(data)
        logs, tax_cache = [], {}
        sign = -1.0 if data['is_refund'] else 1.0

        created = OrderedDict()   # article_code -> product creado en esta importación
        invoice_lines = []
        for line in self.line_ids.sorted('sequence'):
            taxes = self._line_taxes(partner, line, tax_cache, logs)
            product = line.product_id if line.action == 'use' else self.env['product.product']
            if line.action == 'create':
                key = line.article_code or ('line', line.id)
                if key not in created:
                    created[key] = self._create_product(partner, line, taxes)
                product = created[key]
            elif product and line.match_type != STRONG:
                self._remember_supplier_code(partner, line, product)
            name = '[%s] %s' % (line.article_code, line.description) if line.article_code \
                else line.description
            invoice_lines.append(Command.create({
                'product_id': product.id or False,
                'name': name,
                'quantity': line.quantity,
                'price_unit': sign * line.price_unit,
                'discount': line.discount,
                'tax_ids': [Command.set(taxes.ids)],
            }))

        term = self._get_payment_term(data)
        move_vals = {
            'move_type': 'in_refund' if data['is_refund'] else 'in_invoice',
            'partner_id': partner.id,
            'ref': data['ref'],
            'invoice_date': data['issue_date'],
            'currency_id': self.currency_id.id,
            'invoice_line_ids': invoice_lines,
            # El proveedor calcula los impuestos sobre el total, no línea a línea.
            'martos_round_taxes_globally': True,
        }
        if term:
            move_vals['invoice_payment_term_id'] = term.id
        elif data['installments']:
            move_vals['invoice_date_due'] = data['installments'][-1]['due_date']
        move = self.env['account.move'].create(move_vals)
        if term:
            # El onchange del proveedor pudo haber puesto otro plazo; manda el del XML.
            move.invoice_payment_term_id = term

        self.env['ir.attachment'].create({
            'name': self.filename or 'facturae.xml',
            'datas': self.file,
            'res_model': 'account.move',
            'res_id': move.id,
            'mimetype': 'application/xml',
        })

        expected = abs(data['total'])
        if float_compare(abs(move.amount_total), expected, precision_digits=2):
            logs.append(_("El total calculado por Odoo (%(odoo).2f) no coincide con el del XML "
                          "(%(xml).2f). Revisa impuestos y redondeos.",
                          odoo=abs(move.amount_total), xml=expected))
        items = [_("Líneas: %s", len(invoice_lines))]
        if created:
            items.append(_("Productos creados: %s", len(created)))
        items += logs
        body = Markup("<p>%s</p><ul>%s</ul>") % (
            _("Factura importada desde Facturae %(version)s.", version=data['version']),
            Markup('').join(Markup("<li>%s</li>") % escape(i) for i in items))
        move.message_post(body=body)

        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': move.id,
            'view_mode': 'form',
            'target': 'current',
        }


class FacturaeImportWizardLine(models.TransientModel):
    _name = 'martos.facturae.import.wizard.line'
    _description = 'Línea del asistente de importación Facturae'
    _order = 'priority, sequence, id'

    wizard_id = fields.Many2one('martos.facturae.import.wizard', required=True, ondelete='cascade')
    sequence = fields.Integer()
    priority = fields.Integer(help="Orden de revisión: primero las líneas sin producto.")
    article_code = fields.Char(string='Código proveedor')
    description = fields.Char(string='Descripción')
    quantity = fields.Float(string='Cant.')
    price_unit = fields.Float(string='Precio', digits='Product Price')
    discount = fields.Float(string='Dto. %')
    vat_rate = fields.Float()
    surcharge_rate = fields.Float()
    withheld_rate = fields.Float()
    ean = fields.Char(string='EAN')
    sale_price = fields.Float(string='PVP (IVA incl.)')
    match_type = fields.Selection([
        ('strong', 'Exacta'),
        ('probable', 'Probable'),
        ('suggested', 'Sugerida'),
        ('none', 'Sin coincidencia'),
    ], string='Coincidencia')
    product_id = fields.Many2one('product.product', string='Producto')
    candidate_ids = fields.Many2many(
        'product.product', 'martos_facturae_line_candidate_rel', 'line_id', 'product_id',
        string='Productos parecidos')
    has_candidates = fields.Boolean(compute='_compute_has_candidates')
    action = fields.Selection([
        ('use', 'Usar producto'),
        ('create', 'Crear producto'),
        ('none', 'Sin producto'),
    ], string='Acción', default='create', required=True)

    @api.depends('candidate_ids')
    def _compute_has_candidates(self):
        for line in self:
            line.has_candidates = bool(line.candidate_ids)

    @api.onchange('product_id')
    def _onchange_product_id(self):
        for line in self:
            if line.product_id:
                line.action = 'use'
            elif line.action == 'use':
                line.action = 'create'

    def action_accept_suggestion(self):
        for line in self:
            if line.candidate_ids:
                line.write({'product_id': line.candidate_ids[0].id, 'action': 'use'})
        return True
