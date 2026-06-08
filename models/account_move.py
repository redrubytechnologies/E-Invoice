# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

import json

from odoo import api, fields, models, _
from odoo.exceptions import UserError
import base64
import os
from urllib import request
from jinja2 import Environment, FileSystemLoader
from weasyprint import HTML
from odoo import models, fields, api, _
from odoo.http import request
import logging
import math
_logger = logging.getLogger(__name__)


class AccountMove(models.Model):
    _inherit = "account.move"

    l10n_in_edi_cancel_reason = fields.Selection(selection=[
        ("1", "Duplicate"),
        ("2", "Data Entry Mistake"),
        ("3", "Order Cancelled"),
        ("4", "Others"),
        ], string="Cancel reason", copy=False)
    l10n_in_edi_cancel_remarks = fields.Char("Cancel remarks", copy=False)
    l10n_in_edi_show_cancel = fields.Boolean(compute="_compute_l10n_in_edi_show_cancel", string="E-invoice(IN) is sent?")

    invoice_type = fields.Selection([
    ('customer', 'Customer'),
    ('consignee', 'Consignee'),
    ], string="Invoice Type")

    consignee_address_id = fields.Many2one(
        'res.partner',
        string="Consignee Address",
        # domain="[('parent_id', '=', partner_id), ('type', '=', 'delivery')]",
        domain="[('commercial_partner_id', '=', commercial_partner_id)]",
    )

    address_comparison = fields.Selection([
        ('same', 'Customer and Consignee GST are same'),
        ('different', 'Customer and Consignee GST are different'),
    ], compute='_compute_address_comparison', store=False)


    @api.depends('edi_document_ids')
    def _compute_l10n_in_edi_show_cancel(self):
        for invoice in self:
            invoice.l10n_in_edi_show_cancel = bool(invoice.edi_document_ids.filtered(
                lambda i: i.edi_format_id.code == "in_einvoice_1_03"
                and i.state in ("sent", "to_cancel", "cancelled")
            ))

    def button_cancel_posted_moves(self):
        """Mark the edi.document related to this move to be canceled."""
        reason_and_remarks_not_set = self.env["account.move"]
        for move in self:
            send_l10n_in_edi = move.edi_document_ids.filtered(lambda doc: doc.edi_format_id.code == "in_einvoice_1_03")
            # check submitted E-invoice does not have reason and remarks
            # because it's needed to cancel E-invoice
            if send_l10n_in_edi and (not move.l10n_in_edi_cancel_reason or not move.l10n_in_edi_cancel_remarks):
                reason_and_remarks_not_set += move
        if reason_and_remarks_not_set:
            raise UserError(_(
                "To cancel E-invoice set cancel reason and remarks at Other info tab in invoices: \n%s",
                ("\n".join(reason_and_remarks_not_set.mapped("name"))),
            ))
        return super().button_cancel_posted_moves()

    def _get_l10n_in_edi_response_json(self):
        self.ensure_one()
        l10n_in_edi = self.edi_document_ids.filtered(lambda i: i.edi_format_id.code == "in_einvoice_1_03"
            and i.state in ("sent", "to_cancel"))
        if l10n_in_edi:
            return json.loads(l10n_in_edi.sudo().attachment_id.raw.decode("utf-8"))
        else:
            return {}

    @api.model
    def _l10n_in_edi_is_managing_invoice_negative_lines_allowed(self):
        """ Negative lines are not allowed by the Indian government making some features unavailable like sale_coupon
        or global discounts. This method allows odoo to distribute the negative discount lines to each others lines
        with same HSN code making such features available even for Indian people.
        :return: True if odoo needs to distribute the negative discount lines, False otherwise.
        """
        param_name = 'l10n_in_edi.manage_invoice_negative_lines'
        return bool(self.env['ir.config_parameter'].sudo().get_param(param_name))

    def _can_force_cancel(self):
        # OVERRIDE
        self.ensure_one()
        return any(document.edi_format_id.code == 'in_einvoice_1_03' and document.state == 'to_cancel' for document in self.edi_document_ids) or super()._can_force_cancel()


    @api.depends('partner_id', 'consignee_address_id')
    def _compute_address_comparison(self):
        for move in self:
            customer_gst = move.partner_id.vat
            consignee_gst = move.consignee_address_id.vat
            if customer_gst and consignee_gst:
                if customer_gst.strip().upper() == consignee_gst.strip().upper():
                    move.address_comparison = 'same'
                else:
                    move.address_comparison = 'different'
            else:
                move.address_comparison = False

    selected_dc_id = fields.Many2one(
        'stock.picking',
        string="Select DC Number",
        domain="[('picking_type_code', '=', 'outgoing'), ('state', '=', 'done')]"
    )
    work_order_id = fields.Many2one(
        'sale.order',
        string="Work Order",
        domain="[('state', 'in', ['sale', 'done'])]"
    )
    work_order_type = fields.Selection(
        [('elcot', 'ELCOT Order'), ('others', 'Direct Order')],
        related='work_order_id.order_type',
        string="Order Type",
        store=True,
        readonly=True,
    )
    po_number = fields.Char(
    string="PO Number",
    related='work_order_id.client_order_ref',
    store=True
    )

    po_date = fields.Date(
        string="PO Date",
        related='work_order_id.po_issue_date',
        store=True
    )
    submitted_to_customer = fields.Selection([
        ('yes', 'Yes'),
        ('no', 'No'),
    ], string="Submitted to Customer")
    submitted_date = fields.Date(string="Submitted Date")
    delivery_ids = fields.Many2many(
        'stock.picking',
        string="Related Deliveries",
        domain="[('picking_type_code', '=', 'outgoing'), ('state', '=', 'done')]"
    )
    dc_consignee_partner_ids = fields.Many2many(
        'res.partner',
        compute='_compute_dc_consignee_partner_ids',
        string='DC Delivery Partners',
    )

    item_delivery_ids = fields.One2many(
        'stock.picking.item.line',
        compute='_compute_item_delivery_ids',
        inverse='_inverse_item_delivery_ids',
        string="Delivery Items",
        store=False,
        search='_search_item_delivery_ids',
    )

    # ============================================================
    # PURCHASE BILL FIELDS
    # ============================================================
    selected_po_id = fields.Many2one(
        'purchase.order',
        string="Select PO Number",
        domain="[('state', 'in', ['purchase', 'done'])]",
        copy=False,
    )

    po_work_order_ids = fields.Many2many(
        'sale.order',
        'account_move_po_work_order_rel',
        'move_id',
        'sale_id',
        compute='_compute_po_work_order_ids',
        string="Work Orders",
    )

    @api.depends('selected_po_id')
    def _compute_po_work_order_ids(self):
        for move in self:
            move.po_work_order_ids = move.selected_po_id.work_order_no if move.selected_po_id else self.env['sale.order']

    @api.onchange('selected_po_id')
    def _onchange_selected_po_id(self):
        if not self.selected_po_id:
            return
        po = self.selected_po_id
        self.partner_id = po.partner_id
        lines = []
        for line in po.order_line.filtered(lambda l: not l.display_type):
            account = (
                line.product_id.property_account_expense_id
                or line.product_id.categ_id.property_account_expense_categ_id
            )
            lines.append((0, 0, {
                'product_id': line.product_id.id,
                'name': line.name,
                'quantity': line.product_qty,
                'product_uom_id': line.product_uom.id,
                'price_unit': line.price_unit,
                'account_id': account.id if account else False,
                'tax_ids': [(6, 0, line.taxes_id.ids)],
                'purchase_line_id': line.id,
            }))
        self.invoice_line_ids = [(5, 0, 0)] + lines

    def _search_item_delivery_ids(self, operator, value):
        """Allow searching account.move by item_delivery_ids via picking_id."""
        item_lines = self.env['stock.picking.item.line'].search([('id', operator, value)])
        picking_ids = item_lines.mapped('picking_id').ids
        if not picking_ids:
            return [('id', '=', False)]
        return [('delivery_ids', 'in', picking_ids)]
    @api.depends('delivery_ids', 'delivery_ids.partner_id')
    def _compute_dc_consignee_partner_ids(self):
        for move in self:
            move.dc_consignee_partner_ids = move.delivery_ids.mapped('partner_id')

    def _get_dc_partner(self):
        """Return delivery partner: from selected_dc_id, or single delivery_ids DC."""
        if self.selected_dc_id:
            return self.selected_dc_id.partner_id
        dc_partners = self.delivery_ids.mapped('partner_id')
        return dc_partners[0] if len(dc_partners) == 1 else False

    def _get_billing_partner(self):
        """Return billing partner from work_order → DC sale order → commercial parent fallback.

        When in consignee mode partner_id is the consignee address. Using
        commercial_partner_id walks up the hierarchy to the invoicing company,
        so switching back to customer mode always gives the correct billing party.
        """
        if self.work_order_id:
            return self.work_order_id.partner_id
        # Fallback: get sale order from any linked DC
        for dc in self.delivery_ids:
            sale = dc.sale_id or dc.sale_order_id
            if sale and sale.partner_id:
                return sale.partner_id
        # Last resort: climb to the commercial (invoicing) partner to avoid
        # returning a consignee address that was temporarily stored in partner_id.
        return self.partner_id.commercial_partner_id or self.partner_id

    @api.onchange('invoice_type')
    def _onchange_invoice_type(self):
        dc_partner = self._get_dc_partner()
        if self.invoice_type == 'consignee':
            if dc_partner:
                # Set partner_id FIRST so consignee cascade does not override it
                self.partner_id = dc_partner
                self.consignee_address_id = dc_partner
        elif self.invoice_type == 'customer':
            # Set billing partner FIRST before touching consignee
            billing = self._get_billing_partner()
            if billing:
                self.partner_id = billing
            self.consignee_address_id = dc_partner or False

    @api.onchange('selected_dc_id')
    def _onchange_selected_dc_id(self):
        """ When DC is selected, auto-populate work_order_id, partner_id and partner_shipping_id """
        if self.selected_dc_id:
            sale_order = self.selected_dc_id.sale_id or self.selected_dc_id.sale_order_id
            if sale_order:
                self.work_order_id = sale_order
                self.partner_id = sale_order.partner_id
            else:
                raise UserError("No related Work Order found for this DC.")

            # Update partner_shipping_id from selected DC
            self.partner_shipping_id = self.selected_dc_id.partner_id

            # Always fill consignee from DC delivery address
            self.consignee_address_id = self.selected_dc_id.partner_id
            # For consignee-type invoices, also replace partner_id with consignee
            if self.invoice_type == 'consignee':
                self.partner_id = self.selected_dc_id.partner_id

    @api.depends('delivery_ids')
    def _compute_item_delivery_ids(self):
        for move in self:
            if move.delivery_ids:
                move.item_delivery_ids = self.env['stock.picking.item.line'].search([
                    # ('picking_id', 'in', move.delivery_ids.ids)
                    ('picking_id', 'in', move.delivery_ids.ids),
                    ('order_qty', '>', 0),
                ])
            else:
                move.item_delivery_ids = False
    def _inverse_item_delivery_ids(self):
        # Optional: implement if manual editing and saving is needed
        pass
    @api.onchange('work_order_id')
    def _onchange_work_order_id(self):
        if self.work_order_id:
            self.partner_id = self.work_order_id.partner_id
            # self.delivery_ids = self.env['stock.picking'].search([
            #     ('sale_order_id', '=', self.work_order_id.id),
            #     ('state', '=', 'done'),
            #     ('picking_type_code', '=', 'outgoing'),
            # ])
            # self._fetch_delivery_products()

    @api.onchange('delivery_ids')
    def _onchange_delivery_ids(self):
        if self.delivery_ids:
            self._fetch_delivery_products()
            dc_partners = self.delivery_ids.mapped('partner_id')
            if len(dc_partners) == 1:
                # Single DC: auto-fill consignee address
                self.consignee_address_id = dc_partners[0]
                if self.invoice_type == 'consignee':
                    self.partner_id = dc_partners[0]
            else:
                # Multiple DCs: clear consignee so user picks from the DC partners dropdown
                self.consignee_address_id = False
            if self.consignee_address_id:
                self.partner_shipping_id = self.consignee_address_id
        else:
            self.invoice_line_ids = [(5, 0, 0)]
            self.item_delivery_ids = False
            self.consignee_address_id = False

    @api.onchange('consignee_address_id')
    def _onchange_consignee_address_id(self):
        """Keep partner_shipping_id in sync with consignee_address_id.
        For consignee-type invoices, also replace the Customer (partner_id)."""
        if self.consignee_address_id:
            if self.delivery_ids:
                self.partner_shipping_id = self.consignee_address_id
            if self.invoice_type == 'consignee':
                self.partner_id = self.consignee_address_id

    @api.depends('partner_id', 'partner_shipping_id', 'company_id', 'delivery_ids',
                 'consignee_address_id', 'invoice_type')
    def _compute_l10n_in_state_id(self):
        """Place of Supply logic:
        - consignee invoice_type  → use consignee_address_id state
        - customer invoice_type   → use standard Odoo logic (partner_id / partner_shipping_id)
        """
        consignee_moves = self.filtered(
            lambda m: m.invoice_type == 'consignee'
            and m.delivery_ids
            and m.consignee_address_id
            and m.consignee_address_id.state_id
            and m.country_code == 'IN'
            and m.journal_id.type == 'sale'
        )
        for move in consignee_moves:
            state = move.consignee_address_id.state_id
            if state.country_id.code == 'IN':
                move.l10n_in_state_id = state
            else:
                move.l10n_in_state_id = self.env.ref(
                    'l10n_in.state_in_oc', raise_if_not_found=False
                )
        remaining = self - consignee_moves
        if remaining:
            super(AccountMove, remaining)._compute_l10n_in_state_id()



    # def _fetch_delivery_products(self):
    #     for invoice in self:
    #         if not invoice.delivery_ids:
    #             raise UserError("No deliveries found for the selected work order.")

    #         consolidated_lines = {}
    #         for picking in invoice.delivery_ids:
    #             for move_line in picking.move_ids_without_package:
    #                 product = move_line.product_id
    #                 qty = move_line.product_uom_qty

    #                 if product.id in consolidated_lines:
    #                     consolidated_lines[product.id]['quantity'] += qty
    #                 else:
    #                     consolidated_lines[product.id] = {
    #                         'product_id': product.id,
    #                         'quantity': qty,
    #                         'name': product.name,
    #                         'price_unit': product.lst_price,
    #                         'account_id': product.property_account_income_id.id or
    #                                      product.categ_id.property_account_income_categ_id.id,
    #                     }

    #         # Clear and prepare new invoice lines
    #         invoice.invoice_line_ids = [(5, 0, 0)]
    #         invoice.invoice_line_ids = [(0, 0, vals) for vals in consolidated_lines.values()]
    
    def _fetch_delivery_products(self):
        if self.env.context.get('_fetching_delivery_products'):
            return
        self = self.with_context(_fetching_delivery_products=True)
        for invoice in self:
            if not invoice.delivery_ids:
                continue
            consolidated_lines = {}
            for picking in invoice.delivery_ids:
                for move_line in picking.move_ids_without_package:
                    product = move_line.product_id
                    if not product:
                        continue
                    # qty = move_line.product_uom_qty
                    if move_line.state == 'cancel':
                        continue
                    qty = move_line.quantity
                    if not qty:
                        continue
                    price_unit = move_line.price_unit or product.lst_price
                    account = (
                        product.property_account_income_id
                        or product.categ_id.property_account_income_categ_id
                    )
                    key = (product.id, move_line.item_details_id.id if move_line.item_details_id else product.id)
                    if key in consolidated_lines:
                        consolidated_lines[key]['quantity'] += qty
                    else:
                        # consolidated_lines[key] = {
                        #     'product_id': product.id,
                        #     'quantity': qty,
                        #     'name': move_line.name or product.name,
                        #     'price_unit': price_unit,
                        #     'account_id': account.id if account else False,
                        #     'tax_ids': [(6, 0, move_line.tax_id.ids)],
                        # }
                        # Get tax from item_line_ids first, fallback to stock move tax
                        item_line = None
                        if move_line.item_details_id:
                            item_line = move_line.picking_id.item_line_ids.filtered(
                                lambda il: il.item_details_id == move_line.item_details_id
                            )[:1]
                        tax_ids = (item_line.tax_id if item_line else move_line.tax_id).ids

                        consolidated_lines[key] = {
                            'product_id': product.id,
                            'quantity': qty,
                            'name': move_line.name or product.name,
                            'price_unit': price_unit,
                            'account_id': account.id if account else False,
                            'tax_ids': [(6, 0, tax_ids)],
                        }
            invoice.invoice_line_ids = [(5, 0, 0)]
            invoice.invoice_line_ids = [(0, 0, vals) for vals in consolidated_lines.values()]


