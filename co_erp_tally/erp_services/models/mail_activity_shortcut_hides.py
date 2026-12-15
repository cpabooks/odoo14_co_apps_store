# -*- coding: utf-8 -*-
import logging

from odoo import models

_logger = logging.getLogger(__name__)

ACTIVITY_SHORTCUT_HIDE_VIEWS = (
    {
        "xml_name": "mail_activity_hide_create_shortcuts",
        "name": "mail.activity.form.hide.create.shortcuts",
        "parent": "co_erp_tally.mail_activity_create_shortcuts_form",
        "arch": """
            <xpath expr="//group[.//button[@name='action_activity_create_crm']]" position="attributes">
                <attribute name="invisible">1</attribute>
            </xpath>
        """,
    },
    {
        "xml_name": "mail_activity_hide_quick_schedule_group",
        "name": "mail.activity.form.hide.quick.schedule",
        "parent": "co_erp_tally.mail_activity_schedule_shortcuts_form",
        "arch": """
            <xpath expr="//group[.//button[@name='action_schedule_today']]" position="attributes">
                <attribute name="invisible">1</attribute>
            </xpath>
        """,
    },
    {
        "xml_name": "done_mail_activity_hide_quick_schedule_group",
        "name": "done.mail.activity.form.hide.quick.schedule",
        "parent": "co_erp_tally.done_mail_activity_schedule_shortcuts_form",
        "arch": """
            <xpath expr="//group[.//button[@name='action_schedule_today']]" position="attributes">
                <attribute name="invisible">1</attribute>
            </xpath>
        """,
    },
)


def ensure_activity_shortcut_hide_views(env):
    """Hide activity Create/Quick Schedule groups only when the parent views exist.

    Hard XML inherit_id on those xmlids broke Tally/ERP Services upgrades when
    co_erp_tally was an older version without them.
    """
    View = env["ir.ui.view"].sudo()
    Data = env["ir.model.data"].sudo()
    for spec in ACTIVITY_SHORTCUT_HIDE_VIEWS:
        parent = env.ref(spec["parent"], raise_if_not_found=False)
        if not parent:
            continue
        xmlid = "co_erp_tally.%s" % spec["xml_name"]
        existing = env.ref(xmlid, raise_if_not_found=False)
        vals = {
            "name": spec["name"],
            "model": "mail.activity",
            "inherit_id": parent.id,
            "priority": 55,
            "arch": spec["arch"],
        }
        try:
            if existing:
                if existing.inherit_id.id == parent.id:
                    continue
                existing.write(vals)
                continue
            view = View.create(vals)
            if not Data.search([("module", "=", "co_erp_tally"), ("name", "=", spec["xml_name"])], limit=1):
                Data.create({
                    "module": "co_erp_tally",
                    "name": spec["xml_name"],
                    "model": "ir.ui.view",
                    "res_id": view.id,
                    "noupdate": True,
                })
        except Exception:
            _logger.warning(
                "CPABooks ERP Services: skipped activity shortcut hide view %s",
                spec["xml_name"],
                exc_info=True,
            )


class MailActivityShortcutHides(models.Model):
    _inherit = "mail.activity"

    def _register_hook(self):
        super()._register_hook()
        ensure_activity_shortcut_hide_views(self.env)
