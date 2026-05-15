# martos_pos_receipt

Módulo para Odoo 18 que hereda `xtendoo_pos_receipt` y adapta el ticket de TPV para Martos.

Cambios incluidos:

- elimina el bloque con la información del cliente añadido por `l10n_es_pos`
- muestra el nombre de la compañía encima de la dirección
- mueve `Atendido por ...` al bloque inferior, justo antes del mensaje de garantía
- oculta el código interno del producto en las líneas del ticket
- elimina la línea final con la referencia a `xtendoo.es`

