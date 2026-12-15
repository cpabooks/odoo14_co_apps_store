# -*- coding: utf-8 -*-
"""Non-model helpers for unified CPT shell. Imported by project_task + erp_service_unified_shell."""

from odoo import _, fields

# Unified hierarchy (L1 CRM → L6 Activity) — single source for UI, search, shell, and stat buttons.
CPABOOKS_L1_CRM = "L1 CRM"
CPABOOKS_L2_PROJECT = "L2 Project"
CPABOOKS_L3_TASK = "L3 Task"
CPABOOKS_L4_CONT_REGISTER = "L4 CPT Cont. Regi (AMC)"
CPABOOKS_L5_CONT_ORDER = "L5 CPT Cont. Order"
CPABOOKS_L6_ACTIVITY = "L6 Activity"
CPABOOKS_LABEL_PROJECT = "Project"

CPABOOKS_CREATE_L1_CRM = "L1 Create CRM"
CPABOOKS_CREATE_L2_PROJECT = "L2 Create Project"
CPABOOKS_CREATE_L3_TASK = "L3 Create Task"
CPABOOKS_CREATE_L4_CONT_REGISTER = "L4 Create Cont. Regi (AMC)"
CPABOOKS_CREATE_L5_CONT_ORDER = "L5 Create Cont. Order"
CPABOOKS_CREATE_L6_ACTIVITY = "L6 Create Activity"
CPABOOKS_CREATE_PROJECT = "Create Project"
CPABOOKS_CREATE_INVOICE = "Create Invoice"

CPABOOKS_SHELL_L1_CRM_LABEL = CPABOOKS_L1_CRM
CPABOOKS_SHELL_L2_PROJECT_LABEL = CPABOOKS_L2_PROJECT
CPABOOKS_SHELL_L3_TASK_LABEL = CPABOOKS_L3_TASK
CPABOOKS_SHELL_L4_CONT_REGISTER_LABEL = CPABOOKS_L4_CONT_REGISTER
CPABOOKS_SHELL_L5_CONT_ORDER_LABEL = CPABOOKS_L5_CONT_ORDER
CPABOOKS_SHELL_L6_ACTIVITY_LABEL = CPABOOKS_L6_ACTIVITY
# Legacy aliases (erp_service_unified_shell.py)
CPABOOKS_SHELL_L3_CPT_REGISTER_LABEL = CPABOOKS_L4_CONT_REGISTER
CPABOOKS_SHELL_L4_CPT_ORDER_LABEL = CPABOOKS_L5_CONT_ORDER
CPABOOKS_SHELL_L1_PROJECT_LABEL = CPABOOKS_SHELL_L1_CRM_LABEL
CPABOOKS_SHELL_L2_TASK_LABEL = CPABOOKS_SHELL_L2_PROJECT_LABEL
CPABOOKS_SHELL_L2_CONT_REGISTER_LABEL = CPABOOKS_SHELL_L4_CONT_REGISTER_LABEL
CPABOOKS_SHELL_L3_CONT_ORDER_LABEL = CPABOOKS_SHELL_L5_CONT_ORDER_LABEL
CPABOOKS_SHELL_L3_CONTRACT_LABEL = CPABOOKS_SHELL_L4_CONT_REGISTER_LABEL
CPABOOKS_SHELL_L5_ACTIVITY_LABEL = CPABOOKS_SHELL_L6_ACTIVITY_LABEL


CPABOOKS_TOP_INVOICE = "Invoice"

CPABOOKS_TOP_L1_CRM = "L1-CRM"
CPABOOKS_TOP_L2_PROJECT = "L2-Project"
CPABOOKS_TOP_L3_TASK = "L3-Task"
CPABOOKS_TOP_L4_CONT_REGISTER = "L4-CPT Cont. Regi (AMC)"
CPABOOKS_TOP_L5_CONT_ORDER = "L5-CPT Cont. Order"
CPABOOKS_TOP_L6_ACTIVITY = "L6-Activity"
# Legacy aliases (older search / JS)
CPABOOKS_TOP_L2_CONT_REGISTER = CPABOOKS_TOP_L4_CONT_REGISTER
CPABOOKS_TOP_L3_CONT_ORDER = CPABOOKS_TOP_L5_CONT_ORDER
CPABOOKS_TOP_L4_PROJECT = CPABOOKS_TOP_L2_PROJECT
CPABOOKS_TOP_L5_TASK = CPABOOKS_TOP_L3_TASK
CPABOOKS_TOP_L6_INVOICE = CPABOOKS_TOP_INVOICE
CPABOOKS_TOP_L7_ACTIVITY = CPABOOKS_TOP_L6_ACTIVITY

CPABOOKS_GLOBAL_SEARCH_TYPE_ORDER = (
    CPABOOKS_TOP_L1_CRM,
    CPABOOKS_TOP_L2_PROJECT,
    CPABOOKS_TOP_L3_TASK,
    CPABOOKS_TOP_L4_CONT_REGISTER,
    CPABOOKS_TOP_L5_CONT_ORDER,
    CPABOOKS_TOP_L6_ACTIVITY,
    CPABOOKS_TOP_INVOICE,
)

_CPABOOKS_SHELL_INVOICE_FREQ = [
    ("monthly", "Monthly"),
    ("quarterly", "Quarterly"),
    ("quarterly_4m", "4 months"),
    ("stagger_1", "Stagger 1"),
    ("stagger_2", "Stagger 2"),
    ("stagger_3", "Stagger 3"),
    ("half_yearly", "Half Yearly"),
    ("yearly", "Yearly"),
    ("one_time", "One Time"),
]


