from odoo import api, models, fields
from odoo.exceptions import UserError, ValidationError
import logging

_logger = logging.getLogger(__name__)
class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    purchase_person_id = fields.Many2one(
        'res.users',
        string='Purchase Person',
        default=lambda self: self.env['res.users'].browse(self.env.uid),
        help='User responsible for handling this purchase',
    )
    delivery_days = fields.Integer(
        string='Delivery Days',
        help='Number of days expected for delivery'
    )
    warranty = fields.Char(
        string='Warranty',
        help='Warranty details provided by the vendor'
    )
    desc = fields.Char(
        string='Description',
        help='Mail Description'
    )


    salesperson_ids = fields.Many2many(
        'res.users',
        'po_salesperson_rel',
        'po_id',
        'user_id',
        string='Salespersons',
    )


    # ============================================================================
    # DEAL-BASED PURCHASE FIELDS
    # ============================================================================

    # Available deal lines (for domain filtering)
    available_deal_lines = fields.Many2many(
        'sale.order.line',
        'po_available_deal_rel',
        'po_id',
        'sol_id',
        compute='_compute_available_deal_lines',
        string="Available Deal Lines",
        store=False
    )

    # ✅ Changed to Many2many to allow multiple deal selection
    selected_deal_ids = fields.Many2many(
        'sale.order.line',
        'po_selected_deal_rel',
        'po_id',
        'sol_id',
        string="Select Deal IDs",
        domain="[('id', 'in', available_deal_lines)]",
        help="Select one or more deals. Products from selected deals will be combined."
    )

    # Item lines from selected sale orders
    po_item_line_ids = fields.Many2many(
        'sale.order.item.line',
        compute='_compute_po_item_line_ids',
        string="Item Lines",
    )

    # ============================================================================
    # COMPUTE METHODS
    # ============================================================================
    def action_confirm(self):
        """
        Complete override of purchase_stock's action_confirm to handle Many2many work_order_no.
        
        Original code location: /opt/odoo17/addons/purchase_stock/models/purchase_order.py
        Problem: Line 533 tries to access po.work_order_no.id which fails with Many2many
        """
        # First, call the base purchase module's confirmation (NOT purchase_stock)
        # This handles all the standard PO confirmation logic
        result = super(PurchaseOrder, self.with_context(skip_purchase_stock_confirm=True)).button_confirm()
        
        # Now manually create pickings (replacing purchase_stock's logic)
        for order in self:
            if order.state not in ('purchase', 'done'):
                continue
                
            # Create picking using our fixed _prepare_picking method
            order._create_picking()
        
        return result

    def _create_picking(self):
        """
        Create stock picking for the purchase order.
        ✅ Automatically set sale_order_id from work_order_no
        """
        StockPicking = self.env['stock.picking']
        
        for order in self:
            if any(product.type in ['product', 'consu'] for product in order.order_line.mapped('product_id')):
                order = order.with_company(order.company_id)
                
                pickings = order.picking_ids.filtered(lambda x: x.state not in ('done', 'cancel'))
                
                if not pickings:
                    picking_vals = order._prepare_picking()
                    
                    # ✅ AUTO-SET sale_order_id from work_order_no
                    if order.work_order_no:
                        picking_vals['sale_order_id'] = order.work_order_no[0].id
                    
                    picking = StockPicking.create(picking_vals)
                else:
                    picking = pickings[0]
                    
                    # ✅ Update existing picking with sale_order_id
                    if order.work_order_no and not picking.sale_order_id:
                        picking.sale_order_id = order.work_order_no[0].id
                
                # Create stock moves
                moves = order.order_line._create_stock_moves(picking)
                moves = moves.filtered(lambda x: x.state not in ('done', 'cancel'))._action_confirm()
                
                # ✅ Set sale_order_id on all moves
                if order.work_order_no:
                    moves.write({'sale_order_id': order.work_order_no[0].id})
                
                seq = 0
                for move in sorted(moves, key=lambda move: move.date):
                    seq += 5
                    move.sequence = seq
                
                moves._action_assign()
                picking.message_post_with_source(
                    'mail.message_origin_link',
                    render_values={'self': picking, 'origin': order},
                    subtype_xmlid='mail.mt_note',
                )
    def _prepare_picking(self):
        """
        Override to handle Many2many work_order_no.
        """
        self.ensure_one()
        
        if not self.group_id:
            self.group_id = self.env['procurement.group'].create({
                'name': self.name,
                'partner_id': self.partner_id.id
            })
        
        if not self.partner_id.property_stock_supplier.id:
            raise UserError(_("You must set a Vendor Location for this partner %s", self.partner_id.name))
        
        picking_vals = {
            'picking_type_id': self.picking_type_id.id,
            'partner_id': self.partner_id.id,
            'user_id': False,
            'date': self.date_order,
            'origin': self.name,
            'location_dest_id': self._get_destination_location(),
            'location_id': self.partner_id.property_stock_supplier.id,
            'company_id': self.company_id.id,
            'purchase_id': self.id,
        }
        
        # ✅ Store ALL work orders
        if self.work_order_no:
            # Store first ID in Many2one (Odoo requirement)
            picking_vals['sale_order_id'] = self.work_order_no[0].id
            
            # ✅ Store ALL IDs in Many2many
            picking_vals['work_order_ids'] = [(6, 0, self.work_order_no.ids)]
            
            # Update origin with all SO names
            if len(self.work_order_no) > 1:
                so_names = ', '.join(self.work_order_no.mapped('name'))
                picking_vals['origin'] = f"{self.name} | Work Orders: {so_names}"
        
        return picking_vals
    @api.depends('work_order_no')
    def _compute_available_deal_lines(self):
        """
        Get unique sale order lines that have deal_ids.
        Groups by deal_id and shows all SO that have that deal.
        
        Example Display in Dropdown:
            Deal 1234 - SO001, SO002
            Deal 3434 - SO001
            Deal 34555 - SO002
        """
        for rec in self:
            if not rec.work_order_no:
                rec.available_deal_lines = False
                continue
            
            # Get all lines with deal_ids and products
            all_deal_lines = rec.work_order_no.mapped('order_line').filtered(
                lambda l: l.new_deal_id and l.product_id
            )
            
            # Group by deal_id to show one entry per unique deal
            seen_deals = set()
            unique_lines = self.env['sale.order.line']
            
            for line in all_deal_lines:
                if line.new_deal_id not in seen_deals:
                    seen_deals.add(line.new_deal_id)
                    unique_lines |= line
            
            rec.available_deal_lines = unique_lines
            
    @api.depends('work_order_no', 'work_order_no.item_line_ids')
    def _compute_po_item_line_ids(self):
        for rec in self:
            rec.po_item_line_ids = rec.work_order_no.mapped('item_line_ids')
    # ============================================================================
    # PURCHASE QUANTITY TRACKING
    # ============================================================================

    def _get_purchased_quantities_by_product_deal(self):
        """
        Calculate already purchased quantities per (product, deal_id) combination.
        
        Returns:
            dict: {(product, deal_id): purchased_qty}
        """
        purchased_qty = {}
        
        existing_pos = self.env['purchase.order'].search([
            ('state', 'in', ['purchase', 'done']),
            ('work_order_no', 'in', self.work_order_no.ids),
            ('id', '!=', self.id if isinstance(self.id, int) else 0)
        ])
        
        for po in existing_pos:
            # Get all selected deal IDs from this PO
            po_deal_ids = po.selected_deal_ids.mapped('new_deal_id') if po.selected_deal_ids else []
            
            for po_line in po.order_line.filtered(lambda l: not l.display_type):
                product = po_line.product_id
                
                for so in po.work_order_no:
                    if so.id in self.work_order_no.ids:
                        so_lines = so.order_line.filtered(
                            lambda l: l.product_id == product and 
                                    (not po_deal_ids or l.new_deal_id in po_deal_ids)
                        )
                        
                        for so_line in so_lines:
                            deal_id = so_line.new_deal_id or 'NO_DEAL'
                            key = (product, deal_id)
                            
                            total_so_qty = sum(so_lines.mapped('product_uom_qty'))
                            if total_so_qty > 0:
                                proportion = so_line.product_uom_qty / total_so_qty
                                allocated_qty = po_line.product_qty * proportion
                                purchased_qty[key] = purchased_qty.get(key, 0) + allocated_qty
        
        return purchased_qty

    def _get_purchased_quantities_for_deals(self, deal_ids):
        """
        Get purchased quantities for multiple selected deal_ids.
        
        Args:
            deal_ids: list of deal_id strings
            
        Returns:
            dict: {product: purchased_qty}
        """
        purchased_qty = {}
        
        if not deal_ids:
            return purchased_qty
        
        existing_pos = self.env['purchase.order'].search([
            ('selected_deal_ids.new_deal_id', 'in', deal_ids),
            ('state', 'in', ['purchase', 'done']),
            ('work_order_no', 'in', self.work_order_no.ids),
            ('id', '!=', self.id if isinstance(self.id, int) else 0)
        ])
        
        for po in existing_pos:
            for line in po.order_line.filtered(lambda l: not l.display_type):
                product = line.product_id
                purchased_qty[product] = purchased_qty.get(product, 0) + line.product_qty
        
        return purchased_qty

    # # ============================================================================
    # # PRODUCT LOADING LOGIC
    # # ============================================================================

    # def _load_all_remaining_products(self):
    #     """
    #     Load ALL unpurchased products from selected sale orders.
    #     Groups same products with same deal_id and sums quantities.
    #     """
    #     if not self.work_order_no:
    #         return
        
    #     self.order_line = [(5, 0, 0)]
        
    #     so_lines = self.work_order_no.mapped('order_line').filtered(
    #         lambda l: l.product_id and not l.display_type
    #     )
        
    #     if not so_lines:
    #         return
        
    #     purchased_qty = self._get_purchased_quantities_by_product_deal()
        
    #     product_deal_data = {}
        
    #     for line in so_lines:
    #         product = line.product_id
    #         deal_id = line.new_deal_id or 'NO_DEAL'
    #         key = (product, deal_id)
            
    #         purchased = purchased_qty.get(key, 0)
    #         remaining_qty = line.product_uom_qty - purchased
            
    #         if remaining_qty <= 0:
    #             continue
            
    #         if key in product_deal_data:
    #             product_deal_data[key]['qty'] += remaining_qty
    #             # Track which SOs this product came from
    #             if line.order_id.name not in product_deal_data[key]['so_refs']:
    #                 product_deal_data[key]['so_refs'].append(line.order_id.name)
    #         else:
    #             product_deal_data[key] = {
    #                 'product': product,
    #                 'qty': remaining_qty,
    #                 'name': line.name,
    #                 'uom': line.product_uom.id,
    #                 # 'cost': line.cost_price,
    #                 'cost': line.price_unit,
    #                 'taxes': line.tax_id.ids,
    #                 'deal_id': deal_id,
    #                 'so_refs': [line.order_id.name], # Track SO references
    #                 'confirmation': line.confirmation,
    #                 'new_deal_id': line.new_deal_id,
    #                 'price_id': line.price_id,
    #                 'mail_date': line.mail_date,
    #             }
        
    #     if not product_deal_data:
    #         return {
    #             'warning': {
    #                 'title': 'All Products Purchased',
    #                 'message': 'All products from selected Sale Orders have been fully purchased.'
    #             }
    #         }
        
    #     lines = []
    #     for (product, deal_id), data in product_deal_data.items():
    #         # Build description with Deal ID only (SO reference removed)
    #         name = data['name']
    #         if deal_id != 'NO_DEAL':
    #             name = f"{name} [Deal: {deal_id}]"
            
    #         lines.append((0, 0, {
    #             'product_id': data['product'].id,
    #             'name': name,
    #             'product_qty': data['qty'],
    #             'product_uom': data['uom'],
    #             'price_unit': data['cost'],
    #             'date_planned': fields.Date.today(),
    #             'taxes_id': [(6, 0, data['taxes'])],
    #             'confirmation': data.get('confirmation'),
    #             'new_deal_id': data.get('new_deal_id'),
    #             'price_id': data.get('price_id'),
    #             'mail_date': data.get('mail_date'),
    #         }))
        
    #     self.order_line = lines

    # def _load_deal_specific_products(self):
    #     """
    #     Load products ONLY for the selected deal_ids (can be multiple).
    #     Sums quantities across multiple sale orders for same product.
        
    #     Example:
    #         Selected Deals: 1234, 3434
    #         SO1: Mouse (Deal 1234) - Qty 5, Printer (Deal 3434) - Qty 2
    #         SO2: Mouse (Deal 1234) - Qty 3
            
    #         Result:
    #             Mouse [Deal: 1234 | SO: SO1, SO2] - Qty 8
    #             Printer [Deal: 3434 | SO: SO1] - Qty 2
    #     """
    #     if not self.selected_deal_ids:
    #         return
        
    #     self.order_line = [(5, 0, 0)]
        
    #     # Get all selected deal_id values
    #     selected_deal_values = self.selected_deal_ids.mapped('new_deal_id')
        
    #     # Get SO lines matching ANY of the selected deal_ids
    #     deal_lines = self.work_order_no.mapped('order_line').filtered(
    #         lambda l: l.new_deal_id in selected_deal_values and l.product_id
    #     )
        
    #     if not deal_lines:
    #         return {
    #             'warning': {
    #                 'title': 'No Products Found',
    #                 'message': f'No products found for selected Deal IDs: {", ".join(selected_deal_values)}'
    #             }
    #         }
        
    #     # Get purchased quantities for selected deals
    #     purchased_qty_raw = self._get_purchased_quantities_for_deals(selected_deal_values)
        
    #     # ✅ Group by (product, deal_id) to track quantities separately per deal
    #     product_deal_data = {}
        
    #     for line in deal_lines:
    #         product = line.product_id
    #         deal_id = line.new_deal_id
    #         key = (product, deal_id)
            
    #         # Get purchased qty for this specific product+deal combo
    #         purchased = purchased_qty_raw.get(product, 0)
    #         remaining_qty = line.product_uom_qty - purchased
            
    #         if remaining_qty <= 0:
    #             continue
            
    #         if key in product_deal_data:
    #             # Same product + same deal from different SO → SUM
    #             product_deal_data[key]['qty'] += remaining_qty
    #             if line.order_id.name not in product_deal_data[key]['so_refs']:
    #                 product_deal_data[key]['so_refs'].append(line.order_id.name)
    #         else:
    #             product_deal_data[key] = {
    #                 'qty': remaining_qty,
    #                 'name': line.name,
    #                 'uom': line.product_uom.id,
    #                 # 'cost': line.cost_price,
    #                 'cost': line.price_unit,
    #                 'taxes': line.tax_id.ids,
    #                 'deal_id': deal_id,
    #                 'so_refs': [line.order_id.name],
    #                 'confirmation': line.confirmation,
    #                 'new_deal_id': line.new_deal_id,
    #                 'price_id': line.price_id,
    #                 'mail_date': line.mail_date,
    #             }
        
    #     if not product_deal_data:
    #         return {
    #             'warning': {
    #                 'title': 'All Products Purchased',
    #                 'message': f'All products for selected deals have been purchased.'
    #             }
    #         }
        
    #     # Create PO lines with Deal ID only (SO reference removed)
    #     lines = []
    #     for (product, deal_id), data in product_deal_data.items():
    #         name = f"{data['name']} [Deal: {deal_id}]" if deal_id != 'NO_DEAL' else data['name']
            
    #         lines.append((0, 0, {
    #             'product_id': product.id,
    #             'name': name,
    #             'product_qty': data['qty'],
    #             'product_uom': data['uom'],
    #             'price_unit': data['cost'],
    #             'date_planned': fields.Date.today(),
    #             'taxes_id': [(6, 0, data['taxes'])],
    #             'confirmation': data.get('confirmation'),
    #             'new_deal_id': data.get('new_deal_id'),
    #             'price_id': data.get('price_id'),
    #             'mail_date': data.get('mail_date'),
    #         }))
        
    #     self.order_line = lines


    # ============================================================================
    # PRODUCT LOADING LOGIC
    # ============================================================================

    def _load_all_remaining_products(self):
        """
        Load ALL unpurchased products from selected sale orders.
        Consolidates same product across all sale orders and deal IDs into one line.
        """
        if not self.work_order_no:
            return

        self.order_line = [(5, 0, 0)]

        so_lines = self.work_order_no.mapped('order_line').filtered(
            lambda l: l.product_id and not l.display_type
        )

        if not so_lines:
            return

        # Flatten purchased qty to {product: total_purchased} across all deals
        purchased_qty_raw = self._get_purchased_quantities_by_product_deal()
        purchased_by_product = {}
        for (product, deal_id), qty in purchased_qty_raw.items():
            purchased_by_product[product] = purchased_by_product.get(product, 0) + qty

        # Consolidate by product only — sum qty across all SOs and deals
        product_data = {}
        for line in so_lines:
            product = line.product_id
            if product not in product_data:
                product_data[product] = {
                    'product': product,
                    'total_so_qty': 0.0,
                    'name': line.name,
                    'uom': line.product_uom.id,
                    'cost': line.price_unit,
                    'taxes': line.tax_id.ids,
                    'so_refs': [],
                }
            product_data[product]['total_so_qty'] += line.product_uom_qty
            so_name = line.order_id.name
            if so_name not in product_data[product]['so_refs']:
                product_data[product]['so_refs'].append(so_name)

        lines = []
        for product, data in product_data.items():
            purchased = purchased_by_product.get(product, 0)
            remaining_qty = data['total_so_qty'] - purchased
            if remaining_qty <= 0:
                continue

            so_list = ', '.join(data['so_refs'])
            name = f"{data['name']} [SO: {so_list}]"

            lines.append((0, 0, {
                'product_id': product.id,
                'name': name,
                'product_qty': remaining_qty,
                'product_uom': data['uom'],
                'price_unit': data['cost'],
                'date_planned': fields.Date.today(),
                'taxes_id': [(6, 0, data['taxes'])],
            }))

        if not lines:
            return {
                'warning': {
                    'title': 'All Products Purchased',
                    'message': 'All products from selected Sale Orders have been fully purchased.'
                }
            }

        self.order_line = lines

    def _load_deal_specific_products(self):
        """
        Load products ONLY for the selected deal_ids (can be multiple).
        Consolidates same product across all SOs and deals into one line.

        Example:
            Selected Deals: 1234, 3434
            SO1: Mouse (Deal 1234) - Qty 5, Printer (Deal 3434) - Qty 2
            SO2: Mouse (Deal 1234) - Qty 3

            Result:
                Mouse [Deal: 1234 | SO: SO1, SO2] - Qty 8
                Printer [Deal: 3434 | SO: SO1] - Qty 2
        """
        if not self.selected_deal_ids:
            return

        self.order_line = [(5, 0, 0)]

        selected_deal_values = self.selected_deal_ids.mapped('new_deal_id')

        deal_lines = self.work_order_no.mapped('order_line').filtered(
            lambda l: l.new_deal_id in selected_deal_values and l.product_id
        )

        if not deal_lines:
            return {
                'warning': {
                    'title': 'No Products Found',
                    'message': f'No products found for selected Deal IDs: {", ".join(selected_deal_values)}'
                }
            }

        purchased_qty_raw = self._get_purchased_quantities_for_deals(selected_deal_values)

        # Consolidate by product only — sum qty across all SOs and deals
        product_data = {}
        for line in deal_lines:
            product = line.product_id
            if product not in product_data:
                product_data[product] = {
                    'total_so_qty': 0.0,
                    'name': line.name,
                    'uom': line.product_uom.id,
                    'cost': line.price_unit,
                    'taxes': line.tax_id.ids,
                    'so_refs': [],
                    'deal_refs': [],
                }
            product_data[product]['total_so_qty'] += line.product_uom_qty
            so_name = line.order_id.name
            if so_name not in product_data[product]['so_refs']:
                product_data[product]['so_refs'].append(so_name)
            deal_val = line.new_deal_id
            if deal_val and deal_val not in product_data[product]['deal_refs']:
                product_data[product]['deal_refs'].append(deal_val)

        lines = []
        for product, data in product_data.items():
            purchased = purchased_qty_raw.get(product, 0)
            remaining_qty = data['total_so_qty'] - purchased
            if remaining_qty <= 0:
                continue

            so_list = ', '.join(data['so_refs'])
            deal_list = ', '.join(data['deal_refs'])
            name = f"{data['name']} [Deal: {deal_list} | SO: {so_list}]"

            lines.append((0, 0, {
                'product_id': product.id,
                'name': name,
                'product_qty': remaining_qty,
                'product_uom': data['uom'],
                'price_unit': data['cost'],
                'date_planned': fields.Date.today(),
                'taxes_id': [(6, 0, data['taxes'])],
            }))

        if not lines:
            return {
                'warning': {
                    'title': 'All Products Purchased',
                    'message': 'All products for selected deals have been purchased.'
                }
            }

        self.order_line = lines

    # ============================================================================
    # ONCHANGE METHODS
    # ============================================================================

    @api.onchange('work_order_no')
    def _onchange_work_order_no(self):
        """Triggered when sale orders are selected/deselected"""
        if not self.work_order_no:
            self.order_line = [(5, 0, 0)]
            self.selected_deal_ids = False
            self.salesperson_ids = [(5, 0, 0)]
            return

        # Set salespersons from all selected Work Orders
        salesperson_users = self.work_order_no.mapped('user_id')
        self.salesperson_ids = [(6, 0, salesperson_users.ids)]
        if self.work_order_no[0].user_id:
            self.user_id = self.work_order_no[0].user_id

        
        # Don't auto-load if deals already selected
        if self.selected_deal_ids:
            return
        
        self._load_all_remaining_products()

    @api.onchange('selected_deal_ids')
    def _onchange_selected_deal_ids(self):
        """Triggered when deal_ids are selected/changed"""
        if not self.work_order_no:
            return
        
        if self.selected_deal_ids:
            # Load products for selected deals
            self._load_deal_specific_products()
        else:
            # Load all unpurchased products
            self._load_all_remaining_products()

    # ============================================================================
    # VALIDATION
    # ============================================================================

    @api.constrains('state', 'work_order_no', 'selected_deal_ids', 'order_line')
    def _check_purchase_validity(self):
        """
        ✅ CRITICAL: Prevents duplicate purchases
        Validates that PO quantities don't exceed available quantities.
        """
        for rec in self:
            if rec.state not in ['purchase', 'done'] or not rec.work_order_no:
                continue
            
            if rec.selected_deal_ids:
                selected_deal_values = rec.selected_deal_ids.mapped('new_deal_id')
                so_lines = rec.work_order_no.mapped('order_line').filtered(
                    lambda l: l.new_deal_id in selected_deal_values and l.product_id
                )
                purchased_qty = rec._get_purchased_quantities_for_deals(selected_deal_values)
            else:
                so_lines = rec.work_order_no.mapped('order_line').filtered(
                    lambda l: l.product_id and not l.display_type
                )
                purchased_qty_raw = rec._get_purchased_quantities_by_product_deal()
                purchased_qty = {}
                for (product, deal_id), qty in purchased_qty_raw.items():
                    purchased_qty[product] = purchased_qty.get(product, 0) + qty
            
            so_product_qty = {}
            for so_line in so_lines:
                product = so_line.product_id
                so_product_qty[product] = so_product_qty.get(product, 0) + so_line.product_uom_qty
            
            for po_line in rec.order_line.filtered(lambda l: not l.display_type):
                product = po_line.product_id
                so_qty = so_product_qty.get(product, 0)
                already_purchased = purchased_qty.get(product, 0)
                available_qty = so_qty - already_purchased
                
                if po_line.product_qty > available_qty:
                    raise ValidationError(
                        f"❌ Cannot purchase '{product.name}'!\n\n"
                        f"📦 Sale Order Quantity: {so_qty}\n"
                        f"✅ Already Purchased: {already_purchased}\n"
                        f"🔄 Available to Purchase: {available_qty}\n"
                        f"❗ You're trying to purchase: {po_line.product_qty}\n\n"
                        f"This would create duplicate purchase orders!"
                    )

    # ============================================================
    # PURCHASE BILL CREATION - auto-link PO to vendor bill
    # ============================================================
    def _prepare_invoice(self):
        invoice_vals = super()._prepare_invoice()
        invoice_vals['selected_po_id'] = self.id
        return invoice_vals

    def action_create_purchase_bill(self):
        self.ensure_one()

        # Build base invoice values from PO (includes selected_po_id, partner, payment terms, etc.)
        invoice_vals = self._prepare_invoice()

        # Add invoice lines from all PO order lines
        sequence = 10
        for line in self.order_line:
            line_vals = line._prepare_account_move_line()
            line_vals['sequence'] = sequence
            invoice_vals['invoice_line_ids'].append((0, 0, line_vals))
            sequence += 1

        # Create vendor bill
        bill = self.env['account.move'].with_context(
            default_move_type='in_invoice'
        ).create(invoice_vals)

        # Open the bill directly in form view
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'view_mode': 'form',
            'res_id': bill.id,
            'target': 'current',
        }