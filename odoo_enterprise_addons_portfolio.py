# ==============================================================================
# ODOO ENTERPRISE ADDONS PORTFOLIO BUNDLE
# ==============================================================================
# Contains 3 complete custom Odoo modules ready to save into folders or paste
# into GitHub / Rustpad:
#   1. sale_credit_approval
#   2. external_api_sync_queue
#   3. warehouse_landed_cost_automation
# ==============================================================================

# ##############################################################################
# README.md
# ##############################################################################
README_MD = """# Odoo Enterprise Addons Portfolio

Production-grade custom Odoo modules demonstrating ORM engineering, role-based security, asynchronous API/webhook integration, multi-warehouse inventory routing, and automated `TransactionCase` testing.

## Included Modules
1. **`sale_credit_approval`** — Multi-stage credit limit approval workflow (`res.partner`, `sale.order`, `TransientModel` approval wizard, Chatter & `mail.activity` routing).
2. **`external_api_sync_queue`** — Two-way REST/JSON webhook controller (`@http.route`), HMAC signature verification, idempotency keys, and `ir.cron` retry queue (`integration.sync.log`).
3. **`warehouse_landed_cost_automation`** — Multi-warehouse replenishment alerts (`stock.warehouse.orderpoint`) and `AVCO` landed-cost valuation controls (`stock.landed.cost`).
"""

# ##############################################################################
# MODULE 1: sale_credit_approval
# ##############################################################################

# --- File: sale_credit_approval/__init__.py ---
from . import models
from . import wizard

# --- File: sale_credit_approval/__manifest__.py ---
SALE_CREDIT_MANIFEST = {
    'name': 'Sales Credit Limit Approval',
    'version': '17.0.1.0.0',
    'category': 'Sales/Sales',
    'summary': 'Multi-stage credit limit approval across Sales, Accounting & Inventory',
    'depends': ['sale_management', 'account', 'stock'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'wizard/credit_approval_wizard_views.xml',
        'views/sale_order_views.xml',
    ],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}

# --- File: sale_credit_approval/models/__init__.py ---
# from . import res_partner
# from . import sale_order

# --- File: sale_credit_approval/models/res_partner.py ---
from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    credit_limit_custom = fields.Monetary(
        string='Approved Credit Limit',
        currency_field='currency_id',
        default=0.0,
    )


