from odoo import models, fields, api, _
from odoo.exceptions import UserError
import base64
import io
import logging

_logger = logging.getLogger(__name__)


class InvoiceBulkSerialWizard(models.TransientModel):
    _name = 'invoice.bulk.serial.wizard'
    _description = 'Bulk Serial Number Upload from Invoice'

    move_id = fields.Many2one('account.move', string='Invoice', required=True)
    upload_by = fields.Selection([
        ('dc_number', 'DC Number'),
        ('reference_number', 'Reference Number'),
    ], string='Upload By', required=True, default='dc_number')
    import_file = fields.Binary(string='Upload Excel File', attachment=False)
    import_filename = fields.Char(string='File Name')

    def _get_pickings(self):
        """Return all outgoing pickings linked to this invoice."""
        return self.move_id.delivery_ids.filtered(
            lambda p: p.picking_type_code == 'outgoing' and p.state not in ('cancel', 'done')
        )

    def _picking_key(self, picking):
        """Return the identifier string for a picking based on upload_by."""
        if self.upload_by == 'dc_number':
            return (picking.dc_number or picking.name or '').strip()
        return (picking.name or '').strip()

    def action_download_template(self):
        """Generate Excel template for serial-tracked products only."""
        self.ensure_one()
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Font, PatternFill, Alignment
            from openpyxl.utils import get_column_letter
        except ImportError:
            raise UserError(_("openpyxl library is required. Please install it."))

        pickings = self._get_pickings()
        if not pickings:
            raise UserError(_("No active outgoing deliveries found on this invoice."))

        wb = Workbook()
        ws = wb.active
        ws.title = "Serial_Upload"

        id_col_label = 'DC Number' if self.upload_by == 'dc_number' else 'Reference Number'
        headers = [id_col_label, 'Product Code', 'Product Name', 'Line No.', 'Serial Number']
        colors = ['4472C4', '4472C4', '4472C4', '4472C4', 'C00000']

        for col, (h, c) in enumerate(zip(headers, colors), 1):
            cell = ws.cell(row=1, column=col, value=h)
            cell.font = Font(bold=True, color='FFFFFF')
            cell.fill = PatternFill(start_color=c, end_color=c, fill_type='solid')
            cell.alignment = Alignment(horizontal='center')

        row = 2
        for picking in pickings.sorted('dc_number'):
            key = self._picking_key(picking)
            product_qty = {}
            for move in picking.move_ids.filtered(
                lambda m: m.state not in ('cancel', 'done')
                and m.product_id.tracking in ('serial', 'auto_serial')
            ):
                pid = move.product_id.id
                product_qty[pid] = product_qty.get(pid, 0) + move.product_uom_qty

            for pid, qty in sorted(
                product_qty.items(),
                key=lambda x: self.env['product.product'].browse(x[0]).name or '',
            ):
                product = self.env['product.product'].browse(pid)
                for line_no in range(1, int(qty) + 1):
                    ws.cell(row=row, column=1).value = key
                    ws.cell(row=row, column=2).value = product.default_code or ''
                    ws.cell(row=row, column=3).value = product.name or ''
                    ws.cell(row=row, column=4).value = line_no
                    ws.cell(row=row, column=5).value = ''
                    row += 1

        if row == 2:
            raise UserError(_(
                "No serial-tracked products found in the active deliveries. "
                "Non-serial products will be auto-assigned."
            ))

        for col in range(1, 6):
            max_len = max(
                (len(str(ws.cell(r, col).value or '')) for r in range(1, row)),
                default=10,
            )
            ws.column_dimensions[get_column_letter(col)].width = min(max_len + 4, 45)
        ws.freeze_panes = 'A2'

        ws2 = wb.create_sheet("Instructions")
        lines = [
            ("Instructions for Bulk Serial Number Upload", True),
            ("", False),
            ("Column A – %s : Pre-filled. Do NOT modify." % id_col_label, False),
            ("Column B – Product Code    : Pre-filled. Do NOT modify.", False),
            ("Column C – Product Name    : Pre-filled. Do NOT modify.", False),
            ("Column D – Line No.        : Pre-filled. Do NOT modify.", False),
            ("Column E – Serial Number   : FILL IN the serial number for each unit.", False),
            ("", False),
            ("Note: Products WITHOUT serial tracking are auto-assigned.", False),
            ("Note: Serial number must already exist in the system.", False),
            ("Note: Serial number must belong to this invoice's work order.", False),
        ]
        for r, (text, bold) in enumerate(lines, 1):
            cell = ws2.cell(row=r, column=1, value=text)
            if bold:
                cell.font = Font(bold=True, size=11)
        ws2.column_dimensions['A'].width = 75

        output = io.BytesIO()
        wb.save(output)
        output.seek(0)
        encoded = base64.b64encode(output.read()).decode('utf-8')

        attachment = self.env['ir.attachment'].create({
            'name': 'bulk_serial_upload_template.xlsx',
            'type': 'binary',
            'datas': encoded,
            'res_model': self._name,
            'res_id': self.id,
            'public': True,
        })
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/{}?download=true'.format(attachment.id),
            'target': 'new',
        }

    def action_import_serials(self):
        """
        Import serial numbers from file for serial-tracked products.
        Auto-assign for non-serial-tracked products.
        """
        self.ensure_one()
        if not self.import_file:
            raise UserError(_("Please upload an Excel file first."))

        try:
            from openpyxl import load_workbook
        except ImportError:
            raise UserError(_("openpyxl library is required. Please install it."))

        pickings = self._get_pickings()
        if not pickings:
            raise UserError(_("No active outgoing deliveries found on this invoice."))

        sale_order = self.move_id.work_order_id

        # Build lookup: identifier -> picking
        picking_by_key = {}
        for p in pickings:
            key = self._picking_key(p)
            if key:
                picking_by_key[key] = p

        # ── STEP 1: Process serial-tracked products from file ─────────────────
        file_data = base64.b64decode(self.import_file)
        wb = load_workbook(io.BytesIO(file_data), data_only=True)
        ws = wb.active

        errors = []
        serial_success = 0

        for row_num, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            if not any(c for c in row if c not in (None, '')):
                continue

            identifier = str(row[0]).strip() if row[0] is not None else ''
            product_code = str(row[1]).strip() if row[1] is not None else ''
            try:
                line_no = int(float(row[3])) if row[3] is not None else 0
            except (ValueError, TypeError):
                line_no = 0
            serial_name = str(row[4]).strip() if row[4] is not None else ''

            if not identifier or not product_code or not line_no or not serial_name:
                continue

            picking = picking_by_key.get(identifier)
            if not picking:
                errors.append(_("Row %d: '%s' not found in invoice deliveries.") % (row_num, identifier))
                continue

            product = self.env['product.product'].search(
                [('default_code', '=', product_code)], limit=1
            )
            if not product:
                errors.append(_("Row %d: Product code '%s' not found.") % (row_num, product_code))
                continue

            # Only process serial-tracked products here
            if product.tracking not in ('serial', 'auto_serial'):
                continue

            # Validation 1: serial number must exist
            lot = self.env['stock.lot'].search([
                ('name', '=', serial_name),
                ('product_id', '=', product.id),
            ], limit=1)
            if not lot:
                errors.append(_(
                    "Row %d: Serial number '%s' not found."
                ) % (row_num, serial_name))
                continue

            # Validation 2: serial must belong to this sale order
            if sale_order and lot.sale_order_id and lot.sale_order_id != sale_order:
                errors.append(_(
                    "Row %d: Serial number '%s' does not belong to work order '%s'."
                ) % (row_num, serial_name, sale_order.name))
                continue

            # Find the correct move line
            move_lines = picking.move_line_ids.filtered(
                lambda ml: ml.product_id.id == product.id
                and ml.state not in ('done', 'cancel')
            ).sorted('id')

            if not move_lines:
                errors.append(_(
                    "Row %d: No move lines for product '%s' in '%s'. "
                    "Run Check Availability on the DC first."
                ) % (row_num, product_code, identifier))
                continue

            if line_no > len(move_lines):
                errors.append(_(
                    "Row %d: Line No. %d exceeds available lines (%d) for '%s' in '%s'."
                ) % (row_num, line_no, len(move_lines), product_code, identifier))
                continue

            move_lines[line_no - 1].lot_id = lot.id
            serial_success += 1

        if errors:
            raise UserError(_("Upload failed with errors:\n\n") + '\n'.join(errors))

        # ── STEP 2: Auto-assign for non-serial tracked products ────────────────
        auto_success = 0
        auto_errors = []

        for picking in pickings:
            for move in picking.move_ids.filtered(
                lambda m: m.state not in ('cancel', 'done')
                and m.product_id.tracking not in ('serial', 'auto_serial')
            ):
                product = move.product_id
                if product.tracking == 'none':
                    continue

                # Find existing lots for this product linked to this sale order / picking
                domain = [('product_id', '=', product.id)]
                if sale_order:
                    domain.append(('sale_order_id', '=', sale_order.id))

                available_lots = self.env['stock.lot'].search(domain)
                move_lines = move.move_line_ids.filtered(
                    lambda ml: not ml.lot_id and ml.state not in ('done', 'cancel')
                ).sorted('id')

                if not available_lots:
                    auto_errors.append(_(
                        "No lots found for product '%s' in work order '%s' for auto-assign."
                    ) % (product.name, sale_order.name if sale_order else 'N/A'))
                    continue

                lot_iter = iter(available_lots)
                for ml in move_lines:
                    lot = next(lot_iter, None)
                    if not lot:
                        break
                    ml.lot_id = lot.id
                    auto_success += 1

        parts = []
        if serial_success:
            parts.append(_("%d serial number(s) assigned from file.") % serial_success)
        if auto_success:
            parts.append(_("%d serial number(s) auto-assigned for non-serial products.") % auto_success)
        if not parts:
            parts.append(_("No serial numbers were assigned."))

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Bulk Serial Upload'),
                'message': '\n'.join(parts),
                'type': 'success',
                'sticky': False,
            },
        }
