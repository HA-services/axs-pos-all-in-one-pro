/** @odoo-module */
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { NumberPopup } from "@point_of_sale/app/components/popups/number_popup/number_popup";
import { SelectionPopup } from "@point_of_sale/app/components/popups/selection_popup/selection_popup";
import { TextInputPopup } from "@point_of_sale/app/components/popups/text_input_popup/text_input_popup";
import { makeAwaitable, ask } from "@point_of_sale/app/utils/make_awaitable_dialog";
import {
    EMPTY_AIO_DATA,
    convertAmount,
    invoiceLabel,
    permissionProblems,
    referenceProblems,
    restrictionsOf,
    aioRef,
} from "@axs_pos_all_in_one/aio_core";
import { AxsAioFormDialog } from "@axs_pos_all_in_one/app/axs_aio_form_dialog";

patch(PosStore.prototype, {
    async afterProcessServerData() {
        const res = await super.afterProcessServerData(...arguments);
        this.axsAio = { ...EMPTY_AIO_DATA };
        aioRef.pos = this;
        try {
            this.axsAio = {
                ...EMPTY_AIO_DATA,
                ...(await this.data.call("pos.config", "axs_aio_data", [[this.config.id]])),
            };
        } catch {
            // offline start: the data comes with the next reload
        }
        return res;
    },

    // ------------------------------------------------------------------ helpers
    axsAioAlert(title, body) {
        this.dialog.add(AlertDialog, { title, body });
    },
    axsAioFormat(amount) {
        return this.formatCurrency(amount);
    },
    axsAioCall(method, args) {
        return this.data.call("pos.config", method, [[this.config.id], ...args]);
    },
    axsAioIsTechnical(line) {
        const ids = [this.config.axs_discount_product_id?.id, this.config.axs_coupon_product_id?.id,
            this.config.tip_product_id?.id];
        return Boolean(line.axs_coupon_code) || ids.includes(line.product_id?.id);
    },
    /** Restrictions of the current cashier (all false when Cashier Permissions is off). */
    axsAioRights() {
        if (!this.config.axs_aio_permissions || !this.axsAio) {
            return restrictionsOf({}, 0, false);
        }
        const cashier = this.accessRight?.cashier || this.accessRight?.loggedCashier;
        const isEmployee = Boolean(cashier && this.models["hr.employee"]?.get(cashier.id) === cashier);
        return restrictionsOf(this.axsAio, cashier?.id, isEmployee);
    },
    axsAioDenied(right, what) {
        if (this.axsAioRights()[right]) {
            this.axsAioAlert(_t("Not allowed"), _t("You are not allowed to %s. Ask a manager.", what));
            return true;
        }
        return false;
    },

    // ------------------------------------------------------------------ permissions
    async pay() {
        const order = this.getOrder();
        if (order && this.config.axs_aio_permissions) {
            if (this.axsAioDenied("payment", _t("take payments"))) {
                return;
            }
            const problems = permissionProblems(
                order.getOrderlines().map((line) => ({
                    name: line.getFullProductName(),
                    discount: line.getDiscount(),
                    manualPrice: line.price_type === "manual",
                    qty: line.getQuantity(),
                    maxQty: line.axsAioMaxQty,
                    isTechnical: this.axsAioIsTechnical(line),
                })),
                this.axsAioRights()
            );
            if (problems.length) {
                this.axsAioAlert(
                    _t("Changes not allowed"),
                    _t("You are not allowed to make these changes. Ask a manager:\n%s", problems.join("\n"))
                );
                return;
            }
        }
        return super.pay(...arguments);
    },

    // ------------------------------------------------------------------ payments in other currencies
    async axsAioPayInCurrency(order) {
        const currencies = this.axsAio.currencies || [];
        if (!currencies.length) {
            return;
        }
        let currency = currencies[0];
        if (currencies.length > 1) {
            currency = await makeAwaitable(this.dialog, SelectionPopup, {
                title: _t("Currency received"),
                list: currencies.map((c) => ({ id: c.id, label: `${c.name} (1 ${c.name} = ${c.rate.toFixed(4)})`, item: c })),
            });
            if (!currency) {
                return;
            }
        }
        const due = order.remainingDue;
        const suggested = due > 0 ? Math.ceil((due / currency.rate) * 100) / 100 : "";
        const value = await makeAwaitable(this.dialog, NumberPopup, {
            title: _t("Amount received in %s", currency.name),
            subtitle: _t("1 %(code)s = %(rate)s. Still to pay: %(due)s (about %(foreign)s %(code)s)", {
                code: currency.name,
                rate: this.axsAioFormat(currency.rate),
                due: this.axsAioFormat(due),
                foreign: suggested,
            }),
            startingValue: String(suggested),
        });
        if (value === undefined || value === null || value === "") {
            return;
        }
        const amount = this.parseValidFloat(String(value));
        if (!(amount > 0)) {
            return;
        }
        // foreign notes and coins go to the cash method; an empty selected line is reused
        let line = order.getSelectedPaymentline();
        if (!line || line.getAmount()) {
            const method = this.config.payment_method_ids.find((m) => m.is_cash_count || m.type === "cash") ||
                this.config.payment_method_ids.find((m) => !(this.axsAio.ref_methods || []).includes(m.id)) ||
                this.config.payment_method_ids[0];
            const added = order.addPaymentline(method);
            line = added?.status ? added.data : null;
        }
        if (!line) {
            return;
        }
        line.setAmount(convertAmount(amount, currency.rate, this.currency.decimal_places));
        line.axs_aio_currency_name = currency.name;
        line.axs_aio_currency_amount = amount;
        line.axs_aio_rate = currency.rate;
    },
    async axsAioSetReference(order) {
        const line = order.getSelectedPaymentline();
        if (!line) {
            this.axsAioAlert(_t("Select a payment"), _t("Select the payment line that needs a reference."));
            return;
        }
        const reference = await makeAwaitable(this.dialog, TextInputPopup, {
            title: _t("Reference for %s", line.payment_method_id.name),
            startingValue: line.axs_aio_reference || "",
            placeholder: _t("Card slip, cheque or transfer number"),
        });
        if (reference !== undefined && reference !== null) {
            line.axs_aio_reference = String(reference).trim();
        }
    },
    axsAioMissingReferences(order) {
        if (!this.config.axs_aio_payment_ref) {
            return [];
        }
        return referenceProblems(
            order.payment_ids.map((line) => ({
                methodId: line.payment_method_id?.id,
                methodName: line.payment_method_id?.name,
                reference: line.axs_aio_reference,
            })),
            this.axsAio.ref_methods || []
        );
    },

    // ------------------------------------------------------------------ customer payments
    async axsAioCustomerPayment() {
        const partner = this.getOrder()?.getPartner();
        if (!partner) {
            this.axsAioAlert(_t("Customer needed"), _t("Select the customer who pays first."));
            return;
        }
        const invoices = await this.axsAioCall("axs_aio_open_invoices", [partner.id]);
        const target = await makeAwaitable(this.dialog, SelectionPopup, {
            title: _t("Payment of %s", partner.name),
            list: [
                { id: 0, label: _t("On account (no invoice)"), item: { id: false } },
                ...invoices.map((inv) => ({
                    id: inv.id,
                    label: invoiceLabel(inv, (v) => this.axsAioFormat(v)),
                    item: inv,
                })),
            ],
        });
        if (!target) {
            return;
        }
        const journals = this.axsAio.journals || [];
        let journal = journals[0];
        if (journals.length > 1) {
            journal = await makeAwaitable(this.dialog, SelectionPopup, {
                title: _t("Payment received in"),
                list: journals.map((j) => ({ id: j.id, label: j.name, item: j })),
            });
            if (!journal) {
                return;
            }
        }
        const value = await makeAwaitable(this.dialog, NumberPopup, {
            title: target.id ? _t("Amount paid on %s", target.name) : _t("Amount paid on account"),
            subtitle: journal.name,
            startingValue: target.id ? String(target.residual) : "",
        });
        if (!value) {
            return;
        }
        const memo = target.id ? "" : await makeAwaitable(this.dialog, TextInputPopup, {
            title: _t("Memo"),
            placeholder: _t("For example: deposit for order 123"),
        });
        if (memo === undefined || memo === null) {
            return;
        }
        const result = await this.axsAioCall("axs_aio_register_payment", [{
            partner_id: partner.id,
            journal_id: journal.id,
            amount: this.parseValidFloat(String(value)),
            memo,
            invoice_id: target.id || false,
        }]);
        this.notification.add(
            result.invoice
                ? _t("Payment %(name)s of %(amount)s recorded on %(invoice)s.", {
                      name: result.name, amount: this.axsAioFormat(result.amount), invoice: result.invoice })
                : _t("Payment %(name)s of %(amount)s recorded on account.", {
                      name: result.name, amount: this.axsAioFormat(result.amount) }),
            { type: "success" }
        );
    },

    // ------------------------------------------------------------------ products
    axsAioProductFields(product) {
        const category = product?.pos_categ_ids?.[0]?.id ?? "";
        return [
            { name: "name", label: _t("Product Name"), type: "text", required: true, value: product?.name || "" },
            { name: "price", label: _t("Sales Price"), type: "number", required: true, value: product ? product.lst_price : "" },
            { name: "barcode", label: _t("Barcode"), type: "text", value: product?.barcode || "" },
            { name: "default_code", label: _t("Internal Reference"), type: "text", value: product?.default_code || "" },
            { name: "category_id", label: _t("POS Category"), type: "select", value: category,
                options: this.axsAio.categories || [] },
        ];
    },
    async axsAioEditProduct(isNew) {
        const order = this.getOrder();
        const product = isNew ? null : order?.getSelectedOrderline()?.product_id;
        if (!isNew && (!product || this.axsAioIsTechnical(order.getSelectedOrderline()))) {
            this.axsAioAlert(_t("Select a line"), _t("Select the line of the product to edit."));
            return;
        }
        const values = await makeAwaitable(this.dialog, AxsAioFormDialog, {
            title: isNew ? _t("New product") : _t("Edit %s", product.display_name),
            fields: this.axsAioProductFields(product),
            confirmLabel: isNew ? _t("Create") : _t("Save"),
        });
        if (!values) {
            return;
        }
        const result = await this.axsAioCall("axs_aio_save_product", [values, product?.id || false]);
        await this.data.read("product.product", [result.id]);
        const saved = this.models["product.product"].get(result.id);
        if (isNew && saved) {
            await this.addLineToCurrentOrder({ product_id: saved, product_tmpl_id: saved.product_tmpl_id }, {}, false);
        }
        this.notification.add(isNew ? _t("Product created.") : _t("Product saved."), { type: "success" });
    },

    // ------------------------------------------------------------------ internal transfers
    async axsAioTransfer() {
        const order = this.getOrder();
        const lines = (order?.getOrderlines() || [])
            .filter((line) => !this.axsAioIsTechnical(line) && line.getQuantity() > 0)
            .map((line) => ({ product_id: line.product_id.id, qty: line.getQuantity() }));
        if (!lines.length) {
            this.axsAioAlert(_t("Empty cart"), _t("Add the products to move first."));
            return;
        }
        const locations = this.axsAio.locations || [];
        const values = await makeAwaitable(this.dialog, AxsAioFormDialog, {
            title: _t("Internal transfer of %s products", lines.length),
            confirmLabel: _t("Create Transfer"),
            fields: [
                { name: "source_id", label: _t("From"), type: "select", required: true, options: locations,
                    value: this.axsAio.transfer_src || "" },
                { name: "dest_id", label: _t("To"), type: "select", required: true, options: locations,
                    value: this.axsAio.transfer_dest || "" },
                { name: "state", label: _t("Status"), type: "select", required: true, value: "draft",
                    options: [
                        { id: "draft", name: _t("Draft") },
                        { id: "confirmed", name: _t("Waiting (confirmed)") },
                        { id: "done", name: _t("Done (stock moved now)") },
                    ] },
                { name: "note", label: _t("Note"), type: "textarea" },
                { name: "clear", label: _t("Clear the cart afterwards"), type: "checkbox", value: true },
            ],
        });
        if (!values) {
            return;
        }
        const result = await this.axsAioCall("axs_aio_create_transfer", [{ ...values, lines }]);
        if (values.clear) {
            this.removeOrder(order, false);
            this.addNewOrder();
        }
        this.notification.add(_t("Transfer %s created.", result.name), { type: "success" });
    },
});