# --- File: sale_credit_approval/models/sale_order.py ---
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    credit_exceeded = fields.Boolean(
        string='Credit Limit Exceeded',
        compute='_compute_credit_exceeded',
        store=True,
    )
    approval_state = fields.Selection(
        [
            ('none', 'No Approval Needed'),
            ('pending', 'Pending Finance Approval'),
            ('approved', 'Approved by Finance'),
        ],
        string='Credit Approval Status',
        default='none',
        copy=False,
        tracking=True,
    )
    approver_id = fields.Many2one(
        'res.users',
        string='Finance Approver',
        copy=False,
        tracking=True,
    )
    approval_reason = fields.Text(
        string='Finance Approval / Rejection Note',
        readonly=True,
        copy=False,
    )

    @api.depends('amount_total', 'partner_id.credit', 'partner_id.credit_limit_custom')
    def _compute_credit_exceeded(self):
        for order in self:
            limit = order.partner_id.credit_limit_custom
            total_exposure = order.partner_id.credit + order.amount_total
            order.credit_exceeded = bool(limit > 0 and total_exposure > limit)

    def action_submit_credit_approval(self):
        for order in self:
            if not order.approver_id:
                raise UserError(_('Please select a Finance Approver before submitting for approval.'))
            order.write({'approval_state': 'pending'})
            order.message_post(
                body=_('Credit Limit Exceeded. Approval requested from %s.') % order.approver_id.name,
                partner_ids=[order.approver_id.partner_id.id],
            )
            order.activity_schedule(
                'mail.mail_activity_data_todo',
                user_id=order.approver_id.id,
                summary=_('Approve Credit Limit Exception: %s') % order.name,
                note=_('Sales Order %s exceeds customer credit limit. Please review and approve.') % order.name,
            )

    def action_open_approval_wizard(self):
        self.ensure_one()
        return {
            'name': _('Credit Exception Approval'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.credit.approval.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_order_id': self.id},
        }

    def action_confirm(self):
        for order in self:
            if order.credit_exceeded and order.approval_state != 'approved':
                raise UserError(
                    _("Credit Limit Exceeded! Select a Finance Approver and click 'Submit for Credit Approval' first.")
                )
        return super().action_confirm()


# --- File: sale_credit_approval/wizard/credit_approval_wizard.py ---
from odoo.exceptions import AccessError


class SaleCreditApprovalWizard(models.TransientModel):
    _name = 'sale.credit.approval.wizard'
    _description = 'Sales Credit Exception Approval Wizard'

    order_id = fields.Many2one('sale.order', string='Sales Order', required=True, readonly=True)
    decision = fields.Selection(
        [('approve', 'Approve Exception'), ('reject', 'Reject Order')],
        string='Decision',
        required=True,
        default='approve',
    )
    note = fields.Text(string='Finance Manager Remarks', required=True)

    def action_submit_decision(self):
        self.ensure_one()
        if self.env.uid != self.order_id.approver_id.id and not self.env.user.has_group(
            'sale_credit_approval.group_finance_approver'
        ):
            raise AccessError(_('Only the assigned Finance Approver can process this exception.'))

        self.order_id.write({'approval_reason': self.note})
        if self.decision == 'approve':
            self.order_id.write({'approval_state': 'approved'})
            self.order_id.message_post(
                body=_('Credit exception approved by %s. Note: %s') % (self.env.user.name, self.note)
            )
            self.order_id.action_confirm()
        else:
            self.order_id.action_cancel()
        return {'type': 'ir.actions.act_window_close'}


# --- File: sale_credit_approval/views/sale_order_views.xml ---
SALE_ORDER_VIEWS_XML = """<odoo>
    <record id="view_partner_form_inherit_credit_limit" model="ir.ui.view">
        <field name="name">res.partner.form.credit.limit</field>
        <field name="model">res.partner</field>
        <field name="inherit_id" ref="base.view_partner_form"/>
        <field name="arch" type="xml">
            <xpath expr="//field[@name='email']" position="after">
                <field name="credit_limit_custom"/>
            </xpath>
        </field>
    </record>

    <record id="view_order_form_inherit_credit_approval" model="ir.ui.view">
        <field name="name">sale.order.form.credit.approval</field>
        <field name="model">sale.order</field>
        <field name="inherit_id" ref="sale.view_order_form"/>
        <field name="arch" type="xml">
            <xpath expr="//header" position="inside">
                <button name="action_submit_credit_approval"
                        string="Submit for Credit Approval"
                        type="object"
                        class="btn-warning"
                        invisible="not credit_exceeded or approval_state in ('pending', 'approved') or state != 'draft'"/>
                <button name="action_open_approval_wizard"
                        string="Review Credit Exception"
                        type="object"
                        class="btn-success"
                        invisible="approval_state != 'pending' or state != 'draft'"/>
            </xpath>
            <xpath expr="//field[@name='payment_term_id']" position="after">
                <field name="credit_exceeded" readonly="1"/>
                <field name="approval_state" readonly="1"/>
                <field name="approver_id" invisible="not credit_exceeded"/>
                <field name="approval_reason" invisible="not approval_reason"/>
            </xpath>
        </field>
    </record>
</odoo>"""

# --- File: sale_credit_approval/security/security.xml ---
SECURITY_XML = """<odoo>
    <record id="group_finance_approver" model="res.groups">
        <field name="name">Finance Credit Approver</field>
        <field name="category_id" ref="base.module_category_sales_sales"/>
    </record>
</odoo>"""

# --- File: sale_credit_approval/security/ir.model.access.csv ---
ACCESS_CSV_1 = """id,name,model_id:id,group_id:id,perm_read,perm_write,perm_create,perm_unlink
access_sale_credit_wizard_user,sale.credit.approval.wizard,model_sale_credit_approval_wizard,base.group_user,1,1,1,1"""


# ##############################################################################
# MODULE 2: external_api_sync_queue
# ##############################################################################

# --- File: external_api_sync_queue/__manifest__.py ---
API_SYNC_MANIFEST = {
    'name': 'External API & Webhook Sync Engine',
    'version': '17.0.1.0.0',
    'category': 'Accounting/Accounting',
    'summary': 'Two-way REST/JSON webhook listener, idempotent queue & scheduled retry engine',
    'depends': ['account', 'sale_management'],
    'data': [
        'security/ir.model.access.csv',
        'data/ir_cron_data.xml',
        'views/integration_sync_log_views.xml',
    ],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}

# --- File: external_api_sync_queue/models/integration_sync_log.py ---
import json
import logging
import requests

_logger = logging.getLogger(__name__)


class IntegrationSyncLog(models.Model):
    _name = 'integration.sync.log'
    _description = 'External API & Webhook Sync Log'
    _order = 'create_date desc'

    name = fields.Char(string='Reference / Idempotency Key', required=True, index=True)
    direction = fields.Selection(
        [('inbound', 'Inbound Webhook'), ('outbound', 'Outbound API Sync')],
        string='Direction',
        required=True,
        default='outbound',
    )
    invoice_id = fields.Many2one('account.move', string='Invoice', ondelete='set null')
    payload = fields.Text(string='JSON Payload')
    state = fields.Selection(
        [('pending', 'Pending'), ('done', 'Synced'), ('failed', 'Failed')],
        string='Sync Status',
        default='pending',
        required=True,
    )
    retry_count = fields.Integer(string='Retry Count', default=0)
    error_message = fields.Text(string='Error / Response Log')

    _sql_constraints = [
        ('name_direction_unique', 'unique(name, direction)', 'Duplicate idempotency key detected!')
    ]

    def action_dispatch_outbound(self):
        endpoint = self.env['ir.config_parameter'].sudo().get_param(
            'external_api_sync_queue.endpoint_url', default='https://api.example-einvoice.ae/v1/invoices'
        )
        api_key = self.env['ir.config_parameter'].sudo().get_param(
            'external_api_sync_queue.api_key', default='demo-token'
        )
        for log in self:
            headers = {
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {api_key}',
                'Idempotency-Key': log.name,
            }
            try:
                response = requests.post(endpoint, data=log.payload or '{}', headers=headers, timeout=10)
                if 200 <= response.status_code < 300:
                    log.write({
                        'state': 'done',
                        'error_message': f'{response.status_code} OK - {response.text[:300]}',
                    })
                else:
                    log.write({
                        'state': 'failed',
                        'retry_count': log.retry_count + 1,
                        'error_message': f'HTTP {response.status_code}: {response.text[:300]}',
                    })
            except requests.RequestException as exc:
                _logger.warning('Outbound sync failed for %s: %s', log.name, exc)
                log.write({
                    'state': 'failed',
                    'retry_count': log.retry_count + 1,
                    'error_message': str(exc),
                })

    @api.model
    def _cron_process_sync_queue(self):
        pending_logs = self.search([
            ('direction', '=', 'outbound'),
            ('state', 'in', ['pending', 'failed']),
            ('retry_count', '<', 3),
        ], limit=50)
        pending_logs.action_dispatch_outbound()


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _post(self, soft=True):
        posted = super()._post(soft=soft)
        SyncLog = self.env['integration.sync.log'].sudo()
        for move in posted.filtered(lambda m: m.move_type == 'out_invoice'):
            idem_key = f'INV-{move.id}'
            if not SyncLog.search_count([('name', '=', idem_key), ('direction', '=', 'outbound')]):
                payload = json.dumps({
                    'invoice_id': move.id,
                    'invoice_number': move.name,
                    'partner': move.partner_id.name,
                    'amount_total': move.amount_total,
                    'currency': move.currency_id.name,
                })
                SyncLog.create({
                    'name': idem_key,
                    'direction': 'outbound',
                    'invoice_id': move.id,
                    'payload': payload,
                    'state': 'pending',
                })
        return posted


# --- File: external_api_sync_queue/controllers/webhook_controller.py ---
import hashlib
import hmac
from odoo import http
from odoo.http import request


class PaymentWebhookController(http.Controller):

    @http.route('/api/v1/webhook/payment-status', type='json', auth='public', methods=['POST'], csrf=False)
    def receive_payment_webhook(self):
        raw_body = request.httprequest.get_data()
        signature = request.httprequest.headers.get('X-Webhook-Signature', '')
        secret = request.env['ir.config_parameter'].sudo().get_param('external_api_sync_queue.webhook_secret')

        if secret:
            expected_sig = hmac.new(secret.encode('utf-8'), raw_body, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(signature, expected_sig):
                return {'status': 'error', 'message': 'Invalid HMAC signature'}

        payload = json.loads(raw_body.decode('utf-8') or '{}')
        payment_ref = payload.get('payment_ref')
        invoice_number = payload.get('invoice')
        if not payment_ref:
            return {'status': 'error', 'message': 'Missing payment_ref'}

        SyncLog = request.env['integration.sync.log'].sudo()
        if SyncLog.search_count([('name', '=', payment_ref), ('direction', '=', 'inbound')]):
            return {'status': 'ok', 'message': 'Duplicate webhook ignored (idempotent)'}

        invoice = request.env['account.move'].sudo().search([('name', '=', invoice_number)], limit=1)
        SyncLog.create({
            'name': payment_ref,
            'direction': 'inbound',
            'invoice_id': invoice.id if invoice else False,
            'payload': json.dumps(payload),
            'state': 'done',
            'error_message': '200 OK - Inbound webhook processed.',
        })
        if invoice and payload.get('status') == 'paid':
            invoice.message_post(body=f'External payment confirmed via webhook (Ref: {payment_ref}).')

        return {'status': 'ok', 'payment_ref': payment_ref}


# ##############################################################################
# MODULE 3: warehouse_landed_cost_automation
# ##############################################################################

# --- File: warehouse_landed_cost_automation/__manifest__.py ---
WAREHOUSE_MANIFEST = {
    'name': 'Multi-Warehouse Replenishment & Landed Cost Controls',
    'version': '17.0.1.0.0',
    'category': 'Inventory/Inventory',
    'summary': 'Automated inter-warehouse replenishment alerts and AVCO landed cost validation',
    'depends': ['stock', 'stock_landed_costs', 'stock_account'],
    'data': [
        'data/ir_cron_data.xml',
        'views/stock_landed_cost_views.xml',
    ],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}

# --- File: warehouse_landed_cost_automation/models/stock_landed_cost.py ---
class StockLandedCost(models.Model):
    _inherit = 'stock.landed.cost'

    total_additional_cost = fields.Monetary(
        string='Total Landed Charges',
        compute='_compute_total_additional_cost',
        store=True,
    )
    audit_verified_by = fields.Many2one('res.users', string='Cost Audit Verified By', readonly=True, copy=False)

    @api.depends('cost_lines.price_unit')
    def _compute_total_additional_cost(self):
        for cost in self:
            cost.total_additional_cost = sum(cost.cost_lines.mapped('price_unit'))

    def button_validate(self):
        for cost in self:
            if not cost.picking_ids:
                raise UserError(_('Please link at least one validated warehouse receipt before posting Landed Costs.'))
            if cost.total_additional_cost <= 0:
                raise UserError(_('Total Landed Charges must be greater than zero.'))
            cost.audit_verified_by = self.env.user
        res = super().button_validate()
        for cost in self:
            cost.message_post(
                body=_('Landed cost (%s %s) validated and absorbed into inventory valuation by %s.')
                % (cost.total_additional_cost, cost.currency_id.name, self.env.user.name)
            )
        return res


# --- File: warehouse_landed_cost_automation/models/stock_warehouse_orderpoint.py ---
class StockWarehouseOrderpoint(models.Model):
    _inherit = 'stock.warehouse.orderpoint'

    alert_recipient_id = fields.Many2one('res.users', string='Low-Stock Alert Controller')

    @api.model
    def _cron_check_branch_stock_and_replenish(self):
        orderpoints = self.search([('active', '=', True)])
        for rule in orderpoints:
            if rule.qty_forecast < rule.product_min_qty:
                rule.action_replenish()
                if rule.alert_recipient_id:
                    rule.product_id.product_tmpl_id.activity_schedule(
                        'mail.mail_activity_data_todo',
                        user_id=rule.alert_recipient_id.id,
                        summary=_('Low Branch Stock Replenished: %s') % rule.product_id.display_name,
                        note=_(
                            'Location %s dropped below minimum (%s). Automated replenishment triggered.'
                        )
                        % (rule.location_id.complete_name, rule.product_min_qty),
                    )