def _cpabooks_shell_safe_action(env, xmlid, raise_if_not_found=False):
    return env.ref(xmlid, raise_if_not_found=raise_if_not_found)


def _cpabooks_task_tree_view(env):
    return (
        env.ref("co_erp_tally.view_project_task_tree_erp_service_column_cleanup", raise_if_not_found=False)
        or env.ref("co_erp_tally.view_project_task_tree_inherit_erp_service", raise_if_not_found=False)
        or env.ref("project.view_task_tree2", raise_if_not_found=False)
    )


def _cpabooks_task_window_action(env, tasks, name, extra_context=None):
    """Open one task in form view, or a filtered task list when multiple match."""
    tasks = tasks.exists()
    ctx = {k: v for k, v in dict(extra_context or {}).items() if v is not None}
    if len(tasks) == 1:
        form_view = env.ref("project.view_task_form2", raise_if_not_found=False)
        return {
            "type": "ir.actions.act_window",
            "name": name,
            "res_model": "project.task",
            "res_id": tasks.id,
            "view_mode": "form",
            "views": [(form_view.id, "form")] if form_view else [(False, "form")],
            "target": "current",
            "context": ctx,
        }
    action = env.ref("project.action_view_task").read()[0]
    action["domain"] = [("id", "in", tasks.ids)] if tasks else [("id", "=", 0)]
    action["view_mode"] = "tree,form"
    action["name"] = name
    action["context"] = ctx
    tree_view = _cpabooks_task_tree_view(env)
    form_view = env.ref("project.view_task_form2", raise_if_not_found=False)
    views = []
    if tree_view:
        views.append((tree_view.id, "tree"))
    if form_view:
        views.append((form_view.id, "form"))
    if views:
        action["views"] = views
        action["view_id"] = tree_view.id if tree_view else False
    return action


def _cpabooks_shell_unified_form_view(env, model_name):
    xmlids = {
        "project.project": "co_erp_tally.view_project_project_form_cpabooks_unified_shell",
        "project.task": "co_erp_tally.view_project_task_form_cpabooks_unified_shell",
        "erp.service.contract": "co_erp_tally.erp_service_contract_form_view_cpabooks_shell",
        "erp.service.contract.line": "co_erp_tally.erp_service_contract_line_form_view_cpabooks_shell",
        "mail.activity": "co_erp_tally.mail_activity_view_form_cpabooks_shell",
        "res.partner.category": "co_erp_tally.erp_service_customer_group_form_view_shell",
    }
    xmlid = xmlids.get(model_name)
    if xmlid:
        return env.ref(xmlid, raise_if_not_found=False)
    return env["ir.ui.view"]


def _cpabooks_shell_nav_action_flags():
    return {"clear_breadcrumbs": True}


def _cpabooks_shell_form_or_list_action(records, list_xmlid, name=None):
    records = records.exists()
    action = _cpabooks_shell_safe_action(records.env, list_xmlid).read()[0]
    action.pop("search_view_id", None)
    if not action.get("views"):
        action["views"] = [
            (False, mode.strip())
            for mode in (action.get("view_mode") or "tree,form").split(",")
            if mode.strip()
        ]
    model_name = action.get("res_model")
    shell_form = _cpabooks_shell_unified_form_view(records.env, model_name) if model_name else False
    if len(records) == 1:
        views = [(shell_form.id, "form")] if shell_form else [(False, "form")]
        res = {
            "type": "ir.actions.act_window",
            "name": name or action.get("name"),
            "res_model": model_name,
            "view_mode": "form",
            "views": views,
            "res_id": records.id,
            "target": "current",
            "flags": _cpabooks_shell_nav_action_flags(),
        }
        if action.get("context"):
            res["context"] = action["context"]
        return res
    action["domain"] = [("id", "in", records.ids)] if records else [("id", "=", 0)]
    if name:
        action["name"] = name
    action["flags"] = _cpabooks_shell_nav_action_flags()
    if model_name == "project.task":
        action["view_mode"] = "tree,form"
        tree_view = _cpabooks_task_tree_view(records.env)
        form_view = shell_form or records.env.ref("project.view_task_form2", raise_if_not_found=False)
        views = []
        if tree_view:
            views.append((tree_view.id, "tree"))
        if form_view:
            views.append((form_view.id, "form"))
        if views:
            action["views"] = views
            action["view_id"] = tree_view.id if tree_view else False
    return action


def _cpabooks_shell_activity_action_domain_tasks(task_ids):
    return ["|", ("task_id", "in", task_ids), "&", ("res_model", "=", "project.task"), ("res_id", "in", task_ids)]


def _cpabooks_shell_lvl_caption(label, count):
    return "%s (%d)" % (label, int(count))


def _cpabooks_cpt_register_display_label(contract, ignore_shell_label=False):
    """Project name beside CPT number — used in name_get, search, and cont order defaults."""
    contract = contract[:1] if contract else contract
    if not contract:
        return ""
    if not ignore_shell_label and "cpabooks_shell_label" in contract._fields:
        shell_label = (contract.cpabooks_shell_label or "").strip()
        if shell_label:
            return shell_label
    cpt_no = (contract.name or "").strip()
    project = contract.source_project_id or contract.primary_project_id
    project_label = (project.display_name or project.name or "").strip() if project else ""
    if project_label and cpt_no:
        return "%s / %s" % (project_label, cpt_no)
    return cpt_no or project_label or _("CPT Register")


