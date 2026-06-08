
from odoo import http
from odoo.http import request
import base64
import io
import json
import os
import qrcode
from types import SimpleNamespace
from weasyprint import HTML
from jinja2 import Environment, FileSystemLoader
import logging

_logger = logging.getLogger(__name__)

_FONT_PATHS_BOLD = [
    '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
    '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf',
    '/usr/share/fonts/truetype/freefont/FreeSansBold.ttf',
]
_FONT_PATHS_REGULAR = [
    '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
    '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf',
    '/usr/share/fonts/truetype/freefont/FreeSans.ttf',
]


def _build_signature_image(signer_name, sign_date):
    """
    Return a base64 PNG of the signature block (non-selectable in PDF viewers).
    Rendered at 4× then displayed at 36px height → crisp, sharp output.
    """
    try:
        from PIL import Image, ImageDraw, ImageFont

        SCALE = 4
        W, H = 480 * SCALE, 40 * SCALE   # 1920 × 160 px canvas
        img = Image.new('RGB', (W, H), (255, 255, 255))
        draw = ImageDraw.Draw(img)

        def _load(paths, size):
            for p in paths:
                try:
                    return ImageFont.truetype(p, size * SCALE)
                except Exception:
                    pass
            return ImageFont.load_default()

        font_bold = _load(_FONT_PATHS_BOLD, 10)
        font_reg  = _load(_FONT_PATHS_REGULAR, 8)

        # Split name: first 2 words line 1, remainder line 2
        words = signer_name.split()
        name_l1 = ' '.join(words[:2])
        name_l2 = ' '.join(words[2:]) if len(words) > 2 else ''

        # Left column: name centred at 20% of width
        left_cx = int(W * 0.20)
        if name_l2:
            # Two lines: centred vertically around mid-point
            draw.text((left_cx, int(H * 0.33)), name_l1,
                      fill=(0, 0, 0), font=font_bold, anchor='mm')
            draw.text((left_cx, int(H * 0.70)), name_l2,
                      fill=(0, 0, 0), font=font_bold, anchor='mm')
        else:
            draw.text((left_cx, H // 2), name_l1,
                      fill=(0, 0, 0), font=font_bold, anchor='mm')

        # Right column: details starting at 41% of width
        right_x = int(W * 0.41)
        draw.text((right_x, int(H * 0.28)), f'Digitally signed by {signer_name}',
                  fill=(0, 0, 0), font=font_reg)
        draw.text((right_x, int(H * 0.62)), f'Date: {sign_date}',
                  fill=(0, 0, 0), font=font_reg)

        buf = io.BytesIO()
        img.save(buf, format='PNG', optimize=True)
        return base64.b64encode(buf.getvalue()).decode('utf-8')
    except Exception:
        return None


def _get_stored_signed_pdf(env, move_id, pdf_type):
    """Return bytes of the stored DSC-signed custom PDF, or None if not available."""
    field_map = {
        'scanner_invoice': 'scanner_invoice_attachment_id',
        'tax_invoice':     'tax_invoice_attachment_id',
    }
    field = field_map.get(pdf_type)
    if not field:
        return None
    try:
        log = env['dsc.sign.log'].sudo().search([
            ('res_model', '=', 'account.move'),
            ('res_id', '=', move_id),
            ('status', '=', 'success'),
        ], order='sign_date desc', limit=1)
        if log:
            attachment = log[field]
            if attachment and attachment.datas:
                return base64.b64decode(attachment.datas)
    except Exception:
        pass
    return None


def _dsc_stamp_vars_from(signer, date_str):
    """Build DSC stamp vars dict including pre-rendered PNG image."""
    img = _build_signature_image(signer, date_str) if signer else None
    return {
        'dsc_signed':    bool(signer),
        'dsc_signer':    signer,
        'dsc_date':      date_str,
        'dsc_sig_img':   img,
    }


def _get_dsc_stamp_vars(env, move_id):
    """Return DSC signature template variables for a given account.move id."""
    try:
        log = env['dsc.sign.log'].sudo().search([
            ('res_model', '=', 'account.move'),
            ('res_id', '=', move_id),
            ('status', '=', 'success'),
        ], order='sign_date desc', limit=1)
        if log:
            import pytz
            sign_dt = log.sign_date
            if sign_dt:
                ist = pytz.timezone('Asia/Kolkata')
                sign_dt_ist = sign_dt.astimezone(ist) if sign_dt.tzinfo else pytz.utc.localize(sign_dt).astimezone(ist)
                date_str = sign_dt_ist.strftime('%Y-%m-%d %H:%M:%S IST')
            else:
                date_str = ''
            signer = log.certificate_cn or (log.signed_by.name if log.signed_by else '')
            return _dsc_stamp_vars_from(signer, date_str)
    except Exception:
        pass
    return {'dsc_signed': False, 'dsc_signer': '', 'dsc_date': '', 'dsc_sig_img': None}


def _merge_items_with_lots(items_with_lots):
    """Merge rows with the same item_details_id, summing qty/amounts.
    Lot numbers are NOT set here — the caller fills them from all delivery DCs after merge."""
    merged = {}
    order = []

    for idata in items_with_lots:
        item = idata['item']
        key = item.item_details_id.id if item.item_details_id else (item.item_name or id(item))

        if key not in merged:
            igst_pct = float(item.igst_percent or 0.0)
            cgst_pct = float(item.cgst_percent or 0.0)
            sgst_pct = float(item.sgst_percent or 0.0)
            merged[key] = {
                '_item_details_id': key if isinstance(key, int) else False,
                'item': SimpleNamespace(
                    description=item.description or '',
                    hsn_code=item.hsn_code or '',
                    order_qty=item.order_qty or 0,
                    price_unit=item.price_unit or 0.0,
                    igst_amount=float(item.igst_amount or 0.0),
                    cgst_amount=float(item.cgst_amount or 0.0),
                    sgst_amount=float(item.sgst_amount or 0.0),
                    igst_percent=igst_pct,
                    cgst_percent=cgst_pct,
                    sgst_percent=sgst_pct,
                    igst_rate=igst_pct,
                    cgst_rate=cgst_pct,
                    sgst_rate=sgst_pct,
                    price_subtotal=float(item.price_subtotal or 0.0),
                    price_total=float(item.price_total or 0.0),
                ),
                'lot_numbers': [],
                'tracking': idata['tracking'],
            }
            order.append(key)
        else:
            m = merged[key]['item']
            m.order_qty += (item.order_qty or 0)
            m.igst_amount += float(item.igst_amount or 0.0)
            m.cgst_amount += float(item.cgst_amount or 0.0)
            m.sgst_amount += float(item.sgst_amount or 0.0)
            m.price_subtotal += float(item.price_subtotal or 0.0)
            m.price_total += float(item.price_total or 0.0)

    return [merged[k] for k in order]


def _collect_lots_for_merged_items(merged_items, all_dcs):
    """Fill lot_numbers on merged item entries by scanning all delivery DCs."""
    for entry in merged_items:
        _item_details_id = entry.get('_item_details_id')
        lot_numbers = []
        for dc in all_dcs:
            if _item_details_id:
                _id = _item_details_id
                moves = dc.move_ids.filtered(lambda mv: mv.item_details_id.id == _id)
            else:
                moves = dc.move_ids
            for move in moves:
                tracking = move.product_id.tracking
                entry['tracking'] = tracking
                if tracking != 'serial':
                    continue
                _prod_id = move.product_id.id
                # Check split DC lot storage first (move.item_lines)
                if move.item_lines:
                    lot_names = [l.lot_id.name for l in move.item_lines if l.lot_id and not l.lot_id.auto_serial_generated]
                else:
                    ml_filtered = move.move_line_ids.filtered(lambda ml: ml.product_id.id == _prod_id)
                    lot_names = [ml.lot_id.name for ml in ml_filtered if ml.lot_id and not ml.lot_id.auto_serial_generated]
                lot_numbers.extend(lot_names)
        # Deduplicate preserving order
        entry['lot_numbers'] = list(dict.fromkeys(lot_numbers))


def indian_amount_to_words(amount):
    ones = [
        '', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine',
        'Ten', 'Eleven', 'Twelve', 'Thirteen', 'Fourteen', 'Fifteen', 'Sixteen',
        'Seventeen', 'Eighteen', 'Nineteen',
    ]
    tens = ['', '', 'Twenty', 'Thirty', 'Forty', 'Fifty', 'Sixty', 'Seventy', 'Eighty', 'Ninety']

    def two_digits(n):
        if n < 20:
            return ones[n]
        return tens[n // 10] + (' ' + ones[n % 10] if n % 10 else '')

    def three_digits(n):
        if n >= 100:
            rest = two_digits(n % 100)
            return ones[n // 100] + ' Hundred' + (' And ' + rest if rest else '')
        return two_digits(n)

    rupees = int(amount)
    paise = round((amount - rupees) * 100)

    if rupees == 0 and paise == 0:
        return 'Zero Rupees Only'

    parts = []
    crores = rupees // 10000000
    rupees %= 10000000
    lakhs = rupees // 100000
    rupees %= 100000
    thousands = rupees // 1000
    remainder = rupees % 1000

    if crores:
        parts.append(three_digits(crores) + ' Crore')
    if lakhs:
        parts.append(two_digits(lakhs) + ' Lakh')
    if thousands:
        parts.append(two_digits(thousands) + ' Thousand')
    if remainder:
        parts.append(three_digits(remainder))

    result = ' '.join(parts) + ' Rupees'
    if paise:
        result += ' And ' + two_digits(paise) + ' Paise'
    return result + ' Only'


class PurchaseChallanController(http.Controller):

    @http.route(['/custom/purchase/<int:account_id>'], type='http', auth="user")
    def generate_dc_pdf(self, account_id, for_signing=None,
                        dsc_cn='', dsc_org='', dsc_valid_till='', dsc_sign_date='', **kwargs):
        # Return stored DSC-signed PDF if available (no cert params = normal view)
        if not dsc_cn and not for_signing:
            signed_pdf = _get_stored_signed_pdf(request.env, account_id, 'tax_invoice')
            if signed_pdf:
                return request.make_response(signed_pdf, headers=[
                    ('Content-Type', 'application/pdf'),
                    ('Content-Disposition', 'inline; filename="TaxInvoice_signed.pdf"'),
                ])
        quotation = request.env['account.move'].sudo().browse(account_id)
        # print("Quotation data: ", quotation)
        
        # soundharya

        enable_round_off = quotation.enable_round_off
        round_off_amount = quotation.round_off_amount or 0.0
        total_amount = quotation.item_total_amount or 0.0
        display_amount = round_off_amount if enable_round_off else total_amount
        amount_in_words = indian_amount_to_words(total_amount)
        
        fiscal_position = quotation.fiscal_position_id
        total_cgst = 0.0
        total_sgst = 0.0
        total_igst = 0.0
        
        # Calculate tax totals using item_delivery_ids
        for item in quotation.item_delivery_ids:
            total_cgst += item.cgst_amount or 0.0
            total_sgst += item.sgst_amount or 0.0
            total_igst += item.igst_amount or 0.0

        # Use computed tax amounts from your model if items don't have individual amounts
        if not total_cgst and not total_sgst and not total_igst:
            total_cgst = quotation.item_cgst_amount or 0.0
            total_sgst = quotation.item_sgst_amount or 0.0
            total_igst = quotation.item_igst_amount or 0.0

        # Derive is_igst from actual computed amounts (consistent with stock_picking_items.py name matching)
        is_igst = total_igst > 0
        
        company = quotation.company_id or request.env.company
        
        html_path = os.path.join(
            os.path.dirname(__file__),
            '..', 'static', 'templates',  'acco.html'
        )
        html_path = os.path.abspath(html_path)

        env = Environment(loader=FileSystemLoader(os.path.dirname(html_path)))
        template = env.get_template(os.path.basename(html_path))
        items_with_lots = [
            {'item': item, 'lot_numbers': [], 'tracking': 'none'}
            for item in quotation.item_delivery_ids
        ]
        items_with_lots = _merge_items_with_lots(items_with_lots)
        all_dcs = list(quotation.delivery_ids) if quotation.delivery_ids else (
            [quotation.selected_dc_id] if quotation.selected_dc_id else []
        )
        _collect_lots_for_merged_items(items_with_lots, all_dcs)

        # if quotation.invoice_type == 'customer':
        #     billing_name = quotation.partner_id.name
        #     billing_add = quotation.partner_id.street
        #     billing_add2 = quotation.partner_id.street2
        #     billing_city= quotation.partner_id.city
        #     billing_zip= quotation.partner_id.zip 
        #     bil_vat = quotation.partner_id.vat
        # else:
        #     billing_name = quotation.partner_shipping_id.name
        #     billing_add = quotation.partner_shipping_id.street
        #     billing_add2 = quotation.partner_shipping_id.street2
        #     billing_city= quotation.partner_shipping_id.city 
        #     billing_zip= quotation.partner_shipping_id.zip 
        #     bil_vat = quotation.partner_shipping_id.vat

        # Consignee address: always use consignee_address_id if set, else fallback to partner_id
        consignee_partner = quotation.consignee_address_id if quotation.consignee_address_id else quotation.partner_id
        consignee_display = consignee_partner.parent_id.name if consignee_partner.parent_id else consignee_partner.name or ''
        consignee_person = consignee_partner.name or ''

        # Get contact person from consignee's child contacts
        consignee_contact = consignee_partner.child_ids.filtered(lambda c: c.type == 'contact')[:1]
        if consignee_contact:
            consignee_person = consignee_contact.name or consignee_person
            consignee_phone = consignee_contact.phone or consignee_contact.mobile or ''
        else:
            consignee_phone = consignee_partner.phone or consignee_partner.mobile or ''

        # Billing address: if invoice_type == 'consignee', billing = consignee address; else billing = customer address
        if quotation.invoice_type == 'consignee' and quotation.consignee_address_id:
            billing_partner = quotation.consignee_address_id
        else:
            billing_partner = quotation.partner_id

        billing_name = billing_partner.parent_id.name if billing_partner.parent_id else billing_partner.name or ''
        billing_add = billing_partner.street or ''
        billing_add2 = billing_partner.street2 or ''
        billing_city = billing_partner.city or ''
        billing_zip = billing_partner.zip or ''
        billing_state = billing_partner.state_id.name if billing_partner.state_id else ''
        billing_country = billing_partner.country_id.name if billing_partner.country_id else ''
        bil_vat = billing_partner.vat or 'UNREGISTERED'

        html_content = template.render({
        'quotation_no': quotation.name or '',
        'gstin': quotation.partner_id.vat or '',
        'consignee': consignee_person,
        'contact_company': consignee_display,
        'address1': consignee_partner.street or '',
        'address2': consignee_partner.street2 or '',
        'city': consignee_partner.city or '',
        'zip': consignee_partner.zip or '',
        'state': consignee_partner.state_id.name if consignee_partner.state_id else '',
        'country': consignee_partner.country_id.name if consignee_partner.country_id else '',
        'quotation_date': quotation.invoice_date.strftime('%d-%m-%Y') if quotation.invoice_date else '',
        'po_no': quotation.po_number or '',
        'po_date': quotation.po_date.strftime('%d-%m-%Y') if quotation.po_date else '',
        'phone': consignee_phone,
        'consignee_gstin': consignee_partner.vat or '',
        # 'items': quotation.item_delivery_ids or [],
         'items_with_lots': items_with_lots,

        'dc_no': quotation.selected_dc_id.dc_number or '',
        'total_cgst': total_cgst or 0.0,
        'total_sgst': total_sgst or 0.0,
        'total_igst': total_igst or 0.0,
        'amount_tax': quotation.item_tax_amount or 0.0,
        'enquiry_no': quotation.ref or '',
        'amount_totals': total_amount,
        'item_untaxed_amount': quotation.item_untaxed_amount or 0.0,
        'date_order': quotation.invoice_date.strftime('%d-%m-%Y') if quotation.invoice_date else '',
        'amount_in_words': amount_in_words,
        'is_igst': is_igst,
        'work_order': quotation.work_order_id.name if quotation.work_order_id else '',
        'delivery_date': quotation.delivery_date.strftime('%d-%m-%Y') if quotation.delivery_date else '',
        'due_date': quotation.selected_dc_id.scheduled_date.strftime('%d-%m-%Y') if quotation.selected_dc_id.scheduled_date else '',
        'payment_terms': quotation.invoice_payment_term_id.name if quotation.invoice_payment_term_id else '',
        'origin': quotation.invoice_origin or '',
        'billing_address': billing_name or '',
        'ba': billing_add or '',
        'ba2': billing_add2 or '',
        'bc': billing_city or '',
        'bz': billing_zip or '', 
        'billing_state': billing_state or '',
        'billing_country': billing_country or '',
        'bill_vat': bil_vat or '',
        'lot':quotation.selected_dc_id.move_line_ids.lot_id,
        'enable_round_off': enable_round_off,
        'round_off_amount': round_off_amount,
        'delivery_dc_numbers': [dc.dc_number for dc in quotation.delivery_ids if dc.dc_number] if quotation.delivery_ids else [],
        'delivery_count': len(quotation.delivery_ids) if quotation.delivery_ids else 0,
        'customer_title': consignee_partner.contact_person or '',
        **(
            _dsc_stamp_vars_from(dsc_cn, dsc_sign_date)
            if dsc_cn else
            _get_dsc_stamp_vars(request.env, account_id)
        ),
    })
        # html_content = template.render({
        #     'partner_name':quotation.partner_id.name,
        #     'dc_number':quotation.dc_number,
        #     'scheduled_date':quotation.scheduled_date,
        #     'items':quotation.item_line_ids,
        #     'amount_total':quotation.amount_total
        # })

        pdf = HTML(string=html_content).write_pdf()

        return request.make_response(
            pdf,
            headers=[
                ('Content-Type', 'application/pdf'),
                ('Content-Disposition', 'inline; filename="DeliveryChallan.pdf"')
            ]
        )
    
    
    
    @http.route(['/custom/scan/<int:account_id>'], type='http', auth="user")
    def generate_bar_invoice_pdf(self, account_id, for_signing=None,
                                 dsc_cn='', dsc_org='', dsc_valid_till='', dsc_sign_date='', **kwargs):
        # Return stored DSC-signed PDF if available (no cert params = normal view)
        if not dsc_cn and not for_signing:
            signed_pdf = _get_stored_signed_pdf(request.env, account_id, 'scanner_invoice')
            if signed_pdf:
                return request.make_response(signed_pdf, headers=[
                    ('Content-Type', 'application/pdf'),
                    ('Content-Disposition', 'inline; filename="DeliveryChallan_signed.pdf"'),
                ])
        quotation = request.env['account.move'].sudo().browse(account_id)
        # print("Quotation data: ", quotation)
        
        fiscal_position = quotation.fiscal_position_id
        total_cgst = 0.0
        total_sgst = 0.0
        total_igst = 0.0
        
        # Calculate tax totals using item_delivery_ids
        for item in quotation.item_delivery_ids:
            total_cgst += item.cgst_amount or 0.0
            total_sgst += item.sgst_amount or 0.0
            total_igst += item.igst_amount or 0.0

        # Use computed tax amounts from your model if items don't have individual amounts
        if not total_cgst and not total_sgst and not total_igst:
            total_cgst = quotation.item_cgst_amount or 0.0
            total_sgst = quotation.item_sgst_amount or 0.0
            total_igst = quotation.item_igst_amount or 0.0

        # Derive is_igst from actual computed amounts (consistent with stock_picking_items.py name matching)
        is_igst = total_igst > 0
        
        company = quotation.company_id or request.env.company
        
        html_path = os.path.join(
            os.path.dirname(__file__),
            '..', 'static', 'templates',  'acco1.html'
        )
        html_path = os.path.abspath(html_path)

        env = Environment(loader=FileSystemLoader(os.path.dirname(html_path)))
        template = env.get_template(os.path.basename(html_path))
        items_with_lots = [
            {'item': item, 'lot_numbers': [], 'tracking': 'none'}
            for item in quotation.item_delivery_ids
        ]
        items_with_lots = _merge_items_with_lots(items_with_lots)
        all_dcs = list(quotation.delivery_ids) if quotation.delivery_ids else (
            [quotation.selected_dc_id] if quotation.selected_dc_id else []
        )
        _collect_lots_for_merged_items(items_with_lots, all_dcs)

        # Consignee address: always use consignee_address_id if set, else fallback to partner_id
        consignee_addr = quotation.consignee_address_id if quotation.consignee_address_id else quotation.partner_id
        consignee_person2 = consignee_addr.name or ''

        # Get contact person from consignee's child contacts
        consignee_contact2 = consignee_addr.child_ids.filtered(lambda c: c.type == 'contact')[:1]
        if consignee_contact2:
            consignee_person2 = consignee_contact2.name or consignee_person2
            consignee_phone2 = consignee_contact2.phone or consignee_contact2.mobile or ''
        else:
            consignee_phone2 = consignee_addr.phone or consignee_addr.mobile or ''

        # Billing address: if invoice_type == 'consignee', billing = consignee address; else billing = customer address
        if quotation.invoice_type == 'consignee' and quotation.consignee_address_id:
            billing_partner2 = quotation.consignee_address_id
        else:
            billing_partner2 = quotation.partner_id

        billing_name = billing_partner2.parent_id.name if billing_partner2.parent_id else billing_partner2.name or ''
        billing_add = billing_partner2.street or ''
        billing_add2 = billing_partner2.street2 or ''
        billing_city = billing_partner2.city or ''
        billing_zip = billing_partner2.zip or ''
        billing_state2 = billing_partner2.state_id.name if billing_partner2.state_id else ''
        billing_country2 = billing_partner2.country_id.name if billing_partner2.country_id else ''
        bil_vat = billing_partner2.vat or 'UNREGISTERED'

        # Extract e-invoice IRN, AckNo, AckDt and QR code from EDI document
        irn = ''
        ack_no = ''
        ack_dt = ''
        qr_code_b64 = ''
        edi_doc = quotation.edi_document_ids.filtered(
            lambda d: 'einvoice' in (d.edi_format_id.code or '') and d.state == 'sent'
        )
        if edi_doc and edi_doc[0].attachment_id:
            try:
                edi_json = json.loads(edi_doc[0].attachment_id.raw.decode('utf-8'))
                irn = edi_json.get('Irn', '')
                ack_no = str(edi_json.get('AckNo', ''))
                ack_dt = edi_json.get('AckDt', '')
                signed_qr = edi_json.get('SignedQRCode', '')
                if signed_qr:
                    qr_img = qrcode.make(signed_qr)
                    buffer = io.BytesIO()
                    qr_img.save(buffer, format='PNG')
                    qr_code_b64 = base64.b64encode(buffer.getvalue()).decode('utf-8')
            except Exception:
                pass

        html_content = template.render({
        'quotation_no': quotation.name or '',
        'gstin': quotation.partner_id.vat or '',
        # 'consignee': consignee_addr.name or '',
        'consignee': consignee_person2,
        'contact_company': consignee_addr.parent_id.name if consignee_addr.parent_id else consignee_addr.name or '',
        'address1': consignee_addr.street or '',
        'address2': consignee_addr.street2 or '',
        'city': consignee_addr.city or '',
        'zip': consignee_addr.zip or '',
        'state': consignee_addr.state_id.name if consignee_addr.state_id else '',
        'country': consignee_addr.country_id.name if consignee_addr.country_id else '',
        'quotation_date': quotation.invoice_date.strftime('%d-%m-%Y') if quotation.invoice_date else '',
        'po_no': quotation.po_number or '',
        'po_date': quotation.po_date.strftime('%d-%m-%Y') if quotation.po_date else '',
        # 'phone': consignee_addr.phone or consignee_addr.mobile or '',
        'phone': consignee_phone2,
        'consignee_gstin': consignee_addr.vat or '',
        'billing_state': billing_state2 or '',
        'billing_country': billing_country2 or '',
        # 'items': quotation.item_delivery_ids or [],
         'items_with_lots': items_with_lots,

        'dc_no': quotation.selected_dc_id.dc_number or '',
        'delivery_dc_numbers': [dc.dc_number for dc in quotation.delivery_ids if dc.dc_number] if quotation.delivery_ids else ([quotation.selected_dc_id.dc_number] if quotation.selected_dc_id and quotation.selected_dc_id.dc_number else []),
        'delivery_count': len([dc for dc in quotation.delivery_ids if dc.dc_number]) if quotation.delivery_ids else (1 if quotation.selected_dc_id and quotation.selected_dc_id.dc_number else 0),
        'total_cgst': total_cgst or 0.0,
        'total_sgst': total_sgst or 0.0,
        'total_igst': total_igst or 0.0,
        'amount_tax': quotation.item_tax_amount or 0.0,
        'enquiry_no': quotation.ref or '',
        'amount_totals': quotation.item_total_amount or 0.0,
        'item_untaxed_amount': quotation.item_untaxed_amount or 0.0,
        'date_order': quotation.invoice_date.strftime('%d-%m-%Y') if quotation.invoice_date else '',
        'amount_in_words': indian_amount_to_words(quotation.item_total_amount or 0.0),
        'is_igst': is_igst,
        'work_order': quotation.work_order_id.name if quotation.work_order_id else '',
        'delivery_date': quotation.delivery_date.strftime('%d-%m-%Y') if quotation.delivery_date else '',
        'due_date': quotation.selected_dc_id.scheduled_date.strftime('%d-%m-%Y') if quotation.selected_dc_id.scheduled_date else '',
        'payment_terms': quotation.invoice_payment_term_id.name if quotation.invoice_payment_term_id else '',
        'origin': quotation.invoice_origin or '',
        'billing_address': billing_name or '',
        'ba': billing_add or '',
        'ba2': billing_add2 or '',
        'bc': billing_city or '',
        'bz': billing_zip or '', 
        'bill_vat': bil_vat,
        'lot': quotation.selected_dc_id.move_line_ids.lot_id,
        'irn': irn,
        'ack_no': ack_no,
        'ack_dt': ack_dt,
        'qr_code_b64': qr_code_b64,
        **(
            _dsc_stamp_vars_from(dsc_cn, dsc_sign_date)
            if dsc_cn else
            _get_dsc_stamp_vars(request.env, account_id)
        ),
    })
        # html_content = template.render({
        #     'partner_name':quotation.partner_id.name,
        #     'dc_number':quotation.dc_number,
        #     'scheduled_date':quotation.scheduled_date,
        #     'items':quotation.item_line_ids,
        #     'amount_total':quotation.amount_total
        # })

        pdf = HTML(string=html_content).write_pdf()

        return request.make_response(
            pdf,
            headers=[
                ('Content-Type', 'application/pdf'),
                ('Content-Disposition', 'inline; filename="DeliveryChallan.pdf"')
            ]
        )
    # def action_quotation_send(self):
    #     self.ensure_one()
    #     return {
    #         'type': 'ir.actions.act_url',
    #         'url': f'/custom/purchase/{self.id}',
    #         'target': 'new',
    #     }

    # @http.route(['/custom/print/quotation/<int:quotation_id>'], type='http', auth="user")
    # def generate_quotation_pdf(self, quotation_id, **kwargs):
    #     picking = request.env['quotation.management'].sudo().browse(quotation_id)

        
    #     html_path = os.path.join(
    #         os.path.dirname(__file__),
    #         '..', 'static', 'templates', 'static_qoutation_template.html'
    #     )
    #     html_path = os.path.abspath(html_path)

    #     env = Environment(loader=FileSystemLoader(os.path.dirname(html_path)))
    #     template = env.get_template(os.path.basename(html_path))

    #     html_content = template.render(
           
    #     )

    #     pdf = HTML(string=html_content).write_pdf()

    #     return request.make_response(
    #         pdf,
    #         headers=[
    #             ('Content-Type', 'application/pdf'),
    #             ('Content-Disposition', 'inline; filename="DeliveryChallan.pdf"')
    #         ]
    #     )

    # @http.route(['/custom/zigma/<int:account_id>'], type='http', auth="user")
    # def generate_zigma_pdf(self, account_id, **kwargs):
    #     quotation = request.env['project.task'].sudo().browse(account_id)
    #     # print("Quotation data: ", quotation)
        
    #     # fiscal_position = quotation.fiscal_position_id
    #     # total_cgst = 0.0
    #     # total_sgst = 0.0
    #     # total_igst = 0.0
        
    #     # is_igst = False  # Start with False
        
    #     # # Calculate tax totals and determine IGST flag using item_delivery_ids
    #     # for item in quotation.item_delivery_ids:
    #     #     # Use the computed tax component fields from your model
    #     #     total_cgst += item.cgst_amount or 0.0
    #     #     total_sgst += item.sgst_amount or 0.0
    #     #     total_igst += item.igst_amount or 0.0
            
    #     #     # Check taxes to determine IGST
    #     #     taxes = item.tax_id
    #     #     mapped_taxes = fiscal_position.map_tax(taxes) if fiscal_position else taxes
    #     #     for tax in mapped_taxes:
    #     #         if tax.tax_group_id.name == 'IGST':
    #     #             is_igst = True
    #     #             break
    #     #     if is_igst:
    #     #         break  # No need to check further once found
        
    #     # # Use computed tax amounts from your model if items don't have individual amounts
    #     # if not total_cgst and not total_sgst and not total_igst:
    #     #     total_cgst = quotation.item_cgst_amount or 0.0
    #     #     total_sgst = quotation.item_sgst_amount or 0.0
    #     #     total_igst = quotation.item_igst_amount or 0.0
        
    #     company = quotation.company_id or request.env.company
        
    #     html_path = os.path.join(
    #         os.path.dirname(__file__),
    #         '..', 'static', 'templates',  'acco.html'
    #     )
    #     html_path = os.path.abspath(html_path)

    #     env = Environment(loader=FileSystemLoader(os.path.dirname(html_path)))
    #     template = env.get_template(os.path.basename(html_path))
       
    
    #     # if quotation.invoice_type == 'customer':
    #     #     billing_name = quotation.partner_id.name
    #     #     billing_add = quotation.partner_id.street
    #     #     billing_add2 = quotation.partner_id.street2
    #     #     billing_city= quotation.partner_id.city
    #     #     billing_zip= quotation.partner_id.zip 
    #     #     bil_vat = quotation.partner_id.vat
    #     # else:
    #     #     billing_name = quotation.partner_shipping_id.name
    #     #     billing_add = quotation.partner_shipping_id.street
    #     #     billing_add2 = quotation.partner_shipping_id.street2
    #     #     billing_city= quotation.partner_shipping_id.city 
    #     #     billing_zip= quotation.partner_shipping_id.zip 
    #     #     bil_vat = quotation.partner_shipping_id.vat
    #     html_content = template.render({
    #     'quotation_no': quotation.name or '',
    #     'gstin': quotation.partner_id.vat or '',
    #     # 'consignee': quotation.partner_shipping_id.name or '',
    #     'contact_company': quotation.partner_shipping_id.complete_name or '',
    #     'address1': quotation.partner_shipping_id.street or '',
    #     'address2': quotation.partner_shipping_id.street2 or '',
    #     'city': quotation.partner_shipping_id.city or '',
    #     'zip': quotation.partner_shipping_id.zip or '',
    #     'quotation_date': quotation.invoice_date.strftime('%d-%m-%Y') if quotation.invoice_date else '',
    #     'po_no': quotation.po_number or '',
    #     'po_date': quotation.po_date.strftime('%d-%m-%Y') if quotation.po_date else '',
    #     'phone': quotation.partner_shipping_id.phone or '',
    #     'items': quotation.item_delivery_ids or [],
    #      'items_with_lots': items_with_lots, 

    #     'dc_no': quotation.selected_dc_id.dc_number or '',
    #     # 'total_cgst': total_cgst or 0.0,
    #     # 'total_sgst': total_sgst or 0.0,
    #     # 'total_igst': total_igst or 0.0,
    #     # 'amount_tax': quotation.item_tax_amount or 0.0,
    #     # 'enquiry_no': quotation.ref or '',
    #     'amount_totals': quotation.item_total_amount or 0.0,
    #     # 'item_untaxed_amount': quotation.item_untaxed_amount or 0.0,
    #     'date_order': quotation.invoice_date.strftime('%d-%m-%Y') if quotation.invoice_date else '',
    #     'amount_in_words': quotation.amount_total_words or '',
    #     # 'is_igst': is_igst,
    #     # 'work_order': quotation.work_order_id.name if quotation.work_order_id else '',
    #     # 'delivery_date': quotation.delivery_date.strftime('%d-%m-%Y') if quotation.delivery_date else '',
    #     'due_date': quotation.selected_dc_id.scheduled_date.strftime('%d-%m-%Y') if quotation.selected_dc_id.scheduled_date else '',
    #     'payment_terms': quotation.invoice_payment_term_id.name if quotation.invoice_payment_term_id else '',
    #     'origin': quotation.invoice_origin or '',
    #     'billing_address': billing_name or '',
    #     'ba': billing_add or '',
    #     'ba2': billing_add2 or '',
    #     'bc': billing_city or '',
    #     'bz': billing_zip or '', 
    #     'bill_vat': bil_vat or '',
    #     # 'lot':quotation.selected_dc_id.move_line_ids.lot_id
    #     # 'company': {
    #     #     'name': company.name or '',
    #     #     'street': company.street or '',
    #     #     'street2': company.street2 or '',
    #     #     'city': company.city or '',
    #     #     'zip': company.zip or '',
    #     #     'state': company.state_id.name if company.state_id else '',
    #     #     'country': company.country_id.name if company.country_id else '',
    #     #     'phone': company.phone or '',
    #     #     'email': company.email or '',
    #     #     'gstin': company.vat or '',
    #     #     'pan': company.company_registry or '',
    #     # }
    # })
    #     # html_content = template.render({
    #     #     'partner_name':quotation.partner_id.name,
    #     #     'dc_number':quotation.dc_number,
    #     #     'scheduled_date':quotation.scheduled_date,
    #     #     'items':quotation.item_line_ids,
    #     #     'amount_total':quotation.amount_total
    #     # })

    #     pdf = HTML(string=html_content).write_pdf()

    #     return request.make_response(
    #         pdf,
    #         headers=[
    #             ('Content-Type', 'application/pdf'),
    #             ('Content-Disposition', 'inline; filename="DeliveryChallan.pdf"')
    #         ]
    #     )