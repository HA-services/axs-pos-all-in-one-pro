/** @odoo-module */
import { useState } from "@odoo/owl";
import { AbstractAwaitablePopup } from "@point_of_sale/app/popup/abstract_awaitable_popup";

/**
 * Small form in a popup. ``fields`` is a list of
 * ``{name, label, type: "text" | "number" | "select" | "textarea" | "checkbox", options, required, value}``.
 * Gives back ``{name: value}``.
 */
export class AxsAioFormDialog extends AbstractAwaitablePopup {
    static template = "axs_pos_all_in_one.FormDialog";
    static defaultProps = { confirmKey: false, cancelKey: "Escape", confirmLabel: "" };

    setup() {
        super.setup();
        const values = {};
        for (const field of this.props.fields) {
            values[field.name] = field.value ?? (field.type === "checkbox" ? false : "");
        }
        this.state = useState({ values, error: "" });
    }
    async confirm() {
        const missing = this.props.fields.filter(
            (f) => f.required && (this.state.values[f.name] === "" || this.state.values[f.name] === null)
        );
        if (missing.length) {
            this.state.error = missing.map((f) => f.label).join(", ");
            return;
        }
        return super.confirm();
    }
    getPayload() {
        const values = { ...this.state.values };
        for (const field of this.props.fields) {
            if (field.type === "number" && values[field.name] !== "") {
                values[field.name] = parseFloat(String(values[field.name]).replace(",", "."));
            }
            if (field.type === "select" && values[field.name] !== "") {
                const raw = values[field.name];
                values[field.name] = /^\d+$/.test(String(raw)) ? parseInt(raw) : raw;
            }
        }
        return values;
    }
}