def _cpabooks_cpt_order_display_label(line):
    line = line[:1] if line else line
    if not line:
        return ""
    order_ref = (line.name or "").strip()
    if order_ref:
        return order_ref
    register_label = _cpabooks_cpt_register_display_label(line.contract_id) if line.contract_id else ""
    return register_label or _("Cont. Order")


def _cpabooks_shell_assign_lvl_nav(record, crm=0, register=0, cont_order=0, project=0, task=0, activity=0):
    """Set L1–L6 smart-nav captions on a unified shell record (short labels only)."""
    record.cpabooks_shell_lvl_nav_l1 = _cpabooks_shell_lvl_caption(_(CPABOOKS_L1_CRM), crm)
    record.cpabooks_shell_lvl_nav_l2 = _cpabooks_shell_lvl_caption(_(CPABOOKS_L2_PROJECT), project)
    record.cpabooks_shell_lvl_nav_l3 = _cpabooks_shell_lvl_caption(_(CPABOOKS_L3_TASK), task)
    record.cpabooks_shell_lvl_nav_l4 = _cpabooks_shell_lvl_caption(_(CPABOOKS_L4_CONT_REGISTER), register)
    record.cpabooks_shell_lvl_nav_l5 = _cpabooks_shell_lvl_caption(_(CPABOOKS_L5_CONT_ORDER), cont_order)
    record.cpabooks_shell_lvl_nav_l6 = _cpabooks_shell_lvl_caption(_(CPABOOKS_L6_ACTIVITY), activity)


def _cpabooks_shell_commercial_partner_id(partner):
    if not partner:
        return False
    return (partner.commercial_partner_id or partner).id


def _cpabooks_shell_set_partner_defaults(ctx, partner):
    pid = _cpabooks_shell_commercial_partner_id(partner)
    if pid:
        ctx["default_partner_id"] = pid
        ctx["default_erp_customer_id"] = pid
        ctx["default_customer_id"] = pid


def _cpabooks_shell_set_project_defaults(ctx, project):
    if project:
        ctx["default_project_id"] = project.id
        ctx["default_erp_project_id"] = project.id
        ctx["default_source_project_id"] = project.id


def _cpabooks_shell_set_scope_defaults(ctx, scope):
    if scope:
        ctx["default_contract_scope_id"] = scope.id
        ctx["default_erp_contract_scope_id"] = scope.id


def _cpabooks_shell_set_group_defaults(ctx, group):
    if group:
        ctx["default_customer_group_id"] = group.id
        ctx["default_erp_customer_group_id"] = group.id


def _cpabooks_shell_set_task_defaults(env, ctx, task):
    if not task:
        return
    ctx["default_task_id"] = task.id
    ctx["default_erp_task_id"] = task.id
    ctx["default_res_model"] = "project.task"
    ctx["default_res_id"] = task.id
    ctx["default_res_model_id"] = env["ir.model"]._get_id("project.task")
    if task.project_id:
        _cpabooks_shell_set_project_defaults(ctx, task.project_id)
    if "stagger_type" in task._fields and task.stagger_type:
        ctx.setdefault("default_cpabooks_activity_stagger_type", task.stagger_type)
    if "contract_scope_id" in task._fields and task.contract_scope_id:
        _cpabooks_shell_set_scope_defaults(ctx, task.contract_scope_id)
    if "customer_group_id" in task._fields and task.customer_group_id:
        _cpabooks_shell_set_group_defaults(ctx, task.customer_group_id)
    if "partner_id" in task._fields and task.partner_id:
        _cpabooks_shell_set_partner_defaults(ctx, task.partner_id)
    elif task.project_id and task.project_id.partner_id:
        _cpabooks_shell_set_partner_defaults(ctx, task.project_id.partner_id)


def _cpabooks_shell_resolve_task_contract(task):
    """Find the CPT register linked to a task (primary, M2M, or project)."""
    task = task.exists()
    if not task:
        return task.env["erp.service.contract"]
    Contract = task.env["erp.service.contract"]
    contract = task.service_contract_id or task.linked_cpt_ids[:1]
    if not contract and task.project_id and getattr(task.project_id, "service_contract_id", False):
        contract = task.project_id.service_contract_id
    if not contract:
        contract = Contract.search([("primary_task_id", "=", task.id)], limit=1)
    if not contract:
        contract = Contract.search([("task_ids", "in", task.id)], order="id desc", limit=1)
    if not contract and task.project_id:
        contract = Contract.search(
            [("source_project_id", "=", task.project_id.id)],
            order="id desc",
            limit=1,
        )
    return contract


