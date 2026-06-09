# import logging
# from markupsafe import Markup
# from odoo import models, fields, api
# from odoo.exceptions import UserError, ValidationError

# _logger = logging.getLogger(__name__)

# import base64
# from io import BytesIO
# from openpyxl import Workbook
# from openpyxl.styles import Font, PatternFill, Alignment



# class ProjectProject(models.Model):
#     _inherit = 'project.project'
#     name = fields.Char(string="Project Name", required=False , readonly=True)  # Override to make optional

#     customer_po = fields.Many2one(
#         'sale.order',
#         string="Customer PO",
#         domain="[('client_order_ref', '!=', False)]"
#     )
#     project_created_date = fields.Date(
#         string="Created Date",
#         default=fields.Date.today,
#     )

#     work_order = fields.Many2one('sale.order',compute='_compute_po_ref', store=True ,string="Sale Order")
#     customer_po_ref = fields.Char(
#         string="Customer PO Number",
#         compute='_compute_po_ref',
#         store=True
#     )
#     work_order_number = fields.Char(
#         string="Work Order",
#         compute='_compute_po_ref',
#         store=True,
#     )
#     customer_name = fields.Char(
#         string="Customer",
#         compute='_compute_customer_name',
#         store=True,
#     )
#     project_deadline = fields.Date(
#         string="Deadline",
#         compute='_compute_project_deadline',
#         store=True,
#     )
#     project_deadline_label = fields.Char(
#         string="Deadline Label",
#         compute='_compute_deadline_label',
#         store=False,
#     )
#     days_to_deadline = fields.Integer(
#         string="Days to Deadline",
#         compute='_compute_deadline_label',
#         store=False,
#     )

#     @api.depends('task_ids.date_deadline')
#     def _compute_project_deadline(self):
#         from datetime import datetime
#         for rec in self:
#             deadlines = [t.date_deadline for t in rec.task_ids if t.date_deadline]
#             if deadlines:
#                 min_dt = min(deadlines)
#                 rec.project_deadline = min_dt.date() if isinstance(min_dt, datetime) else min_dt
#             else:
#                 rec.project_deadline = False

#     def _compute_deadline_label(self):
#         today = fields.Date.today()
#         for rec in self:
#             if not rec.project_deadline:
#                 rec.project_deadline_label = ''
#                 rec.days_to_deadline = 0
#                 continue
#             delta = (rec.project_deadline - today).days
#             rec.days_to_deadline = delta
#             if delta < -1:
#                 rec.project_deadline_label = f"{abs(delta)} days ago"
#             elif delta == -1:
#                 rec.project_deadline_label = "Yesterday"
#             elif delta == 0:
#                 rec.project_deadline_label = "Today"
#             elif delta == 1:
#                 rec.project_deadline_label = "Tomorrow"
#             else:
#                 rec.project_deadline_label = f"In {delta} days"

#     @api.depends('partner_id', 'partner_id.display_name')
#     def _compute_customer_name(self):
#         for rec in self:
#             rec.customer_name = rec.partner_id.display_name or ''

#     @api.constrains('customer_po')
#     def _check_unique_customer_po(self):
#         for rec in self:
#             if rec.customer_po:
#                 existing = self.search([
#                     ('customer_po', '=', rec.customer_po.id),
#                     ('id', '!=', rec.id)
#                 ], limit=1)
#                 if existing:
#                     raise UserError(
#                         f"The Customer PO '{rec.customer_po.client_order_ref}' is already linked to another Project."
#                     )

#     @api.depends('customer_po')
#     def _compute_po_ref(self):
#         for rec in self:
#             rec.customer_po_ref = rec.customer_po.client_order_ref or ''
#             rec.work_order = rec.customer_po or False
#             rec.work_order_number = rec.customer_po.name or ''


#     dc_id = fields.Many2one(
#         'stock.picking',
#         string="Delivery Challan",
#         domain="[('picking_type_code', '=', 'outgoing'), ('sale_id', '!=', False)]"
#     )
#     user_id = fields.Many2one('res.users', string='Salesperson')  # Odoo default field for salesperson
#     serial_number = fields.Char(string="Project Serial", copy=False, readonly=True)

#     @api.model
#     def create(self, vals):
#         # Get today's date
#         today = fields.Date.context_today(self)
#         year = today.year

#         # Determine financial year
#         if today.month < 4:
#             fy = f"{(year - 1) % 100:02d}-{year % 100:02d}"
#         else:
#             fy = f"{year % 100:02d}-{(year + 1) % 100:02d}"

#         # Dynamic sequence code per FY
#         sequence_code = f'project.project.serial.{fy}'

#         # Get or create sequence
#         seq = self.env['ir.sequence'].search([('code', '=', sequence_code)], limit=1)
#         if not seq:
#             seq = self.env['ir.sequence'].sudo().create({
#                 'name': f'Project Serial {fy}',
#                 'code': sequence_code,
#                 'prefix': 'INS',
#                 'padding': 5,
#                 'suffix': f'/{fy}',
#                 'number_next': 1,
#                 'number_increment': 1,
#                 'implementation': 'no_gap',
#             })

#         # Generate serial number
#         serial_number = seq.next_by_code(sequence_code)
#         vals['serial_number'] = serial_number

#         # Set project name if not provided
#         if not vals.get('name'):
#             vals['name'] = serial_number

#         return super(ProjectProject, self).create(vals)
#     def action_view_tasks(self):
#         action = super().action_view_tasks()
#         action['view_mode'] = 'kanban,tree,form,calendar,activity'
#         if 'views' in action:
#             views = action['views']
#             kanban_views = [(vid, vt) for vid, vt in views if vt == 'kanban']
#             other_views = [(vid, vt) for vid, vt in views if vt != 'kanban']
#             if not kanban_views:
#                 kanban_views = [(False, 'kanban')]
#             action['views'] = kanban_views + other_views
#         return action
#     # def action_view_tasks(self):
#     #     action = super().action_view_tasks()
#     #     action['view_mode'] = 'calendar,kanban,tree,form,activity'
#     #     if 'views' in action:
#     #         views = action['views']
#     #         calendar_views = [(vid, vt) for vid, vt in views if vt == 'calendar']
#     #         other_views = [(vid, vt) for vid, vt in views if vt != 'calendar']
#     #         if not calendar_views:
#     #             calendar_views = [(False, 'calendar')]
#     #         action['views'] = calendar_views + other_views
#     #     return action
#     @api.onchange('customer_po')
#     def _onchange_dc_id(self):
#         if self.customer_po:
#             sale_order = self.customer_po
#             self.work_order = sale_order
#             self.partner_id = self.customer_po.partner_id or sale_order.partner_id
#             self.user_id = sale_order.user_id

#     @api.onchange('work_order')
#     def _onchange_work_order(self):
#         if self.work_order:
#             self.partner_id = self.work_order.partner_id
#             self.user_id = self.work_order.user_id

#     _sql_constraints = [
#     ('unique_customer_po', 'unique(customer_po)', 'This Customer PO is already linked to another Project!')
#     ]


# class ProjectTask(models.Model):
#     _inherit = 'project.task'

#     display_name = fields.Char(string="Task Title", readonly=True)  # Override to make optional
#     name = fields.Char( required=False , readonly=True)  # Override to make optional
#     description = fields.Text(string="Task Description")


#     sale_order_id = fields.Many2one(related='project_id.work_order', string='Sale Order', store=True)
#     task_type = fields.Selection(
#         selection=[
#             ('installation', 'Installation'),
#             ('service', 'Service'),
#             ('repair', 'Repair'),
#             ('maintenance', 'Maintenance'),
#             ('inspection', 'Inspection'),
#             ('other', 'Other')
#         ],
#         required=True,
#         string='Task Type',
#         default='installation'
#     )
#     dc_id = fields.Many2one(
#         comodel_name='delivery.booking',
#         string='Delivery Challans',
#         store=True,
#         domain="[('sale_order_id', '=', sale_order_id), ('state', '=', 'delivered')]"
#     )

#     dc_booking_status_html = fields.Html(
#         string='DC Delivery Status',
#         compute='_compute_dc_booking_status_html',
#         store=False,
#         sanitize=False,
#     )

#     STATE_COLORS = {
#         'draft':      ('#6c757d', 'Draft'),
#         'confirmed':  ('#0dcaf0', 'Confirmed'),
#         'dispatched': ('#ffc107', 'Dispatched'),
#         'delivered':  ('#198754', 'Delivered'),
#         'cancel':     ('#dc3545', 'Cancelled'),
#     }

