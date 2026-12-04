from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError


def open_orders(orders):
    orders.check_access("read")
    values = {"type": "ir.actions.act_window", "name": _("Generated Quotations"), "res_model": orders._name, "view_mode": "list,form", "domain": [("id", "in", orders.ids)]}
    if len(orders) == 1:
        values.update(view_mode="form", res_id=orders.id, views=[(False, "form")])
    return values



class AccountMove(models.Model):
    _inherit = "account.move"

    sm_invoice_sale_id = fields.Many2one("sale.order", string="Generated Sales Quotation", readonly=True, copy=False, check_company=True, ondelete="set null")

    def action_sm_create_sale_from_invoice(self):
        self.ensure_one()
        if not self.env.user.has_group("sales_team.group_sale_salesman"):
            raise AccessError(_("You need Sales access to create quotations."))
        self.check_access("write")
        self.env.cr.execute("SELECT id FROM account_move WHERE id = %s FOR UPDATE", [self.id])
        self.invalidate_recordset()
        self.check_access("write")
        if self.company_id not in self.env.companies:
            raise AccessError(_("Select an invoice from your allowed companies."))
        if self.move_type not in ("out_invoice", "in_invoice") or self.state == "cancel":
            raise UserError(_("Choose a customer invoice or vendor bill that is not cancelled."))
        if self.sm_invoice_sale_id:
            return open_orders(self.sm_invoice_sale_id)
        if not self.partner_id:
            raise UserError(_("Select a customer or vendor first."))
        lines = self.invoice_line_ids.filtered(lambda line: line.product_id and line.display_type not in ("line_section", "line_note"))
        if not lines or any(line.quantity <= 0 for line in lines):
            raise UserError(_("Use invoice product lines with positive quantities."))
        with self.env.cr.savepoint():
            target = self.env["sale.order"].with_company(self.company_id)
            pricelist = self.env["product.pricelist"].search([("currency_id", "=", self.currency_id.id), ("company_id", "in", [False, self.company_id.id])], limit=1)
            if not pricelist:
                raise UserError(_("Configure a sales pricelist in the invoice currency first."))
            order = target.create({"partner_id": self.partner_id.id, "company_id": self.company_id.id, "pricelist_id": pricelist.id, "currency_id": self.currency_id.id, "origin": self.name if self.name != "/" else self.ref or _("Draft Invoice / Bill"), "state": "draft"})
            for line in self.invoice_line_ids:
                if line.display_type in ("line_section", "line_note"):
                    self.env["sale.order.line"].with_company(self.company_id).create({"order_id": order.id, "display_type": line.display_type, "name": line.name})
                elif line in lines:
                    values = {"order_id": order.id, "product_id": line.product_id.id, "name": line.name, "product_uom_qty": line.quantity, "product_uom_id": line.product_uom_id.id, "price_unit": line.price_unit, "discount": line.discount}
                    if self.move_type == "out_invoice":
                        values["tax_ids"] = [fields.Command.set(line.tax_ids.ids)]
                    self.env["sale.order.line"].with_company(self.company_id).create(values)
            self.sm_invoice_sale_id = order
        return open_orders(order)

    def action_sm_open_invoice_sale(self):
        self.ensure_one()
        self.check_access("read")
        return open_orders(self.sm_invoice_sale_id)


class SaleOrder(models.Model):
    _inherit = "sale.order"

    sm_invoice_source_ids = fields.One2many("account.move", "sm_invoice_sale_id", string="Source Invoices / Bills", readonly=True, groups="account.group_account_invoice,account.group_account_readonly")
    sm_invoice_source_count = fields.Integer(string="Source Invoice / Bill Count", compute="_compute_sm_invoice_sources", groups="account.group_account_invoice,account.group_account_readonly")

    @api.depends("sm_invoice_source_ids")
    def _compute_sm_invoice_sources(self):
        for order in self:
            order.sm_invoice_source_count = len(order.sm_invoice_source_ids)

    def action_sm_open_invoice_sources(self):
        self.ensure_one()
        self.check_access("read")
        self.sm_invoice_source_ids.check_access("read")
        return {"type": "ir.actions.act_window", "name": _("Source Invoices / Bills"), "res_model": "account.move", "view_mode": "list,form", "domain": [("id", "in", self.sm_invoice_source_ids.ids)], "context": {"create": False}}