def _cpabooks_shell_hierarchy_defaults(record):
    """Build default_* context from any CPT hierarchy record (L1–L5) or CRM lead."""
    record = record.exists()
    if not record:
        return {}
    env = record.env
    model = record._name
    ctx = {}

    def _group(val):
        _cpabooks_shell_set_group_defaults(ctx, val)

    def _contract(val):
        if not val:
            return
        ctx["default_service_contract_id"] = val.id
        _group(val.customer_group_id)
        _cpabooks_shell_set_partner_defaults(ctx, val.customer_id)
        if val.crm_lead_id:
            ctx["default_crm_lead_id"] = val.crm_lead_id.id
            ctx["default_crm_id"] = val.crm_lead_id.id
        if val.contract_scope_id:
            _cpabooks_shell_set_scope_defaults(ctx, val.contract_scope_id)

    if model == "res.partner.category":
        _group(record)
        contract = record.cpabooks_shell_nav_contract_id
        project = record.cpabooks_shell_nav_project_id
        task = record.cpabooks_shell_nav_task_id
        _contract(contract)
        _cpabooks_shell_set_project_defaults(ctx, project)
        _cpabooks_shell_set_task_defaults(env, ctx, task)
        if not ctx.get("default_partner_id"):
            partner = contract.customer_id if contract else False
            if not partner and project:
                partner = project.partner_id
            _cpabooks_shell_set_partner_defaults(ctx, partner)

    elif model == "erp.service.contract":
        _contract(record)
        project = record.source_project_id or record.primary_project_id
        task = record.primary_task_id or record.all_task_ids[:1]
        _cpabooks_shell_set_project_defaults(ctx, project)
        _cpabooks_shell_set_task_defaults(env, ctx, task)
        if not ctx.get("default_partner_id"):
            partner = record.customer_id
            if not partner and task:
                partner = task.partner_id
            if not partner and project:
                partner = project.partner_id
            _cpabooks_shell_set_partner_defaults(ctx, partner)

    elif model == "project.project":
        _cpabooks_shell_set_project_defaults(ctx, record)
        _cpabooks_shell_set_partner_defaults(ctx, record.partner_id)
        _group(record.customer_group_id if "customer_group_id" in record._fields else False)
        if record.service_contract_id:
            ctx["default_service_contract_id"] = record.service_contract_id.id
        if "crm_lead_id" in record._fields and record.crm_lead_id:
            ctx["default_crm_lead_id"] = record.crm_lead_id.id
            ctx["default_crm_id"] = record.crm_lead_id.id

    elif model == "project.task":
        _cpabooks_shell_set_project_defaults(ctx, record.project_id)
        _cpabooks_shell_set_task_defaults(env, ctx, record)
        _cpabooks_shell_set_partner_defaults(ctx, record.partner_id)
        _group(record.customer_group_id)
        contract = _cpabooks_shell_resolve_task_contract(record)
        if contract:
            _contract(contract)
        if "crm_id" in record._fields and record.crm_id:
            ctx["default_crm_lead_id"] = record.crm_id.id
            ctx["default_crm_id"] = record.crm_id.id
        if record.contract_scope_id:
            ctx["default_contract_scope_id"] = record.contract_scope_id.id

    elif model == "mail.activity":
        task = False
        if hasattr(record, "_cpabooks_shell_primary_task"):
            task = record._cpabooks_shell_primary_task()
        elif hasattr(record, "_erp_activity_resolve_task"):
            task = record._erp_activity_resolve_task(record)
        project = env["project.project"]
        if "project_id" in record._fields and record.project_id:
            project = record.project_id
        elif record.erp_project_id:
            project = record.erp_project_id
        elif task and task.project_id:
            project = task.project_id
        _cpabooks_shell_set_project_defaults(ctx, project)
        _cpabooks_shell_set_task_defaults(env, ctx, task)
        partner = env["res.partner"]
        if "partner_id" in record._fields and record.partner_id:
            partner = record.partner_id
        elif record.erp_customer_id:
            partner = record.erp_customer_id
        elif task and task.partner_id:
            partner = task.partner_id
        elif project and project.partner_id:
            partner = project.partner_id
        _cpabooks_shell_set_partner_defaults(ctx, partner)
        if task:
            _group(task.customer_group_id)
        contract = record.cpabooks_shell_contract_id if hasattr(record, "cpabooks_shell_contract_id") else False
        if not contract and task:
            contract = task.service_contract_id or task.linked_cpt_ids[:1]
        _contract(contract)

    elif model == "crm.lead":
        _cpabooks_shell_set_partner_defaults(ctx, record.partner_id)
        ctx["default_crm_lead_id"] = record.id
        ctx["default_crm_id"] = record.id
        if "erp_service_scope_id" in record._fields and record.erp_service_scope_id:
            ctx["default_contract_scope_id"] = record.erp_service_scope_id.id
        if record.user_id:
            ctx["default_user_id"] = record.user_id.id

    elif model == "erp.service.contract.line":
        _contract(record.contract_id)
        project = record.project_id or record.contract_id.source_project_id or record.contract_id.primary_project_id
        task = record.contract_id.primary_task_id or record.contract_id.all_task_ids[:1]
        _cpabooks_shell_set_project_defaults(ctx, project)
        _cpabooks_shell_set_task_defaults(env, ctx, task)
        if not ctx.get("default_partner_id"):
            partner = record.partner_id or record.contract_id.customer_id
            _cpabooks_shell_set_partner_defaults(ctx, partner)

    elif model == "erp.service.spt":
        ctx["default_spt_id"] = record.id
        if record.partner_id:
            ctx["default_partner_id"] = record.partner_id.id

    elif model == "erp.service.spt.line":
        ctx["default_spt_id"] = record.spt_id.id
        if record.partner_id:
            ctx["default_partner_id"] = record.partner_id.id

    return ctx


def _cpabooks_shell_activity_summary_from_task(task):
    """Activity Summary is Char(size=50); user may still edit after prefill."""
    if not task:
        return False
    return (task.name or "").strip()[:50] or False


