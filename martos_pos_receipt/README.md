# martos_pos_receipt

Módulo para Odoo 18 que depende de `xtendoo_pos_receipt` y añade una única personalización al ticket de TPV.

Comportamiento:

- hereda `point_of_sale.OrderReceipt`
- aumenta el tamaño del texto que aparece antes de las líneas del pedido
- no modifica líneas de producto, pie, cliente ni otros bloques del ticket

