# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.
from odoo import api, models
import re
import json
import pytz
import markupsafe

from collections import defaultdict
from markupsafe import Markup

from odoo import models, fields, api, _
from odoo.tools import html_escape, float_is_zero, float_compare
from odoo.exceptions import AccessError, ValidationError
from odoo.addons.iap import jsonrpc
import logging

_logger = logging.getLogger(__name__)

DEFAULT_IAP_ENDPOINT = "https://l10n-in-edi.api.odoo.com"
DEFAULT_IAP_TEST_ENDPOINT = "https://l10n-in-edi-demo.api.odoo.com"


class AccountEdiFormat(models.Model):
    _inherit = "account.edi.format"

    def _is_enabled_by_default_on_journal(self, journal):
        self.ensure_one()
        if self.code == "in_einvoice_1_03":
            # only applicable for taxpayers turnover higher than Rs.5 crore so default on journal is False
            return False
        return super()._is_enabled_by_default_on_journal(journal)

    def _is_compatible_with_journal(self, journal):
        # OVERRIDE
        self.ensure_one()
        if self.code != 'in_einvoice_1_03':
            return super()._is_compatible_with_journal(journal)
        return journal.country_code == 'IN' and journal.type == 'sale'

    def _get_l10n_in_base_tags(self):
        return (
           self.env.ref('l10n_in.tax_tag_base_sgst').ids
           + self.env.ref('l10n_in.tax_tag_base_cgst').ids
           + self.env.ref('l10n_in.tax_tag_base_igst').ids
           + self.env.ref('l10n_in.tax_tag_base_cess').ids
           + self.env.ref('l10n_in.tax_tag_zero_rated').ids
           + self.env.ref("l10n_in.tax_tag_exempt").ids
           + self.env.ref("l10n_in.tax_tag_nil_rated").ids
           + self.env.ref("l10n_in.tax_tag_non_gst_supplies").ids
        )

    def _get_l10n_in_gst_tags(self):
        return (
           self.env.ref('l10n_in.tax_tag_base_sgst')
           + self.env.ref('l10n_in.tax_tag_base_cgst')
           + self.env.ref('l10n_in.tax_tag_base_igst')
           + self.env.ref('l10n_in.tax_tag_base_cess')
           + self.env.ref('l10n_in.tax_tag_zero_rated')
        ).ids

    def _get_l10n_in_non_taxable_tags(self):
        return (
           self.env.ref("l10n_in.tax_tag_exempt")
           + self.env.ref("l10n_in.tax_tag_nil_rated")
           + self.env.ref("l10n_in.tax_tag_non_gst_supplies")
        ).ids

    # def _get_move_applicability(self, move):
    #     # EXTENDS account_edi
    #     self.ensure_one()
    #     if self.code != 'in_einvoice_1_03':
    #         return super()._get_move_applicability(move)
    #     is_under_gst = any(move_line_tag.id in self._get_l10n_in_gst_tags() for move_line_tag in move.line_ids.tax_tag_ids)
    #     if move.is_sale_document(include_receipts=True) and move.country_code == 'IN' and is_under_gst and move.l10n_in_gst_treatment in (
    #         "regular",
    #         "composition",
    #         "overseas",
    #         "special_economic_zone",
    #         "deemed_export",
    #     ):
    #         return {
    #             'post': self._l10n_in_edi_post_invoice,
    #             'cancel': self._l10n_in_edi_cancel_invoice,
    #             'edi_content': self._l10n_in_edi_xml_invoice_content,
    #         }
    def _get_move_applicability(self, move):
        """
        CRITICAL FIX: Check item_delivery_ids for GST (not just invoice_line_ids)
        """
        self.ensure_one()
        if self.code != 'in_einvoice_1_03':
            return super()._get_move_applicability(move)
        
        # Original check
        is_under_gst = any(
            move_line_tag.id in self._get_l10n_in_gst_tags() 
            for move_line_tag in move.line_ids.tax_tag_ids
        )
        
        # NEW: Also check item_delivery_ids
        if not is_under_gst and move.item_delivery_ids:
            is_under_gst = any(
                item.cgst_amount > 0 or item.sgst_amount > 0 or item.igst_amount > 0
                for item in move.item_delivery_ids
            )
        
        if (move.is_sale_document(include_receipts=True) and 
            move.country_code == 'IN' and 
            is_under_gst and 
            move.l10n_in_gst_treatment in ("regular", "composition", "overseas", "special_economic_zone", "deemed_export")):
            return {
                'post': self._l10n_in_edi_post_invoice,
                'cancel': self._l10n_in_edi_cancel_invoice,
                'edi_content': self._l10n_in_edi_xml_invoice_content,
            }

    def _needs_web_services(self):
        self.ensure_one()
        return self.code == "in_einvoice_1_03" or super()._needs_web_services()

    def _l10n_in_edi_xml_invoice_content(self, invoice):
        return json.dumps(self._l10n_in_edi_generate_invoice_json(invoice)).encode()

    def _l10n_in_edi_extract_digits(self, string):
        if not string:
            return string
        matches = re.findall(r"\d+", string)
        result = "".join(matches)
        return result

    def _l10n_in_is_global_discount(self, line):
        return not line.tax_ids and line.price_subtotal < 0 or False

    # def _check_move_configuration(self, move):
    #     if self.code != "in_einvoice_1_03":
    #         return super()._check_move_configuration(move)
    #     error_message = []
    #     error_message += self._l10n_in_validate_partner(move.partner_id)
    #     error_message += self._l10n_in_validate_partner(move.company_id.partner_id, is_company=True)
    #     if not re.match("^.{1,16}$", move.name):
    #         error_message.append(_("Invoice number should not be more than 16 characters"))
    #     all_base_tags = self._get_l10n_in_gst_tags() + self._get_l10n_in_non_taxable_tags()
    #     for line in move.invoice_line_ids.filtered(lambda line: line.display_type not in ('line_note', 'line_section', 'rounding') and not self._l10n_in_is_global_discount(line)):
    #         if line.price_subtotal < 0:
    #             # Line having a negative amount is not allowed.
    #             if not move._l10n_in_edi_is_managing_invoice_negative_lines_allowed():
    #                 raise ValidationError(_("Invoice lines having a negative amount are not allowed to generate the IRN. "
    #                               "Please create a credit note instead."))
    #         if line.display_type == 'product' and line.discount < 0:
    #             error_message.append(_("Negative discount is not allowed, set in line %s", line.name))
    #         if not line.tax_tag_ids or not any(move_line_tag.id in all_base_tags for move_line_tag in line.tax_tag_ids):
    #             error_message.append(_(
    #                 """Set an appropriate GST tax on line "%s" (if it's zero rated or nil rated then select it also)""", line.product_id.name))
    #         if line.product_id:
    #             hsn_code = self._l10n_in_edi_extract_digits(line.product_id.l10n_in_hsn_code)
    #             if not hsn_code:
    #                 error_message.append(_("HSN code is not set in product %s", line.product_id.name))
    #             elif not re.match("^[0-9]+$", hsn_code):
    #                 error_message.append(_(
    #                     "Invalid HSN Code (%s) in product %s", hsn_code, line.product_id.name
    #                 ))
    #         else:
    #             error_message.append(_("product is required to get HSN code"))
    #     return error_message
