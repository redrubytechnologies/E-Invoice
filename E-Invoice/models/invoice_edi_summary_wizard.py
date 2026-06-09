import json
from odoo import models, fields, api, _
from odoo.exceptions import UserError


class InvoiceEdiSummaryWizard(models.TransientModel):
    _name = 'invoice.edi.summary.wizard'
    _description = 'E-Invoice Summary Preview'

    move_id = fields.Many2one('account.move', required=True)
    generate_mode = fields.Boolean(default=False)

    # ── Source label ──────────────────────────────────────────────────────────
    buyer_source = fields.Char(string='Buyer Details Source', readonly=True)

    # ── Transaction Details ───────────────────────────────────────────────────
    tran_tax_sch = fields.Char(string='Tax Scheme', readonly=True)
    tran_sup_typ = fields.Char(string='Supply Type', readonly=True)
    tran_reg_rev = fields.Char(string='Reverse Charge', readonly=True)
    tran_igst_intra = fields.Char(string='IGST on Intra', readonly=True)

    # ── Document Details ──────────────────────────────────────────────────────
    doc_typ = fields.Char(string='Doc Type', readonly=True)
    doc_no = fields.Char(string='Doc Number', readonly=True)
    doc_dt = fields.Char(string='Doc Date', readonly=True)

    # ── Seller Details ────────────────────────────────────────────────────────
    sel_gstin = fields.Char(string='GSTIN', readonly=True)
    sel_lgl_nm = fields.Char(string='Legal Name', readonly=True)
    sel_addr1 = fields.Char(string='Address 1', readonly=True)
    sel_addr2 = fields.Char(string='Address 2', readonly=True)
    sel_loc = fields.Char(string='City', readonly=True)
    sel_pin = fields.Char(string='PIN', readonly=True)
    sel_stcd = fields.Char(string='State Code', readonly=True)
    sel_ph = fields.Char(string='Phone', readonly=True)
    sel_em = fields.Char(string='Email', readonly=True)

    # ── Buyer Details ─────────────────────────────────────────────────────────
    buy_gstin = fields.Char(string='GSTIN', readonly=True)
    buy_lgl_nm = fields.Char(string='Legal Name', readonly=True)
    buy_addr1 = fields.Char(string='Address 1', readonly=True)
    buy_addr2 = fields.Char(string='Address 2', readonly=True)
    buy_loc = fields.Char(string='City', readonly=True)
    buy_pin = fields.Char(string='PIN', readonly=True)
    buy_stcd = fields.Char(string='State Code', readonly=True)
    buy_pos = fields.Char(string='Place of Supply', readonly=True)

    # ── Value Details ─────────────────────────────────────────────────────────
    val_ass_val = fields.Float(string='Assessable Value', readonly=True, digits=(16, 2))
    val_cgst = fields.Float(string='CGST', readonly=True, digits=(16, 2))
    val_sgst = fields.Float(string='SGST', readonly=True, digits=(16, 2))
    val_igst = fields.Float(string='IGST', readonly=True, digits=(16, 2))
    val_ces = fields.Float(string='CESS', readonly=True, digits=(16, 2))
    val_rnd = fields.Float(string='Round Off', readonly=True, digits=(16, 2))
    val_tot = fields.Float(string='Total Invoice Value', readonly=True, digits=(16, 2))

    # ── Item Lines ────────────────────────────────────────────────────────────
    item_line_ids = fields.One2many(
        'invoice.edi.summary.line', 'wizard_id', string='Items', readonly=True
    )

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        move_id = self.env.context.get('default_move_id')
        if not move_id:
            return res
        move = self.env['account.move'].browse(move_id)
        if not move.exists():
            return res
        res['generate_mode'] = bool(self.env.context.get('generate_mode'))

        edi_format = self.env['account.edi.format'].search(
            [('code', '=', 'in_einvoice_1_03')], limit=1
        )
        if not edi_format:
            raise UserError(_("E-Invoice format (in_einvoice_1_03) not found."))

        try:
            payload = edi_format._l10n_in_edi_generate_invoice_json(move)
        except Exception as e:
            raise UserError(_("Could not generate e-invoice payload: %s") % str(e))

        invoice_type = getattr(move, 'invoice_type', False)
        consignee = getattr(move, 'consignee_address_id', False)
        if invoice_type == 'consignee' and consignee:
            source = _("Consignee Address: %s") % consignee.display_name
        else:
            source = _("Customer (Billing): %s") % move.partner_id.display_name

        tran = payload.get('TranDtls', {})
        doc = payload.get('DocDtls', {})
        sel = payload.get('SellerDtls', {})
        buy = payload.get('BuyerDtls', {})
        val = payload.get('ValDtls', {})
        items = payload.get('ItemList', [])

        res.update({
            'move_id': move_id,
            'buyer_source': source,

            'tran_tax_sch': tran.get('TaxSch', ''),
            'tran_sup_typ': tran.get('SupTyp', ''),
            'tran_reg_rev': tran.get('RegRev', ''),
            'tran_igst_intra': tran.get('IgstOnIntra', ''),

            'doc_typ': doc.get('Typ', ''),
            'doc_no': doc.get('No', ''),
            'doc_dt': doc.get('Dt', ''),

            'sel_gstin': sel.get('GSTIN', ''),
            'sel_lgl_nm': sel.get('LglNm', ''),
            'sel_addr1': sel.get('Addr1', ''),
            'sel_addr2': sel.get('Addr2', ''),
            'sel_loc': sel.get('Loc', ''),
            'sel_pin': str(sel.get('Pin', '')),
            'sel_stcd': sel.get('Stcd', ''),
            'sel_ph': sel.get('Ph', ''),
            'sel_em': sel.get('Em', ''),

            'buy_gstin': buy.get('GSTIN', ''),
            'buy_lgl_nm': buy.get('LglNm', ''),
            'buy_addr1': buy.get('Addr1', ''),
            'buy_addr2': buy.get('Addr2', ''),
            'buy_loc': buy.get('Loc', ''),
            'buy_pin': str(buy.get('Pin', '')),
            'buy_stcd': buy.get('Stcd', ''),
            'buy_pos': buy.get('POS', ''),

            'val_ass_val': val.get('AssVal', 0.0),
            'val_cgst': val.get('CgstVal', 0.0),
            'val_sgst': val.get('SgstVal', 0.0),
            'val_igst': val.get('IgstVal', 0.0),
            'val_ces': val.get('CesVal', 0.0),
            'val_rnd': val.get('RndOffAmt', 0.0),
            'val_tot': val.get('TotInvVal', 0.0),

            'item_line_ids': [(0, 0, {
                'sl_no': it.get('SlNo', ''),
                'prd_desc': it.get('PrdDesc', ''),
                'hsn_cd': it.get('HsnCd', ''),
                'is_servc': it.get('IsServc', ''),
                'qty': it.get('Qty', 0.0),
                'unit': it.get('Unit', ''),
                'unit_price': it.get('UnitPrice', 0.0),
                'tot_amt': it.get('TotAmt', 0.0),
                'discount': it.get('Discount', 0.0),
                'ass_amt': it.get('AssAmt', 0.0),
                'gst_rt': it.get('GstRt', 0.0),
                'cgst_amt': it.get('CgstAmt', 0.0),
                'sgst_amt': it.get('SgstAmt', 0.0),
                'igst_amt': it.get('IgstAmt', 0.0),
                'tot_item_val': it.get('TotItemVal', 0.0),
            }) for it in items],
        })
        return res

    def action_generate_einvoice(self):
        """Delegate to the original built-in action_generate_einvoice, bypassing the wizard intercept."""
        self.ensure_one()
        self.move_id.with_context(skip_einvoice_wizard=True).action_generate_einvoice()
        return {'type': 'ir.actions.act_window_close'}

    def action_download_json(self):
        """Download the raw JSON for debugging."""
        self.ensure_one()
        return self.move_id.action_preview_einvoice_json()