def _cpabooks_shell_activity_create_defaults(record):
    """Defaults for opening a new mail.activity from a hierarchy source record.

    From a task: copy project/customer/scope/task and prefill Summary with the task name.
    From other sources: leave Summary empty for the user to type.
    """
    env = record.env
    ctx = _cpabooks_shell_hierarchy_defaults(record)
    activity_type = env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
    if activity_type:
        ctx["default_activity_type_id"] = activity_type.id
    ctx["default_date_deadline"] = fields.Date.context_today(record)

    model = record._name
    if model == "project.task":
        ctx.setdefault("default_user_id", record.user_id.id if record.user_id else env.user.id)
        if record.company_id:
            ctx.setdefault("default_company_id", record.company_id.id)
        _cpabooks_shell_set_task_defaults(env, ctx, record)
        summary = _cpabooks_shell_activity_summary_from_task(record)
        if summary:
            ctx["default_summary"] = summary
        else:
            ctx["default_summary"] = False
            ctx["cpabooks_activity_summary_pending"] = True
    else:
        ctx["default_summary"] = False
        ctx["cpabooks_activity_summary_pending"] = True

    if model == "erp.service.contract":
        task = record.primary_task_id or record.all_task_ids[:1]
        if not task and record.source_project_id:
            task = record.source_project_id.task_ids[:1]
        ctx.setdefault(
            "default_user_id",
            record.assigned_user_id.id if record.assigned_user_id else env.user.id,
        )
        if task:
            _cpabooks_shell_set_task_defaults(env, ctx, task)
    elif model == "erp.service.contract.line":
        contract = record.contract_id
        task = contract.primary_task_id or contract.all_task_ids[:1] if contract else env["project.task"]
        if not task and contract and contract.source_project_id:
            task = contract.source_project_id.task_ids[:1]
        ctx.setdefault(
            "default_user_id",
            (contract.assigned_user_id.id if contract and contract.assigned_user_id else env.user.id),
        )
        if task:
            _cpabooks_shell_set_task_defaults(env, ctx, task)
        if contract:
            if not ctx.get("default_erp_contract_scope_id") and contract.contract_scope_id:
                _cpabooks_shell_set_scope_defaults(ctx, contract.contract_scope_id)
            if not ctx.get("default_erp_customer_id") and contract.customer_id:
                _cpabooks_shell_set_partner_defaults(ctx, contract.customer_id)
    elif model == "erp.service.spt.line":
        spt = record.spt_id
        ctx.setdefault("default_user_id", env.user.id)
        if record.partner_id:
            _cpabooks_shell_set_partner_defaults(ctx, record.partner_id)
        elif spt and spt.partner_id:
            _cpabooks_shell_set_partner_defaults(ctx, spt.partner_id)
    elif model == "mail.activity":
        task = record._cpabooks_shell_primary_task() if hasattr(record, "_cpabooks_shell_primary_task") else False
        ctx.setdefault("default_user_id", record.user_id.id if record.user_id else env.user.id)
        if task:
            _cpabooks_shell_set_task_defaults(env, ctx, task)
    elif model == "project.project":
        task = record.task_ids[:1]
        ctx.setdefault("default_user_id", record.user_id.id if record.user_id else env.user.id)
        if task:
            _cpabooks_shell_set_task_defaults(env, ctx, task)
    elif model == "res.partner.category":
        task = record.cpabooks_shell_nav_task_id
        ctx.setdefault("default_user_id", env.user.id)
        if task:
            _cpabooks_shell_set_task_defaults(env, ctx, task)
    elif model == "crm.lead":
        ctx.setdefault("default_user_id", record.user_id.id if record.user_id else env.user.id)
    return ctx


def _cpabooks_shell_open_activity_form(record):
    """Open Schedule Activity popup prefilled from source (task name in Summary when from a task)."""
    ctx = _cpabooks_shell_activity_create_defaults(record)
    ctx.setdefault("form_view_initial_mode", "edit")
    activity_form = record.env.ref(
        "co_erp_tally.mail_activity_view_form",
        raise_if_not_found=False,
    )
    views = [(activity_form.id, "form")] if activity_form else [(False, "form")]
    return {
        "type": "ir.actions.act_window",
        "name": _("Schedule Activity"),
        "res_model": "mail.activity",
        "view_mode": "form",
        "views": views,
        "target": "new",
        "context": ctx,
    }


def _cpabooks_shell_task_vals_from_project(project):
    """Stored-field defaults when opening/creating L3 task from L2 project."""
    project = project.exists()
    if not project:
        return {}
    Contract = project.env["erp.service.contract"]
    vals = {
        "project_id": project.id,
        "name": (project.display_name or project.name or "").strip(),
    }
    if project.user_id:
        vals["user_id"] = project.user_id.id
    amounts = project._get_project_rollup_amounts()
    amount = amounts.get("service_amount") or project.service_amount or 0.0
    if amount:
        vals["service_amount"] = amount
    contract = project.service_contract_id
    if not contract:
        contracts = project._cpabooks_shell_cpt_contracts()
        contract = contracts[:1] if contracts else Contract.browse()
    if contract:
        vals["service_contract_id"] = contract.id
    task, scope = _cpabooks_shell_cpt_register_scope_from_project(project)
    if scope:
        vals["contract_scope_id"] = scope.id
    if project.crm_lead_id:
        vals["crm_id"] = project.crm_lead_id.id
    elif "crm_id" in project._fields and project.crm_id:
        vals["crm_id"] = project.crm_id.id
    if project.service_contract_id and project.service_contract_id.customer_group_id:
        vals["customer_group_id"] = project.service_contract_id.customer_group_id.id
        vals["customer_group_name"] = project.service_contract_id.customer_group_name
    return vals


