from odoo import api, models


class AccountTax(models.Model):
    _inherit = 'account.tax'

    @api.model
    def _add_tax_details_in_base_line(self, base_line, company, rounding_method=None):
        # Todo el cálculo de impuestos de facturas (líneas, totales, apuntes de impuesto)
        # pasa por aquí: se fuerza el redondeo global solo en las facturas marcadas.
        if not rounding_method:
            record = base_line.get('record')
            move = False
            if record is not None and getattr(record, '_name', None) == 'account.move.line':
                move = record.move_id
            elif record is not None and getattr(record, '_name', None) == 'account.move':
                move = record
            if move and move.martos_round_taxes_globally:
                rounding_method = 'round_globally'
        return super()._add_tax_details_in_base_line(
            base_line, company, rounding_method=rounding_method)
