{
    'name': 'Martos - Importar factura de proveedor Facturae',
    'version': '18.0.1.0.0',
    'author': 'Xtendoo',
    'category': 'Accounting',
    'summary': 'Importa facturas de proveedor en formato Facturae (3.2, 3.2.1, 3.2.2) '
               'revisando antes los productos que no existen',
    'depends': ['account', 'product'],
    'data': [
        'security/ir.model.access.csv',
        'views/facturae_import_wizard_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
    'license': 'AGPL-3',
}
