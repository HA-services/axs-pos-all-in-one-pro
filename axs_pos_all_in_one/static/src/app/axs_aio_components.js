/** @odoo-module */
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/store/pos_store";
import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { PaymentScreenPaymentLines } from "@point_of_sale/app/screens/payment_screen/payment_lines/payment_lines";
import { currencyNote } from "@axs_pos_all_in_one/aio_core";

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