#     @api.depends('sale_order_id')
#     def _compute_dc_booking_status_html(self):
#         for task in self:
#             if not task.sale_order_id:
#                 task.dc_booking_status_html = Markup('')
#                 continue
#             bookings = self.env['delivery.booking'].search([
#                 ('sale_order_id', '=', task.sale_order_id.id)
#             ])
#             if not bookings:
#                 task.dc_booking_status_html = Markup(
#                     '<p style="color:#6c757d;margin:0;">No delivery bookings found.</p>'
#                 )
#                 continue
#             rows = Markup('')
#             for b in bookings:
#                 color, label = self.STATE_COLORS.get(b.state, ('#6c757d', b.state))
#                 dc_name = b.dc_id.dc_number if b.dc_id else '-'
#                 rows += Markup(
#                     '<tr>'
#                     '<td style="padding:4px 8px;border:1px solid #dee2e6;">{booking_name}</td>'
#                     '<td style="padding:4px 8px;border:1px solid #dee2e6;">{dc_name}</td>'
#                     '<td style="padding:4px 8px;border:1px solid #dee2e6;">'
#                     '<span style="background:{color};color:#fff;padding:2px 8px;border-radius:4px;font-size:12px;">{label}</span>'
#                     '</td>'
#                     '</tr>'
#                 ).format(booking_name=b.name, dc_name=dc_name, color=color, label=label)
#             task.dc_booking_status_html = Markup(
#                 '<table style="border-collapse:collapse;width:100%;font-size:13px;">'
#                 '<thead><tr>'
#                 '<th style="padding:4px 8px;border:1px solid #dee2e6;background:#f8f9fa;text-align:left;">Booking No</th>'
#                 '<th style="padding:4px 8px;border:1px solid #dee2e6;background:#f8f9fa;text-align:left;">DC Number</th>'
#                 '<th style="padding:4px 8px;border:1px solid #dee2e6;background:#f8f9fa;text-align:left;">Status</th>'
#                 '</tr></thead>'
#                 '<tbody>{rows}</tbody>'
#                 '</table>'
#             ).format(rows=rows)

#     installation_address = fields.Text(
#         string='Installation Address',
#         compute='_compute_installation_address',
#         store=True
#     )

#     item_delivery_ids = fields.One2many(
#         'stock.picking.item.line',
#         compute='_compute_item_delivery_ids',
#         inverse='_inverse_item_delivery_ids',
#         string="Delivery Items",
#         store=False,
#     )

#     product_delivery_ids = fields.One2many(
#         'stock.move',
#         compute='_compute_product_delivery_ids',
#         inverse='_inverse_product_delivery_ids',
#         string="Product Items",
#         store=False,
#     )
#     installation_report = fields.Many2many(
#     'ir.attachment',
#     'project_task_installation_report_rel',
#     'task_id',
#     'attachment_id',
#     string="Installation Report"
#     )

#     signed_dc = fields.Many2many(
#         'ir.attachment',
#         'project_task_signed_dc_rel',
#         'task_id',
#         'attachment_id',
#         string="Signed DC"
#     )

#     others = fields.Many2many(
#         'ir.attachment',
#         'project_task_others_rel',
#         'task_id',
#         'attachment_id',
#         string="Others"
#     )
#     attached_types_summary = fields.Char(
#     string="Attached Types",
#     compute='_compute_attached_types_summary',
#     store=False
#     )
#     installation_report_count = fields.Integer(
#     string="Installation Report Count", compute="_compute_attachment_counts", store=True , default=0

#     )
#     signed_dc_count = fields.Integer(
#         string="Signed DC Count", compute="_compute_attachment_counts",
#         store=True , default=0 , 

#     )
#     others_count = fields.Integer(
#         string="Others Count", compute="_compute_attachment_counts" , 
#         store=True , default=0 , 

#     )

#        # add here

#     import_lot_number = fields.Many2many(
#         'ir.attachment',
#         'project_task_import_lot_rel',   # relation table
#         'task_id',
#         'attachment_id',
#         string="Attachment"
#     )

    
#     def action_download_import_template(self):
#         """Generate and download a sample Excel template for inventory items with two sheets"""
#         from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
#         from openpyxl import Workbook
#         from io import BytesIO
#         import base64

#         # Helper function — IMPORTANT
#         def apply_border_to_range(ws, cell_range, border):
#             for row in ws[cell_range]:
#                 for cell in row:
#                     cell.border = border

#         # Create workbook
#         wb = Workbook()

#         # ==========================================================
#         # ================  SHEET 1: DATA ENTRY  ====================
#         # ==========================================================
#         ws1 = wb.active
#         ws1.title = "Data Entry"

#         header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
#         header_font = Font(bold=True, color="FFFFFF", size=12)
#         header_alignment = Alignment(horizontal='center', vertical='center')

#         headers = ['S.No', 'Desktop', 'Monitor', 'KB', 'Mouse']

#         for col_num, header in enumerate(headers, 1):
#             cell = ws1.cell(row=1, column=col_num)
#             cell.value = header
#             cell.fill = header_fill
#             cell.font = header_font
#             cell.alignment = header_alignment

#         column_widths = {'A': 8, 'B': 20, 'C': 20, 'D': 20, 'E': 20}
#         for col, width in column_widths.items():
#             ws1.column_dimensions[col].width = width

#         ws1['A2'] = 1
#         ws1['B2'] = '1N15340D7S'
#         ws1['C2'] = '3CQ52809CL'
#         ws1['D2'] = 'BKTCF0DTJL5Q5M'
#         ws1['E2'] = 'FKTFR0AQWL5SVA'

#         # ==========================================================
#         # =============  SHEET 2: SERIAL FORMAT SHEET  =============
#         # ==========================================================
#         ws2 = wb.create_sheet(title="Serial Number Format")

#         thin_border = Border(
#             left=Side(style='thin'),
#             right=Side(style='thin'),
#             top=Side(style='thin'),
#             bottom=Side(style='thin')
#         )

#         # ---------------- Header Row ----------------
#         ws2.merge_cells('A1:B1')
#         ws2['A1'] = 'ELCOT'
#         ws2['A1'].font = Font(bold=True, size=14)
#         ws2['A1'].alignment = Alignment(horizontal='center')
#         apply_border_to_range(ws2, 'A1:B1', thin_border)

#         ws2.merge_cells('C1:D1')
#         ws2['C1'] = 'Serial Number Format'
#         ws2['C1'].font = Font(bold=True, size=12)
#         ws2['C1'].alignment = Alignment(horizontal='center')
#         apply_border_to_range(ws2, 'C1:D1', thin_border)

#         # ---------------- Address Block ----------------
#         ws2.merge_cells('A2:B5')
#         ws2['A2'] = f"Consignee Address :\n{self.installation_address or ''}"
#         ws2['A2'].alignment = Alignment(wrap_text=True, vertical='top')
#         apply_border_to_range(ws2, 'A2:B5', thin_border)

#         # ---------------- DC & Date ----------------
#         ws2.merge_cells('C2:D2')
#         ws2['C2'] = f"DC No :\n{self.dc_id.dc_id.dc_number or ''}"
#         ws2['C2'].alignment = Alignment(wrap_text=True)
#         apply_border_to_range(ws2, 'C2:D2', thin_border)

#         ws2.merge_cells('C3:D3')
#         ws2['C3'] = f"DC Date :\n{self.dc_id.dc_date or ''}"
#         ws2['C3'].alignment = Alignment(wrap_text=True)
#         apply_border_to_range(ws2, 'C3:D3', thin_border)

#         ws2.merge_cells('C4:D5')
#         ws2['C4'] = f"PO No:\n{self.dc_id.sale_order_id.client_order_ref or ''}"
#         ws2['C4'].alignment = Alignment(wrap_text=True, vertical='top')
#         apply_border_to_range(ws2, 'C4:D5', thin_border)

#         # ---------------- Table Header ----------------
#         ws2['A7'] = 'Po No'
#         ws2['B7'] = 'Item Code'
#         ws2.merge_cells('C7:D7')
#         ws2['C7'] = 'Serial Number'

#         for cell in ['A7', 'B7', 'C7']:
#             ws2[cell].font = Font(bold=True)
#             ws2[cell].alignment = Alignment(horizontal='center')

#         apply_border_to_range(ws2, 'A7:B7', thin_border)
#         apply_border_to_range(ws2, 'C7:D7', thin_border)

#         # ---------------- Table Rows (Dynamic) ----------------
#         start_row = 8

#         for i in range(1, 51):
#             row_num = start_row + i - 1
#             data_row = i + 1

#             # Po No
#             po_no = self.dc_id.sale_order_id.client_order_ref or ''
#             ws2[f'A{row_num}'] = po_no
#             ws2[f'A{row_num}'].alignment = Alignment(horizontal='left')

#             # Item Code
#             ws2[f'B{row_num}'] = f'=IF(\'Data Entry\'!B{data_row}="","","x88bc002")'

#             # Serial Number (Merged C-D)
#             ws2.merge_cells(f'C{row_num}:D{row_num}')
#             ws2[f'C{row_num}'] = (
#                 f'=IF(\'Data Entry\'!B{data_row}="","",'
#                 f'"Desktop- "&\'Data Entry\'!B{data_row}&", Monitor- "&\'Data Entry\'!C{data_row}&", KB- "&\'Data Entry\'!D{data_row}&", Mouse- "&\'Data Entry\'!E{data_row})'
#             )
#             ws2[f'C{row_num}'].alignment = Alignment(wrap_text=True)
#             ws2.row_dimensions[row_num].height = 35

#             apply_border_to_range(ws2, f'A{row_num}:B{row_num}', thin_border)
#             apply_border_to_range(ws2, f'C{row_num}:D{row_num}', thin_border)

#         # ==========================================================
#         # ===================  FOOTER SECTION  =====================
#         # ==========================================================
#         footer_row = start_row + 51

#         # Row 1
#         ws2.merge_cells(f'A{footer_row}:B{footer_row}')
#         ws2[f'A{footer_row}'] = 'Received the above goods in good condition'
#         ws2[f'A{footer_row}'].alignment = Alignment(horizontal='center')
#         apply_border_to_range(ws2, f'A{footer_row}:B{footer_row}', thin_border)

#         ws2.merge_cells(f'C{footer_row}:D{footer_row}')
#         ws2[f'C{footer_row}'] = 'For The Zigma Technologies India (P) Ltd'
#         ws2[f'C{footer_row}'].alignment = Alignment(horizontal='center')
#         apply_border_to_range(ws2, f'C{footer_row}:D{footer_row}', thin_border)

