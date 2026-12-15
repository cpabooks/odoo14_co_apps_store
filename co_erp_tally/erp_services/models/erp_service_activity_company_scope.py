# -*- coding: utf-8 -*-
from odoo import api, models
from odoo.osv import expression


class ProjectProjectActivityCompanyScope(models.Model):
    _inherit = "project.project"

    @api.model
    def _cpabooks_activity_company_domain(self):
        company_ids = self.env.companies.ids or self.env.company.ids
        if not company_ids or "company_id" not in self._fields:
            return []
        return ["|", ("company_id", "=", False), ("company_id", "in", company_ids)]

    @api.model
    def _cpabooks_should_limit_activity_company(self):
        return bool(
            self.env.context.get("mail_activity_limit_task_by_project")
            or self.env.context.get("show_task_name_only")
            or self.env.context.get("cpabooks_limit_task_by_company")
            or self.env.context.get("default_erp_project_id") is not None
        )

    @api.model
    def name_search(self, name="", args=None, operator="ilike", limit=100):
        args = list(args or [])
        if self._cpabooks_should_limit_activity_company() or self.env.context.get("cpabooks_limit_project_by_company"):
            # Always apply for project many2one from activity shell / ERP forms.
            company_domain = self._cpabooks_activity_company_domain()
            if company_domain:
                args = expression.AND([company_domain, args])
        return super().name_search(name=name, args=args, operator=operator, limit=limit)

    @api.model
    def _search(self, args, offset=0, limit=None, order=None, count=False, access_rights_uid=None):
        args = list(args or [])
        # Scope project pickers to selected companies (switcher), not all user companies.
        if self._cpabooks_should_limit_activity_company() or self.env.context.get(
            "cpabooks_limit_project_by_company"
        ):
            company_domain = self._cpabooks_activity_company_domain()
            if company_domain:
                args = expression.AND([company_domain, args])
        return super(ProjectProjectActivityCompanyScope, self)._search(
            args, offset=offset, limit=limit, order=order, count=count, access_rights_uid=access_rights_uid
        )


class MailActivityCompanyGuard(models.Model):
    _inherit = "mail.activity"

    @api.constrains("erp_task_id", "erp_project_id", "task_id", "project_id", "company_id")
    def _check_erp_links_match_selected_company(self):
        selected = set(self.env.companies.ids or self.env.company.ids)
        if not selected:
            return
        for activity in self:
            for task in (activity.erp_task_id, getattr(activity, "task_id", self.env["project.task"])):
                if task and task.company_id and task.company_id.id not in selected:
                    from odoo.exceptions import ValidationError
                    from odoo import _
                    raise ValidationError(
                        _("Task %(task)s belongs to company %(company)s, which is not selected.")
                        % {"task": task.display_name, "company": task.company_id.display_name}
                    )
            for project in (activity.erp_project_id, getattr(activity, "project_id", self.env["project.project"])):
                if project and project.company_id and project.company_id.id not in selected:
                    from odoo.exceptions import ValidationError
                    from odoo import _
                    raise ValidationError(
                        _("Project %(project)s belongs to company %(company)s, which is not selected.")
                        % {"project": project.display_name, "company": project.company_id.display_name}
                    )
