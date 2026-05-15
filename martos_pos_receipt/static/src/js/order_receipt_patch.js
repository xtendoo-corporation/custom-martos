/** @odoo-module */

import { OrderReceipt } from "@point_of_sale/app/screens/receipt_screen/receipt/order_receipt";
import { patch } from "@web/core/utils/patch";

patch(OrderReceipt.prototype, {
    setup() {
        super.setup(...arguments);
        for (const line of this.props.data?.orderlines || []) {
            if (line?.productName) {
                line.productName = this.getDisplayProductName(line);
            }
        }
    },

    getDisplayProductName(line) {
        const productName = line?.productName || "";
        return productName.replace(/^\s*\[[^]]+\]\s*/, "").trim();
    },

    getSanitizedFooter() {
        const footer = this.props.data?.footer || "";
        if (!footer) {
            return "";
        }

        return footer
            .split(/\r?\n/)
            .filter((line) => !/xtendoo\.es|con la tecnolog/i.test(line))
            .join("\n")
            .replace(/\n{3,}/g, "\n\n")
            .trim();
    },

    getCashierLabel() {
        const cashier = (this.props.data?.cashier || "").trim();
        if (!cashier) {
            return "";
        }
        if (/^atendido por\b/i.test(cashier)) {
            return cashier;
        }
        return `Atendido por ${cashier}`;
    },
});