#         # Row 2 – Installation Date
#         footer_row += 1
#         ws2.merge_cells(f'A{footer_row}:B{footer_row}')
#         apply_border_to_range(ws2, f'A{footer_row}:B{footer_row}', thin_border)
#         ws2.merge_cells(f'C{footer_row}:D{footer_row}')
#         ws2[f'C{footer_row}'] = 'Installation Date :'
#         apply_border_to_range(ws2, f'C{footer_row}:D{footer_row}', thin_border)

#         # Row 3 – Warranty Exp Date
#         footer_row += 1
#         ws2.merge_cells(f'A{footer_row}:B{footer_row}')
#         apply_border_to_range(ws2, f'A{footer_row}:B{footer_row}', thin_border)
#         ws2.merge_cells(f'C{footer_row}:D{footer_row}')
#         ws2[f'C{footer_row}'] = 'Warranty Exp.Date :'
#         apply_border_to_range(ws2, f'C{footer_row}:D{footer_row}', thin_border)

#         # Row 4 – Service Engineer
#         footer_row += 1
#         ws2.merge_cells(f'A{footer_row}:B{footer_row}')
#         apply_border_to_range(ws2, f'A{footer_row}:B{footer_row}', thin_border)
#         ws2.merge_cells(f'C{footer_row}:D{footer_row}')
#         ws2[f'C{footer_row}'] = 'Service Eng Name :'
#         apply_border_to_range(ws2, f'C{footer_row}:D{footer_row}', thin_border)

#         # Row 5 – With Signature
#         footer_row += 1
#         ws2.merge_cells(f'A{footer_row}:B{footer_row}')
#         apply_border_to_range(ws2, f'A{footer_row}:B{footer_row}', thin_border)
#         ws2.merge_cells(f'C{footer_row}:D{footer_row}')
#         ws2[f'C{footer_row}'] = 'With Signature :'
#         apply_border_to_range(ws2, f'C{footer_row}:D{footer_row}', thin_border)

#         # Row 6 – Customer Signature
#         footer_row += 1
#         ws2.merge_cells(f'A{footer_row}:B{footer_row}')
#         ws2[f'A{footer_row}'] = "Customer's Signature with Seal"
#         apply_border_to_range(ws2, f'A{footer_row}:B{footer_row}', thin_border)

#         ws2.merge_cells(f'C{footer_row}:D{footer_row}')
#         apply_border_to_range(ws2, f'C{footer_row}:D{footer_row}', thin_border)

#         # ==========================================================
#         # ====================  FINAL SAVE  ========================
#         # ==========================================================
#         output = BytesIO()
#         wb.save(output)
#         output.seek(0)
#         excel_data = output.read()

#         attachment = self.env['ir.attachment'].create({
#             'name': f'SN_Template_{self.name}.xlsx',
#             'type': 'binary',
#             'datas': base64.b64encode(excel_data),
#             'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
#         })

#         return {
#             'type': 'ir.actions.act_url',
#             'url': f'/web/content/{attachment.id}?download=true',
#             'target': 'self',
#         }

#     @api.depends('installation_report_count', 'signed_dc_count', 'others_count')
#     def _compute_attachment_badge_labels(self):
#         for rec in self:
#             rec.installation_report_label = str(rec.installation_report_count)
#             rec.signed_dc_label = str(rec.signed_dc_count)
#             rec.others_label = str(rec.others_count)

#     installation_report_label = fields.Char(compute="_compute_attachment_badge_labels", string="Installation Report", store=False)
#     signed_dc_label = fields.Char(compute="_compute_attachment_badge_labels", string="signed dc", store=False)
#     others_label = fields.Char(compute="_compute_attachment_badge_labels",  string="others",store=False)

#     @api.depends('installation_report', 'signed_dc', 'others')
#     def _compute_attachment_counts(self):
#         for record in self:
#             record.installation_report_count = len(record.installation_report.ids) if record.installation_report else 0
#             record.signed_dc_count = len(record.signed_dc.ids) if record.signed_dc else 0
#             record.others_count = len(record.others.ids) if record.others else 0





#     district_id = fields.Many2one('district', string="District", compute='_compute_installation_address', store=True)
   

#     @api.depends('installation_report', 'signed_dc', 'others')
#     def _compute_attached_types_summary(self):
#         for rec in self:
#             parts = []
#             if rec.installation_report:
#                 parts.append(f"Installation Report ({len(rec.installation_report)})")
#             if rec.signed_dc:
#                 parts.append(f"Signed DC ({len(rec.signed_dc)})")
#             if rec.others:
#                 parts.append(f"Others ({len(rec.others)})")
#             rec.attached_types_summary = ", ".join(parts) if parts else "No Attachments"

#     @api.depends('dc_id')
#     def _compute_item_delivery_ids(self):
#         for task in self:
#             if task.dc_id:
#                 task.item_delivery_ids = self.env['stock.picking.item.line'].search([
#                     ('picking_id', '=', task.dc_id.dc_id.id)
#                 ])
#             else:
#                 task.item_delivery_ids = False

#     def _inverse_item_delivery_ids(self):
#         pass

#     @api.depends('dc_id')
#     def _compute_product_delivery_ids(self):
#         for task in self:
#             if task.dc_id:
#                 task.product_delivery_ids = self.env['stock.move'].search([
#                     ('picking_id', '=', task.dc_id.dc_id.id)
#                 ])
#             else:
#                 task.product_delivery_ids = False

#     def _inverse_product_delivery_ids(self):
#         pass

#     @api.depends('dc_id')
#     def _compute_installation_address(self):
#         for task in self:
#             task.installation_address = task.dc_id.dc_id.partner_id.contact_address or ''
#             task.district_id = task.dc_id.dc_id.partner_id.district_id

#     def action_print_dc_proxy(self):
#         self.ensure_one()
#         if self.dc_id:
#             return self.dc_id.dc_id.action_print_dc()
#         else:
#             raise UserError("No Delivery Challan linked to this task.")
    

#     serial_number = fields.Char(string="Project Serial", copy=False, readonly=True)

#     @api.model
#     def create(self, vals):
#         # Get today's date
#         today = fields.Date.context_today(self)
#         year = today.year

#         # Determine financial year
#         if today.month < 4:
#             fy = f"{(year - 1) % 100:02d}-{year % 100:02d}"
#         else:
#             fy = f"{year % 100:02d}-{(year + 1) % 100:02d}"

#         # Dynamic sequence code per FY
#         sequence_code = f'project.task.serial.{fy}'

#         # Get or create sequence
#         seq = self.env['ir.sequence'].search([('code', '=', sequence_code)], limit=1)
#         if not seq:
#             seq = self.env['ir.sequence'].create({
#                 'name': f'Project Task {fy}',
#                 'code': sequence_code,
#                 'prefix': 'TSK',
#                 'padding': 5,
#                 'suffix': f'/{fy}',
#                 'number_next': 1,
#                 'number_increment': 1,
#                 'implementation': 'no_gap',
#             })

#         # Generate serial number
#         serial_number = seq.next_by_code(sequence_code)
#         vals['serial_number'] = serial_number

#         # Set project name if not provided
#         if not vals.get('name'):
#             vals['name'] = serial_number
#             vals['display_name'] = serial_number

#         return super(ProjectTask, self).create(vals)
    
#     def action_create_expense(self):
#         return {
#             'type': 'ir.actions.act_window',
#             'name': 'HR expense',
#             'res_model': 'hr.expense',
         
#             'view_mode': 'form',
#             'target': 'current',
#             'context': {
#                 'default_name': self.name,
#                  'default_customer_po': self.project_id.customer_po.id,
#             'default_customer_po_ref': self.project_id.customer_po_ref,
#             'default_dc_id': self.dc_id.id,
            
#                           },
            
            
#         }
#     def action_next_stage(self):
#         for task in self:
#             stages = task.project_id.type_ids.sorted('sequence')
#             current_index = stages.ids.index(task.stage_id.id) if task.stage_id.id in stages.ids else -1
#             if 0 <= current_index < len(stages.ids) - 1:
#                 task.stage_id = stages[current_index + 1]

#     def action_previous_stage(self):
#         for task in self:
#             stages = task.project_id.type_ids.sorted('sequence')
#             current_index = stages.ids.index(task.stage_id.id) if task.stage_id.id in stages.ids else -1
#             if current_index > 0:
#                 task.stage_id = stages[current_index - 1]
# class StockMove(models.Model):
#     _inherit = 'stock.move'  # or use your custom model if this is not stock.move

#     serial_numbers_display = fields.Text(string='Serial Numbers', compute='_compute_serial_numbers')

#     @api.depends('lot_ids.name')
#     def _compute_serial_numbers(self):
#         for rec in self:
#             rec.serial_numbers_display = ', '.join(rec.lot_ids.mapped('name')) if rec.lot_ids else ''

# class SaleOrder(models.Model):
#     _inherit = 'sale.order'
#     _rec_name = 'client_order_ref'  # Use PO number as display name

#     @property
#     def _rec_names_search(self):
#         return ['name', 'client_order_ref']

#     @api.depends('name', 'client_order_ref')
#     def _compute_display_name(self):
#         for order in self:
#             if order.client_order_ref and order.name:
#                 order.display_name = f"{order.client_order_ref} - {order.name}"
#             elif order.client_order_ref:
#                 order.display_name = order.client_order_ref
#             else:
#                 order.display_name = order.name or ''



    

# class ResPartner(models.Model):
#     _inherit = 'res.partner'

