/** @odoo-module */
import { PosGlobalState } from "point_of_sale.models";
import Registries from "point_of_sale.Registries";
import { Gui } from "point_of_sale.Gui";
import core from "web.core";
import {
    EMPTY_AIO_DATA,
    convertAmount,
    invoiceLabel,
    permissionProblems,
    referenceProblems,
    restrictionsOf,
    aioRef,
} from "@axs_pos_all_in_one/aio_core";

const _t = (text, ...args) => {
    let translated = core._t(text);
    if (args.length === 1 && typeof args[0] === "object") {
        return translated.replace(/%\((\w+)\)s/g, (m, key) => String(args[0][key] ?? ""));
    }
    for (const arg of args) {
        translated = translated.replace("%s", String(arg));
    }
    return translated;
};

const AxsAioGlobalState = (PosGlobalState) =>
    class extends PosGlobalState {

        async after_load_server_data() {
            const res = await super.after_load_server_data(...arguments);
            this.axsAio = { ...EMPTY_AIO_DATA };
            aioRef.pos = this;
            try {
                this.axsAio = {
                    ...EMPTY_AIO_DATA,
                    ...(await this.env.services.rpc({ model: "pos.config", method: "axs_aio_data", args: [[this.config.id]] })),
                };
            } catch {
                // offline start: the data comes with the next reload
            }
            return res;
        }

        // ------------------------------------------------------------------ helpers
        axsAioAlert(title, body) {
            Gui.showPopup("ErrorPopup", { title, body });
        }
        /** Open a popup and give back its payload, or ``undefined`` when it is cancelled. */
        async axsAioPopup(Popup, props) {
            const { confirmed, payload } = await Gui.showPopup(Popup, props);
            return confirmed ? payload : undefined;
        }
        axsAioParse(value) {
            const number = parseFloat(String(value).replace(",", "."));
            return Number.isFinite(number) ? number : NaN;
        }
        axsAioConfigId(field) {
            const value = this.config[field];
            return Array.isArray(value) ? value[0] : value?.id || value || false;
        }
        axsAioFormat(amount) {
            return this.format_currency(amount);
        }
        axsAioCall(method, args) {
            return this.env.services.rpc({ model: "pos.config", method, args: [[this.config.id], ...args] });
        }
        axsAioIsTechnical(line) {
            const ids = [this.axsAioConfigId("axs_discount_product_id"), this.axsAioConfigId("axs_coupon_product_id"),
                this.axsAioConfigId("tip_product_id")];
            return Boolean(line.axs_coupon_code) || ids.includes(line.get_product().id);
        }
        /** Restrictions of the current cashier (all false when Cashier Permissions is off). */
        axsAioRights() {
            if (!this.config.axs_aio_permissions || !this.axsAio) {
                return restrictionsOf({}, 0, false);
            }
            const cashier = this.get_cashier();
            return restrictionsOf(this.axsAio, cashier?.id, Boolean(this.config.module_pos_hr));
        }
        axsAioDenied(right, what) {
            if (this.axsAioRights()[right]) {
                this.axsAioAlert(_t("Not allowed"), _t("You are not allowed to %s. Ask a manager.", what));
                return true;
            }
            return false;
        }

        // ------------------------------------------------------------------ permissions
        /** False when the cashier may not pay this order (the reason is shown). */
        axsAioCanPay(order) {
            if (order && this.config.axs_aio_permissions) {
                if (this.axsAioDenied("payment", _t("take payments"))) {
                    return false;
                }
                const problems = permissionProblems(
                    order.get_orderlines().map((line) => ({
                        name: line.get_full_product_name(),
                        discount: line.get_discount(),
                        manualPrice: Boolean(line.price_manually_set),
                        qty: line.get_quantity(),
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
                    return false;
                }
            }
            return true;
        }

        // ------------------------------------------------------------------ payments in other currencies
        async axsAioPayInCurrency(order) {
            const currencies = this.axsAio.currencies || [];
            if (!currencies.length) {
                return;
            }
            let currency = currencies[0];
            if (currencies.length > 1) {
                currency = await this.axsAioPopup("SelectionPopup", {
                    title: _t("Currency received"),
                    list: currencies.map((c) => ({ id: c.id, label: `${c.name} (1 ${c.name} = ${c.rate.toFixed(4)})`, item: c })),
                });
                if (!currency) {
                    return;
                }
            }
            const due = order.get_due();
            const suggested = due > 0 ? Math.ceil((due / currency.rate) * 100) / 100 : "";
            const value = await this.axsAioPopup("NumberPopup", {
                title: _t("Amount received in %s", currency.name) + ` (1 ${currency.name} = ${this.axsAioFormat(currency.rate)})`,
                subtitle: _t("1 %(code)s = %(rate)s. Still to pay: %(due)s (about %(foreign)s %(code)s)", {
                    code: currency.name,
                    rate: this.axsAioFormat(currency.rate),
                    due: this.axsAioFormat(due),
                    foreign: suggested,
                }),
                startingValue: suggested || null,
                        });
            if (value === undefined || value === null || value === "") {
                return;
            }
            const amount = this.axsAioParse(String(value));
            if (!(amount > 0)) {
                return;
            }
            // foreign notes and coins go to the cash method; an empty selected line is reused
            let line = order.selected_paymentline;
            if (!line || line.get_amount()) {
                const methods = this.payment_methods.filter((m) => this.config.payment_method_ids.includes(m.id));
                const method = methods.find((m) => m.is_cash_count) ||
                    methods.find((m) => !(this.axsAio.ref_methods || []).includes(m.id)) || methods[0];
                line = order.add_paymentline(method);
            }
            if (!line) {
                return;
            }
            line.set_amount(convertAmount(amount, currency.rate, this.currency.decimals ?? this.currency.decimal_places ?? 2));
            line.axs_aio_currency_name = currency.name;
            line.axs_aio_currency_amount = amount;
            line.axs_aio_rate = currency.rate;
        }
        async axsAioSetReference(order) {
            const line = order.selected_paymentline;
            if (!line) {
                this.axsAioAlert(_t("Select a payment"), _t("Select the payment line that needs a reference."));
                return;
            }
            const reference = await this.axsAioPopup("TextInputPopup", {
                title: _t("Reference for %s", line.payment_method.name),
                startingValue: line.axs_aio_reference || "",
                placeholder: _t("Card slip, cheque or transfer number"),
            });
            if (reference !== undefined && reference !== null) {
                line.axs_aio_reference = String(reference).trim();
            }
        }
        axsAioMissingReferences(order) {
            if (!this.config.axs_aio_payment_ref) {
                return [];
            }
            return referenceProblems(
                order.get_paymentlines().map((line) => ({
                    methodId: line.payment_method?.id,
                    methodName: line.payment_method?.name,
                    reference: line.axs_aio_reference,
                })),
                this.axsAio.ref_methods || []
            );
        }

        // ------------------------------------------------------------------ customer payments
        async axsAioCustomerPayment() {
            const partner = this.get_order()?.get_partner();
            if (!partner) {
                this.axsAioAlert(_t("Customer needed"), _t("Select the customer who pays first."));
                return;
            }
            const invoices = await this.axsAioCall("axs_aio_open_invoices", [partner.id]);
            const target = await this.axsAioPopup("SelectionPopup", {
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
                journal = await this.axsAioPopup("SelectionPopup", {
                    title: _t("Payment received in"),
                    list: journals.map((j) => ({ id: j.id, label: j.name, item: j })),
                });
                if (!journal) {
                    return;
                }
            }
            const value = await this.axsAioPopup("NumberPopup", {
                title: target.id ? _t("Amount paid on %s", target.name) : _t("Amount paid on account"),
                subtitle: journal.name,
                startingValue: target.id ? target.residual : null,
                        });
            if (!value) {
                return;
            }
            const memo = target.id ? "" : await this.axsAioPopup("TextInputPopup", {
                title: _t("Memo"),
                placeholder: _t("For example: deposit for order 123"),
            });
            if (memo === undefined || memo === null) {
                return;
            }
            const result = await this.axsAioCall("axs_aio_register_payment", [{
                partner_id: partner.id,
                journal_id: journal.id,
                amount: this.axsAioParse(String(value)),
                memo,
                invoice_id: target.id || false,
            }]);
            Gui.showNotification(result.invoice
                    ? _t("Payment %(name)s of %(amount)s recorded on %(invoice)s.", {
                          name: result.name, amount: this.axsAioFormat(result.amount), invoice: result.invoice })
                    : _t("Payment %(name)s of %(amount)s recorded on account.", {
                          name: result.name, amount: this.axsAioFormat(result.amount) }), 3000);
        }

        // ------------------------------------------------------------------ products
        axsAioProductFields(product) {
            const category = (product && product.pos_categ_id && product.pos_categ_id[0]) || "";
            return [
                { name: "name", label: _t("Product Name"), type: "text", required: true,
                    value: product ? product.name || (product.display_name || "").replace(/^\[[^\]]*\]\s*/, "") : "" },
                { name: "price", label: _t("Sales Price"), type: "number", required: true, value: product ? product.lst_price : "" },
                { name: "barcode", label: _t("Barcode"), type: "text", value: product?.barcode || "" },
                { name: "default_code", label: _t("Internal Reference"), type: "text", value: product?.default_code || "" },
                { name: "category_id", label: _t("POS Category"), type: "select", value: category,
                    options: this.axsAio.categories || [] },
            ];
        }
        async axsAioEditProduct(isNew) {
            const order = this.get_order();
            const product = isNew ? null : order?.get_selected_orderline()?.get_product();
            if (!isNew && (!product || this.axsAioIsTechnical(order.get_selected_orderline()))) {
                this.axsAioAlert(_t("Select a line"), _t("Select the line of the product to edit."));
                return;
            }
            const values = await this.axsAioPopup("AxsAioFormDialog", {
                title: isNew ? _t("New product") : _t("Edit %s", product.display_name),
                fields: this.axsAioProductFields(product),
                confirmLabel: isNew ? _t("Create") : _t("Save"),
            });
            if (!values) {
                return;
            }
            const result = await this.axsAioCall("axs_aio_save_product", [values, product?.id || false]);
            const known = this.db.get_product_by_id(result.id);
            if (known) {
                // the product cache keeps loaded products: refresh the edited values in place
                Object.assign(known, {
                    display_name: values.default_code ? `[${values.default_code}] ${values.name}` : values.name,
                    lst_price: values.price,
                    barcode: values.barcode || false,
                    default_code: values.default_code || false,
                });
                if (values.category_id) {
                    known.pos_categ_id = [values.category_id, ""];
                }
                if (values.barcode) {
                    this.db.product_by_barcode[values.barcode] = known;
                }
            } else {
                await this._addProducts([result.id], false);
            }
            const saved = this.db.get_product_by_id(result.id);
            if (isNew && saved) {
                this.get_order().add_product(saved);
            }
            Gui.showNotification(isNew ? _t("Product created.") : _t("Product saved."), 3000);
        }

        // ------------------------------------------------------------------ internal transfers
        async axsAioTransfer() {
            const order = this.get_order();
            const lines = (order?.get_orderlines() || [])
                .filter((line) => !this.axsAioIsTechnical(line) && line.get_quantity() > 0)
                .map((line) => ({ product_id: line.get_product().id, qty: line.get_quantity() }));
            if (!lines.length) {
                this.axsAioAlert(_t("Empty cart"), _t("Add the products to move first."));
                return;
            }
            const locations = this.axsAio.locations || [];
            const values = await this.axsAioPopup("AxsAioFormDialog", {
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
                this.removeOrder(order);
                this.add_new_order();
            }
            Gui.showNotification(_t("Transfer %s created.", result.name), 3000);
        }
    };
Registries.Model.extend(PosGlobalState, AxsAioGlobalState);
