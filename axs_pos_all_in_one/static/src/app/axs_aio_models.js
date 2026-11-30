/** @odoo-module */
import { Order, Orderline, Payment } from "point_of_sale.models";
import Registries from "point_of_sale.Registries";
import core from "web.core";
import { currencyNote } from "@axs_pos_all_in_one/aio_core";

const _t = core._t;
const PAYMENT_FIELDS = ["axs_aio_reference", "axs_aio_currency_name", "axs_aio_currency_amount", "axs_aio_rate"];

const AxsAioPayment = (Payment) =>
    class extends Payment {
        init_from_JSON(json) {
            super.init_from_JSON(...arguments);
            for (const field of PAYMENT_FIELDS) {
                this[field] = json[field] || false;
            }
        }
        export_as_JSON() {
            const json = super.export_as_JSON(...arguments);
            for (const field of PAYMENT_FIELDS) {
                json[field] = this[field] || false;
            }
            return json;
        }
    };
Registries.Model.extend(Payment, AxsAioPayment);

const AxsAioOrderline = (Orderline) =>
    class extends Orderline {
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
        }
    };
Registries.Model.extend(Orderline, AxsAioOrderline);

const AxsAioOrder = (Order) =>
    class extends Order {
        remove_orderline(line) {
            const pos = this.pos;
            if (pos.config.axs_aio_permissions && line.get_quantity() && !pos.axsAioIsTechnical(line)) {
                const rights = pos.axsAioRights();
                if (rights.remove || rights.qty_decrease) {
                    pos.axsAioAlert(_t("Not allowed"), _t("You are not allowed to remove lines. Ask a manager."));
                    return false;
                }
            }
            return super.remove_orderline(...arguments);
        }
        axsAioPaymentNotes() {
            const currencyName = (this.pos.currency && this.pos.currency.name) || "";
            const notes = [];
            for (const line of this.get_paymentlines()) {
                const note = currencyNote(line, currencyName);
                if (note) {
                    notes.push(`${line.payment_method.name}: ${note}`);
                }
                if (line.axs_aio_reference) {
                    notes.push(`${line.payment_method.name} ref: ${line.axs_aio_reference}`);
                }
            }
            return notes;
        }
        export_for_printing() {
            const data = super.export_for_printing(...arguments);
            data.axsAioPaymentNotes = this.axsAioPaymentNotes();
            return data;
        }
    };
Registries.Model.extend(Order, AxsAioOrder);