#     district_id = fields.Many2one('district', string="District")





# class EmployeeDistrictMap(models.Model):
#     _name = 'employee.district.map'
#     _description = 'Employee District Mapping'

#     district_id= fields.Many2one('district', string="District", required=True)
#     employee_ids = fields.Many2many('hr.employee', string="Employees")

#     @api.depends('district_id')
#     def name_get(self):
#         result = []
#         for rec in self:
#             name = f"{rec.district_id.name}"
#             result.append((rec.id, name))
#         return result
# class AssignEmployeesWizard(models.TransientModel):
#     _name = 'project.task.assign.wizard'
#     _description = 'Assign Employees to Tasks Wizard'

#     task_ids = fields.Many2many('project.task', string='Tasks')
#     employee_domain_ids = fields.Many2many('hr.employee', compute='_compute_employee_domain_ids', string="Filtered Employees")

#     employee_ids = fields.Many2many('hr.employee', string='Employees', domain="[('id', 'in', employee_domain_ids)]")
#     def _compute_employee_domain_ids(self):
#         for wizard in self:
#             matched_district_ids = wizard.task_ids.mapped('district_id.id')
#             _logger.info("Matched District IDs: %s", matched_district_ids)

#             if matched_district_ids:
#                 mapped_employees = self.env['employee.district.map'].search([
#                     ('district_id', 'in', matched_district_ids)
#                 ]).mapped('employee_ids')
#                 wizard.employee_domain_ids = mapped_employees
#                 _logger.info("Filtered Employees: %s", mapped_employees.mapped('name'))
#             else:
#                 wizard.employee_domain_ids = self.env['hr.employee'].browse([])
#     @api.onchange('task_ids')
#     def _onchange_task_ids(self):
#         self._compute_employee_domain_ids()


#     def action_assign(self):
#             # Check all selected tasks have the same district
#             district_ids = self.task_ids.mapped('district_id.id')
#             unique_district_ids = list(set(district_ids))

#             if len(unique_district_ids) > 1:
#                 raise UserError("You cannot assign employees to tasks from multiple districts. Please select tasks from the same district.")

#             # Assign employees
#             for task in self.task_ids:
#                 task.user_ids = [(6, 0, self.employee_ids.mapped('user_id').ids)]


# class District(models.Model):
#     _name = 'district'

#     name = fields.Char(string="District")



# # class AssignProjectTaskWizard(models.TransientModel):
# #     _name = 'project.assign.task.wizard'
# #     _description = 'Assign Task Wizard from Project'

# #     project_ids = fields.Many2many('project.project', string="Projects")
    
# #     work_order_ids = fields.Many2many('sale.order', string="Work Orders", compute="_compute_work_orders", store=False)
# #     dc_id = fields.Many2one(
# #         'delivery.booking',
# #         string="Delivery Challan",
# #         domain="[('state', '=', 'delivered'), ('sale_order_id', 'in', work_order_ids)]",
        
# #         required=True
# #     )
# #     district_id = fields.Many2one('district', string="District", compute='_compute_district', store=False)
# #     employee_ids = fields.Many2many('hr.employee', string="Employees", domain="[('id', 'in', employee_domain_ids)]")
# #     employee_domain_ids = fields.Many2many('hr.employee', compute='_compute_employee_domain', store=False)

# #     @api.depends('project_ids')
# #     def _compute_work_orders(self):
# #         for wizard in self:
# #             wizard.work_order_ids = wizard.project_ids.mapped('customer_po')

# #     district_id = fields.Many2one('district', string="District", compute='_compute_district', store=False)

# #     @api.depends('dc_id')
# #     def _compute_district(self):
# #         for rec in self:
# #             rec.district_id = rec.dc_id.dc_id.partner_id.district_id if rec.dc_id else False


# #     @api.depends('district_id')
# #     def _compute_employee_domain(self):
# #         for wizard in self:
# #             employees = self.env['employee.district.map'].search([
# #                 ('district_id', '=', wizard.district_id.id)
# #             ]).mapped('employee_ids')
# #             wizard.employee_domain_ids = employees

# #     def action_assign_task(self):
# #         if not self.dc_id or not self.district_id:
# #             raise UserError("Please select a valid Delivery Challan with a district.")

# #         for project in self.project_ids:
# #             if project.dc_id and project.dc_id.partner_id.district_id != self.district_id:
# #                 raise UserError(
# #                     f"Project '{project.name}' is linked to a DC in a different district than the selected DC ({self.district_id.name}).\n"
# #                     "Please select only projects from the same district."
# #                 )

           
# #         for project in self.project_ids:
# #             self.env['project.task'].create({
# #                 'project_id': project.id,
# #                 'dc_id': self.dc_id.id,
# #                 'user_ids': [(6, 0, self.employee_ids.mapped('user_id').ids)],
# #                 'district_id': self.district_id.id,
# #             })

# class AssignProjectTaskWizard(models.TransientModel):
#     _name = 'project.assign.task.wizard'
#     _description = 'Assign Task Wizard from Project'

#     project_ids = fields.Many2many('project.project', string="Projects")
    
#     work_order_ids = fields.Many2many('sale.order', string="Work Orders", compute="_compute_work_orders", store=False)
#     dc_id = fields.Many2one(
#         'delivery.booking',
#         string="Delivery Challan",
#         domain="[('state', '=', 'delivered'), ('sale_order_id', 'in', work_order_ids)]",
#         required=True
#     )
#     district_id = fields.Many2one('district', string="District", compute='_compute_district', store=False)
    
#     # NEW: Assignee Type Selection
#     assignee_type = fields.Selection([
#         ('engineer', 'Engineer'),
#         ('vendor', 'Vendor')
#     ], string='Assignee Type', default='engineer', required=True)
    
#     # Engineers (existing field - now conditional)
#     employee_ids = fields.Many2many('hr.employee', string="Engineers", domain="[('id', 'in', employee_domain_ids)]")
#     employee_domain_ids = fields.Many2many('hr.employee', compute='_compute_employee_domain', store=False)
    
#     # NEW: Vendors
#     vendor_ids = fields.Many2many(
#         'res.partner',
#         'project_assign_wizard_vendor_rel',
#         'wizard_id',
#         'vendor_id',
#         string='Vendors',
#         domain="[('supplier_rank', '>', 0)]"
#     )

#     @api.depends('project_ids')
#     def _compute_work_orders(self):
#         for wizard in self:
#             wizard.work_order_ids = wizard.project_ids.mapped('customer_po')

#     district_id = fields.Many2one('district', string="District", compute='_compute_district', store=False)

#     @api.depends('dc_id')
#     def _compute_district(self):
#         for rec in self:
#             rec.district_id = rec.dc_id.dc_id.partner_id.district_id if rec.dc_id else False


#     @api.depends('district_id')
#     def _compute_employee_domain(self):
#         for wizard in self:
#             employees = self.env['employee.district.map'].search([
#                 ('district_id', '=', wizard.district_id.id)
#             ]).mapped('employee_ids')
#             wizard.employee_domain_ids = employees
    
#     def action_assign_task(self):
#         if not self.dc_id or not self.district_id:
#             raise UserError("Please select a valid Delivery Challan with a district.")

#         for project in self.project_ids:
#             if project.dc_id and project.dc_id.partner_id.district_id != self.district_id:
#                 raise UserError(
#                     f"Project '{project.name}' is linked to a DC in a different district than the selected DC ({self.district_id.name}).\n"
#                     "Please select only projects from the same district."
#                 )

#         # Create tasks based on assignee type
#         for project in self.project_ids:
#             task_vals = {
#                 'project_id': project.id,
#                 'dc_id': self.dc_id.id,
#                 'district_id': self.district_id.id,
#                 'assignee_type': self.assignee_type,
#             }
            
#             # Add assignees based on type
#             if self.assignee_type == 'engineer':
#                 task_vals['user_ids'] = [(6, 0, self.employee_ids.mapped('user_id').ids)]
#             else:  # vendor
#                 task_vals['vendor_ids'] = [(6, 0, self.vendor_ids.ids)]
            
#             self.env['project.task'].create(task_vals)


# class HRExpense(models.Model):
#     _inherit = "hr.expense"

#     order_category = fields.Selection(
#         [
#             ('sale', 'Sale'),
#             ('purchase', 'Purchase')
#         ],
#         string="Order Category"
#     )
#     expense_type = fields.Selection(
#         [
#             ('direct', 'Direct Expense'),
#             ('indirect', 'Indirect Expense')
#         ],
#         string="Expense Type",
#         required=True
#     )

#     sale_order_id = fields.Many2one(
#         'sale.order',
#         string="Work Order",
#         domain="[('client_order_ref', '!=', False)]"
#     )

#     # ADD THIS FIELD - it was missing!
#     customer_po = fields.Many2one(
#         'sale.order',
#         string="Customer PO",
#         domain="[('client_order_ref', '!=', False)]"
#     )

#     purchase_order_id = fields.Many2one(
#         'purchase.order',
#         string="Purchase Order",
#         domain="[('state', 'in', ['purchase', 'done'])]"
#     )

#     customer_po_ref = fields.Char(
#         string="Customer PO Number",
#         compute='_compute_po_ref',
#         store=True
#     )

#     dc_id = fields.Many2one(
#         comodel_name='stock.picking',
#         string='Delivery Challans',
#         store=True,
#         domain="[('sale_id', '=', sale_order_id), ('picking_type_code', '=', 'outgoing')]"
#     )

