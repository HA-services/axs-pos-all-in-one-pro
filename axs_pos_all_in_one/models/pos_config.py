import logging

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .compat import check_read

_logger = logging.getLogger(__name__)

PERMISSIONS = ('axs_aio_deny_payment', 'axs_aio_deny_discount', 'axs_aio_deny_price', 'axs_aio_deny_qty_decrease',
               'axs_aio_deny_remove')


class PosConfig(models.Model):
    _inherit = 'pos.config'

    # ------------------------------------------------------------------ payments
    axs_aio_multi_currency = fields.Boolean(
        string='Payments in Other Currencies',
        help="Adds a Pay in Currency button on the payment screen: the cashier types the amount received in another "
             "currency and the point of sale converts it at today's rate.")
    axs_aio_currency_ids = fields.Many2many(
        'res.currency', 'axs_aio_pos_config_currency_rel', 'config_id', 'currency_id',
        string='Accepted Currencies', help="Currencies the cashier can accept. Their rates come from Accounting.")
    axs_aio_payment_ref = fields.Boolean(
        string='Payment References',
        help="Adds a Reference button on the payment screen to note a card slip, cheque or transfer number on the "
             "selected payment line.")
    axs_aio_ref_method_ids = fields.Many2many(
        'pos.payment.method', 'axs_aio_pos_config_ref_method_rel', 'config_id', 'method_id',
        string='Reference Required For',
        help="Payment methods that cannot be validated without a reference.")
    axs_aio_customer_payments = fields.Boolean(
        string='Customer and Invoice Payments',
        help="Adds a Customer Payment button: the cashier records a payment of the customer, on account or for one "
             "of their open invoices.")
    axs_aio_journal_ids = fields.Many2many(
        'account.journal', 'axs_aio_pos_config_journal_rel', 'config_id', 'journal_id',
        string='Payment Journals', domain=[('type', 'in', ('bank', 'cash'))])
    # ------------------------------------------------------------------ products and stock
    axs_aio_product_ops = fields.Boolean(
        string='Create and Edit Products',
        help="Adds New Product and Edit Product buttons for the users allowed on their user form (and managers).")
    axs_aio_transfer = fields.Boolean(
        string='Internal Transfers',
        help="Adds an Internal Transfer button that moves the products of the cart between two locations.")
    axs_aio_transfer_src_id = fields.Many2one(
        'stock.location', string='Default Source', domain=[('usage', '=', 'internal')])
    axs_aio_transfer_dest_id = fields.Many2one(
        'stock.location', string='Default Destination', domain=[('usage', '=', 'internal')])
    # ------------------------------------------------------------------ permissions
    axs_aio_permissions = fields.Boolean(
        string='Cashier Permissions',
        help="Applies the restrictions set on each user or employee (Point of Sale tab): payments, discounts, "
             "prices, decreasing quantities and removing lines.")

    @api.constrains('axs_aio_multi_currency', 'axs_aio_currency_ids', 'axs_aio_customer_payments',
                    'axs_aio_journal_ids', 'axs_aio_transfer', 'axs_aio_transfer_src_id', 'axs_aio_transfer_dest_id')
    def _check_axs_aio(self):
        for config in self:
            if config.axs_aio_multi_currency and not config.axs_aio_currency_ids:
                raise ValidationError(_("Choose at least one accepted currency."))
            if config.currency_id in config.axs_aio_currency_ids:
                raise ValidationError(_("The currency of the point of sale is accepted already; choose other "
                                        "currencies."))
            if config.axs_aio_customer_payments and not config.axs_aio_journal_ids:
                raise ValidationError(_("Choose at least one journal for customer payments."))
            if config.axs_aio_journal_ids.filtered(lambda j: j.company_id != config.company_id):
                raise ValidationError(_("Payment journals must belong to the company of the point of sale."))
            if (config.axs_aio_transfer_src_id and config.axs_aio_transfer_src_id == config.axs_aio_transfer_dest_id):
                raise ValidationError(_("The default source and destination must be different."))

    # ------------------------------------------------------------------ stock types
    axs_stock_type = fields.Selection(
        selection_add=[('incoming', 'Incoming'), ('outgoing', 'Outgoing')],
        ondelete={'incoming': 'set default', 'outgoing': 'set default'})

    @api.constrains('axs_stock_type', 'axs_stock_deny')
    def _check_axs_aio_stock(self):
        for config in self:
            if config.axs_stock_deny and config.axs_stock_type in ('incoming', 'outgoing'):
                raise ValidationError(_("Out-of-stock blocking needs a quantity on hand, available or forecasted, "
                                        "not incoming or outgoing quantities."))

    def axs_stock_levels(self, product_ids=None):
        self.ensure_one()
        if self.axs_stock_type not in ('incoming', 'outgoing'):
            return super().axs_stock_levels(product_ids)
        # same as POS Suite Pro, with the incoming or outgoing quantity
        check_read(self)
        location = self._axs_stock_location()
        if not self.axs_stock or not location:
            return {'products': {}, 'templates': {}}
        from .compat import storable_domain
        domain = [('available_in_pos', '=', True)] + storable_domain(self.env)
        if product_ids:
            domain.append(('id', 'in', list(product_ids)))
        field = 'incoming_qty' if self.axs_stock_type == 'incoming' else 'outgoing_qty'
        levels = {'products': {}, 'templates': {}}
        products = self.env['product.product'].with_context(location=location.id).search(domain)
        for product in products:
            qty = product[field]
            levels['products'][product.id] = qty
            tmpl = product.product_tmpl_id.id
            levels['templates'][tmpl] = levels['templates'].get(tmpl, 0.0) + qty
        return levels

    # ------------------------------------------------------------------ data for the point of sale
    def _axs_aio_rates(self):
        """Value of one unit of each accepted currency in the currency of the point of sale."""
        self.ensure_one()
        today = fields.Date.context_today(self)
        rates = []
        for currency in self.axs_aio_currency_ids:
            rate = self.env['res.currency']._get_conversion_rate(currency, self.currency_id, self.company_id, today)
            rates.append({'id': currency.id, 'name': currency.name, 'symbol': currency.symbol,
                          'position': currency.position, 'decimals': currency.decimal_places, 'rate': rate})
        return rates

    def _axs_aio_user_permissions(self, record):
        return {name[len('axs_aio_deny_'):]: bool(record[name]) for name in PERMISSIONS}

    def axs_aio_data(self):
        """Everything the point of sale needs from POS All-in-One Pro, in one call."""
        self.ensure_one()
        check_read(self)
        user = self.env.user
        data = {
            'currencies': self._axs_aio_rates() if self.axs_aio_multi_currency else [],
            'ref_methods': self.axs_aio_ref_method_ids.ids if self.axs_aio_payment_ref else [],
            'journals': [{'id': j.id, 'name': j.name} for j in self.axs_aio_journal_ids]
            if self.axs_aio_customer_payments else [],
            'can_edit_products': bool(self.axs_aio_product_ops and (
                user.axs_aio_product_ops or user.has_group('point_of_sale.group_pos_manager'))),
            'locations': [],
            'categories': [],
            'users': {},
            'employees': {},
        }
        if self.axs_aio_transfer:
            locations = self.env['stock.location'].search(
                [('usage', '=', 'internal'), ('company_id', 'in', [False, self.company_id.id])], order='complete_name')
            data['locations'] = [{'id': l.id, 'name': l.complete_name} for l in locations]
            data['transfer_src'] = (self.axs_aio_transfer_src_id or self._axs_aio_pos_location()).id or False
            data['transfer_dest'] = self.axs_aio_transfer_dest_id.id or False
        if data['can_edit_products']:
            data['categories'] = [{'id': c.id, 'name': c.display_name}
                                  for c in self.env['pos.category'].search([], order='sequence, id')]
        if self.axs_aio_permissions:
            users = self.env['res.users'].search([('share', '=', False)])
            data['users'] = {u.id: self._axs_aio_user_permissions(u) for u in users
                             if any(u[name] for name in PERMISSIONS)}
            if 'hr.employee' in self.env:
                employees = self.env['hr.employee'].sudo().search([('company_id', 'in', [False, self.company_id.id])])
                for employee in employees:
                    source = employee.user_id or employee
                    perms = self._axs_aio_user_permissions(source)
                    if any(perms.values()):
                        data['employees'][employee.id] = perms
        return data

    def _axs_aio_pos_location(self):
        return self.picking_type_id.default_location_src_id

    # ------------------------------------------------------------------ payments of customers
    def _axs_aio_check_payments(self):
        if not self.axs_aio_customer_payments:
            raise UserError(_("Customer payments are not enabled on this point of sale."))

    def axs_aio_open_invoices(self, partner_id):
        """Open customer invoices of ``partner_id`` (and its company), oldest due first."""
        self.ensure_one()
        check_read(self)
        self._axs_aio_check_payments()
        partner = self.env['res.partner'].browse(partner_id).exists()
        if not partner:
            return []
        invoices = self.env['account.move'].sudo().search([
            ('move_type', '=', 'out_invoice'), ('state', '=', 'posted'),
            ('payment_state', 'in', ('not_paid', 'partial')),
            ('partner_id', 'child_of', partner.commercial_partner_id.id),
            ('company_id', '=', self.company_id.id),
        ], order='invoice_date_due, id', limit=50)
        today = fields.Date.context_today(self)
        return [{'id': inv.id, 'name': inv.name, 'date': fields.Date.to_string(inv.invoice_date),
                 'due': fields.Date.to_string(inv.invoice_date_due), 'overdue': bool(
                     inv.invoice_date_due and inv.invoice_date_due < today),
                 'total': inv.amount_total, 'residual': inv.amount_residual, 'currency': inv.currency_id.name}
                for inv in invoices]

    def axs_aio_register_payment(self, payload):
        """Record a payment of a customer, on account or for one of their invoices.

        :param dict payload: ``partner_id``, ``journal_id``, ``amount``, ``memo`` and optionally ``invoice_id``
        :returns: ``{id, name, amount, invoice}``
        """
        self.ensure_one()
        check_read(self)
        self._axs_aio_check_payments()
        partner = self.env['res.partner'].browse(payload.get('partner_id') or 0).exists()
        if not partner:
            raise UserError(_("Select the customer who pays."))
        journal = self.axs_aio_journal_ids.filtered(lambda j: j.id == payload.get('journal_id'))
        if not journal:
            raise UserError(_("This journal cannot be used for customer payments here."))
        try:
            amount = round(float(payload.get('amount') or 0), 6)
        except (TypeError, ValueError):
            amount = 0
        if amount <= 0:
            raise UserError(_("The amount must be above zero."))
        memo = (payload.get('memo') or '').strip()
        Payment = self.env['account.payment'].sudo().with_company(self.company_id)
        invoice = self.env['account.move']
        if payload.get('invoice_id'):
            invoice = self.env['account.move'].sudo().browse(payload['invoice_id']).exists()
            if (not invoice or invoice.move_type != 'out_invoice' or invoice.state != 'posted'
                    or invoice.commercial_partner_id != partner.commercial_partner_id
                    or invoice.company_id != self.company_id):
                raise UserError(_("This invoice cannot be paid here."))
            if invoice.payment_state not in ('not_paid', 'partial'):
                raise UserError(_("This invoice is already paid."))
            if amount > invoice.amount_residual + 0.000001:
                raise UserError(_("The amount is above the amount due on the invoice (%s).", invoice.amount_residual))
            register = self.env['account.payment.register'].sudo().with_company(self.company_id).with_context(
                active_model='account.move', active_ids=invoice.ids).create({
                    'amount': amount,
                    'journal_id': journal.id,
                    'payment_date': fields.Date.context_today(self),
                    'communication': memo or invoice.name,
                })
            result = register._create_payments()
            payment = result[:1]
        else:
            memo_field = 'memo' if 'memo' in Payment._fields else 'ref'
            payment = Payment.create({
                'payment_type': 'inbound',
                'partner_type': 'customer',
                'partner_id': partner.commercial_partner_id.id,
                'amount': amount,
                'journal_id': journal.id,
                'currency_id': (journal.currency_id or self.company_id.currency_id).id,
                memo_field: memo or _("Payment at %s", self.name),
            })
            payment.action_post()
        payment.write({'axs_aio_config_id': self.id})
        payment.message_post(body=_("Received at the point of sale %(pos)s by %(user)s.",
                                    pos=self.name, user=self.env.user.name))
        return {'id': payment.id, 'name': payment.name, 'amount': payment.amount,
                'invoice': invoice.name or False}

    # ------------------------------------------------------------------ products
    def _axs_aio_check_product_ops(self):
        user = self.env.user
        if not self.axs_aio_product_ops:
            raise UserError(_("Creating and editing products is not enabled on this point of sale."))
        if not (user.axs_aio_product_ops or user.has_group('point_of_sale.group_pos_manager')):
            raise AccessError(_("You are not allowed to create or edit products."))

    def axs_aio_save_product(self, values, product_id=False):
        """Create a product (or update ``product_id``) from the point of sale.

        :param dict values: ``name``, ``price``, ``barcode``, ``default_code`` and ``category_id`` (POS category)
        :returns: ``{id, template_id}``
        """
        self.ensure_one()
        check_read(self)
        self._axs_aio_check_product_ops()
        Product = self.env['product.product']
        name = (values.get('name') or '').strip()
        if not name:
            raise UserError(_("The product needs a name."))
        try:
            price = float(values.get('price') or 0)
        except (TypeError, ValueError):
            raise UserError(_("The price must be a number."))
        if price < 0:
            raise UserError(_("The price cannot be negative."))
        barcode = (values.get('barcode') or '').strip() or False
        product = Product.browse(product_id).exists() if product_id else Product
        if product_id and not product:
            raise UserError(_("This product no longer exists."))
        if barcode:
            other = Product.with_context(active_test=False).search([('barcode', '=', barcode),
                                                                     ('id', '!=', product.id or 0)], limit=1)
            if other:
                raise UserError(_("The barcode %(code)s is used by %(product)s.", code=barcode,
                                  product=other.display_name))
        vals = {
            'name': name,
            'list_price': price,
            'barcode': barcode,
            'default_code': (values.get('default_code') or '').strip() or False,
            'available_in_pos': True,
            'sale_ok': True,
        }
        category = self.env['pos.category'].browse(values.get('category_id') or 0).exists()
        if 'pos_categ_ids' in Product._fields:  # Odoo 17+
            if category:
                vals['pos_categ_ids'] = [(6, 0, category.ids)]
        elif category:
            vals['pos_categ_id'] = category.id
        Product = Product.sudo().with_company(self.company_id)
        if product:
            product = Product.browse(product.id)
            product.write(vals)
            product.message_post(body=_("Changed from the point of sale %(pos)s by %(user)s.",
                                        pos=self.name, user=self.env.user.name))
        else:
            if 'is_storable' in Product._fields:
                vals['type'] = 'consu'
            else:
                vals['detailed_type'] = 'consu' if 'detailed_type' in Product._fields else None
                vals = {k: v for k, v in vals.items() if v is not None}
            product = Product.create(vals)
            product.message_post(body=_("Created from the point of sale %(pos)s by %(user)s.",
                                        pos=self.name, user=self.env.user.name))
        return {'id': product.id, 'template_id': product.product_tmpl_id.id}

    # ------------------------------------------------------------------ internal transfers
    def axs_aio_create_transfer(self, payload):
        """Create an internal transfer with the products of the cart.

        :param dict payload: ``source_id``, ``dest_id``, ``state`` (draft, confirmed or done), ``note`` and
            ``lines`` (``[{product_id, qty}]``)
        :returns: ``{id, name, state}``
        """
        self.ensure_one()
        check_read(self)
        if not self.axs_aio_transfer:
            raise UserError(_("Internal transfers are not enabled on this point of sale."))
        Location = self.env['stock.location']
        source = Location.browse(payload.get('source_id') or 0).exists()
        dest = Location.browse(payload.get('dest_id') or 0).exists()
        for location in (source, dest):
            if not location or location.usage != 'internal' or location.company_id not in (
                    self.company_id, self.env['res.company']):
                raise UserError(_("Choose internal locations of %s.", self.company_id.name))
        if source == dest:
            raise UserError(_("The source and destination must be different."))
        lines = [line for line in payload.get('lines') or [] if line.get('qty', 0) > 0]
        if not lines:
            raise UserError(_("Add products with a positive quantity."))
        state = payload.get('state') or 'draft'
        if state not in ('draft', 'confirmed', 'done'):
            raise UserError(_("Unknown transfer state."))
        picking_type = self.picking_type_id.warehouse_id.int_type_id or self.env['stock.picking.type'].search(
            [('code', '=', 'internal'), ('company_id', '=', self.company_id.id)], limit=1)
        if not picking_type:
            raise UserError(_("No internal transfer type was found for %s.", self.company_id.name))
        products = self.env['product.product'].browse([line['product_id'] for line in lines]).exists()
        product_by_id = {p.id: p for p in products}
        Move = self.env['stock.move']
        uom_field = 'product_uom' if 'product_uom' in Move._fields else 'uom_id'  # Odoo 20: uom_id
        moves = []
        for line in lines:
            product = product_by_id.get(line['product_id'])
            if not product:
                continue
            vals = {
                'product_id': product.id,
                'product_uom_qty': line['qty'],
                uom_field: product.uom_id.id,
                'location_id': source.id,
                'location_dest_id': dest.id,
            }
            if 'name' in Move._fields and Move._fields['name'].store:  # removed in Odoo 19
                vals['name'] = product.display_name
            moves.append((0, 0, vals))
        picking = self.env['stock.picking'].sudo().with_company(self.company_id).create({
            'picking_type_id': picking_type.id,
            'location_id': source.id,
            'location_dest_id': dest.id,
            'origin': self.name,
            'note': (payload.get('note') or '').strip() or False,
            'axs_aio_config_id': self.id,
            'move_ids': moves,
        })
        if state in ('confirmed', 'done'):
            picking.action_confirm()
        if state == 'done':
            picking.action_assign()
            for move in picking.move_ids:
                if 'quantity_done' in move._fields:  # Odoo 16
                    move.quantity_done = move.product_uom_qty
                else:
                    move.quantity = move.product_uom_qty
                    move.picked = True
            result = picking.with_context(skip_backorder=True, skip_immediate=True, skip_sms=True,
                                          cancel_backorder=True).button_validate()
            if isinstance(result, dict) and picking.state != 'done':
                raise UserError(_("The transfer could not be validated: check the quantities in the back end."))
        picking.message_post(body=_("Created from the point of sale %(pos)s by %(user)s.",
                                    pos=self.name, user=self.env.user.name))
        return {'id': picking.id, 'name': picking.name, 'state': picking.state}
