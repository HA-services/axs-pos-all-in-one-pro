/** @odoo-module */
/**
 * POS All-in-One Pro: logic shared by every Odoo version. Each version passes plain values in.
 */

export const EMPTY_AIO_DATA = {
    currencies: [],
    ref_methods: [],
    journals: [],
    can_edit_products: false,
    locations: [],
    categories: [],
    users: {},
    employees: {},
    transfer_src: false,
    transfer_dest: false,
};

export const NO_RESTRICTION = {
    payment: false,
    discount: false,
    price: false,
    qty_decrease: false,
    remove: false,
};

/** Amount in the currency of the point of sale for ``amount`` received in a currency worth ``rate`` each. */
export function convertAmount(amount, rate, decimals = 2) {
    const factor = 10 ** decimals;
    return Math.round(amount * rate * factor) / factor;
}

/** Text shown under a payment line and on the receipt for a payment in another currency. */
export function currencyNote(line, posCurrencyName) {
    if (!line.axs_aio_currency_name || !line.axs_aio_currency_amount) {
        return "";
    }
    const amount = Math.round(line.axs_aio_currency_amount * 1000) / 1000;
    const rate = Math.round(line.axs_aio_rate * 10000) / 10000;
    return `${amount} ${line.axs_aio_currency_name} (1 ${line.axs_aio_currency_name} = ${rate} ${posCurrencyName})`;
}

/** Restrictions of the cashier: the employee's when the point of sale logs employees in, else the user's. */
export function restrictionsOf(data, cashierId, isEmployee) {
    const map = isEmployee ? data.employees : data.users;
    return { ...NO_RESTRICTION, ...((map && map[cashierId]) || {}) };
}

/**
 * What a restricted cashier changed in an order, checked before payment.
 *
 * @param {Array} lines ``[{name, discount, manualPrice, qty, maxQty, isTechnical}]``
 * @param {Object} rights restrictions of the cashier
 * @returns {string[]} one text per problem
 */
export function permissionProblems(lines, rights) {
    const problems = [];
    for (const line of lines) {
        if (line.isTechnical) {
            continue;
        }
        if (rights.discount && line.discount > 0) {
            problems.push(`${line.name}: discount ${line.discount}%`);
        }
        if (rights.price && line.manualPrice) {
            problems.push(`${line.name}: price changed`);
        }
        if (rights.qty_decrease && line.maxQty !== undefined && line.qty < line.maxQty - 1e-9) {
            problems.push(`${line.name}: quantity lowered from ${line.maxQty} to ${line.qty}`);
        }
    }
    return problems;
}

/** Label of an open invoice in the customer payment list. */
export function invoiceLabel(invoice, format) {
    const due = invoice.due ? ` due ${invoice.due}` : "";
    const late = invoice.overdue ? " (overdue)" : "";
    return `${invoice.name}${due}${late}: ${format(invoice.residual)} to pay`;
}

/** Problems of the payment lines: references missing for the methods that need one. */
export function referenceProblems(paymentLines, requiredMethodIds) {
    return paymentLines
        .filter((line) => requiredMethodIds.includes(line.methodId) && !(line.reference || "").trim())
        .map((line) => line.methodName);
}

/** The running point of sale, for models that have no direct link to it. */
export const aioRef = { pos: null };