def _cpabooks_shell_task_project_schedule(project, task=False, scope=False):
    """Contract schedule defaults from project when no CPT exists yet."""
    project = project.exists()
    if not project:
        return {}
    Contract = project.env["erp.service.contract"]
    if task is False:
        task = project.cpabooks_shell_main_task_id or project.task_ids[:1]
    if scope is False:
        _, scope = _cpabooks_shell_cpt_register_scope_from_project(project)
    contract = project.service_contract_id
    if not contract:
        contracts = project._cpabooks_shell_cpt_contracts()
        contract = contracts[:1] if contracts else Contract.browse()
    if contract and (contract.contract_initiated_date or contract.contract_start_date):
        return {
            "initiated": contract.contract_initiated_date,
            "start": contract.contract_start_date,
            "expiry": contract.contract_expiry_date,
            "renewal": contract.renewal_date,
            "frequency": contract.invoice_frequency,
        }
    initiated = project._cpabooks_project_initiated_date()
    start = project._cpabooks_project_start_date()
    frequency = Contract._map_task_invoice_frequency(task) if task else Contract._default_invoice_frequency_from_scope(scope)
    expiry = renewal = False
    if start:
        expiry = Contract._get_contract_end_date(start, frequency, scope)
        renewal = Contract._get_contract_renewal_date(start, frequency, scope)
    return {
        "initiated": initiated,
        "start": start,
        "expiry": expiry,
        "renewal": renewal,
        "frequency": frequency,
    }


def _cpabooks_shell_task_create_defaults(record):
    ctx = _cpabooks_shell_hierarchy_defaults(record)
    model = record._name
    if model == "project.project":
        ctx.setdefault("default_name", record.display_name or record.name)
        ctx.setdefault("default_project_id", record.id)
        ctx.update(_cpabooks_shell_contract_vals_to_defaults(_cpabooks_shell_task_vals_from_project(record)))
    elif model == "erp.service.contract":
        contract_line = record.contract_ids[:1]
        default_scope = contract_line.scope_id or record.contract_scope_id
        ctx.setdefault(
            "default_name",
            default_scope.display_name if default_scope else (record.primary_task_name or record.name),
        )
        if record.source_project_id:
            ctx.setdefault("default_project_id", record.source_project_id.id)
        if record.id:
            ctx.setdefault("default_service_contract_id", record.id)
        if default_scope:
            ctx.setdefault("default_contract_scope_id", default_scope.id)
        if record.customer_id:
            ctx.setdefault("default_partner_id", record.customer_id.id)
    elif model == "mail.activity":
        task = record._cpabooks_shell_primary_task() if hasattr(record, "_cpabooks_shell_primary_task") else False
        ctx.setdefault("default_name", task.name if task else record.summary or _("Task"))
    return ctx


def _cpabooks_shell_crm_create_defaults(record):
    ctx = _cpabooks_shell_hierarchy_defaults(record)
    ctx.setdefault("default_type", "opportunity")
    ctx.setdefault("default_user_id", record.env.user.id)
    model = record._name
    if model == "erp.service.contract":
        ctx.setdefault("default_name", record.name)
        if record.contract_amount:
            ctx["default_expected_revenue"] = record.contract_amount
    elif model == "project.project":
        ctx.setdefault("default_name", record.name)
        if record.partner_id:
            ctx.setdefault("default_partner_id", record.partner_id.id)
        if "service_amount" in record._fields and record.service_amount:
            ctx["default_expected_revenue"] = record.service_amount
    elif model == "project.task":
        ctx.setdefault("default_name", record.name)
    elif model == "mail.activity":
        task = record._cpabooks_shell_primary_task() if hasattr(record, "_cpabooks_shell_primary_task") else False
        ctx.setdefault("default_name", record.summary or (task.name if task else _("Opportunity")))
    return ctx


def _cpabooks_shell_project_create_defaults(record):
    ctx = _cpabooks_shell_hierarchy_defaults(record)
    model = record._name
    if model == "project.project":
        ctx.setdefault("default_name", record.name)
        ctx.setdefault("default_user_id", record.user_id.id if record.user_id else record.env.user.id)
    elif model == "project.task":
        ctx.setdefault("default_name", record.project_id.name if record.project_id else record.name)
        ctx.setdefault("default_user_id", record.user_id.id if record.user_id else record.env.user.id)
    elif model == "erp.service.contract":
        ctx.setdefault("default_name", record.name)
        ctx.setdefault("default_service_contract_id", record.id)
    elif model == "crm.lead":
        ctx.setdefault("default_name", record.name)
        ctx.setdefault("default_user_id", record.user_id.id if record.user_id else record.env.user.id)
    elif model == "mail.activity":
        task = record._cpabooks_shell_primary_task() if hasattr(record, "_cpabooks_shell_primary_task") else False
        ctx.setdefault("default_name", task.project_id.name if task and task.project_id else record.summary or _("Project"))
    return ctx


def _cpabooks_shell_contract_vals_to_defaults(vals):
    """Map erp.service.contract create vals to default_* action context keys."""
    monetary_keys = {
        "contract_amount",
        "invoice_value",
        "paid_amount",
        "due_amount",
        "monthly_amount",
        "quarterly_amount",
        "half_yearly_amount",
        "yearly_amount",
    }
    out = {}
    for key, val in (vals or {}).items():
        if val is None:
            continue
        if val is False and key not in monetary_keys:
            continue
        out["default_%s" % key] = val
    return out


def _cpabooks_shell_cpt_register_scope_from_project(project):
    task = project.cpabooks_shell_main_task_id or project.task_ids[:1]
    scope = task.contract_scope_id if task and task.contract_scope_id else project.env["erp.service.contract.scope"]
    if not scope and project.crm_lead_id and "erp_service_scope_id" in project.crm_lead_id._fields:
        scope = project.crm_lead_id.erp_service_scope_id
    return task, scope