#     @api.depends('sale_order_id', 'customer_po')
#     def _compute_po_ref(self):
#         for rec in self:
#             # Use customer_po if available, otherwise fall back to sale_order_id
#             source_order = rec.customer_po or rec.sale_order_id
#             rec.customer_po_ref = source_order.client_order_ref if source_order else ''

#     @api.onchange('order_category')
#     def _onchange_order_category(self):
#         """Clear fields when switching categories"""
#         if self.order_category == 'sale':
#             self.purchase_order_id = False
#         elif self.order_category == 'purchase':
#             self.sale_order_id = False
#             self.customer_po = False
#             self.customer_po_ref = False
#             self.dc_id = False
#         else:
#             # Clear all when no category selected
#             self.sale_order_id = False
#             self.purchase_order_id = False
#             self.customer_po = False
#             self.customer_po_ref = False
#             self.dc_id = False


import logging
from markupsafe import Markup
from odoo import models, fields, api
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

import base64
from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment



class ProjectProject(models.Model):
    _inherit = 'project.project'
    name = fields.Char(string="Project Name", required=False , readonly=True)  # Override to make optional

    customer_po = fields.Many2one(
        'sale.order',
        string="Customer PO",
        domain="[('client_order_ref', '!=', False)]"
    )
    project_created_date = fields.Date(
        string="Created Date",
        default=fields.Date.today,
    )

    work_order = fields.Many2one('sale.order',compute='_compute_po_ref', store=True ,string="Sale Order")
    customer_po_ref = fields.Char(
        string="Customer PO Number",
        compute='_compute_po_ref',
        store=True
    )
    work_order_number = fields.Char(
        string="Work Order",
        compute='_compute_po_ref',
        store=True,
    )
    customer_name = fields.Char(
        string="Customer",
        compute='_compute_customer_name',
        store=True,
    )
    project_deadline = fields.Date(
        string="Deadline",
        compute='_compute_project_deadline',
        store=True,
    )
    project_deadline_label = fields.Char(
        string="Deadline Label",
        compute='_compute_deadline_label',
        store=False,
    )
    days_to_deadline = fields.Integer(
        string="Days to Deadline",
        compute='_compute_deadline_label',
        store=False,
    )

    @api.depends('task_ids.date_deadline')
    def _compute_project_deadline(self):
        from datetime import datetime
        for rec in self:
            deadlines = [t.date_deadline for t in rec.task_ids if t.date_deadline]
            if deadlines:
                min_dt = min(deadlines)
                rec.project_deadline = min_dt.date() if isinstance(min_dt, datetime) else min_dt
            else:
                rec.project_deadline = False

    def _compute_deadline_label(self):
        today = fields.Date.today()
        for rec in self:
            if not rec.project_deadline:
                rec.project_deadline_label = ''
                rec.days_to_deadline = 0
                continue
            delta = (rec.project_deadline - today).days
            rec.days_to_deadline = delta
            if delta < -1:
                rec.project_deadline_label = f"{abs(delta)} days ago"
            elif delta == -1:
                rec.project_deadline_label = "Yesterday"
            elif delta == 0:
                rec.project_deadline_label = "Today"
            elif delta == 1:
                rec.project_deadline_label = "Tomorrow"
            else:
                rec.project_deadline_label = f"In {delta} days"

    @api.depends('partner_id', 'partner_id.display_name')
    def _compute_customer_name(self):
        for rec in self:
            rec.customer_name = rec.partner_id.display_name or ''

    @api.constrains('customer_po')
    def _check_unique_customer_po(self):
        for rec in self:
            if rec.customer_po:
                existing = self.search([
                    ('customer_po', '=', rec.customer_po.id),
                    ('id', '!=', rec.id)
                ], limit=1)
                if existing:
                    raise UserError(
                        f"The Customer PO '{rec.customer_po.client_order_ref}' is already linked to another Project."
                    )

    @api.depends('customer_po')
    def _compute_po_ref(self):
        for rec in self:
            rec.customer_po_ref = rec.customer_po.client_order_ref or ''
            rec.work_order = rec.customer_po or False
            rec.work_order_number = rec.customer_po.name or ''


    dc_id = fields.Many2one(
        'stock.picking',
        string="Delivery Challan",
        domain="[('picking_type_code', '=', 'outgoing'), ('sale_id', '!=', False)]"
    )
    user_id = fields.Many2one('res.users', string='Salesperson')  # Odoo default field for salesperson
    serial_number = fields.Char(string="Project Serial", copy=False, readonly=True)

    @api.model
    def create(self, vals):
        # Get today's date
        today = fields.Date.context_today(self)
        year = today.year

        # Determine financial year
        if today.month < 4:
            fy = f"{(year - 1) % 100:02d}-{year % 100:02d}"
        else:
            fy = f"{year % 100:02d}-{(year + 1) % 100:02d}"

        # Dynamic sequence code per FY
        sequence_code = f'project.project.serial.{fy}'

        # Get or create sequence
        seq = self.env['ir.sequence'].search([('code', '=', sequence_code)], limit=1)
        if not seq:
            seq = self.env['ir.sequence'].sudo().create({
                'name': f'Project Serial {fy}',
                'code': sequence_code,
                'prefix': 'INS',
                'padding': 5,
                'suffix': f'/{fy}',
                'number_next': 1,
                'number_increment': 1,
                'implementation': 'no_gap',
            })

        # Generate serial number
        serial_number = seq.next_by_code(sequence_code)
        vals['serial_number'] = serial_number

        # Set project name if not provided
        if not vals.get('name'):
            vals['name'] = serial_number

        return super(ProjectProject, self).create(vals)
    def action_view_tasks(self):
        action = super().action_view_tasks()
        action['view_mode'] = 'kanban,tree,form,calendar,activity'
        if 'views' in action:
            views = action['views']
            kanban_views = [(vid, vt) for vid, vt in views if vt == 'kanban']
            other_views = [(vid, vt) for vid, vt in views if vt != 'kanban']
            if not kanban_views:
                kanban_views = [(False, 'kanban')]
            action['views'] = kanban_views + other_views
        return action
    # def action_view_tasks(self):
    #     action = super().action_view_tasks()
    #     action['view_mode'] = 'calendar,kanban,tree,form,activity'
    #     if 'views' in action:
    #         views = action['views']
    #         calendar_views = [(vid, vt) for vid, vt in views if vt == 'calendar']
    #         other_views = [(vid, vt) for vid, vt in views if vt != 'calendar']
    #         if not calendar_views:
    #             calendar_views = [(False, 'calendar')]
    #         action['views'] = calendar_views + other_views
    #     return action
    @api.onchange('customer_po')
    def _onchange_dc_id(self):
        if self.customer_po:
            sale_order = self.customer_po
            self.work_order = sale_order
            self.partner_id = self.customer_po.partner_id or sale_order.partner_id
            self.user_id = sale_order.user_id

    @api.onchange('work_order')
    def _onchange_work_order(self):
        if self.work_order:
            self.partner_id = self.work_order.partner_id
            self.user_id = self.work_order.user_id

    _sql_constraints = [
    ('unique_customer_po', 'unique(customer_po)', 'This Customer PO is already linked to another Project!')
    ]


