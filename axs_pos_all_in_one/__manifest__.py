{
    'name': 'POS All-in-One Pro | Multi-Currency, Invoice Payments, Transfers, Product Edit, Permissions, Reports',
    'version': '20.0.1.0.0',
    'category': 'Sales/Point of Sale',
    'summary': 'Point of sale payments in other currencies, payment references, customer and invoice payments, '
               'internal transfers, product creation and editing, cashier permissions, incoming and outgoing '
               'stock, and eleven point of sale reports in PDF and Excel.',
    'description': """
POS All-in-One Pro by AXSync
============================
Builds on POS Suite Pro (reorder, returns, coupons, discounts, bags, stock, quotations, receipts) and adds
payments in other currencies, payment references, customer and invoice payments, internal transfers,
product creation and editing from the till, cashier permissions per user or employee, incoming and outgoing
stock on product cards, and eleven reports in PDF and Excel.
""",
    'author': 'AXSync',
    'website': 'https://axsync.com',
    'support': 'hunain@axsync.com',
    'license': 'OPL-1',
    'price': 35.0,
    'currency': 'USD',
    'depends': ['axs_pos_suite', 'hr', 'account'],
    'data': [
        'security/ir.access.csv',
        'views/pos_config_views.xml',
        'views/wizard_views.xml',
        'report/aio_reports.xml',
        'receipt/pos_order_receipt.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'axs_pos_all_in_one/static/src/**/*',
        ],
    },
    'images': ['static/description/banner.png'],
    'installable': True,
    'application': False,
}
