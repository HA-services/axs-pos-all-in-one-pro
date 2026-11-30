/** @odoo-module */
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { PosOrderline } from "@point_of_sale/app/models/pos_order_line";
import { GeneratePrinterData } from "@point_of_sale/app/utils/printer/generate_printer_data";
import { aioRef, currencyNote } from "@axs_pos_all_in_one/aio_core";

patch(PosOrderline.prototype, {
    /** Remember the highest quantity of the line: lowering it can need a manager. */
    setQuantity(quantity, keep_price) {
        const before = this.getQuantity();
        const result = super.setQuantity(...arguments);
        if (result === true) {
            const value = typeof quantity === "number" ? quantity : parseFloat("" + (quantity || 0));
            const known = [this.axsAioMaxQty, before, value].filter((n) => Number.isFinite(n));
            this.axsAioMaxQty = known.length ? Math.max(...known) : undefined;
        }
        return result;
    },
});

patch(PosOrder.prototype, {
    removeOrderline(line, deep = true) {
        const pos = aioRef.pos;
        if (pos && pos.config.axs_aio_permissions && line.getQuantity() && !pos.axsAioIsTechnical(line)) {
            const rights = pos.axsAioRights();
            if (rights.remove || rights.qty_decrease) {
                pos.axsAioAlert(_t("Not allowed"), _t("You are not allowed to remove lines. Ask a manager."));
                return false;
            }
        }
        return super.removeOrderline(...arguments);
    },
    axsAioPaymentNotes() {
        const currencyName = this.currency_id?.name || "";
        const notes = [];
        for (const line of this.payment_ids) {
            const note = currencyNote(line, currencyName);
            if (note) {
                notes.push(`${line.payment_method_id.name}: ${note}`);
            }
            if (line.axs_aio_reference) {
                notes.push(`${line.payment_method_id.name} ref: ${line.axs_aio_reference}`);
            }
        }
        return notes;
    },
});

// Odoo 20 prints receipts from a server template filled with this data (mirrored in Python)
patch(GeneratePrinterData.prototype, {
    generateReceiptData() {
        const data = super.generateReceiptData(...arguments);
        data.extra_data = data.extra_data || {};
        data.extra_data.axs_aio = { payment_notes: this.order.axsAioPaymentNotes() };
        return data;
    },
});
