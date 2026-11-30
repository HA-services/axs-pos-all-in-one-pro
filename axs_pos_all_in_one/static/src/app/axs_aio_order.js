/** @odoo-module */
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { PosOrderline } from "@point_of_sale/app/models/pos_order_line";
import { aioRef, currencyNote } from "@axs_pos_all_in_one/aio_core";

patch(PosOrderline.prototype, {
    /** Remember the highest quantity of the line: lowering it can need a manager. */
    set_quantity(quantity, keep_price) {
        const before = this.get_quantity();
        const result = super.set_quantity(...arguments);
        if (result === true) {
            const value = typeof quantity === "number" ? quantity : parseFloat("" + (quantity || 0));
            const known = [this.axsAioMaxQty, before, value].filter((n) => Number.isFinite(n));
            this.axsAioMaxQty = known.length ? Math.max(...known) : undefined;
        }
        return result;
    },
});

patch(PosOrder.prototype, {
    removeOrderline(line) {
        const pos = aioRef.pos;
        if (pos && pos.config.axs_aio_permissions && line.get_quantity() && !pos.axsAioIsTechnical(line)) {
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
    export_for_printing() {
        const data = super.export_for_printing(...arguments);
        data.axsAioPaymentNotes = this.axsAioPaymentNotes();
        return data;
    },
});
