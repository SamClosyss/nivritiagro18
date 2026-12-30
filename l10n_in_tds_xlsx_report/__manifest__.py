{
    'name': 'Indian - TDS Report XLSX (Section-wise)',
    'version': '18.0.1.0.0',
    'summary': 'Odoo 19 style TDS workbook: summary sheet plus one detail sheet per TDS section',
    'category': 'Accounting/Localizations/Reporting',
    'author': 'Closyss Technologies',
    'countries': ['in'],
    'depends': [
        'l10n_in_withholding',
        'l10n_in_reports_tds_tcs',
    ],
    'data': [
        'data/account_report_data.xml',
        'views/res_partner_views.xml',
    ],
    'uninstall_hook': 'uninstall_hook',
    'installable': True,
    'license': 'OEEL-1',
}
