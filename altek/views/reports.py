from collections import defaultdict

from flask import Blueprint, abort, render_template, request

from .. import can
from .. import services as S
from ..i18n import _
from ..models import (
    Customer, Employee, Location, PayrollRun, Product, SalesOrder, SalesOrderLine, StockLevel, StockMovement, db,
)
from .common import PERIODS, csv_response, period_range
from .dashboard import revenue_split

bp = Blueprint("reports", __name__, url_prefix="/reports")


@bp.route("/")
def sales():
    key = request.args.get("period", "12m")
    start, end, label = period_range(key)
    orders = (SalesOrder.query.filter(SalesOrder.invoice_number.isnot(None), SalesOrder.status != "Cancelled",
                                      SalesOrder.invoice_date >= start, SalesOrder.invoice_date <= end).all())
    revenue = sum(o.subtotal for o in orders)
    cogs = sum(l.qty * (l.unit_cost or 0) for o in orders for l in o.lines)
    by_customer, by_product, by_rep = defaultdict(float), defaultdict(lambda: [0, 0.0]), defaultdict(float)
    for o in orders:
        by_customer[o.customer] += o.subtotal
        if o.sales_rep:
            by_rep[o.sales_rep.full_name] += o.subtotal
        for l in o.lines:
            by_product[l.product][0] += l.qty
            by_product[l.product][1] += l.line_total
    quotes = SalesOrder.query.filter(SalesOrder.order_date >= start, SalesOrder.order_date <= end).all()
    won = [q for q in quotes if q.status not in ("Quote", "Cancelled")]
    lost = [q for q in quotes if q.status == "Cancelled"]
    decided = len(won) + len(lost)

    def chart(items, n=10):
        items = items[:n]
        return dict(labels=[k for k, _ in items], values=[round(v) for _, v in items], fmt="cop")

    by_line = revenue_split(start, end, "line")
    by_cat = revenue_split(start, end, "category")
    by_loc = revenue_split(start, end, "location")
    by_channel = [(_(k), v) for k, v in revenue_split(start, end, "channel")]  # channels are translated; lines etc. are names
    return render_template(
        "reports.html", period=key, periods=PERIODS, label=label, start=start, end=end,
        revenue=revenue, cogs=cogs, margin=((revenue - cogs) / revenue * 100) if revenue else None,
        orders=len(orders), avg=(revenue / len(orders)) if orders else 0,
        win_rate=(len(won) / decided * 100) if decided else None,
        top_customers=sorted(by_customer.items(), key=lambda kv: -kv[1])[:10],
        top_products=sorted(by_product.items(), key=lambda kv: -kv[1][1])[:10],
        reps=sorted(by_rep.items(), key=lambda kv: -kv[1]),
        c_line=chart(by_line), c_cat=chart(by_cat, 12), c_loc=chart(by_loc), c_channel=chart(by_channel),
        c_rep=chart(sorted(by_rep.items(), key=lambda kv: -kv[1]), 12),
    )


def header(*labels):
    """CSV column titles in the user's language. The rows keep the stored values as they are."""
    return [l if l == "IVA" else _(l) for l in labels]


@bp.route("/export/<what>.csv")
def export(what):
    if what == "orders":
        if not can("sales"):
            abort(403)
        rows = [(o.number, o.order_date, o.customer.name, o.customer.ctype, o.location.name if o.location else "",
                 o.channel, o.sales_rep.full_name if o.sales_rep else "", o.status, o.invoice_number or "",
                 o.invoice_date or "", round(o.subtotal), round(o.iva), round(o.total), round(o.amount_paid),
                 round(o.balance), o.payment_status)
                for o in SalesOrder.query.order_by(SalesOrder.order_date).all()]
        return csv_response("altek-sales-orders.csv",
                            header("Order", "Date", "Customer", "Customer type", "Showroom", "Channel", "Sales rep",
                                   "Status", "Invoice", "Invoice date", "Subtotal", "IVA", "Total", "Paid", "Balance",
                                   "Payment status"),
                            rows)
    if what == "customers":
        if not can("sales"):
            abort(403)
        rows = [(c.code, c.name, c.ctype, c.id_type, c.id_number, c.contact_name, c.email, c.phone, c.city,
                 c.location.name if c.location else "", c.payment_terms, round(c.credit_limit or 0))
                for c in Customer.query.order_by(Customer.name).all()]
        return csv_response("altek-customers.csv",
                            header("Code", "Name", "Type", "ID type", "ID", "Contact", "Email", "Phone", "City",
                                   "Showroom", "Terms (days)", "Credit limit"), rows)
    if what == "stock":
        if not can("inventory"):
            abort(403)
        locs = Location.query.order_by(Location.id).all()
        levels = defaultdict(dict)
        for pid, lid, qty in db.session.query(StockLevel.product_id, StockLevel.location_id, StockLevel.qty).all():
            levels[pid][lid] = qty
        rows = []
        for p in Product.query.order_by(Product.kind, Product.sku).all():
            total = sum(levels[p.id].values())
            rows.append([p.sku, p.name, p.kind, p.line or "", p.category, p.uom]
                        + [levels[p.id].get(l.id, 0) for l in locs]
                        + [total, round(p.unit_cost or 0), round(total * (p.unit_cost or 0)), round(p.price or 0)])
        return csv_response("altek-stock.csv", header("SKU", "Name", "Kind", "Line", "Category", "Unit")
                            + [l.code for l in locs] + header("Total", "Unit cost", "Stock value", "Price"), rows)
    if what == "movements":
        if not can("inventory"):
            abort(403)
        rows = [(m.at, m.product.sku, m.product.name, m.location.code, m.kind, m.qty, m.reference, m.lot or "",
                 m.user_name, m.note or "")
                for m in StockMovement.query.order_by(StockMovement.at).all()]
        return csv_response("altek-stock-movements.csv",
                            header("When", "SKU", "Product", "Location", "Type", "Qty", "Source document", "Lot", "By", "Note"),
                            rows)
    if what == "payroll":
        if not can("hr"):
            abort(403)
        rows = []
        for r in PayrollRun.query.order_by(PayrollRun.period).all():
            for s in r.slips:
                rows.append((r.period, r.status, s.employee.code, s.employee.full_name, s.employee.department,
                             round(s.gross), round(s.health_emp + s.pension_emp + s.solidarity), round(s.other_deductions or 0),
                             round(s.net), round(s.employer_cost)))
        return csv_response("altek-payroll.csv", header("Period", "Status", "Code", "Employee", "Department", "Gross",
                                                        "Social security (employee)", "Other deductions", "Net",
                                                        "Total employer cost"), rows)
    abort(404)
