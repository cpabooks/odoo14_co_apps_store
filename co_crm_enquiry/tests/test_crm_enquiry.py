# -*- coding: utf-8 -*-
from datetime import date

from odoo import fields
from odoo.tests.common import SavepointCase, new_test_user, tagged

from ..hooks import post_init_hook


@tagged('post_install', '-at_install')
class TestCrmEnquiry(SavepointCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Lead = cls.env['crm.lead']
        cls.project = cls.env['project.project'].create({'name': 'Office Tower'})

    def test_numbers_are_unique_and_yearly(self):
        leads = self.Lead.create([{'name': 'A'}, {'name': 'B'}])
        year = fields.Date.today().year
        numbers = leads.mapped('enquiry_number')
        self.assertEqual(len(set(numbers)), 2)
        for number in numbers:
            self.assertRegex(number, r'^ENQ/%s/\d{5}$' % year)
        self.assertRegex(
            self.Lead._next_enquiry_number(sequence_date=date(2020, 5, 1)), r'^ENQ/2020/00001$')

    def test_copy_gets_new_number(self):
        lead = self.Lead.create({'name': 'A'})
        self.assertNotEqual(lead.copy().enquiry_number, lead.enquiry_number)

    def test_given_number_is_kept(self):
        lead = self.Lead.create({'name': 'A', 'enquiry_number': 'OLD-7'})
        self.assertEqual(lead.enquiry_number, 'OLD-7')

    def test_only_manager_edits_number(self):
        user = new_test_user(self.env, 'enq_user', groups='sales_team.group_sale_salesman_all_leads')
        manager = new_test_user(self.env, 'enq_manager', groups='sales_team.group_sale_manager')
        lead = self.Lead.with_user(user).create({'name': 'A'})
        self.assertNotEqual(lead.enquiry_number, 'New')
        self.assertFalse(lead.can_edit_enquiry_number)
        self.assertTrue(lead.with_user(manager).can_edit_enquiry_number)

    def test_company_can_have_its_own_sequence(self):
        company = self.env['res.company'].create({'name': 'Second Company'})
        self.env['ir.sequence'].create({
            'name': 'Second', 'code': 'cpabooks.crm.enquiry', 'prefix': 'SEC/',
            'padding': 3, 'company_id': company.id})
        lead = self.Lead.create({'name': 'A', 'company_id': company.id})
        self.assertEqual(lead.enquiry_number, 'SEC/001')
        self.assertRegex(self.Lead.create({'name': 'B'}).enquiry_number, r'^ENQ/')

    def test_company_details_filled(self):
        partner = self.env['res.partner'].create({
            'name': 'Skyline', 'is_company': True, 'street': 'Road 1', 'city': 'Dubai',
            'country_id': self.env.ref('base.ae').id, 'lang': 'en_US'})
        lead = self.Lead.new({'name': 'A', 'consultant_company_name': partner.id,
                              'client_company_name': partner.id})
        lead._onchange_consultant_company_name()
        lead._onchange_client_company_name()
        for prefix in ('consultant', 'client'):
            self.assertEqual(lead[prefix + '_street'], 'Road 1')
            self.assertEqual(lead[prefix + '_country_id'], self.env.ref('base.ae'))
            self.assertEqual(lead[prefix + '_lang_id'].code, 'en_US')

    def test_project_amount(self):
        leads = self.Lead.create([
            {'name': 'A', 'project_id': self.project.id, 'expected_revenue': 100},
            {'name': 'B', 'project_id': self.project.id, 'expected_revenue': 50}])
        self.assertEqual(self.project.crm_amount, 150)
        leads[1].active = False
        self.project.invalidate_cache()
        self.assertEqual(self.project.crm_amount, 100)

    def test_project_user_without_sales_access(self):
        user = new_test_user(self.env, 'enq_project', groups='project.group_project_manager')
        view = self.env['project.project'].with_user(user).fields_view_get(
            view_id=self.env.ref('project.edit_project').id, view_type='form')
        self.assertNotIn('crm_amount', view['fields'])
        self.assertTrue(self.project.with_user(user).read(['name']))

    def test_quotation_shows_number(self):
        partner = self.env['res.partner'].create({'name': 'Client'})
        lead = self.Lead.create({'name': 'A', 'type': 'opportunity', 'partner_id': partner.id})
        order = self.env['sale.order'].create({
            'partner_id': partner.id, 'opportunity_id': lead.id})
        self.assertEqual(order.enquiry_number, lead.enquiry_number)

    def test_install_hook_numbers_old_leads(self):
        lead = self.Lead.create({'name': 'Old lead'})
        self.Lead.flush()
        self.env.cr.execute(
            "UPDATE crm_lead SET enquiry_number = 'New', create_date = '2021-03-04 08:00:00' "
            "WHERE id = %s", [lead.id])
        self.Lead.invalidate_cache()
        post_init_hook(self.env.cr, self.env.registry)
        self.Lead.invalidate_cache()
        self.assertRegex(lead.enquiry_number, r'^ENQ/2021/\d{5}$')
        self.assertEqual(lead.crm_date, date(2021, 3, 4))
        self.assertFalse(lead.next_action_date)
