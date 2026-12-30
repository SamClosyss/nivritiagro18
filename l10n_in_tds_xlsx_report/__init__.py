from . import models


def uninstall_hook(env):
    """ Detach the handler set by this module on the I.T. Act 2025 TDS report.

    Without this module, the standard handler does not support that report and raises when opening it.
    """
    report = env.ref('l10n_in_withholding.tds_report_it_act_25', raise_if_not_found=False)
    if report:
        report.custom_handler_model_id = False
