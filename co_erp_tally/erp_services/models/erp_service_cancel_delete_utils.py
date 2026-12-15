# -*- coding: utf-8 -*-
from odoo import models, api, _

def _cpabooks_collect_downstream_records(record):
    env = record.env
    model = record._name
    
    leads = env['crm.lead']
    projects = env['project.project']
    tasks = env['project.task']
    contracts = env['erp.service.contract']
    contract_lines = env['erp.service.contract.line']
    activities = env['mail.activity']
    
    if model == 'crm.lead':
        leads = record
        projects = env['project.project'].with_context(active_test=False).search([('crm_lead_id', 'in', leads.ids)])
        Task = env['project.task'].with_context(active_test=False)
        task_leaves = [('project_id', 'in', projects.ids)] + [
            (name, 'in', leads.ids) for name in ('crm_lead_id', 'crm_id') if name in Task._fields]
        tasks = Task.search(['|'] * (len(task_leaves) - 1) + task_leaves)
        contracts = env['erp.service.contract'].with_context(active_test=False).search(['|', '|', ('crm_lead_id', 'in', leads.ids), ('project_id', 'in', projects.ids), ('task_ids', 'in', tasks.ids)])
        contract_lines = env['erp.service.contract.line'].with_context(active_test=False).search(['|', ('contract_id', 'in', contracts.ids), ('project_id', 'in', projects.ids)])
        
    elif model == 'project.project':
        projects = record
        tasks = env['project.task'].with_context(active_test=False).search([('project_id', 'in', projects.ids)])
        contracts = env['erp.service.contract'].with_context(active_test=False).search(['|', ('project_id', 'in', projects.ids), ('task_ids', 'in', tasks.ids)])
        contract_lines = env['erp.service.contract.line'].with_context(active_test=False).search(['|', ('contract_id', 'in', contracts.ids), ('project_id', 'in', projects.ids)])
        
    elif model == 'project.task':
        tasks = record
        contracts = env['erp.service.contract'].with_context(active_test=False).search([('task_ids', 'in', tasks.ids)])
        contract_lines = env['erp.service.contract.line'].with_context(active_test=False).search([('contract_id', 'in', contracts.ids)])
        
    elif model == 'erp.service.contract':
        contracts = record
        contract_lines = env['erp.service.contract.line'].with_context(active_test=False).search([('contract_id', 'in', contracts.ids)])
        
    elif model == 'erp.service.contract.line':
        contract_lines = record
        
    elif model == 'mail.activity':
        activities = record

    if not activities:
        act_domains = []
        if tasks:
            act_domains.append([('task_id', 'in', tasks.ids)])
            act_domains.append([('res_model', '=', 'project.task'), ('res_id', 'in', tasks.ids)])
        if projects:
            act_domains.append([('project_id', 'in', projects.ids)])
            act_domains.append([('res_model', '=', 'project.project'), ('res_id', 'in', projects.ids)])
        if contracts:
            act_domains.append([('res_model', '=', 'erp.service.contract'), ('res_id', 'in', contracts.ids)])
        if contract_lines:
            act_domains.append([('res_model', '=', 'erp.service.contract.line'), ('res_id', 'in', contract_lines.ids)])
            
        if act_domains:
            combined_domain = ['|'] * (len(act_domains) - 1)
            for d in act_domains:
                combined_domain += d
            activities = env['mail.activity'].with_context(active_test=False).search(combined_domain)
            
    return {
        'leads': leads,
        'projects': projects,
        'tasks': tasks,
        'contracts': contracts,
        'contract_lines': contract_lines,
        'activities': activities,
    }


def _cpabooks_cancel_all_archive_core(record):
    collected = _cpabooks_collect_downstream_records(record)
    
    # 1. Activities
    if collected['activities']:
        collected['activities'].write({
            'active': False,
            'state': 'cancel',
        })
        
    # 2. Contract Lines (Cont. Orders)
    if collected['contract_lines']:
        vals = {'invoice_status': 'cancelled'}
        if 'active' in record.env['erp.service.contract.line']._fields:
            vals['active'] = False
        collected['contract_lines'].write(vals)
        
    # 3. Contracts (Cont. Regi)
    if collected['contracts']:
        vals = {}
        if 'contract_status' in record.env['erp.service.contract']._fields:
            vals['contract_status'] = 'cancelled'
        if 'active' in record.env['erp.service.contract']._fields:
            vals['active'] = False
        if vals:
            collected['contracts'].write(vals)
            
    # 4. Tasks
    if collected['tasks']:
        cancelled_stage = record.env['project.task.type'].search([('name', 'ilike', 'cancel')], limit=1)
        vals = {'active': False}
        if cancelled_stage:
            vals['stage_id'] = cancelled_stage.id
        collected['tasks'].write(vals)
        
    # 5. Projects
    if collected['projects']:
        collected['projects'].write({'active': False})
        
    # 6. Leads
    if collected['leads']:
        for lead in collected['leads']:
            lead.action_erp_service_mark_lost()

    # Archive self
    vals = {}
    if 'active' in record._fields:
        vals['active'] = False
    if record._name == 'crm.lead':
        record.action_erp_service_mark_lost()
    elif record._name == 'project.task':
        cancelled_stage = record.env['project.task.type'].search([('name', 'ilike', 'cancel')], limit=1)
        if cancelled_stage:
            vals['stage_id'] = cancelled_stage.id
        record.write(vals)
    elif record._name == 'erp.service.contract':
        if 'contract_status' in record._fields:
            vals['contract_status'] = 'cancelled'
        record.write(vals)
    elif record._name == 'erp.service.contract.line':
        vals['invoice_status'] = 'cancelled'
        record.write(vals)
    elif record._name == 'mail.activity':
        record.write({'active': False, 'state': 'cancel'})
    else:
        if vals:
            record.write(vals)


