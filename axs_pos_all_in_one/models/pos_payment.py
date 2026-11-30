from odoo import api, fields, models


def short_amount(value):
    """80.0 -> '80', 12.345 -> '12.345' (three decimals at most, for currencies such as KWD)."""
    return ('%.3f' % value).rstrip('0').rstrip('.')


class PosPayment(models.Model):
    _inherit = 'pos.payment'

    axs_aio_reference = fields.Char(string='Reference', help="Card slip, cheque or transfer number.")
    axs_aio_currency_id = fields.Many2one('res.currency', string='Paid in Currency')
    axs_aio_currency_name = fields.Char(string='Currency Code', help="Code sent by the point of sale.")
    axs_aio_currency_amount = fields.Float(string='Amount in Currency', digits=(16, 3))
    axs_aio_rate = fields.Float(string='Rate Used', digits=(16, 6),
                                help="Value of one unit of the currency paid in the currency of the point of sale.")


    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('axs_aio_currency_name') and not vals.get('axs_aio_currency_id'):
                currency = self.env['res.currency'].with_context(active_test=False).search(
                    [('name', '=', vals['axs_aio_currency_name'])], limit=1)
                vals['axs_aio_currency_id'] = currency.id or False
        return super().create(vals_list)


class PosOrder(models.Model):
    _inherit = 'pos.order'

    @api.model
    def _payment_fields(self, order, ui_paymentline):
        """Odoo 16 and 17 build the payments from these values (Odoo 18+ takes the payment fields as they are)."""
        values = super()._payment_fields(order, ui_paymentline)
        for name in ('axs_aio_reference', 'axs_aio_currency_id', 'axs_aio_currency_name', 'axs_aio_currency_amount',
                     'axs_aio_rate'):
            if ui_paymentline.get(name):
                values[name] = ui_paymentline[name]
        return values

    def _axs_aio_payment_notes(self):
        """Receipt lines for payments in other currencies and payment references (Odoo 20 receipts)."""
        self.ensure_one()
        notes = []
        for payment in self.payment_ids:
            if payment.axs_aio_currency_id and payment.axs_aio_currency_amount:
                notes.append('%s: %s %s (1 %s = %s %s)' % (
                    payment.payment_method_id.name, short_amount(payment.axs_aio_currency_amount),
                    payment.axs_aio_currency_id.name, payment.axs_aio_currency_id.name,
                    round(payment.axs_aio_rate, 4), self.currency_id.name))
            if payment.axs_aio_reference:
                notes.append('%s ref: %s' % (payment.payment_method_id.name, payment.axs_aio_reference))
        return notes

    def order_receipt_generate_data(self, basic_receipt=False):
        data = super().order_receipt_generate_data(basic_receipt=basic_receipt)
        data.setdefault('extra_data', {})['axs_aio'] = {'payment_notes': self._axs_aio_payment_notes()}
        return data
