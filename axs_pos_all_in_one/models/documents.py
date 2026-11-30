from odoo import fields, models


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    axs_aio_config_id = fields.Many2one('pos.config', string='Received at POS', readonly=True, copy=False,
                                        index='btree_not_null')


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    axs_aio_config_id = fields.Many2one('pos.config', string='Created at POS', readonly=True, copy=False,
                                        index='btree_not_null')
