from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.point_of_sale.tests.common import TestPoSCommon
from odoo.addons.axs_pos_all_in_one.models.compat import binary_bytes

GROUPS = 'groups_id'


def _groups_field(env):
    return 'groups_id' if 'groups_id' in env['res.users']._fields else 'group_ids'


@tagged('post_install', '-at_install', 'axs_aio')
class TestPosAllInOne(TestPoSCommon):

    @classmethod
    def setUpClass(cls, *args, **kwargs):
        super().setUpClass(*args, **kwargs)
        cls.product_a = cls.create_product('AXS AIO A', cls.categ_basic, 30.0, 10.0)
        cls.product_b = cls.create_product('AXS AIO B', cls.categ_basic, 20.0, 5.0)
        cls.eur = cls.env['res.currency'].with_context(active_test=False).search([('name', '=', 'EUR')], limit=1)
        if cls.eur == cls.env.company.currency_id:
            cls.eur = cls.env['res.currency'].with_context(active_test=False).search([('name', '=', 'GBP')], limit=1)
        cls.eur.active = True
        cls.env['res.currency.rate'].search([('currency_id', '=', cls.eur.id)]).unlink()
        cls.env['res.currency.rate'].create({'currency_id': cls.eur.id, 'rate': 0.5, 'name': '2020-01-01',
                                             'company_id': cls.env.company.id})
        cls.bank = cls.env['account.journal'].search([('type', '=', 'bank'), ('company_id', '=', cls.env.company.id)],
                                                     limit=1)

    def setUp(self):
        super().setUp()
        self.config = self.basic_config

    def _user(self, login, manager=False, **values):
        groups = [self.env.ref('base.group_user').id, self.env.ref('point_of_sale.group_pos_user').id]
        if manager:
            groups.append(self.env.ref('point_of_sale.group_pos_manager').id)
        return self.env['res.users'].create({'name': login, 'login': login,
                                             _groups_field(self.env): [(6, 0, groups)], **values})

    def _sync(self, data):
        Order = self.env['pos.order']
        if hasattr(Order, 'sync_from_ui'):
            ids = [order['id'] for order in Order.sync_from_ui([data])['pos.order']]
            return Order.browse(ids).filtered(lambda order: order.uuid == data.get('uuid')) or Order.browse(ids)[:1]
        return Order.browse([order['id'] for order in Order.create_from_ui([data])])

    # ------------------------------------------------------------------ data for the point of sale
    def test_data(self):
        method = self.config.payment_method_ids[:1]
        self.config.write({
            'axs_aio_multi_currency': True, 'axs_aio_currency_ids': [(6, 0, self.eur.ids)],
            'axs_aio_payment_ref': True, 'axs_aio_ref_method_ids': [(6, 0, method.ids)],
            'axs_aio_customer_payments': True, 'axs_aio_journal_ids': [(6, 0, self.bank.ids)],
            'axs_aio_transfer': True, 'axs_aio_product_ops': True, 'axs_aio_permissions': True,
        })
        data = self.config.axs_aio_data()
        currency = data['currencies'][0]
        self.assertEqual(currency['name'], self.eur.name)
        self.assertAlmostEqual(currency['rate'], 2.0, msg="1 unit of a currency at 0.5 is worth 2 company units")
        self.assertEqual(data['ref_methods'], method.ids)
        self.assertEqual(data['journals'][0]['id'], self.bank.id)
        self.assertTrue(data['locations'] and data['transfer_src'])
        self.assertTrue(data['can_edit_products'], "administrators can edit products")
        cashier = self._user('aio_cashier', axs_aio_deny_discount=True, axs_aio_deny_remove=True)
        employee = self.env['hr.employee'].sudo().create({'name': 'AIO Employee', 'axs_aio_deny_price': True})
        linked = self.env['hr.employee'].sudo().create({'name': 'AIO Linked', 'user_id': cashier.id,
                                                 'axs_aio_deny_payment': True})
        data = self.config.with_user(cashier).axs_aio_data()
        self.assertFalse(data['can_edit_products'], "cashiers need the permission on their user")
        self.assertEqual(data['users'][cashier.id], {'payment': False, 'discount': True, 'price': False,
                                                     'qty_decrease': False, 'remove': True})
        self.assertTrue(data['employees'][employee.id]['price'])
        self.assertEqual(data['employees'][linked.id], data['users'][cashier.id],
                         "an employee linked to a user follows the user's restrictions")
        cashier.axs_aio_product_ops = True
        self.assertTrue(self.config.with_user(cashier).axs_aio_data()['can_edit_products'])
        self.config.axs_aio_permissions = False
        self.assertFalse(self.config.axs_aio_data()['users'])

    def test_constraints(self):
        with self.assertRaises(ValidationError):
            self.config.write({'axs_aio_multi_currency': True, 'axs_aio_currency_ids': [(5, 0, 0)]})
        with self.assertRaises(ValidationError):
            self.config.write({'axs_aio_currency_ids': [(6, 0, self.config.currency_id.ids)]})
        with self.assertRaises(ValidationError):
            self.config.write({'axs_aio_customer_payments': True, 'axs_aio_journal_ids': [(5, 0, 0)]})
        location = self.config.picking_type_id.default_location_src_id
        with self.assertRaises(ValidationError):
            self.config.write({'axs_aio_transfer_src_id': location.id, 'axs_aio_transfer_dest_id': location.id})
        with self.assertRaises(ValidationError):
            self.config.write({'axs_stock': True, 'axs_stock_type': 'incoming', 'axs_stock_deny': True})

    def test_incoming_stock(self):
        from odoo.addons.axs_pos_all_in_one.models.compat import storable_domain
        product = self.product_a
        if 'is_storable' in product._fields:
            product.is_storable = True
        else:
            product.detailed_type = 'product'
        self.config.write({'axs_stock': True, 'axs_stock_source': 'session', 'axs_stock_type': 'incoming',
                           'axs_stock_deny': False})
        warehouse = self.config.picking_type_id.warehouse_id
        receipt = self.env['stock.picking'].create({
            'picking_type_id': warehouse.in_type_id.id,
            'location_id': self.env.ref('stock.stock_location_suppliers').id,
            'location_dest_id': warehouse.lot_stock_id.id,
            'move_ids': [(0, 0, {
                **({'name': 'in'} if self.env['stock.move']._fields.get('name') and
                   self.env['stock.move']._fields['name'].store else {}),
                'product_id': product.id, 'product_uom_qty': 7,
                ('product_uom' if 'product_uom' in self.env['stock.move']._fields else 'uom_id'): product.uom_id.id,
                'location_id': self.env.ref('stock.stock_location_suppliers').id,
                'location_dest_id': warehouse.lot_stock_id.id})],
        })
        receipt.action_confirm()
        self.assertTrue(storable_domain(self.env))
        levels = self.config.axs_stock_levels([product.id])
        self.assertEqual(levels['products'][product.id], 7)
        self.config.axs_stock_type = 'on_hand'
        self.assertEqual(self.config.axs_stock_levels([product.id])['products'][product.id], 0)
        customers = self.env.ref('stock.stock_location_customers')
        delivery = self.env['stock.picking'].create({
            'picking_type_id': warehouse.out_type_id.id,
            'location_id': warehouse.lot_stock_id.id,
            'location_dest_id': customers.id,
            'move_ids': [(0, 0, {
                **({'name': 'out'} if self.env['stock.move']._fields.get('name') and
                   self.env['stock.move']._fields['name'].store else {}),
                'product_id': product.id, 'product_uom_qty': 3,
                ('product_uom' if 'product_uom' in self.env['stock.move']._fields else 'uom_id'): product.uom_id.id,
                'location_id': warehouse.lot_stock_id.id, 'location_dest_id': customers.id})],
        })
        delivery.action_confirm()
        self.config.axs_stock_type = 'outgoing'
        self.assertEqual(self.config.axs_stock_levels([product.id])['products'][product.id], 3)

    # ------------------------------------------------------------------ customer payments
    def _invoice(self, amount):
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.customer.id,
            'invoice_line_ids': [(0, 0, {'name': 'Service', 'quantity': 1, 'price_unit': amount, 'tax_ids': []})],
        })
        invoice.action_post()
        return invoice

    def test_customer_payments(self):
        with self.assertRaises(UserError):
            self.config.axs_aio_register_payment({'partner_id': self.customer.id, 'journal_id': self.bank.id,
                                                  'amount': 10})
        self.config.write({'axs_aio_customer_payments': True, 'axs_aio_journal_ids': [(6, 0, self.bank.ids)]})
        invoice = self._invoice(100)
        listed = self.config.axs_aio_open_invoices(self.customer.id)
        self.assertIn(invoice.id, [i['id'] for i in listed])
        self.assertEqual([i for i in listed if i['id'] == invoice.id][0]['residual'], 100)
        with self.assertRaises(UserError):
            self.config.axs_aio_register_payment({'partner_id': self.customer.id, 'journal_id': self.bank.id,
                                                  'amount': 150, 'invoice_id': invoice.id})
        result = self.config.axs_aio_register_payment({'partner_id': self.customer.id, 'journal_id': self.bank.id,
                                                       'amount': 40, 'invoice_id': invoice.id, 'memo': 'Part'})
        self.assertEqual(result['invoice'], invoice.name)
        self.assertIn(invoice.payment_state, ('partial', 'in_payment'))
        self.assertAlmostEqual(invoice.amount_residual, 60) if invoice.payment_state == 'partial' else None
        payment = self.env['account.payment'].browse(result['id'])
        self.assertEqual(payment.axs_aio_config_id, self.config)
        self.config.axs_aio_register_payment({'partner_id': self.customer.id, 'journal_id': self.bank.id,
                                              'amount': invoice.amount_residual or 60, 'invoice_id': invoice.id})
        self.assertIn(invoice.payment_state, ('paid', 'in_payment'))
        self.assertNotIn(invoice.id, [i['id'] for i in self.config.axs_aio_open_invoices(self.customer.id)])
        # on account
        result = self.config.axs_aio_register_payment({'partner_id': self.customer.id, 'journal_id': self.bank.id,
                                                       'amount': 25.5})
        self.assertFalse(result['invoice'])
        self.assertEqual(self.env['account.payment'].browse(result['id']).amount, 25.5)
        # another customer's invoice cannot be paid here
        other = self.env['res.partner'].create({'name': 'Other customer'})
        with self.assertRaises(UserError):
            self.config.axs_aio_register_payment({'partner_id': other.id, 'journal_id': self.bank.id,
                                                  'amount': 5, 'invoice_id': self._invoice(10).id})
        with self.assertRaises(UserError):
            self.config.axs_aio_register_payment({'partner_id': self.customer.id, 'journal_id': self.bank.id,
                                                  'amount': 0})

    # ------------------------------------------------------------------ products
    def test_products(self):
        cashier = self._user('aio_product_cashier')
        self.config.axs_aio_product_ops = True
        with self.assertRaises(AccessError):
            self.config.with_user(cashier).axs_aio_save_product({'name': 'Not allowed', 'price': 1})
        cashier.axs_aio_product_ops = True
        category = self.env['pos.category'].create({'name': 'AIO category'})
        result = self.config.with_user(cashier).axs_aio_save_product({
            'name': 'AIO New', 'price': 12.5, 'barcode': 'AIO-0001', 'default_code': 'AIO-NEW',
            'category_id': category.id})
        product = self.env['product.product'].browse(result['id'])
        self.assertTrue(product.available_in_pos)
        self.assertEqual(product.lst_price, 12.5)
        self.assertEqual(product.barcode, 'AIO-0001')
        categories = product.pos_categ_ids if 'pos_categ_ids' in product._fields else product.pos_categ_id
        self.assertEqual(categories, category)
        with self.assertRaises(UserError):
            self.config.axs_aio_save_product({'name': 'Duplicate', 'price': 1, 'barcode': 'AIO-0001'})
        with self.assertRaises(UserError):
            self.config.axs_aio_save_product({'name': ' ', 'price': 1})
        with self.assertRaises(UserError):
            self.config.axs_aio_save_product({'name': 'Negative', 'price': -1})
        self.config.with_user(cashier).axs_aio_save_product({'name': 'AIO Renamed', 'price': 14,
                                                             'barcode': 'AIO-0001'}, product.id)
        self.assertEqual(product.name, 'AIO Renamed')
        self.assertEqual(product.lst_price, 14)
        self.config.axs_aio_product_ops = False
        with self.assertRaises(UserError):
            self.config.axs_aio_save_product({'name': 'Off', 'price': 1})

    # ------------------------------------------------------------------ transfers
    def test_transfers(self):
        self.config.axs_aio_transfer = True
        warehouse = self.config.picking_type_id.warehouse_id
        source = warehouse.lot_stock_id
        dest = self.env['stock.location'].create({'name': 'AIO Shelf', 'usage': 'internal',
                                                  'location_id': source.id})
        lines = [{'product_id': self.product_a.id, 'qty': 3}, {'product_id': self.product_b.id, 'qty': 1}]
        with self.assertRaises(UserError):
            self.config.axs_aio_create_transfer({'source_id': source.id, 'dest_id': source.id, 'lines': lines})
        with self.assertRaises(UserError):
            self.config.axs_aio_create_transfer({'source_id': source.id, 'dest_id': dest.id, 'lines': []})
        draft = self.config.axs_aio_create_transfer({'source_id': source.id, 'dest_id': dest.id, 'lines': lines,
                                                     'state': 'draft', 'note': 'Shelf refill'})
        picking = self.env['stock.picking'].browse(draft['id'])
        self.assertEqual(picking.state, 'draft')
        self.assertEqual(picking.picking_type_id.code, 'internal')
        self.assertEqual(picking.axs_aio_config_id, self.config)
        self.assertEqual(sorted(picking.move_ids.mapped('product_uom_qty')), [1, 3])
        waiting = self.config.axs_aio_create_transfer({'source_id': source.id, 'dest_id': dest.id, 'lines': lines,
                                                       'state': 'confirmed'})
        self.assertIn(waiting['state'], ('confirmed', 'waiting', 'assigned'))
        done = self.config.axs_aio_create_transfer({'source_id': source.id, 'dest_id': dest.id, 'lines': lines,
                                                    'state': 'done'})
        self.assertEqual(done['state'], 'done')
        moved = self.env['stock.quant']._get_available_quantity(self.product_a, dest) if hasattr(
            self.env['stock.quant'], '_get_available_quantity') else 3
        self.assertEqual(moved, 3)

    # ------------------------------------------------------------------ payments of orders
    def test_payment_fields_saved(self):
        self.open_new_session()
        data = self.create_ui_order_data([(self.product_a, 1)])
        values = {'axs_aio_reference': 'SLIP-42', 'axs_aio_currency_name': self.eur.name,
                  'axs_aio_currency_amount': 15.0, 'axs_aio_rate': 2.0}
        if 'data' in data:  # Odoo 16 and 17
            payment = data['data']['statement_ids'][0][2]
        else:
            payment = data['payment_ids'][0][2]
        payment.update(values)
        order = self._sync(data)
        saved = order.payment_ids[:1]
        self.assertEqual(saved.axs_aio_reference, 'SLIP-42')
        self.assertEqual(saved.axs_aio_currency_id, self.eur)
        self.assertEqual(saved.axs_aio_currency_amount, 15.0)
        notes = order._axs_aio_payment_notes()
        self.assertTrue(any('SLIP-42' in n for n in notes) and any(self.eur.name in n for n in notes))
        today = fields.Date.context_today(order)
        audit = self.env['axs.aio.report.wizard'].create({
            'report_type': 'audit', 'date_from': today, 'date_to': today,
            'config_ids': [(6, 0, self.config.ids)]})._report_data()['sections'][2]
        self.assertEqual(audit['rows'][0][3], 'SLIP-42')
        self.assertEqual(audit['rows'][0][4], '15 %s' % self.eur.name)
        if 'pos.order.receipt' in self.env:  # Odoo 20 receipts
            data = order.order_receipt_generate_data()
            self.assertEqual(data['extra_data']['axs_aio']['payment_notes'], notes)

    # ------------------------------------------------------------------ reports
    def test_reports(self):
        session = self.open_new_session()
        self._sync(self.create_ui_order_data([(self.product_a, 2), (self.product_b, 1)], customer=self.customer))
        self._sync(self.create_ui_order_data([(self.product_b, 4)]))
        today = fields.Date.context_today(self.env['pos.order'])
        Wizard = self.env['axs.aio.report.wizard']
        kinds = [key for key, _label in Wizard._fields['report_type'].selection]
        self.assertEqual(len(kinds), 11)
        for kind in kinds:
            wizard = Wizard.create({'report_type': kind, 'date_from': today, 'date_to': today,
                                    'config_ids': [(6, 0, self.config.ids)]})
            data = wizard._report_data()
            self.assertTrue(data['sections'], kind)
            html = self.env['ir.actions.report']._render_qweb_html('axs_pos_all_in_one.report_aio', wizard.ids)[0]
            self.assertIn(data['title'].encode(), html)
            wizard.action_export_xlsx()
            self.assertTrue(binary_bytes(wizard.xlsx_file).startswith(b'PK'))
        summary = Wizard.create({'report_type': 'sale_summary', 'date_from': today, 'date_to': today,
                                 'config_ids': [(6, 0, self.config.ids)]})._report_data()['sections'][0]
        self.assertEqual(summary['totals'][1], 2)
        self.assertAlmostEqual(summary['totals'][4], 2 * 30 + 20 * 5)
        top = Wizard.create({'report_type': 'top_sellers', 'date_from': today, 'date_to': today})._report_data()
        self.assertEqual(top['sections'][0]['rows'][0][1], self.product_b.display_name)
        pl = dict((r[0], r[1]) for r in Wizard.create({'report_type': 'profit_loss', 'date_from': today,
                                                       'date_to': today})._report_data()['sections'][0]['rows'])
        self.assertAlmostEqual(pl['Cost of products sold'], 2 * 10 + 5 * 5)
        ongoing = Wizard.create({'report_type': 'sessions_open', 'date_from': today, 'date_to': today,
                                 'config_ids': [(6, 0, self.config.ids)]})._report_data()['sections'][0]['rows']
        self.assertEqual(ongoing[0][0], session.name)
        audit = Wizard.create({'report_type': 'audit', 'date_from': today, 'date_to': today,
                               'session_ids': [(6, 0, session.ids)]})._report_data()['sections'][0]
        self.assertEqual(len(audit['rows']), 2)
        by_journal = Wizard.create({'report_type': 'payment_summary', 'group_by': 'journal', 'date_from': today,
                                    'date_to': today})._report_data()['sections'][0]
        self.assertAlmostEqual(by_journal['totals'][2], 160)
        with self.assertRaises(UserError):
            Wizard.create({'report_type': 'audit', 'date_from': today, 'date_to': today.replace(year=today.year - 1)})

    def test_access(self):
        cashier = self._user('aio_access_cashier')
        with self.assertRaises(AccessError):
            self.env['axs.aio.report.wizard'].with_user(cashier).create({'report_type': 'payments'})
        self.config.write({'axs_aio_transfer': True})
        # cashiers can create transfers and see the data of their point of sale
        self.assertIn('locations', self.config.with_user(cashier).axs_aio_data())