class ProjectTask(models.Model):
    _inherit = 'project.task'

    display_name = fields.Char(string="Task Title", readonly=True)  # Override to make optional
    name = fields.Char( required=False , readonly=True)  # Override to make optional
    description = fields.Text(string="Task Description")


    sale_order_id = fields.Many2one(related='project_id.work_order', string='Sale Order', store=True)
    task_type = fields.Selection(
        selection=[
            ('installation', 'Installation'),
            ('service', 'Service'),
            ('repair', 'Repair'),
            ('maintenance', 'Maintenance'),
            ('inspection', 'Inspection'),
            ('other', 'Other')
        ],
        required=True,
        string='Task Type',
        default='installation'
    )
    dc_id = fields.Many2one(
        comodel_name='delivery.booking',
        string='Delivery Challans',
        store=True,
        domain="[('sale_order_id', '=', sale_order_id), ('state', '=', 'delivered')]"
    )

    dc_booking_status_html = fields.Html(
        string='DC Delivery Status',
        compute='_compute_dc_booking_status_html',
        store=False,
        sanitize=False,
    )

    DC_STATE_COLORS = {
        'draft':     ('#6c757d', 'Draft'),
        'waiting':   ('#0dcaf0', 'Waiting'),
        'assigned':  ('#e67e00', 'Inspection'),
        'done':      ('#198754', 'Done'),
        'cancel':    ('#dc3545', 'Cancelled'),
    }

    BOOKING_STATE_COLORS = {
        'draft':      ('#6c757d', 'Draft'),
        'confirmed':  ('#0dcaf0', 'Confirmed'),
        'dispatched': ('#e67e00', 'Dispatched'),
        'delivered':  ('#198754', 'Delivered'),
        'cancel':     ('#dc3545', 'Cancelled'),
    }

    @api.depends('sale_order_id')
    def _compute_dc_booking_status_html(self):
        for task in self:
            if not task.sale_order_id:
                task.dc_booking_status_html = Markup('')
                continue
            pickings = self.env['stock.picking'].search([
                ('picking_type_code', '=', 'outgoing'),
                ('state', '!=', 'cancel'),
                '|',
                ('sale_id', '=', task.sale_order_id.id),
                ('sale_order_id', '=', task.sale_order_id.id),
            ], order='id asc')
            if not pickings:
                task.dc_booking_status_html = Markup(
                    '<p style="color:#6c757d;margin:0;">No deliveries found.</p>'
                )
                continue
            booking_map = {
                b.dc_id.id: b
                for b in self.env['delivery.booking'].search([
                    ('dc_id', 'in', pickings.ids)
                ])
            }
            rows = Markup('')
            for p in pickings:
                color, label = self.DC_STATE_COLORS.get(p.state, ('#6c757d', p.state))
                dc_num = p.dc_number or p.name
                booking = booking_map.get(p.id)
                if booking:
                    bcolor, blabel = self.BOOKING_STATE_COLORS.get(booking.state, ('#6c757d', booking.state))
                    booking_cell = Markup(
                        '<span style="background:{bcolor};color:#fff;padding:2px 8px;'
                        'border-radius:4px;font-size:12px;">{blabel}</span>'
                    ).format(bcolor=bcolor, blabel=blabel)
                else:
                    booking_cell = Markup('<span style="color:#6c757d;font-size:12px;">-</span>')
                rows += Markup(
                    '<tr>'
                    '<td style="padding:4px 8px;border:1px solid #dee2e6;">{dc_num}</td>'
                    '<td style="padding:4px 8px;border:1px solid #dee2e6;">'
                    '<span style="background:{color};color:#fff;padding:2px 8px;'
                    'border-radius:4px;font-size:12px;">{label}</span>'
                    '</td>'
                    '<td style="padding:4px 8px;border:1px solid #dee2e6;">{booking_cell}</td>'
                    '</tr>'
                ).format(dc_num=dc_num, color=color, label=label, booking_cell=booking_cell)
            task.dc_booking_status_html = Markup(
                '<table style="border-collapse:collapse;width:100%;font-size:13px;">'
                '<thead><tr>'
                '<th style="padding:4px 8px;border:1px solid #dee2e6;background:#f8f9fa;'
                'text-align:left;">DC Number</th>'
                '<th style="padding:4px 8px;border:1px solid #dee2e6;background:#f8f9fa;'
                'text-align:left;">DC Status</th>'
                '<th style="padding:4px 8px;border:1px solid #dee2e6;background:#f8f9fa;'
                'text-align:left;">Delivery Booking</th>'
                '</tr></thead>'
                '<tbody>{rows}</tbody>'
                '</table>'
            ).format(rows=rows)

    installation_address = fields.Text(
        string='Installation Address',
        compute='_compute_installation_address',
        store=True
    )

    item_delivery_ids = fields.One2many(
        'stock.picking.item.line',
        compute='_compute_item_delivery_ids',
        inverse='_inverse_item_delivery_ids',
        string="Delivery Items",
        store=False,
    )

    product_delivery_ids = fields.One2many(
        'stock.move',
        compute='_compute_product_delivery_ids',
        inverse='_inverse_product_delivery_ids',
        string="Product Items",
        store=False,
    )
    installation_report = fields.Many2many(
    'ir.attachment',
    'project_task_installation_report_rel',
    'task_id',
    'attachment_id',
    string="Installation Report"
    )

    signed_dc = fields.Many2many(
        'ir.attachment',
        'project_task_signed_dc_rel',
        'task_id',
        'attachment_id',
        string="Signed DC"
    )

    others = fields.Many2many(
        'ir.attachment',
        'project_task_others_rel',
        'task_id',
        'attachment_id',
        string="Others"
    )
    attached_types_summary = fields.Char(
    string="Attached Types",
    compute='_compute_attached_types_summary',
    store=False
    )
    installation_report_count = fields.Integer(
    string="Installation Report Count", compute="_compute_attachment_counts", store=True , default=0

    )
    signed_dc_count = fields.Integer(
        string="Signed DC Count", compute="_compute_attachment_counts",
        store=True , default=0 , 

    )
    others_count = fields.Integer(
        string="Others Count", compute="_compute_attachment_counts" , 
        store=True , default=0 , 

    )

       # add here

    import_lot_number = fields.Many2many(
        'ir.attachment',
        'project_task_import_lot_rel',   # relation table
        'task_id',
        'attachment_id',
        string="Attachment"
    )

    
    def action_download_import_template(self):
        """Generate and download a sample Excel template for inventory items with two sheets"""
        from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
        from openpyxl import Workbook
        from io import BytesIO
        import base64

        # Helper function — IMPORTANT
        def apply_border_to_range(ws, cell_range, border):
            for row in ws[cell_range]:
                for cell in row:
                    cell.border = border

        # Create workbook
        wb = Workbook()

        # ==========================================================
        # ================  SHEET 1: DATA ENTRY  ====================
        # ==========================================================
        ws1 = wb.active
        ws1.title = "Data Entry"

        header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF", size=12)
        header_alignment = Alignment(horizontal='center', vertical='center')

        headers = ['S.No', 'Desktop', 'Monitor', 'KB', 'Mouse']

        for col_num, header in enumerate(headers, 1):
            cell = ws1.cell(row=1, column=col_num)
            cell.value = header
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_alignment

        column_widths = {'A': 8, 'B': 20, 'C': 20, 'D': 20, 'E': 20}
        for col, width in column_widths.items():
            ws1.column_dimensions[col].width = width

        ws1['A2'] = 1
        ws1['B2'] = '1N15340D7S'
        ws1['C2'] = '3CQ52809CL'
        ws1['D2'] = 'BKTCF0DTJL5Q5M'
        ws1['E2'] = 'FKTFR0AQWL5SVA'

        # ==========================================================
        # =============  SHEET 2: SERIAL FORMAT SHEET  =============
        # ==========================================================
        ws2 = wb.create_sheet(title="Serial Number Format")

        thin_border = Border(
            left=Side(style='thin'),
            right=Side(style='thin'),
            top=Side(style='thin'),
            bottom=Side(style='thin')
        )

        # ---------------- Header Row ----------------
        ws2.merge_cells('A1:B1')
        ws2['A1'] = 'ELCOT'
        ws2['A1'].font = Font(bold=True, size=14)
        ws2['A1'].alignment = Alignment(horizontal='center')
        apply_border_to_range(ws2, 'A1:B1', thin_border)

        ws2.merge_cells('C1:D1')
        ws2['C1'] = 'Serial Number Format'
        ws2['C1'].font = Font(bold=True, size=12)
        ws2['C1'].alignment = Alignment(horizontal='center')
        apply_border_to_range(ws2, 'C1:D1', thin_border)

        # ---------------- Address Block ----------------
        ws2.merge_cells('A2:B5')
        ws2['A2'] = f"Consignee Address :\n{self.installation_address or ''}"
        ws2['A2'].alignment = Alignment(wrap_text=True, vertical='top')
        apply_border_to_range(ws2, 'A2:B5', thin_border)

        # ---------------- DC & Date ----------------
        ws2.merge_cells('C2:D2')
        ws2['C2'] = f"DC No :\n{self.dc_id.dc_id.dc_number or ''}"
        ws2['C2'].alignment = Alignment(wrap_text=True)
        apply_border_to_range(ws2, 'C2:D2', thin_border)

        ws2.merge_cells('C3:D3')
        ws2['C3'] = f"DC Date :\n{self.dc_id.dc_date or ''}"
        ws2['C3'].alignment = Alignment(wrap_text=True)
        apply_border_to_range(ws2, 'C3:D3', thin_border)

        ws2.merge_cells('C4:D5')
        ws2['C4'] = f"PO No:\n{self.dc_id.sale_order_id.client_order_ref or ''}"
        ws2['C4'].alignment = Alignment(wrap_text=True, vertical='top')
        apply_border_to_range(ws2, 'C4:D5', thin_border)

        # ---------------- Table Header ----------------
        ws2['A7'] = 'Po No'
        ws2['B7'] = 'Item Code'
        ws2.merge_cells('C7:D7')
        ws2['C7'] = 'Serial Number'

        for cell in ['A7', 'B7', 'C7']:
            ws2[cell].font = Font(bold=True)
            ws2[cell].alignment = Alignment(horizontal='center')

        apply_border_to_range(ws2, 'A7:B7', thin_border)
        apply_border_to_range(ws2, 'C7:D7', thin_border)

        # ---------------- Table Rows (Dynamic) ----------------
        start_row = 8

        for i in range(1, 51):
            row_num = start_row + i - 1
            data_row = i + 1

            # Po No
            po_no = self.dc_id.sale_order_id.client_order_ref or ''
            ws2[f'A{row_num}'] = po_no
            ws2[f'A{row_num}'].alignment = Alignment(horizontal='left')

            # Item Code
            ws2[f'B{row_num}'] = f'=IF(\'Data Entry\'!B{data_row}="","","x88bc002")'

            # Serial Number (Merged C-D)
            ws2.merge_cells(f'C{row_num}:D{row_num}')
            ws2[f'C{row_num}'] = (
                f'=IF(\'Data Entry\'!B{data_row}="","",'
                f'"Desktop- "&\'Data Entry\'!B{data_row}&", Monitor- "&\'Data Entry\'!C{data_row}&", KB- "&\'Data Entry\'!D{data_row}&", Mouse- "&\'Data Entry\'!E{data_row})'
            )
            ws2[f'C{row_num}'].alignment = Alignment(wrap_text=True)
            ws2.row_dimensions[row_num].height = 35

            apply_border_to_range(ws2, f'A{row_num}:B{row_num}', thin_border)
            apply_border_to_range(ws2, f'C{row_num}:D{row_num}', thin_border)

        # ==========================================================
        # ===================  FOOTER SECTION  =====================
        # ==========================================================
        footer_row = start_row + 51

        # Row 1
        ws2.merge_cells(f'A{footer_row}:B{footer_row}')
        ws2[f'A{footer_row}'] = 'Received the above goods in good condition'
        ws2[f'A{footer_row}'].alignment = Alignment(horizontal='center')
        apply_border_to_range(ws2, f'A{footer_row}:B{footer_row}', thin_border)

        ws2.merge_cells(f'C{footer_row}:D{footer_row}')
        ws2[f'C{footer_row}'] = 'For The Zigma Technologies India (P) Ltd'
        ws2[f'C{footer_row}'].alignment = Alignment(horizontal='center')
        apply_border_to_range(ws2, f'C{footer_row}:D{footer_row}', thin_border)

        # Row 2 – Installation Date
        footer_row += 1
        ws2.merge_cells(f'A{footer_row}:B{footer_row}')
        apply_border_to_range(ws2, f'A{footer_row}:B{footer_row}', thin_border)
        ws2.merge_cells(f'C{footer_row}:D{footer_row}')
        ws2[f'C{footer_row}'] = 'Installation Date :'
        apply_border_to_range(ws2, f'C{footer_row}:D{footer_row}', thin_border)

        # Row 3 – Warranty Exp Date
        footer_row += 1
        ws2.merge_cells(f'A{footer_row}:B{footer_row}')
        apply_border_to_range(ws2, f'A{footer_row}:B{footer_row}', thin_border)
        ws2.merge_cells(f'C{footer_row}:D{footer_row}')
        ws2[f'C{footer_row}'] = 'Warranty Exp.Date :'
        apply_border_to_range(ws2, f'C{footer_row}:D{footer_row}', thin_border)

        # Row 4 – Service Engineer
        footer_row += 1
        ws2.merge_cells(f'A{footer_row}:B{footer_row}')
        apply_border_to_range(ws2, f'A{footer_row}:B{footer_row}', thin_border)
        ws2.merge_cells(f'C{footer_row}:D{footer_row}')
        ws2[f'C{footer_row}'] = 'Service Eng Name :'
        apply_border_to_range(ws2, f'C{footer_row}:D{footer_row}', thin_border)

        # Row 5 – With Signature
        footer_row += 1
        ws2.merge_cells(f'A{footer_row}:B{footer_row}')
        apply_border_to_range(ws2, f'A{footer_row}:B{footer_row}', thin_border)
        ws2.merge_cells(f'C{footer_row}:D{footer_row}')
        ws2[f'C{footer_row}'] = 'With Signature :'
        apply_border_to_range(ws2, f'C{footer_row}:D{footer_row}', thin_border)

        # Row 6 – Customer Signature
        footer_row += 1
        ws2.merge_cells(f'A{footer_row}:B{footer_row}')
        ws2[f'A{footer_row}'] = "Customer's Signature with Seal"
        apply_border_to_range(ws2, f'A{footer_row}:B{footer_row}', thin_border)

        ws2.merge_cells(f'C{footer_row}:D{footer_row}')
        apply_border_to_range(ws2, f'C{footer_row}:D{footer_row}', thin_border)

        # ==========================================================
        # ====================  FINAL SAVE  ========================
        # ==========================================================
        output = BytesIO()
        wb.save(output)
        output.seek(0)
        excel_data = output.read()

        attachment = self.env['ir.attachment'].create({
            'name': f'SN_Template_{self.name}.xlsx',
            'type': 'binary',
            'datas': base64.b64encode(excel_data),
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })

        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{attachment.id}?download=true',
            'target': 'self',
        }

    @api.depends('installation_report_count', 'signed_dc_count', 'others_count')
    def _compute_attachment_badge_labels(self):
        for rec in self:
            rec.installation_report_label = str(rec.installation_report_count)
            rec.signed_dc_label = str(rec.signed_dc_count)
            rec.others_label = str(rec.others_count)

    installation_report_label = fields.Char(compute="_compute_attachment_badge_labels", string="Installation Report", store=False)
    signed_dc_label = fields.Char(compute="_compute_attachment_badge_labels", string="signed dc", store=False)
    others_label = fields.Char(compute="_compute_attachment_badge_labels",  string="others",store=False)

    @api.depends('installation_report', 'signed_dc', 'others')
    def _compute_attachment_counts(self):
        for record in self:
            record.installation_report_count = len(record.installation_report.ids) if record.installation_report else 0
            record.signed_dc_count = len(record.signed_dc.ids) if record.signed_dc else 0
            record.others_count = len(record.others.ids) if record.others else 0





    district_id = fields.Many2one('district', string="District", compute='_compute_installation_address', store=True)
   

    @api.depends('installation_report', 'signed_dc', 'others')
    def _compute_attached_types_summary(self):
        for rec in self:
            parts = []
            if rec.installation_report:
                parts.append(f"Installation Report ({len(rec.installation_report)})")
            if rec.signed_dc:
                parts.append(f"Signed DC ({len(rec.signed_dc)})")
            if rec.others:
                parts.append(f"Others ({len(rec.others)})")
            rec.attached_types_summary = ", ".join(parts) if parts else "No Attachments"

    @api.depends('dc_id')
    def _compute_item_delivery_ids(self):
        for task in self:
            if task.dc_id:
                task.item_delivery_ids = self.env['stock.picking.item.line'].search([
                    ('picking_id', '=', task.dc_id.dc_id.id)
                ])
            else:
                task.item_delivery_ids = False

    def _inverse_item_delivery_ids(self):
        pass

    @api.depends('dc_id')
    def _compute_product_delivery_ids(self):
        for task in self:
            if task.dc_id:
                task.product_delivery_ids = self.env['stock.move'].search([
                    ('picking_id', '=', task.dc_id.dc_id.id)
                ])
            else:
                task.product_delivery_ids = False

    def _inverse_product_delivery_ids(self):
        pass

    @api.depends('dc_id')
    def _compute_installation_address(self):
        for task in self:
            task.installation_address = task.dc_id.dc_id.partner_id.contact_address or ''
            task.district_id = task.dc_id.dc_id.partner_id.district_id

    def action_print_dc_proxy(self):
        self.ensure_one()
        if self.dc_id:
            return self.dc_id.dc_id.action_print_dc()
        else:
            raise UserError("No Delivery Challan linked to this task.")
    

    serial_number = fields.Char(string="Project Serial", copy=False, readonly=True)

    @api.model
    def create(self, vals):
        # Get today's date
        today = fields.Date.context_today(self)
        year = today.year

        # Determine financial year
        if today.month < 4:
            fy = f"{(year - 1) % 100:02d}-{year % 100:02d}"
        else:
            fy = f"{year % 100:02d}-{(year + 1) % 100:02d}"

        # Dynamic sequence code per FY
        sequence_code = f'project.task.serial.{fy}'

        # Get or create sequence
        seq = self.env['ir.sequence'].search([('code', '=', sequence_code)], limit=1)
        if not seq:
            seq = self.env['ir.sequence'].create({
                'name': f'Project Task {fy}',
                'code': sequence_code,
                'prefix': 'TSK',
                'padding': 5,
                'suffix': f'/{fy}',
                'number_next': 1,
                'number_increment': 1,
                'implementation': 'no_gap',
            })

        # Generate serial number
        serial_number = seq.next_by_code(sequence_code)
        vals['serial_number'] = serial_number

        # Set project name if not provided
        if not vals.get('name'):
            vals['name'] = serial_number
            vals['display_name'] = serial_number

        return super(ProjectTask, self).create(vals)
    
    def action_create_expense(self):
        return {
            'type': 'ir.actions.act_window',
            'name': 'HR expense',
            'res_model': 'hr.expense',
         
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_name': self.name,
                 'default_customer_po': self.project_id.customer_po.id,
            'default_customer_po_ref': self.project_id.customer_po_ref,
            'default_dc_id': self.dc_id.id,
            
                          },
            
            
        }
    def action_next_stage(self):
        for task in self:
            stages = task.project_id.type_ids.sorted('sequence')
            current_index = stages.ids.index(task.stage_id.id) if task.stage_id.id in stages.ids else -1
            if 0 <= current_index < len(stages.ids) - 1:
                task.stage_id = stages[current_index + 1]

    def action_previous_stage(self):
        for task in self:
            stages = task.project_id.type_ids.sorted('sequence')
            current_index = stages.ids.index(task.stage_id.id) if task.stage_id.id in stages.ids else -1
            if current_index > 0:
                task.stage_id = stages[current_index - 1]