#########################down
    # def _check_move_configuration(self, move):
    #     if self.code != "in_einvoice_1_03":
    #         return super()._check_move_configuration(move)

    #     error_message = []

    #     error_message += self._l10n_in_validate_partner(move.partner_id)
    #     error_message += self._l10n_in_validate_partner(move.company_id.partner_id, is_company=True)

    #     if not re.match("^.{1,16}$", move.name):
    #         error_message.append(_("Invoice number should not be more than 16 characters"))

    #     all_base_tags = self._get_l10n_in_gst_tags() + self._get_l10n_in_non_taxable_tags()

    #     item_lines = move.item_delivery_ids
    #     if not item_lines:
    #         error_message.append(_("No Delivery Item Lines (item_delivery_ids) found for validation."))

    #     for item in item_lines:
    #         if item.price_subtotal < 0:
    #             if not move._l10n_in_edi_is_managing_invoice_negative_lines_allowed():
    #                 raise ValidationError(_(
    #                     "Invoice lines having a negative amount are not allowed to generate the IRN. "
    #                     "Please create a credit note instead."))

    #         if item.display_type == 'product' and item.item_details_id and item.item_details_id.discount < 0:
    #             error_message.append(_("Negative discount is not allowed in item line %s") % (item.item_name or 'Unknown'))

    #         if not item.tax_id:
    #             error_message.append(_("No GST tax set in item line: %s") % (item.item_name or 'Unknown'))

    #         if item.item_details_id:
    #             hsn_code = self._l10n_in_edi_extract_digits(item.hsn_code or "")
    #             if not hsn_code:
    #                 error_message.append(_("HSN code is not set in item: %s") % (item.item_name or 'Unknown'))
    #             elif not re.match("^[0-9]+$", hsn_code):
    #                 error_message.append(_("Invalid HSN Code (%s) in item: %s") % (hsn_code, item.item_name or 'Unknown'))
    #         else:
    #             error_message.append(_("Item is required to get HSN code"))

    #     return error_message

    def _check_move_configuration(self, move):
        """
        Override validation to check item_delivery_ids for e-invoice
        """
        if self.code != "in_einvoice_1_03":
            return super()._check_move_configuration(move)
        
        error_message = []
        
        # Check if item lines exist
        item_lines = move.item_delivery_ids
        if not item_lines:
            error_message.append(_('No delivery item lines found for e-invoice generation.'))
        else:
            # Validate each item line
            for item in item_lines:
                # Validate HSN code
                hsn = self._l10n_in_edi_extract_digits(item.hsn_code or "")
                if not hsn:
                    error_message.append(_("HSN code is not set in item line: %s") % (item.item_name or 'Unknown'))
                elif not re.match("^[0-9]+$", hsn):
                    error_message.append(_("Invalid HSN code (%s) in item line: %s") % (hsn, item.item_name or 'Unknown'))
                
                # Validate quantity (using order_qty from your model)
                if not item.order_qty or item.order_qty <= 0:
                    error_message.append(_("Quantity must be greater than 0 in item line: %s") % (item.item_name or 'Unknown'))
                
                # Validate unit price (using price_unit from your model)
                if item.price_unit is False or item.price_unit < 0:
                    error_message.append(_("Unit price is required in item line: %s") % (item.item_name or 'Unknown'))
        
        # Validate partner details
        error_message += self._l10n_in_validate_partner(move.partner_id)
        error_message += self._l10n_in_validate_partner(move.company_id.partner_id, is_company=True)
        
        # Validate document number
        if not re.match("^.{1,16}$", move.name):
            error_message.append(_("Invoice number should not be more than 16 characters"))
        
        if error_message:
            error_message.insert(0, _("Impossible to generate e-invoice."))
        
        return error_message
    def _l10n_in_edi_get_iap_buy_credits_message(self, company):
        url = self.env["iap.account"].get_credits_url(service_name="l10n_in_edi")
        return markupsafe.Markup("""<p><b>%s</b></p><p>%s <a href="%s">%s</a></p>""") % (
            _("You have insufficient credits to send this document!"),
            _("Please buy more credits and retry: "),
            url,
            _("Buy Credits")
        )

    def _l10n_in_edi_post_invoice(self, invoice):
        generate_json = self._l10n_in_edi_generate_invoice_json(invoice)
        response = self._l10n_in_edi_generate(invoice.company_id, generate_json)
        if response.get("error"):
            error = response["error"]
            error_codes = [e.get("code") for e in error]
            if "1005" in error_codes:
                # Invalid token eror then create new token and send generate request again.
                # This happen when authenticate called from another odoo instance with same credentials (like. Demo/Test)
                authenticate_response = self._l10n_in_edi_authenticate(invoice.company_id)
                if not authenticate_response.get("error"):
                    error = []
                    response = self._l10n_in_edi_generate(invoice.company_id, generate_json)
                    if response.get("error"):
                        error = response["error"]
                        error_codes = [e.get("code") for e in error]
            if "2150" in error_codes:
                # Get IRN by details in case of IRN is already generated
                # this happens when timeout from the Government portal but IRN is generated
                response = self._l10n_in_edi_get_irn_by_details(invoice.company_id, {
                    "doc_type": invoice.move_type == "out_refund" and "CRN" or "INV",
                    "doc_num": invoice.name,
                    "doc_date": invoice.invoice_date and invoice.invoice_date.strftime("%d/%m/%Y") or False,
                })
                if not response.get("error"):
                    error = []
                    odoobot = self.env.ref("base.partner_root")
                    invoice.message_post(author_id=odoobot.id, body=Markup(_(
                        "Somehow this invoice had been submited to government before." \
                        "<br/>Normally, this should not happen too often" \
                        "<br/>Just verify value of invoice by uploade json to government website " \
                        "<a href='https://einvoice1.gst.gov.in/Others/VSignedInvoice'>here<a>."
                    )))
            if "no-credit" in error_codes:
                return {invoice: {
                    "success": False,
                    "error": self._l10n_in_edi_get_iap_buy_credits_message(invoice.company_id),
                    "blocking_level": "error",
                }}
            elif error:
                error_message = "<br/>".join(["[%s] %s" % (e.get("code"), html_escape(e.get("message"))) for e in error])
                return {invoice: {
                    "success": False,
                    "error": error_message,
                    "blocking_level": ("404" in error_codes) and "warning" or "error",
                }}
        if not response.get("error"):
            json_dump = json.dumps(response.get("data"))
            json_name = "%s_einvoice.json" % (invoice.name.replace("/", "_"))
            attachment = self.env["ir.attachment"].create({
                "name": json_name,
                "raw": json_dump.encode(),
                "res_model": "account.move",
                "res_id": invoice.id,
                "mimetype": "application/json",
            })
            return {invoice: {"success": True, "attachment": attachment}}

    def _l10n_in_edi_cancel_invoice(self, invoice):
        l10n_in_edi_response_json = invoice._get_l10n_in_edi_response_json()
        cancel_json = {
            "Irn": l10n_in_edi_response_json.get("Irn"),
            "CnlRsn": invoice.l10n_in_edi_cancel_reason,
            "CnlRem": invoice.l10n_in_edi_cancel_remarks,
        }
        response = self._l10n_in_edi_cancel(invoice.company_id, cancel_json)
        if response.get("error"):
            error = response["error"]
            error_codes = [e.get("code") for e in error]
            if "1005" in error_codes:
                # Invalid token eror then create new token and send generate request again.
                # This happen when authenticate called from another odoo instance with same credentials (like. Demo/Test)
                authenticate_response = self._l10n_in_edi_authenticate(invoice.company_id)
                if not authenticate_response.get("error"):
                    error = []
                    response = self._l10n_in_edi_cancel(invoice.company_id, cancel_json)
                    if response.get("error"):
                        error = response["error"]
                        error_codes = [e.get("code") for e in error]
            if "9999" in error_codes:
                response = {}
                error = []
                odoobot = self.env.ref("base.partner_root")
                invoice.message_post(author_id=odoobot.id, body=Markup(_(
                    "Somehow this invoice had been cancelled to government before." \
                    "<br/>Normally, this should not happen too often" \
                    "<br/>Just verify by logging into government website " \
                    "<a href='https://einvoice1.gst.gov.in'>here<a>."
                )))
            if "no-credit" in error_codes:
                return {invoice: {
                    "success": False,
                    "error": self._l10n_in_edi_get_iap_buy_credits_message(invoice.company_id),
                    "blocking_level": "error",
                }}
            if error:
                error_message = "<br/>".join(["[%s] %s" % (e.get("code"), html_escape(e.get("message"))) for e in error])
                return {invoice: {
                    "success": False,
                    "error": error_message,
                    "blocking_level": ("404" in error_codes) and "warning" or "error",
                }}
        if not response.get("error"):
            json_dump = json.dumps(response.get("data", {}))
            json_name = "%s_cancel_einvoice.json" % (invoice.name.replace("/", "_"))
            attachment = False
            if json_dump:
                attachment = self.env["ir.attachment"].create({
                    "name": json_name,
                    "raw": json_dump.encode(),
                    "res_model": "account.move",
                    "res_id": invoice.id,
                    "mimetype": "application/json",
                })
            return {invoice: {"success": True, "attachment": attachment}}

    def _l10n_in_validate_partner(self, partner, is_company=False):
        self.ensure_one()
        message = []
        if not re.match("^.{3,100}$", partner.street or ""):
            message.append(_("- Street required min 3 and max 100 characters"))
        if partner.street2 and not re.match("^.{3,100}$", partner.street2):
            message.append(_("- Street2 should be min 3 and max 100 characters"))
        if not re.match("^.{3,100}$", partner.city or ""):
            message.append(_("- City required min 3 and max 100 characters"))
        if partner.country_id.code == "IN" and not re.match("^.{3,50}$", partner.state_id.name or ""):
            message.append(_("- State required min 3 and max 50 characters"))
        if partner.country_id.code == "IN" and not re.match("^[0-9]{6,}$", partner.zip or ""):
            message.append(_("- Zip code required 6 digits"))
        if partner.phone and not re.match("^[0-9]{10,12}$",
            self._l10n_in_edi_extract_digits(partner.phone)
        ):
            message.append(_("- Mobile number should be minimum 10 or maximum 12 digits"))
        if partner.email and (
            not re.match(r"^[a-zA-Z0-9+_.-]+@[a-zA-Z0-9.-]+$", partner.email)
            or not re.match("^.{6,100}$", partner.email)
        ):
            message.append(_("- Email address should be valid and not more then 100 characters"))
        if message:
            message.insert(0, "%s" %(partner.display_name))
        return message

    def _get_l10n_in_edi_saler_buyer_party(self, move):
        return {
            "seller_details": move.company_id.partner_id,
            "dispatch_details": move._l10n_in_get_warehouse_address() or move.company_id.partner_id,
            "buyer_details": move.partner_id,
            "ship_to_details": move.partner_shipping_id or move.partner_id,
        }

    @api.model
    def _get_l10n_in_edi_partner_details(self, partner, set_vat=True, set_phone_and_email=True,
            is_overseas=False, pos_state_id=False):
        """
            Create the dictionary based partner details
            if set_vat is true then, vat(GSTIN) and legal name(LglNm) is added
            if set_phone_and_email is true then phone and email is add
            if set_pos is true then state code from partner or passed state_id is added as POS(place of supply)
            if is_overseas is true then pin is 999999 and GSTIN(vat) is URP and Stcd is .
            if pos_state_id is passed then we use set POS
        """
        zip_digits = self._l10n_in_edi_extract_digits(partner.zip)
        partner_details = {
            "Addr1": partner.street or "",
            "Loc": partner.city or "",
            "Pin": zip_digits and int(zip_digits) or "",
            "Stcd": partner.state_id.l10n_in_tin or "",
        }
        if partner.street2:
            partner_details.update({"Addr2": partner.street2})
        if set_phone_and_email:
            if partner.email:
                partner_details.update({"Em": partner.email})
            if partner.phone:
                partner_details.update({"Ph": self._l10n_in_edi_extract_digits(partner.phone)})
        if pos_state_id:
            partner_details.update({"POS": pos_state_id.l10n_in_tin or ""})
        if set_vat:
            partner_details.update({
                "LglNm": partner.commercial_partner_id.name,
                "GSTIN": partner.vat or "URP",
            })
        else:
            partner_details.update({"Nm": partner.name or partner.commercial_partner_id.name})
        # For no country I would suppose it is India, so not sure this is super right
        if is_overseas and (not partner.country_id or partner.country_id.code != 'IN'):
            partner_details.update({
                "GSTIN": "URP",
                "Pin": 999999,
                "Stcd": "96",
                "POS": "96",
            })
        return partner_details

    @api.model
    def _l10n_in_round_value(self, amount, precision_digits=2):
        """
            This method is call for rounding.
            If anything is wrong with rounding then we quick fix in method
        """
        value = round(amount, precision_digits)
        # avoid -0.0
        return value if value else 0.0

    def _get_l10n_in_edi_line_details(self, index, line, line_tax_details):
        """
        Create the dictionary with line details
        return {
            account.move.line('1'): {....},
            account.move.line('2'): {....},
            ....
        }
        """
        sign = line.move_id.is_inbound() and -1 or 1
        tax_details_by_code = self._get_l10n_in_tax_details_by_line_code(line_tax_details.get("tax_details", {}))
        quantity = line.quantity
        full_discount_or_zero_quantity = line.discount == 100.00 or float_is_zero(quantity, 3)
        if full_discount_or_zero_quantity:
            unit_price_in_inr = line.currency_id._convert(
                line.price_unit,
                line.company_currency_id,
                line.company_id,
                line.date or fields.Date.context_today(self)
                )
        else:
            unit_price_in_inr = ((sign * line.balance) / (1 - (line.discount / 100))) / quantity

        if unit_price_in_inr < 0 and quantity < 0:
            # If unit price and quantity both is negative then
            # We set unit price and quantity as positive because
            # government does not accept negative in qty or unit price
            unit_price_in_inr = unit_price_in_inr * -1
            quantity = quantity * -1
        return {
            "SlNo": str(index),
            "PrdDesc": line.name.replace("\n", ""),
            "IsServc": line.product_id.type == "service" and "Y" or "N",
            "HsnCd": self._l10n_in_edi_extract_digits(line.product_id.l10n_in_hsn_code),
            "Qty": self._l10n_in_round_value(quantity or 0.0, 3),
            "Unit": line.product_uom_id.l10n_in_code and line.product_uom_id.l10n_in_code.split("-")[0] or "OTH",
            # Unit price in company currency and tax excluded so its different then price_unit
            "UnitPrice": self._l10n_in_round_value(unit_price_in_inr, 3),
            # total amount is before discount
            "TotAmt": self._l10n_in_round_value(unit_price_in_inr * quantity),
            "Discount": self._l10n_in_round_value((unit_price_in_inr * quantity) * (line.discount / 100)),
            "AssAmt": self._l10n_in_round_value((sign * line.balance)),
            "GstRt": self._l10n_in_round_value(tax_details_by_code.get("igst_rate", 0.00) or (
                tax_details_by_code.get("cgst_rate", 0.00) + tax_details_by_code.get("sgst_rate", 0.00)), 3),
            "IgstAmt": self._l10n_in_round_value(tax_details_by_code.get("igst_amount", 0.00)),
            "CgstAmt": self._l10n_in_round_value(tax_details_by_code.get("cgst_amount", 0.00)),
            "SgstAmt": self._l10n_in_round_value(tax_details_by_code.get("sgst_amount", 0.00)),
            "CesRt": self._l10n_in_round_value(tax_details_by_code.get("cess_rate", 0.00), 3),
            "CesAmt": self._l10n_in_round_value(tax_details_by_code.get("cess_amount", 0.00)),
            "CesNonAdvlAmt": self._l10n_in_round_value(
                tax_details_by_code.get("cess_non_advol_amount", 0.00)),
            "StateCesRt": self._l10n_in_round_value(tax_details_by_code.get("state_cess_rate_amount", 0.00), 3),
            "StateCesAmt": self._l10n_in_round_value(tax_details_by_code.get("state_cess_amount", 0.00)),
            "StateCesNonAdvlAmt": self._l10n_in_round_value(
                tax_details_by_code.get("state_cess_non_advol_amount", 0.00)),
            "OthChrg": self._l10n_in_round_value(tax_details_by_code.get("other_amount", 0.00)),
            "TotItemVal": self._l10n_in_round_value(((sign * line.balance) + line_tax_details.get("tax_amount", 0.00))),
        }

    def _l10n_in_edi_generate_invoice_json_managing_negative_lines(self, invoice, json_payload):
        """Set negative lines against positive lines as discount with same HSN code and tax rate

            With negative lines

            product name | hsn code | unit price | qty | discount | total
            =============================================================
            product A    | 123456   | 1000       | 1   | 100      |  900
            product B    | 123456   | 1500       | 2   | 0        | 3000
            Discount     | 123456   | -300       | 1   | 0        | -300

            Converted to without negative lines

            product name | hsn code | unit price | qty | discount | total
            =============================================================
            product A    | 123456   | 1000       | 1   | 100      |  900
            product B    | 123456   | 1500       | 2   | 300      | 2700

            totally discounted lines are kept as 0, though
        """
        def discount_group_key(line_vals):
            return "%s-%s"%(line_vals['HsnCd'], line_vals['GstRt'])

        def put_discount_on(discount_line_vals, other_line_vals):
            discount = discount_line_vals['AssAmt'] * -1
            discount_to_allow = other_line_vals['AssAmt']
            if float_compare(discount_to_allow, discount, precision_rounding=invoice.currency_id.rounding) < 0:
                # Update discount line, needed when discount is more then max line, in short remaining_discount is not zero
                discount_line_vals.update({
                    'AssAmt': self._l10n_in_round_value(discount_line_vals['AssAmt'] + other_line_vals['AssAmt']),
                    'IgstAmt': self._l10n_in_round_value(discount_line_vals['IgstAmt'] + other_line_vals['IgstAmt']),
                    'CgstAmt': self._l10n_in_round_value(discount_line_vals['CgstAmt'] + other_line_vals['CgstAmt']),
                    'SgstAmt': self._l10n_in_round_value(discount_line_vals['SgstAmt'] + other_line_vals['SgstAmt']),
                    'CesAmt': self._l10n_in_round_value(discount_line_vals['CesAmt'] + other_line_vals['CesAmt']),
                    'CesNonAdvlAmt': self._l10n_in_round_value(discount_line_vals['CesNonAdvlAmt'] + other_line_vals['CesNonAdvlAmt']),
                    'StateCesAmt': self._l10n_in_round_value(discount_line_vals['StateCesAmt'] + other_line_vals['StateCesAmt']),
                    'StateCesNonAdvlAmt': self._l10n_in_round_value(discount_line_vals['StateCesNonAdvlAmt'] + other_line_vals['StateCesNonAdvlAmt']),
                    'OthChrg': self._l10n_in_round_value(discount_line_vals['OthChrg'] + other_line_vals['OthChrg']),
                    'TotItemVal': self._l10n_in_round_value(discount_line_vals['TotItemVal'] + other_line_vals['TotItemVal']),
                })
                other_line_vals.update({
                    'Discount': self._l10n_in_round_value(other_line_vals['Discount'] + discount_to_allow),
                    'AssAmt': 0.00,
                    'IgstAmt': 0.00,
                    'CgstAmt': 0.00,
                    'SgstAmt': 0.00,
                    'CesAmt': 0.00,
                    'CesNonAdvlAmt': 0.00,
                    'StateCesAmt': 0.00,
                    'StateCesNonAdvlAmt': 0.00,
                    'OthChrg': 0.00,
                    'TotItemVal': 0.00,
                })
                return False
            other_line_vals.update({
                'Discount': self._l10n_in_round_value(other_line_vals['Discount'] + discount),
                'AssAmt': self._l10n_in_round_value(other_line_vals['AssAmt'] + discount_line_vals['AssAmt']),
                'IgstAmt': self._l10n_in_round_value(other_line_vals['IgstAmt'] + discount_line_vals['IgstAmt']),
                'CgstAmt': self._l10n_in_round_value(other_line_vals['CgstAmt'] + discount_line_vals['CgstAmt']),
                'SgstAmt': self._l10n_in_round_value(other_line_vals['SgstAmt'] + discount_line_vals['SgstAmt']),
                'CesAmt': self._l10n_in_round_value(other_line_vals['CesAmt'] + discount_line_vals['CesAmt']),
                'CesNonAdvlAmt': self._l10n_in_round_value(other_line_vals['CesNonAdvlAmt'] + discount_line_vals['CesNonAdvlAmt']),
                'StateCesAmt': self._l10n_in_round_value(other_line_vals['StateCesAmt'] + discount_line_vals['StateCesAmt']),
                'StateCesNonAdvlAmt': self._l10n_in_round_value(other_line_vals['StateCesNonAdvlAmt'] + discount_line_vals['StateCesNonAdvlAmt']),
                'OthChrg': self._l10n_in_round_value(other_line_vals['OthChrg'] + discount_line_vals['OthChrg']),
                'TotItemVal': self._l10n_in_round_value(other_line_vals['TotItemVal'] + discount_line_vals['TotItemVal']),
            })
            return True

        discount_lines = []
        for discount_line in json_payload['ItemList'].copy(): #to be sure to not skip in the loop:
            if discount_line['AssAmt'] < 0:
                discount_lines.append(discount_line)
                json_payload['ItemList'].remove(discount_line)
        if not discount_lines:
            return json_payload

        lines_grouped_and_sorted = defaultdict(list)
        for line in sorted(json_payload['ItemList'], key=lambda i: i['AssAmt'], reverse=True):
            lines_grouped_and_sorted[discount_group_key(line)].append(line)

        for discount_line in discount_lines:
            apply_discount_on_lines = lines_grouped_and_sorted.get(discount_group_key(discount_line), [])
            for apply_discount_on in apply_discount_on_lines:
                if put_discount_on(discount_line, apply_discount_on):
                    break
        return json_payload

    # def _l10n_in_edi_generate_invoice_json(self, invoice):
    #     tax_details = self._l10n_in_prepare_edi_tax_details(invoice)
    #     saler_buyer = self._get_l10n_in_edi_saler_buyer_party(invoice)
    #     tax_details_by_code = self._get_l10n_in_tax_details_by_line_code(tax_details.get("tax_details", {}))
    #     is_intra_state = invoice.l10n_in_state_id == invoice.company_id.state_id
    #     is_overseas = invoice.l10n_in_gst_treatment == "overseas"
    #     lines = invoice.invoice_line_ids.filtered(lambda line: line.display_type not in ('line_note', 'line_section', 'rounding'))
    #     global_discount_line = lines.filtered(self._l10n_in_is_global_discount)
    #     lines -= global_discount_line
    #     tax_details_per_record = tax_details.get("tax_details_per_record")
    #     sign = invoice.is_inbound() and -1 or 1
    #     rounding_amount = sum(line.balance for line in invoice.line_ids if line.display_type == 'rounding') * sign
    #     global_discount_amount = sum(line.balance for line in global_discount_line) * sign * -1
    #     json_payload = {
    #         "Version": "1.1",
    #         "TranDtls": {
    #             "TaxSch": "GST",
    #             "SupTyp": self._l10n_in_get_supply_type(invoice, tax_details_by_code),
    #             "RegRev": tax_details_by_code.get("is_reverse_charge") and "Y" or "N",
    #             "IgstOnIntra": is_intra_state and tax_details_by_code.get("igst") and "Y" or "N"},
    #         "DocDtls": {
    #             "Typ": invoice.move_type == "out_refund" and "CRN" or "INV",
    #             "No": invoice.name,
    #             "Dt": invoice.invoice_date.strftime("%d/%m/%Y")},
    #         "SellerDtls": self._get_l10n_in_edi_partner_details(saler_buyer.get("seller_details")),
    #         "BuyerDtls": self._get_l10n_in_edi_partner_details(
    #             saler_buyer.get("buyer_details"), pos_state_id=invoice.l10n_in_state_id, is_overseas=is_overseas),
    #         "ItemList": [
    #             self._get_l10n_in_edi_line_details(index, line, tax_details_per_record.get(line, {}))
    #             for index, line in enumerate(lines, start=1)
    #         ],
    #         "ValDtls": {
    #             "AssVal": self._l10n_in_round_value(tax_details.get("base_amount") + global_discount_amount),
    #             "CgstVal": self._l10n_in_round_value(tax_details_by_code.get("cgst_amount", 0.00)),
    #             "SgstVal": self._l10n_in_round_value(tax_details_by_code.get("sgst_amount", 0.00)),
    #             "IgstVal": self._l10n_in_round_value(tax_details_by_code.get("igst_amount", 0.00)),
    #             "CesVal": self._l10n_in_round_value((
    #                 tax_details_by_code.get("cess_amount", 0.00)
    #                 + tax_details_by_code.get("cess_non_advol_amount", 0.00)),
    #             ),
    #             "StCesVal": self._l10n_in_round_value((
    #                 tax_details_by_code.get("state_cess_amount", 0.00)
    #                 + tax_details_by_code.get("state_cess_non_advol_amount", 0.00)),
    #             ),
    #             "Discount": self._l10n_in_round_value(global_discount_amount),
    #             "RndOffAmt": self._l10n_in_round_value(
    #                 rounding_amount),
    #             "TotInvVal": self._l10n_in_round_value(
    #                 (tax_details.get("base_amount") + tax_details.get("tax_amount") + rounding_amount)),
    #         },
    #     }
    #     if invoice.company_currency_id != invoice.currency_id:
    #         json_payload["ValDtls"].update({
    #             "TotInvValFc": self._l10n_in_round_value(
    #                 (tax_details.get("base_amount_currency") + tax_details.get("tax_amount_currency")))
    #         })
    #     if saler_buyer.get("seller_details") != saler_buyer.get("dispatch_details"):
    #         json_payload.update({
    #             "DispDtls": self._get_l10n_in_edi_partner_details(saler_buyer.get("dispatch_details"),
    #                 set_vat=False, set_phone_and_email=False)
    #         })
    #     if saler_buyer.get("buyer_details") != saler_buyer.get("ship_to_details"):
    #         json_payload.update({
    #             "ShipDtls": self._get_l10n_in_edi_partner_details(saler_buyer.get("ship_to_details"), is_overseas=is_overseas)
    #         })
    #     if is_overseas:
    #         json_payload.update({
    #             "ExpDtls": {
    #                 "RefClm": tax_details_by_code.get("igst") and "Y" or "N",
    #                 "ForCur": invoice.currency_id.name,
    #                 "CntCode": saler_buyer.get("buyer_details").country_id.code or "",
    #             }
    #         })
    #         if invoice.l10n_in_shipping_bill_number:
    #             json_payload["ExpDtls"].update({
    #                 "ShipBNo": invoice.l10n_in_shipping_bill_number,
    #             })
    #         if invoice.l10n_in_shipping_bill_date:
    #             json_payload["ExpDtls"].update({
    #                 "ShipBDt": invoice.l10n_in_shipping_bill_date.strftime("%d/%m/%Y"),
    #             })
    #         if invoice.l10n_in_shipping_port_code_id:
    #             json_payload["ExpDtls"].update({
    #                 "Port": invoice.l10n_in_shipping_port_code_id.code
    #             })
    #     if not invoice._l10n_in_edi_is_managing_invoice_negative_lines_allowed():
    #         return json_payload
    #     return self._l10n_in_edi_generate_invoice_json_managing_negative_lines(invoice, json_payload)
    def _l10n_in_edi_generate_invoice_json(self, invoice):
        """
        COMPLETE REWRITE: Use item_delivery_ids instead of invoice_line_ids
        """
        if self.code != 'in_einvoice_1_03':
            return super()._l10n_in_edi_generate_invoice_json(invoice)
        
        item_lines = invoice.item_delivery_ids
        if not item_lines:
            raise UserError(_('No delivery item lines found for e-invoice generation.'))
        
        saler_buyer = self._get_l10n_in_edi_saler_buyer_party(invoice)
        is_intra_state = invoice.l10n_in_state_id == invoice.company_id.state_id
        is_overseas = invoice.l10n_in_gst_treatment == "overseas"
        
        # Calculate totals from item_delivery_ids
        total_assessable = sum(item.price_subtotal for item in item_lines)
        total_cgst = sum(item.cgst_amount for item in item_lines)
        total_sgst = sum(item.sgst_amount for item in item_lines)
        total_igst = sum(item.igst_amount for item in item_lines)
        total_value = sum(item.price_total for item in item_lines)
        
        # Determine supply type
        supply_type = "B2B"
        if is_overseas:
            supply_type = "EXPWP" if total_igst > 0 else "EXPWOP"
        elif invoice.l10n_in_gst_treatment == "special_economic_zone":
            supply_type = "SEZWP" if total_igst > 0 else "SEZWOP"
        elif invoice.l10n_in_gst_treatment == "deemed_export":
            supply_type = "DEXP"
        
        json_payload = {
            "Version": "1.1",
            "TranDtls": {
                "TaxSch": "GST",
                "SupTyp": supply_type,
                "RegRev": "N",
                "IgstOnIntra": "Y" if (is_intra_state and total_igst > 0) else "N"
            },
            "DocDtls": {
                "Typ": "CRN" if invoice.move_type == "out_refund" else "INV",
                "No": invoice.name,
                "Dt": invoice.invoice_date.strftime("%d/%m/%Y")
            },
            "SellerDtls": self._get_l10n_in_edi_partner_details(saler_buyer["seller_details"]),
            "BuyerDtls": self._get_l10n_in_edi_partner_details(
                saler_buyer["buyer_details"], 
                pos_state_id=invoice.l10n_in_state_id, 
                is_overseas=is_overseas
            ),
            "ItemList": [
                self._get_l10n_in_edi_item_line_details(item, idx, invoice)
                for idx, item in enumerate(item_lines, 1)
            ],
            "ValDtls": {
                "AssVal": self._l10n_in_round_value(total_assessable, 2),
                "CgstVal": self._l10n_in_round_value(total_cgst, 2),
                "SgstVal": self._l10n_in_round_value(total_sgst, 2),
                "IgstVal": self._l10n_in_round_value(total_igst, 2),
                "CesVal": 0.0,
                "StCesVal": 0.0,
                "Discount": 0.0,
                "OthChrg": 0.0,
                "RndOffAmt": 0.0,
                "TotInvVal": self._l10n_in_round_value(total_value, 2),
            },
        }
        
        # Add shipping/dispatch details if different
        if saler_buyer["seller_details"] != saler_buyer["dispatch_details"]:
            json_payload["DispDtls"] = self._get_l10n_in_edi_partner_details(
                saler_buyer["dispatch_details"], set_vat=False, set_phone_and_email=False
            )
        
        if saler_buyer["buyer_details"] != saler_buyer["ship_to_details"]:
            json_payload["ShipDtls"] = self._get_l10n_in_edi_partner_details(
                saler_buyer["ship_to_details"], is_overseas=is_overseas
            )
        
        # Export details
        if is_overseas:
            exp_dtls = {
                "RefClm": "Y" if total_igst > 0 else "N",
                "ForCur": invoice.currency_id.name,
                "CntCode": saler_buyer["buyer_details"].country_id.code or "",
            }
            if invoice.l10n_in_shipping_bill_number:
                exp_dtls["ShipBNo"] = invoice.l10n_in_shipping_bill_number
            if invoice.l10n_in_shipping_bill_date:
                exp_dtls["ShipBDt"] = invoice.l10n_in_shipping_bill_date.strftime("%d/%m/%Y")
            if invoice.l10n_in_shipping_port_code_id:
                exp_dtls["Port"] = invoice.l10n_in_shipping_port_code_id.code
            json_payload["ExpDtls"] = exp_dtls
        
        return json_payload

    # def _get_l10n_in_edi_item_line_details(self, item, index, invoice):
    #     """
    #     Generate item-wise line details for e-invoice from item_delivery_ids
    #     """
    #     extract_digits = self._l10n_in_edi_extract_digits
    #     sign = invoice.is_inbound() and -1 or 1
        
    #     # Get HSN code from item
    #     hsn_code = extract_digits(item.hsn_code or "")
        
    #     # Calculate item values
    #     unit_price = item.rate or 0.0
    #     quantity = item.quantity or 0.0
    #     discount = item.discount or 0.0
        
    #     # Calculate gross and taxable amounts
    #     gross_amount = unit_price * quantity
    #     discount_amount = (gross_amount * discount) / 100 if discount else 0.0
    #     taxable_amount = gross_amount - discount_amount
        
    #     # Get tax rates from item (you may need to adjust based on your tax configuration)
    #     cgst_rate = item.cgst_rate or 0.0
    #     sgst_rate = item.sgst_rate or 0.0
    #     igst_rate = item.igst_rate or 0.0
    #     cess_rate = item.cess_rate or 0.0
        
    #     # Calculate tax amounts
    #     cgst_amount = (taxable_amount * cgst_rate) / 100
    #     sgst_amount = (taxable_amount * sgst_rate) / 100
    #     igst_amount = (taxable_amount * igst_rate) / 100
    #     cess_amount = (taxable_amount * cess_rate) / 100 if cess_rate else 0.0
        
    #     total_amount = taxable_amount + cgst_amount + sgst_amount + igst_amount + cess_amount
        
    #     item_details = {
    #         "SlNo": str(index),
    #         "PrdDesc": item.item_name or "",
    #         "IsServc": item.is_service and "Y" or "N",
    #         "HsnCd": hsn_code,
    #         "Qty": round(quantity, 2),
    #         "Unit": item.uom or "OTH",
    #         "UnitPrice": round(unit_price, 2),
    #         "TotAmt": round(gross_amount, 2),
    #         "Discount": round(discount_amount, 2),
    #         "AssAmt": round(taxable_amount, 2),
    #         "GstRt": round(cgst_rate + sgst_rate + igst_rate, 2),
    #         "CgstAmt": round(cgst_amount, 2),
    #         "SgstAmt": round(sgst_amount, 2),
    #         "IgstAmt": round(igst_amount, 2),
    #         "CesRt": round(cess_rate, 2) if cess_rate else 0.0,
    #         "CesAmt": round(cess_amount, 2) if cess_amount else 0.0,
    #         "CesNonAdvlAmt": 0.0,
    #         "StateCesRt": 0.0,
    #         "StateCesAmt": 0.0,
    #         "StateCesNonAdvlAmt": 0.0,
    #         "OthChrg": 0.0,
    #         "TotItemVal": round(total_amount, 2),
    #     }
        
    #     # Add batch details if available
    #     if hasattr(item, 'batch_name') and item.batch_name:
    #         item_details['BchDtls'] = {
    #             "Nm": item.batch_name[:20],  # Max 20 chars
    #         }
    #         if hasattr(item, 'expiry_date') and item.expiry_date:
    #             item_details['BchDtls']['ExpDt'] = item.expiry_date.strftime("%d/%m/%Y")
        
    #     return item_details
    def _get_l10n_in_edi_item_line_details(self, item, index, invoice):
        """
        Generate item details from item_delivery_ids
        """
        hsn_code = self._l10n_in_edi_extract_digits(item.hsn_code or "")
        unit_price = item.price_unit or 0.0
        quantity = item.order_qty or 0.0
        gross_amount = unit_price * quantity
        taxable_amount = item.price_subtotal or gross_amount
        
        cgst_rate = item.cgst_percent or 0.0
        sgst_rate = item.sgst_percent or 0.0
        igst_rate = item.igst_percent or 0.0
        total_gst_rate = cgst_rate + sgst_rate + igst_rate
        
        return {
            "SlNo": str(index),
            "PrdDesc": item.item_name or "",
            "IsServc": "Y" if hsn_code.startswith("99") else "N",
            "HsnCd": hsn_code,
            "Qty": self._l10n_in_round_value(quantity, 3),
            "Unit": "OTH",
            "UnitPrice": self._l10n_in_round_value(unit_price, 3),
            "TotAmt": self._l10n_in_round_value(gross_amount, 2),
            "Discount": 0.0,
            "AssAmt": self._l10n_in_round_value(taxable_amount, 2),
            "GstRt": self._l10n_in_round_value(total_gst_rate, 3),
            "CgstAmt": self._l10n_in_round_value(item.cgst_amount or 0.0, 2),
            "SgstAmt": self._l10n_in_round_value(item.sgst_amount or 0.0, 2),
            "IgstAmt": self._l10n_in_round_value(item.igst_amount or 0.0, 2),
            "CesRt": 0.0,
            "CesAmt": 0.0,
            "CesNonAdvlAmt": 0.0,
            "StateCesRt": 0.0,
            "StateCesAmt": 0.0,
            "StateCesNonAdvlAmt": 0.0,
            "OthChrg": 0.0,
            "TotItemVal": self._l10n_in_round_value(item.price_total or 0.0, 2),
        }

    
    # def _update_invoice_totals(self, json_payload, invoice, tax_details):
    #     """
    #     Update the invoice totals in JSON based on item lines
    #     """
    #     item_lines = invoice.item_delivery_ids
        
    #     # Calculate totals from items
    #     total_assessable_value = sum(
    #         (item.quantity * item.rate * (1 - (item.discount or 0) / 100)) 
    #         for item in item_lines
    #     )
        
    #     total_cgst = sum(
    #         (item.quantity * item.rate * (1 - (item.discount or 0) / 100) * (item.cgst_rate or 0) / 100) 
    #         for item in item_lines
    #     )
        
    #     total_sgst = sum(
    #         (item.quantity * item.rate * (1 - (item.discount or 0) / 100) * (item.sgst_rate or 0) / 100) 
    #         for item in item_lines
    #     )
        
    #     total_igst = sum(
    #         (item.quantity * item.rate * (1 - (item.discount or 0) / 100) * (item.igst_rate or 0) / 100) 
    #         for item in item_lines
    #     )
        
    #     total_cess = sum(
    #         (item.quantity * item.rate * (1 - (item.discount or 0) / 100) * (item.cess_rate or 0) / 100) 
    #         for item in item_lines if hasattr(item, 'cess_rate') and item.cess_rate
    #     )
        
    #     total_invoice_value = total_assessable_value + total_cgst + total_sgst + total_igst + total_cess
        
    #     # Update ValDtls in JSON
    #     json_payload['ValDtls'] = {
    #         "AssVal": round(total_assessable_value, 2),
    #         "CgstVal": round(total_cgst, 2),
    #         "SgstVal": round(total_sgst, 2),
    #         "IgstVal": round(total_igst, 2),
    #         "CesVal": round(total_cess, 2),
    #         "StCesVal": 0.0,
    #         "Discount": 0.0,
    #         "OthChrg": 0.0,
    #         "RndOffAmt": round(invoice.amount_total - total_invoice_value, 2),
    #         "TotInvVal": round(invoice.amount_total, 2),
    #     }
    def _update_invoice_totals(self, json_payload, invoice, tax_details):
        """
        Update the invoice totals in JSON based on item lines
        Using actual computed values from your stock.picking.item.line model
        """
        item_lines = invoice.item_delivery_ids
        
        # Calculate totals from items using your model's computed fields
        total_assessable_value = sum(item.price_subtotal for item in item_lines)
        
        total_cgst = sum(item.cgst_amount for item in item_lines)
        total_sgst = sum(item.sgst_amount for item in item_lines)
        total_igst = sum(item.igst_amount for item in item_lines)
        
        # Total tax
        total_tax = sum(item.price_tax for item in item_lines)
        
        # Total invoice value from item lines
        total_invoice_value = sum(item.price_total for item in item_lines)
        
        # Calculate rounding - this should be small (between -99.99 and 99.99)
        # Use invoice.amount_total only if it exists and is properly set
        # Otherwise use calculated total from items
        if hasattr(invoice, 'amount_total') and invoice.amount_total:
            invoice_total = invoice.amount_total
            rounding_amount = invoice_total - total_invoice_value
            # Ensure rounding is within acceptable range
            if abs(rounding_amount) > 99.99:
                # If rounding is too large, it means amount_total is wrong
                # Use calculated total instead
                invoice_total = total_invoice_value
                rounding_amount = 0.0
        else:
            # No amount_total field, use calculated total
            invoice_total = total_invoice_value
            rounding_amount = 0.0
        
        # Update ValDtls in JSON
        json_payload['ValDtls'] = {
            "AssVal": self._l10n_in_round_value(total_assessable_value, 2),
            "CgstVal": self._l10n_in_round_value(total_cgst, 2),
            "SgstVal": self._l10n_in_round_value(total_sgst, 2),
            "IgstVal": self._l10n_in_round_value(total_igst, 2),
            "CesVal": 0.0,  # Add if you have cess
            "StCesVal": 0.0,
            "Discount": 0.0,  # Add if you have discount field
            "OthChrg": 0.0,
            "RndOffAmt": self._l10n_in_round_value(rounding_amount, 2),
            "TotInvVal": self._l10n_in_round_value(invoice_total, 2),
        }


    @api.model
    def _l10n_in_prepare_edi_tax_details(self, move, in_foreign=False, filter_invl_to_apply=None):
        def l10n_in_grouping_key_generator(base_line, tax_values):
            invl = base_line['record']
            tax = tax_values['tax_repartition_line'].tax_id
            tags = tax_values['tax_repartition_line'].tag_ids
            line_code = "other"
            if not invl.currency_id.is_zero(tax_values['tax_amount_currency']):
                if any(tag in tags for tag in self.env.ref("l10n_in.tax_tag_cess")):
                    if tax.amount_type != "percent":
                        line_code = "cess_non_advol"
                    else:
                        line_code = "cess"
                elif any(tag in tags for tag in self.env.ref("l10n_in.tax_tag_state_cess")):
                    if tax.amount_type != "percent":
                        line_code = "state_cess_non_advol"
                    else:
                        line_code = "state_cess"
                else:
                    for gst in ["cgst", "sgst", "igst"]:
                        if any(tag in tags for tag in self.env.ref("l10n_in.tax_tag_%s"%(gst))):
                            line_code = gst
                        # need to separate rc tax value so it's not pass to other values
                        if any(tag in tags for tag in self.env.ref("l10n_in.tax_tag_%s_rc" % (gst))):
                            line_code = gst + '_rc'
            return {
                "tax": tax,
                "base_product_id": invl.product_id,
                "tax_product_id": invl.product_id,
                "base_product_uom_id": invl.product_uom_id,
                "tax_product_uom_id": invl.product_uom_id,
                "line_code": line_code,
            }

        def l10n_in_filter_to_apply(base_line, tax_values):
            if base_line['record'].display_type == 'rounding':
                return False
            return True

        return move._prepare_edi_tax_details(
            filter_to_apply=l10n_in_filter_to_apply,
            grouping_key_generator=l10n_in_grouping_key_generator,
            filter_invl_to_apply=filter_invl_to_apply,
        )

    @api.model
    def _get_l10n_in_tax_details_by_line_code(self, tax_details):
        l10n_in_tax_details = {}
        for tax_detail in tax_details.values():
            if tax_detail["tax"].l10n_in_reverse_charge:
                l10n_in_tax_details.setdefault("is_reverse_charge", True)
            l10n_in_tax_details.setdefault("%s_rate" % (tax_detail["line_code"]), tax_detail["tax"].amount)
            l10n_in_tax_details.setdefault("%s_amount" % (tax_detail["line_code"]), 0.00)
            l10n_in_tax_details.setdefault("%s_amount_currency" % (tax_detail["line_code"]), 0.00)
            l10n_in_tax_details["%s_amount" % (tax_detail["line_code"])] += tax_detail["tax_amount"]
            l10n_in_tax_details["%s_amount_currency" % (tax_detail["line_code"])] += tax_detail["tax_amount_currency"]
        return l10n_in_tax_details

    def _l10n_in_get_supply_type(self, move, tax_details_by_code):
        supply_type = "B2B"
        if move.l10n_in_gst_treatment in ("overseas", "special_economic_zone") and tax_details_by_code.get("igst_amount"):
            supply_type = move.l10n_in_gst_treatment == "overseas" and "EXPWP" or "SEZWP"
        elif move.l10n_in_gst_treatment in ("overseas", "special_economic_zone"):
            supply_type = move.l10n_in_gst_treatment == "overseas" and "EXPWOP" or "SEZWOP"
        elif move.l10n_in_gst_treatment == "deemed_export":
            supply_type = "DEXP"
        return supply_type

    #================================ API methods ===========================

    @api.model
    def _l10n_in_edi_no_config_response(self):
        return {'error': [{
            'code': '0',
            'message': _(
                "Ensure GST Number set on company setting and API are Verified."
            )}
        ]}

    @api.model
    def _l10n_in_edi_get_token(self, company):
        sudo_company = company.sudo()
        if sudo_company.l10n_in_edi_username and sudo_company._l10n_in_edi_token_is_valid():
            return sudo_company.l10n_in_edi_token
        elif sudo_company.l10n_in_edi_username and sudo_company.l10n_in_edi_password:
            self._l10n_in_edi_authenticate(company)
            return sudo_company.l10n_in_edi_token
        return False

    @api.model
    def _l10n_in_edi_connect_to_server(self, company, url_path, params):
        user_token = self.env["iap.account"].get("l10n_in_edi")
        params.update({
            "account_token": user_token.account_token,
            "dbuuid": self.env["ir.config_parameter"].sudo().get_param("database.uuid"),
            "username": company.sudo().l10n_in_edi_username,
            "gstin": company.vat,
        })
        if company.sudo().l10n_in_edi_production_env:
            default_endpoint = DEFAULT_IAP_ENDPOINT
        else:
            default_endpoint = DEFAULT_IAP_TEST_ENDPOINT
        endpoint = self.env["ir.config_parameter"].sudo().get_param("l10n_in_edi.endpoint", default_endpoint)
        url = "%s%s" % (endpoint, url_path)
        try:
            return jsonrpc(url, params=params, timeout=25)
        except AccessError as e:
            _logger.warning("Connection error: %s", e.args[0])
            return {
                "error": [{
                    "code": "404",
                    "message": _("Unable to connect to the online E-invoice service."
                        "The web service may be temporary down. Please try again in a moment.")
                }]
            }

    @api.model
    def _l10n_in_edi_authenticate(self, company):
        params = {"password": company.sudo().l10n_in_edi_password}
        response = self._l10n_in_edi_connect_to_server(company, url_path="/iap/l10n_in_edi/1/authenticate", params=params)
        # validity data-time in Indian standard time(UTC+05:30) so remove that gap and store in odoo
        if "data" in response:
            tz = pytz.timezone("Asia/Kolkata")
            local_time = tz.localize(fields.Datetime.to_datetime(response["data"]["TokenExpiry"]))
            utc_time = local_time.astimezone(pytz.utc)
            company.sudo().l10n_in_edi_token_validity = fields.Datetime.to_string(utc_time)
            company.sudo().l10n_in_edi_token = response["data"]["AuthToken"]
        return response

    @api.model
    def _l10n_in_edi_generate(self, company, json_payload):
        token = self._l10n_in_edi_get_token(company)
        if not token:
            return self._l10n_in_edi_no_config_response()
        params = {
            "auth_token": token,
            "json_payload": json_payload,
        }
        return self._l10n_in_edi_connect_to_server(company, url_path="/iap/l10n_in_edi/1/generate", params=params)

    @api.model
    def _l10n_in_edi_get_irn_by_details(self, company, json_payload):
        token = self._l10n_in_edi_get_token(company)
        if not token:
            return self._l10n_in_edi_no_config_response()
        params = {
            "auth_token": token,
        }
        params.update(json_payload)
        return self._l10n_in_edi_connect_to_server(
            company,
            url_path="/iap/l10n_in_edi/1/getirnbydocdetails",
            params=params,
        )

    @api.model
    def _l10n_in_edi_cancel(self, company, json_payload):
        token = self._l10n_in_edi_get_token(company)
        if not token:
            return self._l10n_in_edi_no_config_response()
        params = {
            "auth_token": token,
            "json_payload": json_payload,
        }
        return self._l10n_in_edi_connect_to_server(company, url_path="/iap/l10n_in_edi/1/cancel", params=params)


    # add here new function

    def _get_l10n_in_edi_saler_buyer_party(self, move):
        result = super()._get_l10n_in_edi_saler_buyer_party(move)
        invoice_type = getattr(move, 'invoice_type', False)
        consignee = getattr(move, 'consignee_address_id', False)
        if invoice_type == 'consignee' and consignee:
            result['buyer_details'] = consignee
        else:
            result['buyer_details'] = move.partner_id
        result['ship_to_details'] = result['buyer_details']
        return result

    def _l10n_in_edi_generate_invoice_json(self, invoice):
        result = super()._l10n_in_edi_generate_invoice_json(invoice)

        invoice_type = getattr(invoice, 'invoice_type', False)
        consignee = getattr(invoice, 'consignee_address_id', False)
        if invoice_type == 'consignee' and consignee:
            pos_state = consignee.state_id
        elif invoice_type == 'customer':
            pos_state = invoice.partner_id.state_id
        else:
            return result

        if not pos_state or not pos_state.l10n_in_tin:
            return result

        # Fix BuyerDtls.POS — standard code reads stale stored l10n_in_state_id
        if 'BuyerDtls' in result:
            result['BuyerDtls']['POS'] = pos_state.l10n_in_tin

        # Fix TranDtls.IgstOnIntra.
        # Standard code sets IgstOnIntra="Y" when l10n_in_state_id == company state
        # (is_intra_state=True) AND IGST is present. If the stored l10n_in_state_id
        # is stale (e.g. old consignee state), this flag is wrong and the portal
        # rejects with error [2262]/[2294]. Recompute from the correct POS state.
        if 'TranDtls' in result:
            correct_is_intra = (pos_state == invoice.company_id.state_id)
            if not correct_is_intra:
                # Inter-state supply — IGST is normal, IgstOnIntra must be "N"
                result['TranDtls']['IgstOnIntra'] = 'N'

        return result

    @api.model
    def _get_l10n_in_edi_partner_details(
        self, partner, set_vat=True, set_phone_and_email=True,
        is_overseas=False, pos_state_id=False
    ):
        result = super()._get_l10n_in_edi_partner_details(
            partner,
            set_vat=set_vat,
            set_phone_and_email=set_phone_and_email,
            is_overseas=is_overseas,
            pos_state_id=pos_state_id,
        )
        # Use company name for LglNm
        if set_vat and not is_overseas:
            result['LglNm'] = partner.commercial_partner_id.name or partner.name
        return result