def _cpabooks_shell_cpt_register_create_defaults(record):
    """Defaults for opening a new CPT register from L1–L4 hierarchy sources."""
    ctx = _cpabooks_shell_hierarchy_defaults(record)
    record = record.exists()
    if not record:
        return ctx
    Contract = record.env["erp.service.contract"]
    model = record._name

    if model == "project.project":
        project = record
        ctx.setdefault("default_cpabooks_shell_label", (project.display_name or project.name or "").strip())
        ctx.setdefault("default_assigned_user_id", project.user_id.id if project.user_id else record.env.user.id)
        amounts = project._get_project_rollup_amounts()
        amount = amounts.get("service_amount") or 0.0
        if amount:
            ctx.setdefault("default_contract_amount", amount)
            ctx.setdefault("default_invoice_value", amount)
        initiated = project._cpabooks_project_initiated_date()
        start = project._cpabooks_project_start_date()
        ctx.setdefault("default_contract_initiated_date", initiated)
        ctx.setdefault("default_contract_start_date", start)
        task, scope = _cpabooks_shell_cpt_register_scope_from_project(project)
        if scope:
            ctx.setdefault("default_contract_scope_id", scope.id)
        frequency = Contract._map_task_invoice_frequency(task) if task else Contract._default_invoice_frequency_from_scope(scope)
        ctx.setdefault("default_invoice_frequency", frequency)
        if start:
            ctx.setdefault("default_contract_expiry_date", Contract._get_contract_end_date(start, frequency, scope))
            ctx.setdefault("default_renewal_date", Contract._get_contract_renewal_date(start, frequency, scope))
        if task:
            ctx.setdefault("default_primary_task_id", task.id)
    elif model == "project.task":
        vals = Contract._prepare_contract_vals_from_task(record)
        ctx.update(_cpabooks_shell_contract_vals_to_defaults(vals))
        project = record.project_id
        label = (project.display_name or project.name) if project else record.name
        ctx.setdefault("default_cpabooks_shell_label", (label or "").strip())
    elif model == "erp.service.contract":
        ctx.setdefault("default_cpabooks_shell_label", (record.cpabooks_shell_label or record.display_name or record.name or "").strip())
        ctx.setdefault("default_contract_amount", record.contract_amount)
        ctx.setdefault("default_invoice_value", record.invoice_value)
        ctx.setdefault("default_invoice_frequency", record.invoice_frequency)
        ctx.setdefault("default_contract_initiated_date", record.contract_initiated_date)
        ctx.setdefault("default_contract_start_date", record.contract_start_date)
        ctx.setdefault("default_contract_expiry_date", record.contract_expiry_date)
        ctx.setdefault("default_renewal_date", record.renewal_date)
        ctx.setdefault("default_assigned_user_id", record.assigned_user_id.id if record.assigned_user_id else record.env.user.id)
        ctx.setdefault("default_contract_status", "draft")
        ctx.setdefault("default_remarks", record.remarks)
    elif model == "crm.lead":
        ctx.setdefault("default_cpabooks_shell_label", (record.name or "").strip())
        if record.expected_revenue:
            ctx.setdefault("default_contract_amount", record.expected_revenue)
            ctx.setdefault("default_invoice_value", record.expected_revenue)
        if "erp_service_scope_id" in record._fields and record.erp_service_scope_id:
            ctx.setdefault("default_contract_scope_id", record.erp_service_scope_id.id)
    return ctx


def _cpabooks_shell_cont_order_create_defaults(record):
    ctx = _cpabooks_shell_hierarchy_defaults(record)
    Contract = record.env["erp.service.contract"]
    contract = Contract.browse()
    task = record.env["project.task"].browse()
    if record._name == "erp.service.contract":
        contract = record
        task = record.primary_task_id or record.all_task_ids[:1]
    elif record._name == "erp.service.contract.line":
        contract = record.contract_id
        task = contract.primary_task_id or contract.all_task_ids[:1]
    elif record._name == "project.task":
        task = record
        contract = _cpabooks_shell_resolve_task_contract(task)
    elif record._name == "project.project":
        task = record.task_ids[:1]
        contract = record.service_contract_id or (
            _cpabooks_shell_resolve_task_contract(task) if task else Contract.browse()
        )
    today = fields.Date.context_today(record)
    if contract:
        ctx["default_contract_id"] = contract.id
        ctx.setdefault("default_invoice_frequency", contract.invoice_frequency or "monthly")
        ctx.setdefault("default_period_start", contract.contract_start_date or today)
        ctx.setdefault(
            "default_period_end",
            contract.contract_expiry_date or contract.contract_start_date or today,
        )
        ctx.setdefault("default_invoice_due_date", contract.contract_start_date or today)
        ctx.setdefault("default_amount", contract.invoice_value or contract.contract_amount or 0.0)
    if task:
        ctx.setdefault("default_name", task.name or _("Cont. Order"))
        if not ctx.get("default_amount"):
            amount = task.service_amount or getattr(task, "amount", 0.0) or 0.0
            if amount:
                ctx["default_amount"] = amount
        if not contract:
            ContractModel = record.env["erp.service.contract"]
            ctx.setdefault("default_invoice_frequency", ContractModel._map_task_invoice_frequency(task))
            due = task.date_deadline or task.date_start or today
            if due:
                ctx.setdefault("default_invoice_due_date", due)
                ctx.setdefault("default_period_start", due)
                ctx.setdefault("default_period_end", due)
    if "default_name" not in ctx:
        ctx.setdefault("default_name", _("Cont. Order"))
    if ctx.get("default_invoice_frequency") == "one_time":
        due = ctx.get("default_invoice_due_date") or today
        ctx["default_period_start"] = due
        ctx["default_period_end"] = due
    return ctx


