/** @odoo-module */
import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";

/**
 * Small form in a dialog. ``fields`` is a list of
 * ``{name, label, type: "text" | "number" | "select" | "textarea" | "checkbox", options, required, value}``.
 * Gives back ``{name: value}``.
 */
export class AxsAioFormDialog extends Component {
    static template = "axs_pos_all_in_one.FormDialog";
    static components = { Dialog };
    static props = {
        title: String,
        fields: Array,
        confirmLabel: { type: String, optional: true },
        getPayload: Function,
        close: Function,
    };

    setup() {
        const values = {};
        for (const field of this.props.fields) {
            values[field.name] = field.value ?? (field.type === "checkbox" ? false : "");
        }
        this.state = useState({ values, error: "" });
    }
    confirm() {
        const missing = this.props.fields.filter(
            (f) => f.required && (this.state.values[f.name] === "" || this.state.values[f.name] === null)
        );
        if (missing.length) {
            this.state.error = missing.map((f) => f.label).join(", ");
            return;
        }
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
        this.props.getPayload(values);
        this.props.close();
    }
}