class InvoiceEdiSummaryLine(models.TransientModel):
    _name = 'invoice.edi.summary.line'
    _description = 'E-Invoice Summary Item Line'

    wizard_id = fields.Many2one('invoice.edi.summary.wizard', required=True, ondelete='cascade')
    sl_no = fields.Char(string='S.No', readonly=True)
    prd_desc = fields.Char(string='Description', readonly=True)
    hsn_cd = fields.Char(string='HSN', readonly=True)
    is_servc = fields.Char(string='Service', readonly=True)
    qty = fields.Float(string='Qty', readonly=True, digits=(16, 3))
    unit = fields.Char(string='Unit', readonly=True)
    unit_price = fields.Float(string='Unit Price', readonly=True, digits=(16, 3))
    tot_amt = fields.Float(string='Gross Amt', readonly=True, digits=(16, 2))
    discount = fields.Float(string='Discount', readonly=True, digits=(16, 2))
    ass_amt = fields.Float(string='Taxable Amt', readonly=True, digits=(16, 2))
    gst_rt = fields.Float(string='GST %', readonly=True, digits=(16, 3))
    cgst_amt = fields.Float(string='CGST', readonly=True, digits=(16, 2))
    sgst_amt = fields.Float(string='SGST', readonly=True, digits=(16, 2))
    igst_amt = fields.Float(string='IGST', readonly=True, digits=(16, 2))
    tot_item_val = fields.Float(string='Total', readonly=True, digits=(16, 2))