class StockMove(models.Model):
    _inherit = 'stock.move'  # or use your custom model if this is not stock.move

    serial_numbers_display = fields.Text(string='Serial Numbers', compute='_compute_serial_numbers')

    @api.depends('lot_ids.name')
    def _compute_serial_numbers(self):
        for rec in self:
            rec.serial_numbers_display = ', '.join(rec.lot_ids.mapped('name')) if rec.lot_ids else ''

class SaleOrder(models.Model):
    _inherit = 'sale.order'
    _rec_name = 'client_order_ref'  # Use PO number as display name

    @property
    def _rec_names_search(self):
        return ['name', 'client_order_ref']

    @api.depends('name', 'client_order_ref')
    def _compute_display_name(self):
        for order in self:
            if order.client_order_ref and order.name:
                order.display_name = f"{order.client_order_ref} - {order.name}"
            elif order.client_order_ref:
                order.display_name = order.client_order_ref
            else:
                order.display_name = order.name or ''



    

class ResPartner(models.Model):
    _inherit = 'res.partner'

    district_id = fields.Many2one('district', string="District")





class EmployeeDistrictMap(models.Model):
    _name = 'employee.district.map'
    _description = 'Employee District Mapping'

    district_id= fields.Many2one('district', string="District", required=True)
    employee_ids = fields.Many2many('hr.employee', string="Employees")

    @api.depends('district_id')
    def name_get(self):
        result = []
        for rec in self:
            name = f"{rec.district_id.name}"
            result.append((rec.id, name))
        return result
