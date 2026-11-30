/** @odoo-module */
import PosComponent from "point_of_sale.PosComponent";
import AbstractAwaitablePopup from "point_of_sale.AbstractAwaitablePopup";
import ProductScreen from "point_of_sale.ProductScreen";
import PaymentScreen from "point_of_sale.PaymentScreen";
import PaymentScreenPaymentLines from "point_of_sale.PaymentScreenPaymentLines";
import Registries from "point_of_sale.Registries";
import core from "web.core";
import { currencyNote } from "@axs_pos_all_in_one/aio_core";

const { useState } = owl;
const _t = core._t;

/** One control button of the product screen; each subclass names its action. */
class AxsAioButton extends PosComponent {
    get info() {
        return this.constructor.info;
    }
    get disabled() {
        // the actions explain themselves when the cart is empty or no line is selected
        return false;
    }
    async onClick() {
        await this.env.pos[this.info.action](...(this.info.args || []));
    }
}
AxsAioButton.template = "axs_pos_all_in_one.AioButton";

const BUTTONS = [
    ["products", "axsAioEditProduct", [true], _t("New Product"), "fa-plus-square", "axs-aio-new-product-button"],
    ["products", "axsAioEditProduct", [false], _t("Edit Product"), "fa-pencil-square-o", "axs-aio-edit-product-button", "selection"],
    ["axs_aio_transfer", "axsAioTransfer", [], _t("Internal Transfer"), "fa-exchange", "axs-aio-transfer-button", "lines"],
    ["axs_aio_customer_payments", "axsAioCustomerPayment", [], _t("Customer Payment"), "fa-credit-card", "axs-aio-customer-payment-button"],
];
for (const [field, action, args, label, icon, cls, needs] of BUTTONS) {
    // components are registered and keyed by class name: each button needs its own name
    const name = `AxsAioButton_${cls.replace(/-/g, "_")}`;
    const Button = { [name]: class extends AxsAioButton {} }[name];
    Button.info = { action, args, label, icon, cls, needsLines: needs === "lines", needsSelection: needs === "selection" };
    Registries.Component.add(Button);
    ProductScreen.addControlButton({
        component: Button,
        condition: function () {
            return field === "products"
                ? Boolean(this.env.pos.axsAio && this.env.pos.axsAio.can_edit_products)
                : this.env.pos.config[field];
        },
    });
}

/** Small form in a popup; gives back ``{name: value}``. */
class AxsAioFormDialog extends AbstractAwaitablePopup {
    setup() {
        super.setup();
        const values = {};
        for (const field of this.props.fields) {
            values[field.name] = field.value !== undefined && field.value !== null
                ? field.value : field.type === "checkbox" ? false : "";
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
    async getPayload() {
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
AxsAioFormDialog.template = "axs_pos_all_in_one.FormDialog";
AxsAioFormDialog.defaultProps = { confirmText: _t("Save"), cancelText: _t("Cancel"), confirmLabel: "" };
Registries.Component.add(AxsAioFormDialog);

const AxsAioProductScreen = (ProductScreen) =>
    class extends ProductScreen {
        _setNumpadMode(event) {
            const pos = this.env.pos;
            const mode = event.detail && event.detail.mode;
            if (pos.config.axs_aio_permissions) {
                if (mode === "discount" && pos.axsAioDenied("discount", _t("give discounts"))) {
                    return;
                }
                if (mode === "price" && pos.axsAioDenied("price", _t("change prices"))) {
                    return;
                }
            }
            return super._setNumpadMode(...arguments);
        }
        async _onClickPay() {
            if (!this.env.pos.axsAioCanPay(this.env.pos.get_order())) {
                return;
            }
            return super._onClickPay(...arguments);
        }
    };
Registries.Component.extend(ProductScreen, AxsAioProductScreen);

const AxsAioPaymentScreen = (PaymentScreen) =>
    class extends PaymentScreen {
        async _isOrderValid(isForceValidate) {
            const missing = this.env.pos.axsAioMissingReferences(this.currentOrder);
            if (missing.length) {
                this.env.pos.axsAioAlert(
                    _t("Reference needed"),
                    _t("Enter a reference for: %s. Select the payment line and press Reference.").replace("%s", missing.join(", "))
                );
                return false;
            }
            return super._isOrderValid(...arguments);
        }
    };
Registries.Component.extend(PaymentScreen, AxsAioPaymentScreen);

const AxsAioPaymentLines = (PaymentScreenPaymentLines) =>
    class extends PaymentScreenPaymentLines {
        axsAioNote(line) {
            const parts = [currencyNote(line, this.env.pos.currency.name)];
            if (line.axs_aio_reference) {
                parts.push(_t("Ref: %s").replace("%s", line.axs_aio_reference));
            }
            return parts.filter(Boolean).join(" · ");
        }
    };
Registries.Component.extend(PaymentScreenPaymentLines, AxsAioPaymentLines);
