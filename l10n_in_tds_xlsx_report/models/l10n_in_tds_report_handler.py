import io
import re

from stdnum.in_ import pan

from odoo import _, models
from odoo.tools.misc import xlsxwriter


class IndianTDSTCSReportCustomHandler(models.AbstractModel):
    _inherit = 'l10n_in_withholding.tds.tcs.report.handler'

    # -------------------------------------------------------------------------
    # Report hooks
    # -------------------------------------------------------------------------

    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(report, options, previous_options)
        if report not in self._l10n_in_get_tds_reports():
            return
        for button in options['buttons']:
            if button.get('action_param') == 'export_to_xlsx':
                button['action_param'] = 'l10n_in_tds_export_to_xlsx'

    def _dynamic_lines_generator(self, report, options, all_column_groups_expression_totals, warnings=None):
        # The standard handler only knows the I.T. Act 1961 reports.
        if report != self.env.ref('l10n_in_withholding.tds_report_it_act_25'):
            return super()._dynamic_lines_generator(report, options, all_column_groups_expression_totals, warnings=warnings)

        if warnings is not None:
            lines_without_pan = self._l10n_in_get_tds_lines(
                report, options, [('move_id.commercial_partner_id.l10n_in_pan', '=', False)],
            )
            moves = self.env['account.move'].union(*(
                self._l10n_in_get_tds_source_move(move) or move for move in lines_without_pan.move_id
            ))
            if moves:
                warnings['l10n_in_reports_tds_tcs.missing_pan_tds_tcs_warning'] = {'ids': moves.ids, 'alert_type': 'warning'}
        return []

    # -------------------------------------------------------------------------
    # XLSX export
    # -------------------------------------------------------------------------

    def l10n_in_tds_export_to_xlsx(self, options):
        report = self.env['account.report'].browse(options['report_id'])
        period = options['date']['string']

        output = io.BytesIO()
        with xlsxwriter.Workbook(output, {'in_memory': True, 'strings_to_formulas': False}) as workbook:
            header_style = workbook.add_format({'bold': True, 'font_name': 'Arial'})
            line_style = workbook.add_format({'font_name': 'Arial', 'font_size': 11, 'align': 'left'})

            def add_sheet(name, titles, column_widths, rows):
                sheet = workbook.add_worksheet(name)
                for index, width in enumerate(column_widths):
                    sheet.set_column(index, index, width)
                for index, title in enumerate(titles):
                    sheet.write(index, 0, title, header_style)
                for row_index, row in enumerate(rows):
                    style = line_style if row_index else header_style
                    for column_index, value in enumerate(row):
                        sheet.write(row_index + 3, column_index, value, style)

            add_sheet(
                name='Summary',
                titles=[period, self.env.company.name],
                column_widths=[60, 15],
                rows=[(_("Section"), _("Balance")), *self._l10n_in_get_tds_summary_rows(report, options)],
            )
            columns, column_widths = zip(*self._l10n_in_get_tds_columns())
            for section in self._l10n_in_get_tds_sections(report, options):
                add_sheet(
                    name=section['code'],
                    titles=[period, section['name']],
                    column_widths=column_widths,
                    rows=[columns, *section['rows']],
                )

        file_period = re.sub(r'[^a-z0-9_]', '', period.lower().replace(' - ', '_').replace(' ', '_'))
        return {
            'file_name': f'{file_period}_tds_report.xlsx',
            'file_content': output.getvalue(),
            'file_type': 'xlsx',
        }

    def _l10n_in_get_tds_columns(self):
        """ Return the (header, width) of each column of the section sheets. """
        return [
            (_("Sr. No."), 6),
            (_("Journal Entry"), 16),
            (_("Bill"), 16),
            (_("Bill Ref. (Supplier Inv. No.)"), 22),
            (_("PAN"), 12),
            (_("Vendor"), 18),
            (_("Bill/Payment Date"), 14),
            (_("Bill/Payment Amount"), 18),
            (_("Credit Note/Refund/TDS Cr. Amount"), 16),
            (_("TDS Dr. Amount"), 14),
            (_("Deduction Date"), 14),
            (_("Remarks (Reason for non-deduction/lower deduction/higher deduction/threshold)"), 12),
            (_("Deductee Code (1. Company, 2. Other than Company)"), 12),
            (_("TDS Rate"), 10),
        ]

    def _l10n_in_get_tds_summary_rows(self, report, options):
        """ Return the (section, balance) of each line of the report, as displayed on screen.

        That balance is the net movement of the section: next to the deductions listed in the section sheets, it
        includes every other journal item having the tax grid of the section, like the deposit of the TDS.
        """
        def is_main_period_balance(column):
            forced_options = options['column_groups'][column['column_group_key']]['forced_options']
            date = forced_options.get('date', options['date'])
            return (
                column['expression_label'] == 'balance'
                and date['date_from'] == options['date']['date_from']
                and date['date_to'] == options['date']['date_to']
            )

        balance_index = next(index for index, column in enumerate(options['columns']) if is_main_period_balance(column))
        return [
            (line['name'], f"{float(line['columns'][balance_index]['no_format'] or 0.0):.2f}")
            for line in report._get_lines(options)
        ]

    def _l10n_in_get_tds_sections(self, report, options):
        """ Return the sections having at least one deduction in the period, in the order of the report. """
        sections = []
        section_by_tag = {}
        for expression in report.line_ids.expression_ids.filtered(lambda e: e.engine == 'tax_tags'):
            section = {'code': expression.formula, 'name': expression.report_line_id.name, 'rows': []}
            sections.append(section)
            # A section has two tags in Odoo 18: +section and -section.
            section_by_tag.update(dict.fromkeys(expression._get_matching_tags().ids, section))

        # The access rights are checked by the search. The related records are read as superuser because the
        # vendor or the tax can belong to another company.
        for line in self._l10n_in_get_tds_lines(report, options).sudo():
            for tag in line.tax_tag_ids:
                if section := section_by_tag.get(tag.id):
                    section['rows'].append([len(section['rows']) + 1, *self._l10n_in_get_tds_row(line)])

        return [section for section in sections if section['rows']]

    def _l10n_in_get_tds_row(self, line):
        """ Return the values of a TDS journal item, in the order of the columns (without the serial number). """
        def format_date(date):
            return date.strftime('%d/%m/%y') if date else ''

        partner = line.partner_id
        source_move = self._l10n_in_get_tds_source_move(line.move_id)
        return [
            line.move_id.name,
            source_move.name or '',
            source_move.ref or '',
            partner.l10n_in_pan or '',
            partner.name or '',
            format_date(source_move.invoice_date),
            f'{line.tax_base_amount:.2f}',
            f'{line.credit:.2f}',
            f'{line.debit:.2f}',
            format_date(line.date),
            (partner.l10n_in_pan and partner.l10n_in_tds_deduction) or '',
            self._l10n_in_get_deductee_code(partner.l10n_in_pan),
            f'{abs(line.tax_line_id.amount)}%',
        ]

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------

    def _l10n_in_get_tds_reports(self):
        return (
            self.env.ref('l10n_in_withholding.tds_report')
            + self.env.ref('l10n_in_withholding.tds_report_it_act_25')
        )

    def _l10n_in_get_tds_lines(self, report, options, extra_domain=()):
        """ Return the posted journal items of the period deducting TDS on a purchase, for the sections of the report. """
        tags = report.line_ids.expression_ids._get_matching_tags()
        return self.env['account.move.line'].with_context(active_test=False).search([
            ('company_id', 'in', report.get_report_company_ids(options)),
            ('date', '>=', options['date']['date_from']),
            ('date', '<=', options['date']['date_to']),
            ('parent_state', '=', 'posted'),
            ('tax_line_id', '!=', False),
            ('tax_tag_ids', 'in', tags.ids),
            ('move_id.line_ids.tax_ids.l10n_in_tds_tax_type', '=', 'purchase'),
            *extra_domain,
        ], order='date, move_name, id')

    def _l10n_in_get_tds_source_move(self, move):
        """ Return the document the TDS was deducted on.

        It is the document linked to the TDS entry, or the bill itself when the TDS tax is set on its lines.
        """
        return move.l10n_in_withholding_ref_move_id or move.filtered(lambda m: m.is_invoice(include_receipts=True))

    def _l10n_in_get_deductee_code(self, pan_number):
        """ The fourth character of a PAN is the type of its holder, where C is a company. """
        if not pan_number or not pan.is_valid(pan_number):
            return ''
        return 1 if pan.compact(pan_number)[3] == 'C' else 2
