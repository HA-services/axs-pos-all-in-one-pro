from odoo import fields, models

DENY_HELP = "Applies in points of sale where Cashier Permissions is on."


class ResUsers(models.Model):
    _inherit = 'res.users'

    axs_aio_product_ops = fields.Boolean(
        string='Create and Edit Products in POS',
        help="The user can create and edit products from the point of sale where this is enabled. Point of Sale "
             "administrators always can.")
    axs_aio_deny_payment = fields.Boolean(string='No Payments in POS', help=DENY_HELP)
    axs_aio_deny_discount = fields.Boolean(string='No Discounts in POS', help=DENY_HELP)
    axs_aio_deny_price = fields.Boolean(string='No Price Changes in POS', help=DENY_HELP)
    axs_aio_deny_qty_decrease = fields.Boolean(string='No Quantity Decrease in POS', help=DENY_HELP)
    axs_aio_deny_remove = fields.Boolean(string='No Line Removal in POS', help=DENY_HELP)


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    axs_aio_deny_payment = fields.Boolean(string='No Payments in POS', groups='hr.group_hr_user', help=DENY_HELP)
    axs_aio_deny_discount = fields.Boolean(string='No Discounts in POS', groups='hr.group_hr_user', help=DENY_HELP)
    axs_aio_deny_price = fields.Boolean(string='No Price Changes in POS', groups='hr.group_hr_user', help=DENY_HELP)
    axs_aio_deny_qty_decrease = fields.Boolean(string='No Quantity Decrease in POS', groups='hr.group_hr_user',
                                               help=DENY_HELP)
    axs_aio_deny_remove = fields.Boolean(string='No Line Removal in POS', groups='hr.group_hr_user', help=DENY_HELP)