def _cpabooks_shell_invoice_create_defaults(record):
    ctx = _cpabooks_shell_hierarchy_defaults(record)
    ctx["default_move_type"] = "out_invoice"
    today = fields.Date.context_today(record)
    ctx.setdefault("default_invoice_date", today)

    def _set_partner(partner):
        if partner:
            pid = _cpabooks_shell_commercial_partner_id(partner)
            if pid:
                ctx["default_partner_id"] = pid

    if record._name == "erp.service.contract.line":
        if hasattr(record, "_get_invoice_partner"):
            _set_partner(record._get_invoice_partner(write_back=False))
        else:
            _set_partner(record.partner_id or record.contract_id.customer_id)
        ctx["default_service_contract_line_id"] = record.id
        # Do not also default service_contract_id — payment plan lines allow only one parent.
        ctx.setdefault("default_invoice_date", record.invoice_due_date or today)
        ctx.setdefault("default_invoice_origin", record.contract_id.name)
        if record.amount:
            ctx.setdefault("default_invoice_payment_ref", record.name)
    elif record._name == "erp.service.contract":
        _set_partner(record.customer_id)
        ctx["default_service_contract_id"] = record.id
        ctx.setdefault("default_invoice_origin", record.name)
        amount = record.invoice_value or record.contract_amount
        if amount:
            ctx.setdefault("default_narration", record.name)
    elif record._name == "project.task":
        _set_partner(record.partner_id or (record.project_id.partner_id if record.project_id else False))
        if record.service_contract_id:
            ctx["default_service_contract_id"] = record.service_contract_id.id
    elif record._name == "project.project":
        _set_partner(record.partner_id)
        if record.service_contract_id:
            ctx["default_service_contract_id"] = record.service_contract_id.id
    elif record._name == "account.move" and record.move_type in ("out_invoice", "out_refund"):
        _set_partner(record.partner_id)
        if "service_contract_id" in record._fields and record.service_contract_id:
            ctx["default_service_contract_id"] = record.service_contract_id.id
        if "service_contract_line_id" in record._fields and record.service_contract_line_id:
            ctx["default_service_contract_line_id"] = record.service_contract_line_id.id
        ctx.setdefault("default_invoice_date", record.invoice_date or today)
        ctx.setdefault("default_invoice_origin", record.invoice_origin)
    return ctx


def _cpabooks_shell_open_task_create_form(env, source_record=None):
    """Open unified L3 task form with defaults from project, task, or other shell parent."""
    ctx = dict(env.context)
    record = source_record.exists() if source_record else env["project.project"]
    if record:
        model = record._name
        if model == "project.project":
            ctx.update(_cpabooks_shell_task_create_defaults(record))
            ctx.setdefault("default_project_id", record.id)
            ctx.setdefault("default_name", record.display_name or record.name)
            ctx.update(_cpabooks_shell_contract_vals_to_defaults(_cpabooks_shell_task_vals_from_project(record)))
        elif model == "project.task":
            project = record.project_id
            if project:
                ctx.update(_cpabooks_shell_task_create_defaults(project))
                ctx.setdefault("default_project_id", project.id)
                ctx.setdefault("default_name", project.display_name or project.name)
            else:
                ctx.update(_cpabooks_shell_task_create_defaults(record))
                ctx.setdefault("default_name", record.name)
        else:
            ctx.update(_cpabooks_shell_task_create_defaults(record))
    ctx.setdefault("skip_registration_documents", True)
    form_view = env.ref(
        "co_erp_tally.view_project_task_form_cpabooks_unified_shell",
        raise_if_not_found=False,
    )
    return {
        "type": "ir.actions.act_window",
        "name": _("Task"),
        "res_model": "project.task",
        "view_mode": "form",
        "views": [(form_view.id, "form")] if form_view else [(False, "form")],
        "target": "current",
        "context": ctx,
    }


def _cpabooks_shell_open_create_wizard(record, target_type):
    """Open create wizard with optional copy-from-previous for ERP quick-create buttons."""
    return record.env["erp.service.create.from.wizard"].action_open_create_wizard(target_type, record)


def _cpabooks_shell_merge_action_context(action, extra_ctx, target=None, view_mode=None):
    """Merge create defaults into a window action dict."""
    base_ctx = action.get("context") or {}
    if isinstance(base_ctx, str):
        base_ctx = {}
    action["context"] = dict(base_ctx, **extra_ctx)
    if target:
        action["target"] = target
    if view_mode:
        action["view_mode"] = view_mode
        action["views"] = [(False, view_mode)]
    return action


def _cpabooks_shell_spt_cont_order_create_defaults(record):
    ctx = _cpabooks_shell_hierarchy_defaults(record)
    Spt = record.env["erp.service.spt"]
    spt = Spt.browse()
    if record._name == "erp.service.spt":
        spt = record
    elif record._name == "erp.service.spt.line":
        spt = record.spt_id
    today = fields.Date.context_today(record)
    if spt:
        ctx["default_spt_id"] = spt.id
        ctx.setdefault("default_period_start", spt.start_date or today)
        ctx.setdefault(
            "default_period_end",
            spt.end_date or spt.start_date or today,
        )
        ctx.setdefault("default_service_date", spt.start_date or today)
        ctx.setdefault("default_amount", spt.monthly_amount or spt.yearly_amount or 0.0)
    return ctx
