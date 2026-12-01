"""Emparejamiento del ``ArticleCode`` del proveedor con productos de Odoo."""
import difflib
import re

from odoo import api, models

STRONG, PROBABLE, SUGGESTED, NONE = 'strong', 'probable', 'suggested', 'none'
# Orden de revisión: lo que más atención necesita, primero.
PRIORITY = {NONE: 0, SUGGESTED: 1, PROBABLE: 2, STRONG: 3}


def normalize(code):
    return re.sub(r'[^0-9a-z]', '', (code or '').lower())


def strip_supplier_prefix(code):
    """'B41281/3' -> '41281/3' (letra de familia del proveedor seguida de dígito)."""
    return re.sub(r'^[A-Za-z]{1,2}(?=\d)', '', code or '')


class FacturaeProductMatcher(models.AbstractModel):
    _name = 'martos.facturae.product.matcher'
    _description = 'Emparejador de productos de Facturae'

    @api.model
    def _build_index(self, partner):
        Product = self.env['product.product']
        products = Product.search_read([('default_code', '!=', False)], ['default_code'])
        by_code, by_norm, buckets = {}, {}, {}
        for rec in products:
            code = rec['default_code']
            by_code.setdefault(code, rec['id'])
            norm = normalize(code)
            if not norm:
                continue
            if norm not in by_norm:
                by_norm[norm] = rec['id']
                buckets.setdefault(norm[:2], []).append(norm)
        by_supplier = {}
        if partner:
            for si in self.env['product.supplierinfo'].search_read(
                    [('partner_id', '=', partner.id), ('product_code', '!=', False)],
                    ['product_code', 'product_id', 'product_tmpl_id']):
                by_supplier.setdefault(si['product_code'], si)
        return {'by_code': by_code, 'by_norm': by_norm, 'buckets': buckets,
                'by_supplier': by_supplier}

    @api.model
    def _suggest(self, index, code, limit=5):
        """Productos parecidos: su código es prefijo del del proveedor (o al revés)
        y, si faltan, los más próximos por similitud."""
        targets = {normalize(code), normalize(strip_supplier_prefix(code))}
        targets.discard('')
        found = []
        for norm in index['by_norm']:
            if len(norm) < 4:
                continue
            if any(t.startswith(norm) or norm.startswith(t) for t in targets if len(t) >= 4):
                found.append((-len(norm), norm))
        found = [n for _l, n in sorted(found)]
        for t in targets:
            close = difflib.get_close_matches(
                t, index['buckets'].get(t[:2], []), n=limit, cutoff=0.8)
            found += [c for c in close if c not in found]
        ids = []
        for norm in found:
            pid = index['by_norm'][norm]
            if pid not in ids:
                ids.append(pid)
            if len(ids) >= limit:
                break
        return ids

    @api.model
    def match(self, index, code, ean=False):
        """Devuelve ``(match_type, product_id, candidate_ids)``."""
        if not code:
            return NONE, False, []
        Product = self.env['product.product']
        si = index['by_supplier'].get(code)
        if si:
            if si['product_id']:
                return STRONG, si['product_id'][0], []
            product = Product.search([('product_tmpl_id', '=', si['product_tmpl_id'][0])], limit=1)
            if product:
                return STRONG, product.id, []
        if ean:
            product = Product.search([('barcode', '=', ean)], limit=1)
            if product:
                return STRONG, product.id, []
        if code in index['by_code']:
            return STRONG, index['by_code'][code], []
        stripped = strip_supplier_prefix(code)
        if stripped != code and stripped in index['by_code']:
            return PROBABLE, index['by_code'][stripped], []
        candidates = self._suggest(index, code)
        return (SUGGESTED if candidates else NONE), False, candidates