# soundharya
    enable_round_off = fields.Boolean(string="Round Off", default=False)
    round_off_amount = fields.Monetary(
        string='Rounded Total Amount',
        compute='_compute_round_off_amount',
        currency_field='currency_id',
        store=True
    )

    @api.depends('item_delivery_ids.price_subtotal', 'item_delivery_ids.price_tax', 'enable_round_off')
    def _compute_round_off_amount(self):
        for move in self:
            if move.enable_round_off:
                lines = move.item_delivery_ids.filtered(lambda l: not l.display_type)
                total = sum(lines.mapped('price_subtotal')) + sum(lines.mapped('price_tax'))
                move.round_off_amount = math.floor(total + 0.5)
            else:
                move.round_off_amount = 0.0
# end
    # Tax & Total Computation
    item_untaxed_amount = fields.Monetary(
        string='Item Untaxed Amount',
        compute='_compute_item_amounts',
        currency_field='currency_id',
        store=True
    )
    item_tax_amount = fields.Monetary(
        string='Item Tax Amount',
        compute='_compute_item_amounts',
        currency_field='currency_id',store=True
    )
    item_total_amount = fields.Monetary(
        string='Item Total Amount',
        compute='_compute_item_amounts',
        currency_field='currency_id',
        store=True
    )
    item_sgst_amount = fields.Monetary(
        string='SGST Amount',
        compute='_compute_item_tax_components',
        currency_field='currency_id',
        store=True
    )
    item_cgst_amount = fields.Monetary(
        string='CGST Amount',
        compute='_compute_item_tax_components',
        currency_field='currency_id',
        store=True
    )
    item_igst_amount = fields.Monetary(
        string='IGST Amount',
        compute='_compute_item_tax_components',
        currency_field='currency_id',
        store=True
    )

    # @api.depends('item_delivery_ids.price_subtotal', 'item_delivery_ids.price_tax')
    # @api.depends(
    #     'delivery_ids',
    #     'delivery_ids.item_line_ids.price_subtotal',
    #     'delivery_ids.item_line_ids.price_tax',
    # )
    # def _compute_item_amounts(self):
    #     for move in self:
    #         # lines = move.item_delivery_ids.filtered(lambda l: not l.display_type)
    #         lines = move.delivery_ids.mapped('item_line_ids').filtered(lambda l: not l.display_type)
    #         move.item_untaxed_amount = sum(lines.mapped('price_subtotal'))
    #         move.item_tax_amount = sum(lines.mapped('price_tax'))
    #         # move.item_total_amount = move.item_untaxed_amount + move.item_tax_amount
    #         move.item_total_amount = move.item_untaxed_amount + move.item_tax_amount

    @api.depends(
        'delivery_ids',
        'delivery_ids.item_line_ids.price_subtotal',
        'delivery_ids.item_line_ids.price_tax',
    )
    def _compute_item_amounts(self):
        for move in self:
            lines = move.delivery_ids.mapped('item_line_ids').filtered(lambda l: not l.display_type)
            move.item_untaxed_amount = sum(lines.mapped('price_subtotal'))
            move.item_tax_amount = sum(lines.mapped('price_tax'))
            move.item_total_amount = move.item_untaxed_amount + move.item_tax_amount

    # @api.depends('item_delivery_ids.tax_id', 'item_delivery_ids.price_tax')
    @api.depends(
        'delivery_ids',
        'delivery_ids.item_line_ids.tax_id',
        'delivery_ids.item_line_ids.price_tax',
    )
    def _compute_item_tax_components(self):
        for move in self:
            sgst_total = cgst_total = igst_total = 0.0
            # lines = move.item_delivery_ids.filtered(lambda l: not l.display_type)
            lines = move.delivery_ids.mapped('item_line_ids').filtered(lambda l: not l.display_type)

            for line in lines:
                if not line.tax_id or not line.price_tax:
                    continue

                applicable_taxes = line.tax_id.flatten_taxes_hierarchy()
                split_count = len(applicable_taxes)
                if split_count == 0:
                    continue

                tax_amount_per_tax = line.price_tax / split_count

                for tax in applicable_taxes:
                    name = (tax.name or '').upper()
                    if 'SGST' in name:
                        sgst_total += tax_amount_per_tax
                    elif 'CGST' in name:
                        cgst_total += tax_amount_per_tax
                    elif 'IGST' in name:
                        igst_total += tax_amount_per_tax

            move.item_sgst_amount = sgst_total
            move.item_cgst_amount = cgst_total
            move.item_igst_amount = igst_total

    @api.constrains('delivery_ids') 
    def _check_delivery_used_in_invoice(self):
        for move in self:
            for picking in move.delivery_ids:
                existing_invoice = self.env['account.move'].search([
                    ('id', '!=', move.id),
                    ('delivery_ids', 'in', [picking.id]),
                    ('move_type', '=', move.move_type),
                    ('state', 'in', ['draft', 'posted'])  # Block even draft
                ], limit=1)
                if existing_invoice:
                    raise UserError(
                        f"Delivery Challan '{picking.dc_number or picking.name}' is already used "
                        f"in Invoice '{existing_invoice.name}' (State: {existing_invoice.state})."
                )


    # def generate_quotation_pdf(self, account_id, **kwargs):
    #     quotation = request.env['account.move'].sudo().browse(account_id)
    #     # print("Quotation data: ", quotation)
    #     _logger.info(quotation.item_line_ids)
    #     fiscal_position = quotation.fiscal_position_id
    #     total_cgst = 0.0
    #     total_sgst = 0.0
    #     total_igst = 0.0
        
    #     is_igst = False  # Start with False
        
    #     # Calculate tax totals and determine IGST flag using item_delivery_ids
    #     for item in quotation.item_delivery_ids:
    #         # Use the computed tax component fields from your model
    #         total_cgst += item.cgst_amount or 0.0
    #         total_sgst += item.sgst_amount or 0.0
    #         total_igst += item.igst_amount or 0.0
            
    #         # Check taxes to determine IGST
    #         taxes = item.tax_id
    #         mapped_taxes = fiscal_position.map_tax(taxes) if fiscal_position else taxes
    #         for tax in mapped_taxes:
    #             if tax.tax_group_id.name == 'IGST':
    #                 is_igst = True
    #                 break
    #         if is_igst:
    #             break  # No need to check further once found
        
    #     # Use computed tax amounts from your model if items don't have individual amounts
    #     if not total_cgst and not total_sgst and not total_igst:
    #         total_cgst = quotation.item_cgst_amount or 0.0
    #         total_sgst = quotation.item_sgst_amount or 0.0
    #         total_igst = quotation.item_igst_amount or 0.0
        
    #     company = quotation.company_id or request.env.company
        
    #     # Path to HTML template
    #     html_path = os.path.join(
    #         os.path.dirname(__file__),
    #         '..', 'static', 'templates', 'acco.html'
    #     )
    #     html_path = os.path.abspath(html_path)
        
    #     env = Environment(loader=FileSystemLoader(os.path.dirname(html_path)))
    #     template = env.get_template(os.path.basename(html_path))
        
    #     # Render HTML with context using correct field names
    #     html_content = template.render({
    #         'quotation_no': quotation.name,  # Correct field name
    #         'gstin': quotation.partner_id.vat,
    #         'contact_person': quotation.partner_id.name ,
    #         'contact_company': quotation.partner_id.name ,
    #         'address1': quotation.partner_id.street,
    #         'address2': quotation.partner_id.street2 ,
    #         'city': quotation.partner_id.city ,
    #         'zip': quotation.partner_id.zip ,
    #         'quotation_date': quotation.invoice_date,  # Use invoice_date instead of quotation_date
    #         'po_no': quotation.po_number,  # Use po_number field from your model
    #         'po_date': quotation.po_date,  # Use po_date field from your model
    #         'phone': quotation.partner_id.phone ,
    #         'items': quotation.item_delivery_ids,  # Use item_delivery_ids instead of item_line_ids
    #         'total_cgst': total_cgst,
    #         'total_sgst': total_sgst,
    #         'total_igst': total_igst,
    #         'amount_tax': quotation.id,
    #         'enquiry_no': quotation.ref,  # Use ref field as enquiry number
    #         'amount_totals': quotation.id,
    #         'item_untaxed_amount': quotation.amount_untaxed,
    #         'date_order': quotation.date,  # Use date field instead of lead.date_order
    #         'amount_in_words': quotation.amount_total_words,  # Use amount_total_words
    #         'is_igst': is_igst,
    #         'work_order': quotation.work_order_id.name ,
    #         'delivery_date': quotation.delivery_date,
    #         'due_date': quotation.invoice_date_due,
    #         'payment_terms': quotation.invoice_payment_term_id.name,
    #         'origin': quotation.invoice_origin,
    #         'company': {
    #             'name': company.name,
    #             'street': company.street,
    #             'street2': company.street2,
    #             'city': company.city,
    #             'zip': company.zip,
    #             'state': company.state_id.name if company.state_id else '',
    #             'country': company.country_id.name if company.country_id else '',
    #             'phone': company.phone,
    #             'email': company.email,
    #             'gstin': company.vat,
    #             'pan': company.company_registry,
    #         }
    #     })
        
    #     pdf = HTML(string=html_content).write_pdf()
    #     return pdf

    def _get_last_step_stock_moves(self):
        """Block sale_stock from auto-injecting stock move lines
        when delivery_ids is managed manually."""
        if self.delivery_ids:
            return self.env['stock.move']
        return super()._get_last_step_stock_moves()

    def _get_invoiced_lot_values(self):
        if self.delivery_ids:
            return []
        return super()._get_invoiced_lot_values()

    def _stock_account_prepare_anglo_saxon_in_lines_vals(self):
        if self.delivery_ids:
            return []
        return super()._stock_account_prepare_anglo_saxon_in_lines_vals()

    # @api.onchange('delivery_ids')
    # def _onchange_delivery_ids(self):
    #     if self.delivery_ids:
    #         self._fetch_delivery_products()
    #     else:
    #         self.invoice_line_ids = [(5, 0, 0)]
    #         self.item_delivery_ids = False



    def write(self, vals):
        # Enforce correct partner_id when invoice_type is written explicitly.
        # This is a safety net for cases where the onchange cascade doesn't
        # propagate correctly to the client before the user saves.
        invoice_type = vals.get('invoice_type')
        if invoice_type == 'consignee':
            for move in self:
                dc_partner = move._get_dc_partner()
                if dc_partner:
                    vals['partner_id'] = dc_partner.id
                    break
        elif invoice_type == 'customer':
            for move in self:
                # Only override if partner_id is not already being set by the caller
                if 'partner_id' not in vals:
                    billing = move._get_billing_partner()
                    if billing and billing != move.partner_id:
                        vals = dict(vals, partner_id=billing.id)
                break

        res = super().write(vals)
        # After any write, strip 0.00 no-product lines injected by stock modules
        for move in self:
            if not move.delivery_ids:
                continue
            bad_lines = move.invoice_line_ids.filtered(
                lambda l: not l.product_id
                and (l.price_unit or 0.0) == 0.0
                and l.display_type not in ('line_section', 'line_note', 'cogs')
                and not l.tax_line_id
            )
            if bad_lines:
                bad_lines.unlink()
        return res

    def action_bulk_serial_upload(self):
        self.ensure_one()
        return {
            'name': _('Bulk Upload Serial Numbers'),
            'type': 'ir.actions.act_window',
            'res_model': 'invoice.bulk.serial.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_move_id': self.id},
        }

    def action_einvoice_summary(self):
        """Preview only — opened from the E-Invoice stat button."""
        self.ensure_one()
        return {
            'name': _('E-Invoice Summary'),
            'type': 'ir.actions.act_window',
            'res_model': 'invoice.edi.summary.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_move_id': self.id},
        }

    def action_generate_einvoice(self):
        """Show confirmation wizard first; bypass flag lets the wizard call the real submission."""
        if self.env.context.get('skip_einvoice_wizard'):
            return super().action_generate_einvoice()
        self.ensure_one()
        return {
            'name': _('Generate E-Invoice'),
            'type': 'ir.actions.act_window',
            'res_model': 'invoice.edi.summary.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_move_id': self.id,
                'generate_mode': True,
            },
        }

    def action_preview_einvoice_json(self):
        self.ensure_one()
        edi_format = self.env['account.edi.format'].search([('code', '=', 'in_einvoice_1_03')], limit=1)
        if not edi_format:
            raise UserError("E-Invoice format (in_einvoice_1_03) not found.")
        import json
        payload = edi_format._l10n_in_edi_generate_invoice_json(self)
        json_bytes = json.dumps(payload, indent=2, ensure_ascii=False).encode('utf-8')
        attachment = self.env['ir.attachment'].create({
            'name': '%s_einvoice_preview.json' % self.name.replace('/', '_'),
            'datas': __import__('base64').b64encode(json_bytes),
            'res_model': 'account.move',
            'res_id': self.id,
            'mimetype': 'application/json',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%d?download=true' % attachment.id,
            'target': 'self',
        }

    def action_quotation_send(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': f'/custom/purchase/{self.id}',
            'target': 'new',
        }
    def action_quotation_sent(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': f'/custom/scan/{self.id}',
            'target': 'new',
        }

        # for record in self:
        #     record.ensure_one()
            
        #     # Generate PDF
        #     pdf_data = record.generate_quotation_pdf(record.id)
        #     pdf_filename = f"Quotation_{record.name}.pdf"
        #     pdf_content_base64 = base64.b64encode(pdf_data)

        #     # Use sudo() for attachment operations to bypass access restrictions
        #     Attachment = self.env['ir.attachment'].sudo()
        #     existing_attachment = Attachment.search([
        #         ('name', '=', pdf_filename),
        #         ('res_model', '=', 'account.move'),  # Changed from 'quotation.management'
        #         ('res_id', '=', record.id)
        #     ], limit=1)

        #     if existing_attachment:
        #         # Update existing attachment
        #         existing_attachment.write({
        #             'datas': pdf_content_base64
        #         })
        #         attachment = existing_attachment
        #     else:
        #         # Create new attachment
        #         attachment = Attachment.create({
        #             'name': pdf_filename,
        #             'type': 'binary',
        #             'datas': pdf_content_base64,
        #             'res_model': 'account.move',  # Changed from 'quotation.management'
        #             'res_id': record.id,
        #             'mimetype': 'application/pdf',
        #         })

        #     # Get mail template - ADD ERROR HANDLING
        #     # mail_template = self.env.ref('zigma_erp.email_template_quotation_to_customer', raise_if_not_found=False)
            
        #     # if not mail_template:
        #     #     raise UserError("Email template 'zigma_erp.email_template_quotation_to_customer' not found.")

        #     # # Prepare context for mail composer
        #     # ctx = {
        #     #     'default_model': 'account.move',  # Changed from 'quotation.management'
        #     #     'default_res_ids': [record.id],  # Changed from self.id
        #     #     'default_template_id': mail_template.id if mail_template else None,
        #     #     'default_composition_mode': 'comment',
        #     #     'mark_quotation_as_sent': True,
        #     #     'default_email_layout_xmlid': 'mail.mail_notification_layout_with_responsible_signature',
        #     #     'force_email': True,
        #     #     #'default_partner_ids': record.partner_id.ids if record.partner_id else [],  # Changed from customer_id
        #     #     'default_attachment_ids': [(6, 0, [attachment.id])], 
        #     # }

        #     return {
        #         'type': 'ir.actions.act_window',
        #         'view_mode': 'form',
        #         'res_model': 'mail.compose.message',
        #         'views': [(False, 'form')],
        #         'view_id': False,
        #         'target': 'new',
        #         'context': ctx,
        #     }


class StockPicking(models.Model):
    _inherit = 'stock.picking'
    _rec_name = 'dc_number'

class ResPartner(models.Model):
    _inherit = 'res.partner'

    @api.model
    def _name_search(self, name='', domain=None, operator='ilike', limit=100, order=None):
        if self.env.context.get('show_child_name_only'):
            domain = domain or []
            return self.search(domain + [('name', operator, name)], limit=limit).ids
        return super()._name_search(name=name, domain=domain, operator=operator, limit=limit, order=order)

    def _get_full_address(self):
        parts = []
        if self.street:
            parts.append(self.street)
        if self.street2:
            parts.append(self.street2)
        if self.city:
            parts.append(self.city)
        if self.state_id:
            parts.append(self.state_id.name)
        if self.zip:
            parts.append(self.zip)
        return ', '.join(parts) if parts else ''

    def name_get(self):
        if self.env.context.get('show_child_name_only'):
            result = []
            for partner in self:
                address = partner._get_full_address()
                if address:
                    result.append((partner.id, f"{partner.name} ({address})"))
                else:
                    result.append((partner.id, partner.name))
            return result
        return super().name_get()

    def _compute_display_name(self):
        if self.env.context.get('show_child_name_only'):
            for partner in self:
                address = partner._get_full_address()
                if address:
                    partner.display_name = f"{partner.name} ({address})"
                else:
                    partner.display_name = partner.name
        else:
            super()._compute_display_name()

