import io
import json

import openpyxl

from odoo import Command
from odoo.addons.l10n_in_reports.tests.common import L10nInTestAccountReportsCommon
from odoo.tests import tagged


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestTdsXlsxReport(L10nInTestAccountReportsCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.default_company
        cls.report = cls.env.ref('l10n_in_withholding.tds_report_it_act_25')
        cls.tax_contract = cls._get_company_tax('tds_2_us_393_1_6_i_b')
        cls.tax_professional = cls._get_company_tax('tds_10_us_393_1_6_iii_b')
        cls.tax_1961 = cls._get_company_tax('tds_1_us_194c')
        cls.partner_a.write({'l10n_in_pan': 'AABCG3636Q'})
        cls.partner_b.write({'l10n_in_pan': 'AJZPB8862F', 'l10n_in_tds_deduction': 'lower'})
        cls.partner_no_pan = cls.env['res.partner'].create({'name': '=1+1', 'country_id': cls.country_in.id})

    @classmethod
    def _create_bill(cls, partner, amount, date='2026-06-10', taxes=None, move_type='in_invoice', ref='INV-1', company=None):
        bill = cls.init_invoice(move_type, partner=partner, invoice_date=date, amounts=[amount], company=company)
        bill.ref = ref
        bill.invoice_line_ids.tax_ids = taxes or cls.env['account.tax']
        bill.action_post()
        return bill

    @classmethod
    def _withhold(cls, record, tax, base, date='2026-06-15'):
        wizard = cls.env['l10n_in.withhold.wizard'].with_context(active_model=record._name, active_ids=record.ids).create({
            'date': date,
            'withhold_line_ids': [Command.create({'tax_id': tax.id, 'base': base})],
        })
        return wizard.action_create_and_post_withhold()

    def _get_options(self, report=None, date_from='2026-06-01', date_to='2026-06-30', **default_options):
        return self._generate_options(report or self.report, date_from, date_to, default_options=default_options)

    def _export(self, report=None, **options_kwargs):
        """ Export the report the way the XLSX button of the web client does, and return the cells of each sheet. """
        report = report or self.report
        options = self._get_options(report, **options_kwargs)
        button = next(button for button in options['buttons'] if button['name'] == 'XLSX')
        action = report.dispatch_report_action(options, button['action'], button['action_param'])
        result = report.dispatch_report_action(json.loads(action['data']['options']), action['data']['file_generator'])
        workbook = openpyxl.load_workbook(io.BytesIO(result['file_content']))
        return {sheet.title: [list(row) for row in sheet.iter_rows(values_only=True)] for sheet in workbook}

    def _get_balance(self, sheets, code):
        return next(row[1] for row in sheets['Summary'][4:] if row[0].startswith(f'Section {code}:'))

    def test_tds_entries(self):
        bill_company = self._create_bill(self.partner_a, 10000, ref='INV-A')
        entry_company = self._withhold(bill_company, self.tax_contract, 10000)
        bill_individual = self._create_bill(self.partner_b, 5000, ref='INV-B')
        entry_individual = self._withhold(bill_individual, self.tax_professional, 5000)
        # Not reported: draft, other period, section of the other act
        self._withhold(bill_company, self.tax_contract, 100).button_draft()
        self._withhold(bill_company, self.tax_contract, 100, date='2026-07-01')
        self._withhold(bill_company, self.tax_1961, 100)

        sheets = self._export()

        self.assertEqual(list(sheets), ['Summary', '393(1) SI.6(i) D(b)', '393(1) SI.6(iii) D(b)'])
        self.assertEqual(sheets['Summary'][:4], [['Jun 2026', None], [self.company.name, None], [None, None], ['Section', 'Balance']])
        self.assertEqual(len(sheets['Summary']) - 4, len(self.report.line_ids))
        self.assertEqual(self._get_balance(sheets, '393(1) SI.6(i) D(b)'), '200.00')
        self.assertEqual(self._get_balance(sheets, '393(1) SI.6(iii) D(b)'), '500.00')
        self.assertEqual(sheets['393(1) SI.6(i) D(b)'][3:], [
            [
                'Sr. No.', 'Journal Entry', 'Bill', 'Bill Ref. (Supplier Inv. No.)', 'PAN', 'Vendor', 'Bill/Payment Date',
                'Bill/Payment Amount', 'Credit Note/Refund/TDS Cr. Amount', 'TDS Dr. Amount', 'Deduction Date',
                'Remarks (Reason for non-deduction/lower deduction/higher deduction/threshold)',
                'Deductee Code (1. Company, 2. Other than Company)', 'TDS Rate',
            ],
            [
                1, entry_company.name, bill_company.name, 'INV-A', 'AABCG3636Q', self.partner_a.name, '10/06/26',
                '10000.00', '200.00', '0.00', '15/06/26', 'normal', 1, '2.0%',
            ],
        ])
        self.assertEqual(sheets['393(1) SI.6(iii) D(b)'][4:], [[
            1, entry_individual.name, bill_individual.name, 'INV-B', 'AJZPB8862F', self.partner_b.name, '10/06/26',
            '5000.00', '500.00', '0.00', '15/06/26', 'lower', 2, '10.0%',
        ]])

        sheets_1961 = self._export(self.env.ref('l10n_in_withholding.tds_report'))
        self.assertEqual(list(sheets_1961), ['Summary', '194C'])
        self.assertEqual(self._get_balance(sheets_1961, '194C'), '1.00')

    def test_tds_set_on_the_bill(self):
        """ TDS taxes can be set directly on the lines of a bill: that bill is then the reported document. """
        bill = self._create_bill(self.partner_a, 10000, taxes=self.tax_contract, ref='INV-A')
        refund = self._create_bill(self.partner_a, 3000, date='2026-06-20', taxes=self.tax_contract, move_type='in_refund', ref='CN-A')

        sheets = self._export()

        self.assertEqual(self._get_balance(sheets, '393(1) SI.6(i) D(b)'), '140.00')
        self.assertEqual([row[:4] + row[6:11] for row in sheets['393(1) SI.6(i) D(b)'][4:]], [
            [1, bill.name, bill.name, 'INV-A', '10/06/26', '10000.00', '200.00', '0.00', '10/06/26'],
            [2, refund.name, refund.name, 'CN-A', '20/06/26', '3000.00', '0.00', '60.00', '20/06/26'],
        ])

    def test_tds_deposit_only_in_summary(self):
        """ The deposit of the TDS lowers the balance of the section, but is not a deduction. """
        self._withhold(self._create_bill(self.partner_a, 10000), self.tax_contract, 10000)
        tags = self.report.line_ids.expression_ids.filtered(lambda e: e.formula == '393(1) SI.6(i) D(b)')._get_matching_tags()
        self.env['account.move'].create({
            'date': '2026-06-30',
            'line_ids': [
                Command.create({
                    'account_id': self.company_data['default_account_payable'].id,
                    'debit': 150,
                    'tax_tag_ids': [Command.set(tags.filtered('tax_negate').ids)],
                }),
                Command.create({'account_id': self.company_data['default_account_expense'].id, 'credit': 150}),
            ],
        }).action_post()

        sheets = self._export()

        self.assertEqual(self._get_balance(sheets, '393(1) SI.6(i) D(b)'), '50.00')
        self.assertEqual([row[8] for row in sheets['393(1) SI.6(i) D(b)'][4:]], ['200.00'])

    def test_summary_uses_main_period_with_comparison(self):
        bill = self._create_bill(self.partner_a, 10000, date='2026-05-10')
        self._withhold(bill, self.tax_contract, 1000, date='2026-05-15')
        self._withhold(bill, self.tax_contract, 2000)
        for period_order in ('descending', 'ascending'):
            with self.subTest(period_order=period_order):
                sheets = self._export(comparison={'filter': 'previous_period', 'number_period': 1, 'period_order': period_order})
                self.assertEqual(self._get_balance(sheets, '393(1) SI.6(i) D(b)'), '40.00')
                self.assertEqual([row[8] for row in sheets['393(1) SI.6(i) D(b)'][4:]], ['40.00'])

    def test_only_companies_of_the_report(self):
        other_company = self.setup_other_company(name="Other Indian Company")['company']
        other_company.state_id = self.state_in_mh
        self.env.user.company_ids |= other_company
        self._withhold(self._create_bill(self.partner_a, 10000), self.tax_contract, 10000)
        tax = self._get_company_tax('tds_2_us_393_1_6_i_b', other_company)
        self._create_bill(self.partner_a, 70000, taxes=tax, company=other_company)

        report = self.report.with_context(allowed_company_ids=[self.company.id, other_company.id])
        sheets = self._export(report)

        self.assertEqual(self._get_balance(sheets, '393(1) SI.6(i) D(b)'), '200.00')
        self.assertEqual([row[8] for row in sheets['393(1) SI.6(i) D(b)'][4:]], ['200.00'])

    def test_missing_pan_warning(self):
        bill = self._create_bill(self.partner_no_pan, 10000)
        self._withhold(bill, self.tax_contract, 10000)
        bill_with_tds = self._create_bill(self.partner_no_pan, 10000, taxes=self.tax_contract)
        self._withhold(self._create_bill(self.partner_a, 10000), self.tax_contract, 10000)

        warnings = self.report.get_report_information(self._get_options())['warnings']
        warning = warnings['l10n_in_reports_tds_tcs.missing_pan_tds_tcs_warning']
        self.assertCountEqual(warning['ids'], (bill + bill_with_tds).ids)

        rows = self._export()['393(1) SI.6(i) D(b)'][4:]
        self.assertEqual(
            [[row[4], row[5], row[11], row[12]] for row in rows if row[5] == '=1+1'],
            [[None, '=1+1', None, None]] * 2,
        )

    def test_other_reports_keep_the_standard_export(self):
        for xmlid in ('l10n_in_withholding.tcs_report', 'l10n_in_withholding.tcs_report_it_act_25', 'account.generic_tax_report'):
            with self.subTest(report=xmlid):
                buttons = self._get_options(self.env.ref(xmlid))['buttons']
                self.assertIn('export_to_xlsx', [button.get('action_param') for button in buttons])
