from odoo import api, fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    # Odoo 19 stores this on the PAN entity, a model that does not exist in Odoo 18.
    l10n_in_tds_deduction = fields.Selection(
        selection=[
            ('normal', "Normal"),
            ('lower', "Lower"),
            ('higher', "Higher"),
            ('no', "No"),
        ],
        string="TDS Deduction",
        default='normal',
        help="Reported in the Remarks column of the TDS report (XLSX).",
    )

    @api.model
    def _commercial_fields(self):
        return super()._commercial_fields() + ['l10n_in_tds_deduction']
