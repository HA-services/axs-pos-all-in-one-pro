/** @odoo-module */
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { Component } from "@odoo/owl";
import { usePos } from "@point_of_sale/app/store/pos_hook";
import { PosStore } from "@point_of_sale/app/store/pos_store";
import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { PaymentScreenPaymentLines } from "@point_of_sale/app/screens/payment_screen/payment_lines/payment_lines";
import { currencyNote } from "@axs_pos_all_in_one/aio_core";

/** One control button of the product screen; each subclass names its action. */
class AxsAioButton extends Component {
    static template = "axs_pos_all_in_one.AioButton";
    setup() {
        this.pos = usePos();
    }
    get info() {
        return this.constructor.info;
    }
    get disabled() {
        const order = this.pos.get_order();
        if (this.info.needsLines) {
            return !order || order.is_empty();
        }
        if (this.info.needsSelection) {
            return !order?.get_selected_orderline();
        }
        return false;
    }
    async click() {
        await this.pos[this.info.action](...(this.info.args || []));
    }
}

const BUTTONS = [
    ["products", "axsAioEditProduct", [true], _t("New Product"), "fa-plus-square", "axs-aio-new-product-button"],
    ["products", "axsAioEditProduct", [false], _t("Edit Product"), "fa-pencil-square-o", "axs-aio-edit-product-button", "selection"],
    ["axs_aio_transfer", "axsAioTransfer", [], _t("Internal Transfer"), "fa-exchange", "axs-aio-transfer-button", "lines"],
    ["axs_aio_customer_payments", "axsAioCustomerPayment", [], _t("Customer Payment"), "fa-credit-card", "axs-aio-customer-payment-button"],
];
for (const [field, action, args, label, icon, cls, needs] of BUTTONS) {
    // the point of sale keys control buttons by class name: each button needs its own name
    const name = `AxsAioButton_${cls.replace(/-/g, "_")}`;
    const Button = {
        [name]: class extends AxsAioButton {
            static info = { action, args, label, icon, cls, needsLines: needs === "lines", needsSelection: needs === "selection" };
        },
    }[name];
    ProductScreen.addControlButton({
        component: Button,
        condition: function () {
            return field === "products" ? Boolean(this.pos.axsAio?.can_edit_products) : this.pos.config[field];
        },
    });
}

patch(PosStore.prototype, {
    /** POS Suite Pro's order discount follows the discount restriction too. */
    async axsApplyDiscount() {
        if (this.config.axs_aio_permissions && this.axsAioDenied("discount", _t("give discounts"))) {
            return;
        }
        return super.axsApplyDiscount(...arguments);
    },
});

patch(ProductScreen.prototype, {
    onNumpadClick(buttonValue) {
        if (this.pos.config.axs_aio_permissions) {
            if (buttonValue === "discount" && this.pos.axsAioDenied("discount", _t("give discounts"))) {
                return;
            }
            if (buttonValue === "price" && this.pos.axsAioDenied("price", _t("change prices"))) {
                return;
            }
        }
        return super.onNumpadClick(...arguments);
    },
});

patch(PaymentScreen.prototype, {
    async _isOrderValid(isForceValidate) {
        const missing = this.pos.axsAioMissingReferences(this.currentOrder);
        if (missing.length) {
            this.pos.axsAioAlert(
                _t("Reference needed"),
                _t("Enter a reference for: %s. Select the payment line and press Reference.", missing.join(", "))
            );
            return false;
        }
        return super._isOrderValid(...arguments);
    },
});

patch(PaymentScreenPaymentLines.prototype, {
    axsAioNote(line) {
        const parts = [currencyNote(line, this.env.services.pos.currency.name)];
        if (line.axs_aio_reference) {
            parts.push(_t("Ref: %s", line.axs_aio_reference));
        }
        return parts.filter(Boolean).join(" · ");
    },
});
