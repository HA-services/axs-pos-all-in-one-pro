import base64
import io
from collections import defaultdict
from datetime import datetime, time, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.pos_payment import short_amount

REPORTS = [
    ('sale_summary', 'Sales Summary by Salesperson'),
    ('sessions_open', 'Ongoing Sessions'),
    ('sessions_closed', 'Posted Sessions'),
    ('top_sellers', 'Top Sellers (products, customers, categories)'),
    ('profit_loss', 'Profit and Loss'),
    ('payments', 'Payments by Method'),
    ('audit', 'Audit (orders and payments)'),
    ('category_summary', 'Category Summary'),
    ('product_summary', 'Product Summary'),
    ('order_summary', 'Order Summary by Status'),
    ('payment_summary', 'Payment Summary by Salesperson or Journal'),
]
SOLD_STATES = ('paid', 'done', 'invoiced')


def _order_states(self):
    return self.env['pos.order']._fields['state']._description_selection(self.env)


class AxsAioReportWizard(models.TransientModel):
    _name = 'axs.aio.report.wizard'
    _description = 'Point of Sale Reports (All-in-One)'

    report_type = fields.Selection(REPORTS, string='Report', required=True, default='sale_summary')
    date_from = fields.Date(string='From', required=True, default=fields.Date.context_today)
    date_to = fields.Date(string='To', required=True, default=fields.Date.context_today)
    config_ids = fields.Many2many('pos.config', string='Points of Sale', help="Leave empty for all.")
    session_ids = fields.Many2many(
        'pos.session', string='Sessions',
        help="Audit and payment reports: limit to these sessions instead of the period.")
    user_ids = fields.Many2many('res.users', string='Salespeople', help="Sales summary: leave empty for all.")
    order_state = fields.Selection(_order_states, string='Order Status', help="Order summary: leave empty for all.")
    group_by = fields.Selection([('user', 'Salesperson'), ('journal', 'Journal')], string='Group Payments By',
                                default='user', required=True)
    limit = fields.Integer(string='Rows in Top Sellers', default=10)
    xlsx_file = fields.Binary(readonly=True, attachment=False)
    xlsx_name = fields.Char(readonly=True)

    @api.constrains('date_from', 'date_to', 'limit')
    def _check_values(self):
        for wizard in self:
            if wizard.date_from > wizard.date_to:
                raise UserError(_("The start date must be before the end date."))
            if wizard.limit < 1:
                raise UserError(_("Show at least one row."))

    # ------------------------------------------------------------------ helpers
    def _period(self):
        import pytz
        try:
            tz = pytz.timezone(self.env.context.get('tz') or self.env.user.tz or 'UTC')
        except pytz.UnknownTimeZoneError:
            tz = pytz.utc
        start = tz.localize(datetime.combine(self.date_from, time.min)).astimezone(pytz.utc).replace(tzinfo=None)
        end = tz.localize(datetime.combine(self.date_to + timedelta(days=1), time.min)).astimezone(pytz.utc).replace(
            tzinfo=None)
        return start, end

    def _stamp(self, value):
        return fields.Datetime.context_timestamp(self, value).strftime('%Y-%m-%d %H:%M') if value else ''

    def _order_domain(self, states=SOLD_STATES):
        if self.session_ids:
            domain = [('session_id', 'in', self.session_ids.ids)]
        else:
            start, end = self._period()
            domain = [('date_order', '>=', start), ('date_order', '<', end)]
        if states:
            domain.append(('state', 'in', list(states)))
        if self.config_ids:
            domain.append(('config_id', 'in', self.config_ids.ids))
        return domain

    def _orders(self, states=SOLD_STATES):
        return self.env['pos.order'].search(self._order_domain(states), order='date_order, id')

    def _technical_products(self):
        configs = self.env['pos.config'].search([])
        products = configs.mapped('axs_discount_product_id') | configs.mapped('axs_coupon_product_id')
        if 'tip_product_id' in configs._fields:
            products |= configs.mapped('tip_product_id')
        return products

    def _lines(self, orders):
        if not orders:
            return []
        return self.env['pos.order.line'].search_read(
            [('order_id', 'in', orders.ids), ('product_id', 'not in', self._technical_products().ids)],
            ['order_id', 'product_id', 'qty', 'price_unit', 'discount', 'price_subtotal', 'price_subtotal_incl',
             'total_cost'])

    def _product_totals(self, orders):
        totals = defaultdict(lambda: {'qty': 0.0, 'untaxed': 0.0, 'total': 0.0, 'cost': 0.0, 'discount': 0.0})
        names = {}
        for line in self._lines(orders):
            pid = line['product_id'][0]
            names[pid] = line['product_id'][1]
            item = totals[pid]
            item['qty'] += line['qty']
            item['untaxed'] += line['price_subtotal']
            item['total'] += line['price_subtotal_incl']
            item['cost'] += line['total_cost'] or 0.0
            item['discount'] += line['qty'] * line['price_unit'] * (line['discount'] or 0.0) / 100.0
        return totals, names

    def _category_totals(self, totals):
        products = self.env['product.product'].with_context(active_test=False).browse(list(totals))
        by_categ = defaultdict(lambda: {'qty': 0.0, 'untaxed': 0.0, 'total': 0.0, 'cost': 0.0})
        for product in products:
            key = product.categ_id.complete_name or _('No category')
            for k in ('qty', 'untaxed', 'total', 'cost'):
                by_categ[key][k] += totals[product.id][k]
        return by_categ

    @staticmethod
    def _col(label, kind='text'):
        return {'label': label, 'kind': kind}

    @staticmethod
    def _section(title, columns, rows, totals=None):
        return {'title': title, 'columns': columns, 'rows': rows, 'totals': totals}

    def _sum(self, rows, index):
        return sum(r[index] or 0 for r in rows)

    # ------------------------------------------------------------------ report data
    def _report_data(self):
        self.ensure_one()
        title = dict(self._fields['report_type']._description_selection(self.env))[self.report_type]
        scope = ', '.join(self.session_ids.mapped('name')) if self.session_ids else _(
            '%(start)s to %(end)s', start=fields.Date.to_string(self.date_from), end=fields.Date.to_string(self.date_to))
        return {
            'title': title,
            'subtitle': '%s, %s' % (scope, ', '.join(self.config_ids.mapped('name')) or _('all points of sale')),
            'currency': self.env.company.currency_id.symbol,
            'sections': getattr(self, '_data_%s' % self.report_type)(),
        }

    def _data_sale_summary(self):
        orders = self._orders()
        if self.user_ids:
            orders = orders.filtered(lambda o: o.user_id in self.user_ids)
        by_user = defaultdict(lambda: [0, 0.0, 0.0, 0.0])
        for order in orders:
            item = by_user[order.user_id.name or _('Unknown')]
            item[0] += 1
            item[1] += order.amount_total - order.amount_tax
            item[2] += order.amount_tax
            item[3] += order.amount_total
        rows = [[name, *values] for name, values in sorted(by_user.items(), key=lambda i: -i[1][3])]
        payments = defaultdict(float)
        for payment in orders.payment_ids:
            payments[payment.payment_method_id.name] += payment.amount
        return [
            self._section(_('Sales per salesperson'),
                          [self._col(_('Salesperson')), self._col(_('Orders'), 'int'), self._col(_('Untaxed'), 'money'),
                           self._col(_('Taxes'), 'money'), self._col(_('Total'), 'money')],
                          rows, [_('Total'), self._sum(rows, 1), self._sum(rows, 2), self._sum(rows, 3),
                                 self._sum(rows, 4)]),
            self._section(_('Payments of these orders'),
                          [self._col(_('Payment Method')), self._col(_('Amount'), 'money')],
                          [[k, v] for k, v in sorted(payments.items())], [_('Total'), sum(payments.values())]),
        ]

    def _session_rows(self, states):
        domain = [('state', 'in', states)]
        if self.config_ids:
            domain.append(('config_id', 'in', self.config_ids.ids))
        if states == ['closed']:
            start, end = self._period()
            domain += [('stop_at', '>=', start), ('stop_at', '<', end)]
        sessions = self.env['pos.session'].search(domain, order='start_at desc')
        rows = []
        for session in sessions:
            orders = session.order_ids.filtered(lambda o: o.state in SOLD_STATES)
            rows.append([session.name, session.config_id.name, session.user_id.name, self._stamp(session.start_at),
                         self._stamp(session.stop_at), len(orders), sum(orders.mapped('amount_total')),
                         session.cash_register_difference if 'cash_register_difference' in session._fields else 0.0])
        return rows

    def _session_columns(self):
        return [self._col(_('Session')), self._col(_('Point of Sale')), self._col(_('Opened By')),
                self._col(_('Opened')), self._col(_('Closed')), self._col(_('Orders'), 'int'),
                self._col(_('Sales'), 'money'), self._col(_('Cash Difference'), 'money')]

    def _data_sessions_open(self):
        rows = self._session_rows(['opening_control', 'opened', 'closing_control'])
        return [self._section(_('Sessions not closed yet'), self._session_columns(), rows,
                              ['', '', '', '', _('Total'), self._sum(rows, 5), self._sum(rows, 6), ''])]

    def _data_sessions_closed(self):
        rows = self._session_rows(['closed'])
        return [self._section(_('Sessions closed in the period'), self._session_columns(), rows,
                              ['', '', '', '', _('Total'), self._sum(rows, 5), self._sum(rows, 6),
                               self._sum(rows, 7)])]

    def _data_top_sellers(self):
        orders = self._orders()
        totals, names = self._product_totals(orders)
        products = sorted(totals.items(), key=lambda i: -i[1]['total'])[:self.limit]
        customers = defaultdict(lambda: [0, 0.0])
        cnames = {}
        for order in orders.filtered('partner_id'):
            partner = order.partner_id.commercial_partner_id
            cnames[partner.id] = partner.display_name
            customers[partner.id][0] += 1
            customers[partner.id][1] += order.amount_total
        top_customers = sorted(customers.items(), key=lambda i: -i[1][1])[:self.limit]
        categories = sorted(self._category_totals(totals).items(), key=lambda i: -i[1]['total'])[:self.limit]
        return [
            self._section(_('Top products'), [self._col('#', 'int'), self._col(_('Product')),
                                              self._col(_('Quantity'), 'qty'), self._col(_('Sales'), 'money')],
                          [[i, names[pid], v['qty'], v['total']] for i, (pid, v) in enumerate(products, 1)]),
            self._section(_('Top customers'), [self._col('#', 'int'), self._col(_('Customer')),
                                               self._col(_('Orders'), 'int'), self._col(_('Sales'), 'money')],
                          [[i, cnames[pid], c, a] for i, (pid, (c, a)) in enumerate(top_customers, 1)]),
            self._section(_('Top categories'), [self._col('#', 'int'), self._col(_('Category')),
                                                self._col(_('Quantity'), 'qty'), self._col(_('Sales'), 'money')],
                          [[i, name, v['qty'], v['total']] for i, (name, v) in enumerate(categories, 1)]),
        ]

    def _data_profit_loss(self):
        orders = self._orders()
        totals, _names = self._product_totals(orders)
        revenue = sum(v['untaxed'] for v in totals.values())
        cost = sum(v['cost'] for v in totals.values())
        discounts = sum(v['discount'] for v in totals.values())
        technical = self._technical_products()
        order_reductions = -sum(orders.lines.filtered(lambda l: l.product_id in technical).mapped('price_subtotal'))
        net = revenue - order_reductions
        profit = net - cost
        summary = [
            [_('Sales (untaxed, before order discounts)'), revenue, 'money'],
            [_('Line discounts given (included above)'), discounts, 'money'],
            [_('Order discounts, coupons and tips'), order_reductions, 'money'],
            [_('Net sales'), net, 'money'],
            [_('Cost of products sold'), cost, 'money'],
            [_('Gross profit'), profit, 'money'],
            [_('Margin'), (profit / net * 100.0) if net else 0.0, 'percent'],
        ]
        rows = []
        for name, v in sorted(self._category_totals(totals).items(), key=lambda i: -(i[1]['untaxed'] - i[1]['cost'])):
            margin = v['untaxed'] - v['cost']
            rows.append([name, v['untaxed'], v['cost'], margin, (margin / v['untaxed'] * 100.0) if v['untaxed'] else 0.0])
        return [
            {'title': _('Summary'), 'kv': True, 'columns': [self._col(_('Item')), self._col(_('Value'))],
             'rows': summary, 'totals': None},
            self._section(_('By product category'),
                          [self._col(_('Category')), self._col(_('Sales (untaxed)'), 'money'),
                           self._col(_('Cost'), 'money'), self._col(_('Profit'), 'money'),
                           self._col(_('Margin %'), 'percent')], rows),
        ]

    def _payment_rows(self, orders):
        totals = defaultdict(lambda: [0, 0.0])
        for payment in orders.payment_ids:
            totals[payment.payment_method_id.name][0] += 1
            totals[payment.payment_method_id.name][1] += payment.amount
        return [[name, c, a] for name, (c, a) in sorted(totals.items())]

    def _data_payments(self):
        rows = self._payment_rows(self._orders())
        return [self._section(_('Payments by method'),
                              [self._col(_('Payment Method')), self._col(_('Payments'), 'int'),
                               self._col(_('Amount'), 'money')],
                              rows, [_('Total'), self._sum(rows, 1), self._sum(rows, 2)])]

    def _data_audit(self):
        orders = self._orders(states=None)
        states = dict(_order_states(self))
        rows = []
        for order in orders:
            methods = ', '.join(sorted(set(order.payment_ids.mapped('payment_method_id.name'))))
            rows.append([order.name, self._stamp(order.date_order), order.session_id.name, order.user_id.name or '',
                         order.partner_id.display_name or '', states.get(order.state, order.state), methods,
                         order.amount_total])
        return [
            self._section(_('Orders'), [self._col(_('Order')), self._col(_('Date')), self._col(_('Session')),
                                        self._col(_('Salesperson')), self._col(_('Customer')),
                                        self._col(_('Status')), self._col(_('Paid With')),
                                        self._col(_('Total'), 'money')],
                          rows, ['', '', '', '', '', '', _('Total'), self._sum(rows, 7)]),
            self._section(_('Payments'), [self._col(_('Payment Method')), self._col(_('Payments'), 'int'),
                                          self._col(_('Amount'), 'money')],
                          self._payment_rows(orders)),
            self._section(_('References and other currencies'),
                          [self._col(_('Order')), self._col(_('Payment Method')), self._col(_('Amount'), 'money'),
                           self._col(_('Reference')), self._col(_('Received')), self._col(_('Rate'), 'qty')],
                          self._detail_payment_rows(orders)),
        ]

    def _detail_payment_rows(self, orders):
        rows = []
        payments = orders.mapped('payment_ids').filtered(lambda p: p.axs_aio_reference or p.axs_aio_currency_id)
        for payment in payments.sorted(lambda p: (p.pos_order_id.date_order, p.id)):
            received = ''
            if payment.axs_aio_currency_id:
                received = '%s %s' % (short_amount(payment.axs_aio_currency_amount), payment.axs_aio_currency_id.name)
            rows.append([payment.pos_order_id.name, payment.payment_method_id.name, payment.amount,
                         payment.axs_aio_reference or '', received, payment.axs_aio_rate or ''])
        return rows

    def _data_category_summary(self):
        totals, _names = self._product_totals(self._orders())
        rows = [[name, v['qty'], v['untaxed'], v['total']]
                for name, v in sorted(self._category_totals(totals).items(), key=lambda i: -i[1]['total'])]
        return [self._section(_('Sales by product category'),
                              [self._col(_('Category')), self._col(_('Quantity'), 'qty'),
                               self._col(_('Untaxed'), 'money'), self._col(_('Total'), 'money')],
                              rows, [_('Total'), self._sum(rows, 1), self._sum(rows, 2), self._sum(rows, 3)])]

    def _data_product_summary(self):
        totals, names = self._product_totals(self._orders())
        rows = [[names[pid], v['qty'], v['discount'], v['untaxed'], v['total']]
                for pid, v in sorted(totals.items(), key=lambda i: names[i[0]])]
        return [self._section(_('Sales by product'),
                              [self._col(_('Product')), self._col(_('Quantity'), 'qty'),
                               self._col(_('Line Discounts'), 'money'), self._col(_('Untaxed'), 'money'),
                               self._col(_('Total'), 'money')],
                              rows, [_('Total'), self._sum(rows, 1), self._sum(rows, 2), self._sum(rows, 3),
                                     self._sum(rows, 4)])]

    def _data_order_summary(self):
        orders = self._orders(states=[self.order_state] if self.order_state else None)
        states = dict(_order_states(self))
        by_state = defaultdict(lambda: [0, 0.0])
        for order in orders:
            by_state[states.get(order.state, order.state)][0] += 1
            by_state[states.get(order.state, order.state)][1] += order.amount_total
        rows = [[name, c, a] for name, (c, a) in sorted(by_state.items())]
        detail = [[o.name, self._stamp(o.date_order), o.partner_id.display_name or '',
                   states.get(o.state, o.state), o.amount_total] for o in orders]
        return [
            self._section(_('Orders by status'), [self._col(_('Status')), self._col(_('Orders'), 'int'),
                                                  self._col(_('Total'), 'money')],
                          rows, [_('Total'), self._sum(rows, 1), self._sum(rows, 2)]),
            self._section(_('Orders'), [self._col(_('Order')), self._col(_('Date')), self._col(_('Customer')),
                                        self._col(_('Status')), self._col(_('Total'), 'money')], detail),
        ]

    def _data_payment_summary(self):
        orders = self._orders()
        totals = defaultdict(lambda: defaultdict(float))
        for payment in orders.payment_ids:
            if self.group_by == 'journal':
                key = payment.payment_method_id.journal_id.name or _('No journal (customer account)')
            else:
                key = payment.pos_order_id.user_id.name or _('Unknown')
            totals[key][payment.payment_method_id.name] += payment.amount
        rows = []
        for key in sorted(totals):
            for method, amount in sorted(totals[key].items()):
                rows.append([key, method, amount])
        label = _('Journal') if self.group_by == 'journal' else _('Salesperson')
        return [self._section(_('Payments by %s', label.lower()),
                              [self._col(label), self._col(_('Payment Method')), self._col(_('Amount'), 'money')],
                              rows, ['', _('Total'), self._sum(rows, 2)])]

    # ------------------------------------------------------------------ outputs
    def action_print_pdf(self):
        self.ensure_one()
        return self.env.ref('axs_pos_all_in_one.action_report_aio').report_action(self)

    def action_export_xlsx(self):
        self.ensure_one()
        import xlsxwriter
        data = self._report_data()
        buffer = io.BytesIO()
        book = xlsxwriter.Workbook(buffer, {'in_memory': True})
        sheet = book.add_worksheet(data['title'][:31])
        formats = {'money': book.add_format({'num_format': '#,##0.00'}),
                   'qty': book.add_format({'num_format': '#,##0.###'}),
                   'percent': book.add_format({'num_format': '0.00"%"'}),
                   'int': book.add_format({'num_format': '0'})}
        bold = book.add_format({'bold': True})
        head = book.add_format({'bold': True, 'bg_color': '#E8EAF2', 'border': 1})
        sheet.write(0, 0, data['title'], book.add_format({'bold': True, 'font_size': 14}))
        sheet.write(1, 0, data['subtitle'])
        row = 3
        for section in data['sections']:
            sheet.write(row, 0, section['title'], bold)
            row += 1
            kinds = [c['kind'] for c in section['columns']]
            if not section.get('kv'):
                for col, column in enumerate(section['columns']):
                    sheet.write(row, col, column['label'], head)
                row += 1
            for values in section['rows']:
                row_kinds = ['text', values[2]] if section.get('kv') else kinds
                for col, value in enumerate(values[:2] if section.get('kv') else values):
                    fmt = formats.get(row_kinds[col] if col < len(row_kinds) else 'text')
                    if fmt:
                        sheet.write(row, col, value, fmt)
                    else:
                        sheet.write(row, col, value)
                row += 1
            if section.get('totals'):
                for col, value in enumerate(section['totals']):
                    sheet.write(row, col, value, bold)
                row += 1
            row += 1
        sheet.set_column(0, 8, 20)
        book.close()
        self.write({'xlsx_file': base64.b64encode(buffer.getvalue()).decode(),
                    'xlsx_name': '%s.xlsx' % data['title'].replace('/', '-')})
        return {'type': 'ir.actions.act_url', 'target': 'self',
                'url': '/web/content/%s/%s/xlsx_file/%s?download=true' % (self._name, self.id, self.xlsx_name)}


class ReportAio(models.AbstractModel):
    _name = 'report.axs_pos_all_in_one.report_aio'
    _description = 'Point of Sale Report (All-in-One)'

    @api.model
    def _get_report_values(self, docids, data=None):
        wizards = self.env['axs.aio.report.wizard'].browse(docids)
        return {'doc_ids': docids, 'doc_model': 'axs.aio.report.wizard', 'docs': wizards,
                'reports': [wizard._report_data() for wizard in wizards], 'fmt': self._format}

    def _format(self, value, kind):
        if value is None or value is False or (isinstance(value, str) and value == ''):
            return ''
        if kind == 'money':
            return '{:,.2f}'.format(value)
        if kind == 'qty':
            return ('{:,.3f}'.format(value)).rstrip('0').rstrip('.')
        if kind == 'percent':
            return '{:.2f}%'.format(value)
        if kind == 'int':
            return '{:,}'.format(int(value)) if isinstance(value, (int, float)) else value
        return value
