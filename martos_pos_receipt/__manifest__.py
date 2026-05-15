# -*- coding: utf-8 -*-

{
    'name': 'Martos POS Receipt',
    'version': '18.0.1.0.0',
    'category': 'Point of Sale',
    'summary': 'Oculta los datos del cliente en el ticket del POS',
    'depends': [
        'xtendoo_pos_receipt',
    ],
    'data': [],
    'assets': {
        'point_of_sale._assets_pos': [
            'martos_pos_receipt/static/src/js/order_receipt_patch.js',
            'martos_pos_receipt/static/src/xml/receipt_header.xml',
            'martos_pos_receipt/static/src/xml/order_receipt.xml',
        ],
    },
    'installable': True,
    'auto_install': False,
    'application': False,
    'license': 'AGPL-3',
}