class AssignEmployeesWizard(models.TransientModel):
    _name = 'project.task.assign.wizard'
    _description = 'Assign Employees to Tasks Wizard'

    task_ids = fields.Many2many('project.task', string='Tasks')
    employee_domain_ids = fields.Many2many('hr.employee', compute='_compute_employee_domain_ids', string="Filtered Employees")

    employee_ids = fields.Many2many('hr.employee', string='Employees', domain="[('id', 'in', employee_domain_ids)]")
    def _compute_employee_domain_ids(self):
        for wizard in self:
            matched_district_ids = wizard.task_ids.mapped('district_id.id')
            _logger.info("Matched District IDs: %s", matched_district_ids)

            if matched_district_ids:
                mapped_employees = self.env['employee.district.map'].search([
                    ('district_id', 'in', matched_district_ids)
                ]).mapped('employee_ids')
                wizard.employee_domain_ids = mapped_employees
                _logger.info("Filtered Employees: %s", mapped_employees.mapped('name'))
            else:
                wizard.employee_domain_ids = self.env['hr.employee'].browse([])
    @api.onchange('task_ids')
    def _onchange_task_ids(self):
        self._compute_employee_domain_ids()


    def action_assign(self):
            # Check all selected tasks have the same district
            district_ids = self.task_ids.mapped('district_id.id')
            unique_district_ids = list(set(district_ids))

            if len(unique_district_ids) > 1:
                raise UserError("You cannot assign employees to tasks from multiple districts. Please select tasks from the same district.")

            # Assign employees
            for task in self.task_ids:
                task.user_ids = [(6, 0, self.employee_ids.mapped('user_id').ids)]


class District(models.Model):
    _name = 'district'

    name = fields.Char(string="District")



# class AssignProjectTaskWizard(models.TransientModel):
#     _name = 'project.assign.task.wizard'
#     _description = 'Assign Task Wizard from Project'

#     project_ids = fields.Many2many('project.project', string="Projects")
    
#     work_order_ids = fields.Many2many('sale.order', string="Work Orders", compute="_compute_work_orders", store=False)
#     dc_id = fields.Many2one(
#         'delivery.booking',
#         string="Delivery Challan",
#         domain="[('state', '=', 'delivered'), ('sale_order_id', 'in', work_order_ids)]",
        
#         required=True
#     )
#     district_id = fields.Many2one('district', string="District", compute='_compute_district', store=False)
#     employee_ids = fields.Many2many('hr.employee', string="Employees", domain="[('id', 'in', employee_domain_ids)]")
#     employee_domain_ids = fields.Many2many('hr.employee', compute='_compute_employee_domain', store=False)

#     @api.depends('project_ids')
#     def _compute_work_orders(self):
#         for wizard in self:
#             wizard.work_order_ids = wizard.project_ids.mapped('customer_po')

#     district_id = fields.Many2one('district', string="District", compute='_compute_district', store=False)

#     @api.depends('dc_id')
#     def _compute_district(self):
#         for rec in self:
#             rec.district_id = rec.dc_id.dc_id.partner_id.district_id if rec.dc_id else False


#     @api.depends('district_id')
#     def _compute_employee_domain(self):
#         for wizard in self:
#             employees = self.env['employee.district.map'].search([
#                 ('district_id', '=', wizard.district_id.id)
#             ]).mapped('employee_ids')
#             wizard.employee_domain_ids = employees

#     def action_assign_task(self):
#         if not self.dc_id or not self.district_id:
#             raise UserError("Please select a valid Delivery Challan with a district.")

#         for project in self.project_ids:
#             if project.dc_id and project.dc_id.partner_id.district_id != self.district_id:
#                 raise UserError(
#                     f"Project '{project.name}' is linked to a DC in a different district than the selected DC ({self.district_id.name}).\n"
#                     "Please select only projects from the same district."
#                 )

           
#         for project in self.project_ids:
#             self.env['project.task'].create({
#                 'project_id': project.id,
#                 'dc_id': self.dc_id.id,
#                 'user_ids': [(6, 0, self.employee_ids.mapped('user_id').ids)],
#                 'district_id': self.district_id.id,
#             })

class AssignProjectTaskWizard(models.TransientModel):
    _name = 'project.assign.task.wizard'
    _description = 'Assign Task Wizard from Project'

    project_ids = fields.Many2many('project.project', string="Projects")
    
    work_order_ids = fields.Many2many('sale.order', string="Work Orders", compute="_compute_work_orders", store=False)
    dc_id = fields.Many2one(
        'delivery.booking',
        string="Delivery Challan",
        domain="[('state', '=', 'delivered'), ('sale_order_id', 'in', work_order_ids)]",
        required=True
    )
    district_id = fields.Many2one('district', string="District", compute='_compute_district', store=False)
    
    # NEW: Assignee Type Selection
    assignee_type = fields.Selection([
        ('engineer', 'Engineer'),
        ('vendor', 'Vendor')
    ], string='Assignee Type', default='engineer', required=True)
    
    # Engineers (existing field - now conditional)
    employee_ids = fields.Many2many('hr.employee', string="Engineers", domain="[('id', 'in', employee_domain_ids)]")
    employee_domain_ids = fields.Many2many('hr.employee', compute='_compute_employee_domain', store=False)
    
    # NEW: Vendors
    vendor_ids = fields.Many2many(
        'res.partner',
        'project_assign_wizard_vendor_rel',
        'wizard_id',
        'vendor_id',
        string='Vendors',
        domain="[('supplier_rank', '>', 0)]"
    )

    @api.depends('project_ids')
    def _compute_work_orders(self):
        for wizard in self:
            wizard.work_order_ids = wizard.project_ids.mapped('customer_po')

    district_id = fields.Many2one('district', string="District", compute='_compute_district', store=False)

    @api.depends('dc_id')
    def _compute_district(self):
        for rec in self:
            rec.district_id = rec.dc_id.dc_id.partner_id.district_id if rec.dc_id else False


    @api.depends('district_id')
    def _compute_employee_domain(self):
        for wizard in self:
            employees = self.env['employee.district.map'].search([
                ('district_id', '=', wizard.district_id.id)
            ]).mapped('employee_ids')
            wizard.employee_domain_ids = employees
    
    def action_assign_task(self):
        if not self.dc_id or not self.district_id:
            raise UserError("Please select a valid Delivery Challan with a district.")

        for project in self.project_ids:
            if project.dc_id and project.dc_id.partner_id.district_id != self.district_id:
                raise UserError(
                    f"Project '{project.name}' is linked to a DC in a different district than the selected DC ({self.district_id.name}).\n"
                    "Please select only projects from the same district."
                )

        # Create tasks based on assignee type
        for project in self.project_ids:
            task_vals = {
                'project_id': project.id,
                'dc_id': self.dc_id.id,
                'district_id': self.district_id.id,
                'assignee_type': self.assignee_type,
            }
            
            # Add assignees based on type
            if self.assignee_type == 'engineer':
                task_vals['user_ids'] = [(6, 0, self.employee_ids.mapped('user_id').ids)]
            else:  # vendor
                task_vals['vendor_ids'] = [(6, 0, self.vendor_ids.ids)]
            
            self.env['project.task'].create(task_vals)


class HRExpense(models.Model):
    _inherit = "hr.expense"

    order_category = fields.Selection(
        [
            ('sale', 'Sale'),
            ('purchase', 'Purchase')
        ],
        string="Order Category"
    )
    expense_type = fields.Selection(
        [
            ('direct', 'Direct Expense'),
            ('indirect', 'Indirect Expense')
        ],
        string="Expense Type",
        required=True
    )

    sale_order_id = fields.Many2one(
        'sale.order',
        string="Work Order",
        domain="[('client_order_ref', '!=', False)]"
    )

    # ADD THIS FIELD - it was missing!
    customer_po = fields.Many2one(
        'sale.order',
        string="Customer PO",
        domain="[('client_order_ref', '!=', False)]"
    )

    purchase_order_id = fields.Many2one(
        'purchase.order',
        string="Purchase Order",
        domain="[('state', 'in', ['purchase', 'done'])]"
    )

    customer_po_ref = fields.Char(
        string="Customer PO Number",
        compute='_compute_po_ref',
        store=True
    )

    dc_id = fields.Many2one(
        comodel_name='stock.picking',
        string='Delivery Challans',
        store=True,
        domain="[('sale_id', '=', sale_order_id), ('picking_type_code', '=', 'outgoing')]"
    )

    @api.depends('sale_order_id', 'customer_po')
    def _compute_po_ref(self):
        for rec in self:
            # Use customer_po if available, otherwise fall back to sale_order_id
            source_order = rec.customer_po or rec.sale_order_id
            rec.customer_po_ref = source_order.client_order_ref if source_order else ''

    @api.onchange('order_category')
    def _onchange_order_category(self):
        """Clear fields when switching categories"""
        if self.order_category == 'sale':
            self.purchase_order_id = False
        elif self.order_category == 'purchase':
            self.sale_order_id = False
            self.customer_po = False
            self.customer_po_ref = False
            self.dc_id = False
        else:
            # Clear all when no category selected
            self.sale_order_id = False
            self.purchase_order_id = False
            self.customer_po = False
            self.customer_po_ref = False
            self.dc_id = False