def _cpabooks_cancel_all_delete_core(record):
    collected = _cpabooks_collect_downstream_records(record)
    
    # 1. Delete planning slots (forecasts)
    if 'planning.slot' in record.env:
        Slot = record.env['planning.slot']
        slot_fields = Slot._fields
        planning_domains = []
        if collected['tasks'] and 'task_id' in slot_fields:
            planning_domains.append([('task_id', 'in', collected['tasks'].ids)])
        if collected['projects'] and 'project_id' in slot_fields:
            planning_domains.append([('project_id', 'in', collected['projects'].ids)])
        if planning_domains:
            combined_plan_domain = ['|'] * (len(planning_domains) - 1)
            for pd in planning_domains:
                combined_plan_domain += pd
            plannings = Slot.with_context(active_test=False).search(combined_plan_domain)
            if plannings:
                plannings.unlink()
                
    # 2. Delete timesheets
    if collected['tasks']:
        timesheets = record.env['account.analytic.line'].with_context(active_test=False).search([('task_id', 'in', collected['tasks'].ids)])
        if timesheets:
            timesheets.unlink()
            
    # 3. Delete activities
    if collected['activities']:
        collected['activities'].unlink()
        
    # 4. Delete contract lines (orders)
    if collected['contract_lines']:
        collected['contract_lines'].unlink()
        
    # 5. Delete contracts (cont. regi)
    if collected['contracts']:
        collected['contracts'].unlink()
        
    # 6. Delete tasks
    if collected['tasks']:
        collected['tasks'].unlink()
        
    # 7. Delete projects
    if collected['projects']:
        collected['projects'].unlink()
        
    # 8. Delete leads
    if collected['leads']:
        collected['leads'].unlink()
        
    # 9. Delete self
    if record.exists():
        record.unlink()


class CrmLeadCancelDelete(models.Model):
    _inherit = "crm.lead"

    def action_cpabooks_cancel_all_archive(self):
        self.ensure_one()
        _cpabooks_cancel_all_archive_core(self)
        return {
            'type': 'ir.actions.client',
            'tag': 'reload',
        }

    def action_cpabooks_cancel_all_delete(self):
        self.ensure_one()
        _cpabooks_cancel_all_delete_core(self)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'crm.lead',
            'view_mode': 'tree,kanban,form',
            'target': 'main',
        }


class ProjectTaskCancelDelete(models.Model):
    _inherit = "project.task"

    def action_cpabooks_cancel_all_archive(self):
        self.ensure_one()
        _cpabooks_cancel_all_archive_core(self)
        return {
            'type': 'ir.actions.client',
            'tag': 'reload',
        }

    def action_cpabooks_cancel_all_delete(self):
        self.ensure_one()
        _cpabooks_cancel_all_delete_core(self)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'project.task',
            'view_mode': 'tree,kanban,form',
            'target': 'main',
        }


class ErpServiceContractCancelDelete(models.Model):
    _inherit = "erp.service.contract"

    def action_cpabooks_cancel_all_archive(self):
        self.ensure_one()
        _cpabooks_cancel_all_archive_core(self)
        return {
            'type': 'ir.actions.client',
            'tag': 'reload',
        }

    def action_cpabooks_cancel_all_delete(self):
        self.ensure_one()
        _cpabooks_cancel_all_delete_core(self)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'erp.service.contract',
            'view_mode': 'tree,form',
            'target': 'main',
        }


class ErpServiceContractLineCancelDelete(models.Model):
    _inherit = "erp.service.contract.line"

    def action_cpabooks_cancel_all_archive(self):
        self.ensure_one()
        _cpabooks_cancel_all_archive_core(self)
        return {
            'type': 'ir.actions.client',
            'tag': 'reload',
        }

    def action_cpabooks_cancel_all_delete(self):
        self.ensure_one()
        _cpabooks_cancel_all_delete_core(self)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'erp.service.contract.line',
            'view_mode': 'tree,form',
            'target': 'main',
        }


class MailActivityCancelDelete(models.Model):
    _inherit = "mail.activity"

    def action_cpabooks_cancel_all_archive(self):
        self.ensure_one()
        _cpabooks_cancel_all_archive_core(self)
        return {
            'type': 'ir.actions.client',
            'tag': 'reload',
        }

    def action_cpabooks_cancel_all_delete(self):
        self.ensure_one()
        _cpabooks_cancel_all_delete_core(self)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mail.activity',
            'view_mode': 'tree,form',
            'target': 'main',
        }
