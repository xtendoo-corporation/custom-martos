from odoo import fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    martos_round_taxes_globally = fields.Boolean(
        string='Redondeo global de impuestos',
        copy=False,
        help="Calcula los impuestos de esta factura redondeando sobre el total y no línea a "
             "línea, como hace el proveedor en su Facturae. No afecta al método de la compañía.")
