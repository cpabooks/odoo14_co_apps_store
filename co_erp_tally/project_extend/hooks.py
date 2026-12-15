# -*- coding: utf-8 -*-


def post_init_hook(cr, registry):
    from odoo import api, SUPERUSER_ID
    from odoo.tools.sql import column_exists, create_column

    for col, col_type in (
        ('plan_time', 'double precision'),
        ('name_tree', 'text'),
    ):
        if not column_exists(cr, 'account_analytic_line', col):
            create_column(cr, 'account_analytic_line', col, col_type)

    env = api.Environment(cr, SUPERUSER_ID, {})
    env["project.project"].cpabooks_normalize_task_stages_global()
    _register_task_tree_erp_column_hides(env)


def _register_task_tree_erp_column_hides(env):
    """Hide CPT amount columns under optional columns when ERP Services is installed."""
    installed = env["ir.module.module"].search([
        ("name", "=", "co_erp_tally"),
        ("state", "=", "installed"),
    ])
    if not installed:
        return
    parent = env.ref(
        "co_erp_tally.view_project_task_tree_inherit_erp_service",
        raise_if_not_found=False,
    )
    if not parent:
        return
    xmlid = "co_erp_tally.project_task_tree_hide_erp_amounts"
    existing = env.ref(xmlid, raise_if_not_found=False)
    arch = """
        <data>
            <xpath expr="//field[@name='service_amount']" position="attributes">
                <attribute name="optional">hide</attribute>
            </xpath>
            <xpath expr="//field[@name='service_amount_paid']" position="attributes">
                <attribute name="optional">hide</attribute>
            </xpath>
            <xpath expr="//field[@name='service_amount_due']" position="attributes">
                <attribute name="optional">hide</attribute>
            </xpath>
            <xpath expr="//field[@name='linked_cpt_ids']" position="attributes">
                <attribute name="optional">hide</attribute>
            </xpath>
        </data>
    """
    vals = {
        "name": "project.task.tree.hide.erp.amounts",
        "model": "project.task",
        "inherit_id": parent.id,
        "arch": arch,
        "mode": "extension",
        "priority": 1000,
    }
    if existing:
        existing.sudo().write({"arch": arch, "inherit_id": parent.id})
    else:
        view = env["ir.ui.view"].sudo().create(vals)
        env["ir.model.data"].sudo().create({
            "name": "project_task_tree_hide_erp_amounts",
            "module": "co_erp_tally",
            "model": "ir.ui.view",
            "res_id": view.id,
            "noupdate": True,
        })
