from collections import defaultdict
from datetime import timedelta

from flask import Blueprint, abort, g, render_template, request
from sqlalchemy import or_

from .. import can
from .. import services as S
from ..i18n import _
from ..i18n import strftime as i18n_strftime
from ..models import (
    ActivityLog, Customer, Employee, Location, PayrollRun, Product, ProductionOrder, SalesOrder,
    SalesOrderLine, StockLevel, Supplier, db, today,
)
from .common import last_n_months, page_of

bp = Blueprint("dashboard", __name__)


def revenue_by_month(months):
    start = months[0]
    totals = defaultdict(float)
    for d, sub in (db.session.query(SalesOrder.invoice_date, SalesOrder.subtotal)
                   .filter(SalesOrder.invoice_number.isnot(None), SalesOrder.status != "Cancelled",
                           SalesOrder.invoice_date >= start).all()):
        totals[d.replace(day=1)] += sub or 0
    return [totals.get(m, 0) for m in months]


def revenue_split(start, end, key):
    """Invoiced revenue (ex-IVA) between two dates, grouped by product line, channel or location."""
    out = defaultdict(float)
    q = (db.session.query(SalesOrder, SalesOrderLine, Product)
         .join(SalesOrderLine, SalesOrderLine.order_id == SalesOrder.id)
         .join(Product, Product.id == SalesOrderLine.product_id)
         .filter(SalesOrder.invoice_number.isnot(None), SalesOrder.status != "Cancelled",
                 SalesOrder.invoice_date >= start, SalesOrder.invoice_date <= end))
    for o, l, p in q.all():
        if key == "line":
            k = p.line or "Other"
        elif key == "category":
            k = p.category or "Other"
        elif key == "channel":
            k = o.channel or "Other"
        elif key == "location":
            k = o.location.name.replace("Showroom ", "") if o.location else "—"
        else:
            k = "All"
        out[k] += l.line_total
    return sorted(out.items(), key=lambda kv: -kv[1])


def low_stock_items():
    """Raw materials below reorder point at the plant; stocked finished goods below theirs company-wide."""
    plant = S.plant()
    levels = defaultdict(float)
    plant_levels = defaultdict(float)
    for pid, lid, qty in db.session.query(StockLevel.product_id, StockLevel.location_id, StockLevel.qty).all():
        levels[pid] += qty
        if plant and lid == plant.id:
            plant_levels[pid] += qty
    rows = []
    for p in Product.query.filter(Product.active.is_(True), Product.reorder_point > 0).all():
        have = plant_levels[p.id] if p.kind == "raw" else levels[p.id]
        if have < p.reorder_point:
            rows.append(dict(product=p, on_hand=have, reorder=p.reorder_point,
                             pct=have / p.reorder_point if p.reorder_point else 0))
    rows.sort(key=lambda r: r["pct"])
    return rows


@bp.route("/")
def index():
    T = today()
    months = last_n_months(12)
    rev = revenue_by_month(months)
    this_m, last_m = rev[-1], rev[-2] if len(rev) > 1 else 0
    # same days last month, for a fair month-to-date comparison
    lm_start = months[-2] if len(months) > 1 else T
    lm_end = lm_start + timedelta(days=T.day - 1)
    lm_to_date = sum(o.subtotal for o in SalesOrder.query.filter(
        SalesOrder.invoice_number.isnot(None), SalesOrder.status != "Cancelled",
        SalesOrder.invoice_date >= lm_start, SalesOrder.invoice_date <= lm_end).all())

    open_orders = SalesOrder.query.filter(SalesOrder.status.in_(S.OPEN_ORDER_STATUSES)).all()
    quotes = SalesOrder.query.filter_by(status="Quote").all()
    invoiced_open = [o for o in SalesOrder.query.filter(SalesOrder.invoice_number.isnot(None),
                                                         SalesOrder.status != "Cancelled").all() if o.balance > 1]
    ar_total = sum(o.balance for o in invoiced_open)
    ar_overdue = sum(o.balance for o in invoiced_open if o.due_date and o.due_date < T)

    inv_value = sum(qty * (cost or 0) for qty, cost in db.session.query(StockLevel.qty, Product.unit_cost)
                    .join(Product, Product.id == StockLevel.product_id).all())
    low = low_stock_items()

    prod_open = ProductionOrder.query.filter(
        ProductionOrder.status.in_(("Planned", "In Progress", "Quality Check"))).order_by(ProductionOrder.due_date).all()
    prod_late = [p for p in prod_open if p.due_date and p.due_date < T]
    last_run = PayrollRun.query.order_by(PayrollRun.period.desc()).first()

    upcoming = sorted([o for o in open_orders if o.promised_date and o.promised_date <= T + timedelta(days=14)],
                      key=lambda o: o.promised_date)[:8]
    recent = SalesOrder.query.order_by(SalesOrder.created_at.desc()).limit(8).all()

    start12 = months[0]
    by_line = revenue_split(start12, T, "line")
    by_loc = revenue_split(start12, T, "location")

    chart_rev = dict(labels=[i18n_strftime(m, "%b %y") for m in months], values=[round(v) for v in rev],
                     fmt="cop", title=_("Invoiced revenue by month"))
    return render_template(
        "dashboard.html", T=T, this_m=this_m, lm_to_date=lm_to_date,
        mtd_change=((this_m - lm_to_date) / lm_to_date * 100) if lm_to_date else None,
        open_orders=open_orders, open_value=sum(o.total for o in open_orders),
        quotes=quotes, quotes_value=sum(o.total for o in quotes),
        ar_total=ar_total, ar_overdue=ar_overdue, inv_value=inv_value, low=low[:8], low_count=len(low),
        prod_open=prod_open[:8], prod_open_count=len(prod_open), prod_late=prod_late, last_run=last_run,
        upcoming=upcoming, recent=recent, chart_rev=chart_rev,
        chart_line=dict(labels=[_(k) if k == "Other" else k for k, v in by_line], values=[round(v) for k, v in by_line],
                        fmt="cop"),
        chart_loc=dict(labels=[k for k, v in by_loc], values=[round(v) for k, v in by_loc], fmt="cop"),
        rev_12m=sum(rev),
    )


@bp.route("/search")
def search():
    q = request.args.get("q", "").strip()
    results = {}
    if len(q) >= 2:
        like = f"%{q}%"
        if can("sales"):
            results["Customers"] = Customer.query.filter(or_(
                Customer.name.ilike(like), Customer.code.ilike(like), Customer.id_number.ilike(like),
                Customer.email.ilike(like), Customer.contact_name.ilike(like))).limit(15).all()
            results["Sales orders"] = SalesOrder.query.filter(or_(
                SalesOrder.number.ilike(like), SalesOrder.invoice_number.ilike(like))).limit(15).all()
        if can("inventory"):
            results["Products"] = Product.query.filter(or_(Product.name.ilike(like), Product.sku.ilike(like))).limit(15).all()
        if can("production"):
            results["Production orders"] = ProductionOrder.query.filter(or_(
                ProductionOrder.number.ilike(like), ProductionOrder.lot_code.ilike(like))).limit(15).all()
        if can("purchasing"):
            results["Suppliers"] = Supplier.query.filter(Supplier.name.ilike(like)).limit(10).all()
        if can("hr"):
            results["Employees"] = Employee.query.filter(or_(
                Employee.first_name.ilike(like), Employee.last_name.ilike(like), Employee.code.ilike(like),
                Employee.position.ilike(like))).limit(15).all()
    total = sum(len(v) for v in results.values())
    return render_template("search.html", q=q, results=results, total=total)


@bp.route("/activity")
def activity():
    if g.user.role not in ("admin", "manager"):
        abort(403)
    q = ActivityLog.query
    who = request.args.get("who", "").strip()
    what = request.args.get("q", "").strip()
    entity = request.args.get("entity", "")
    if who:
        q = q.filter(ActivityLog.user_name.ilike(f"%{who}%"))
    if what:
        q = q.filter(or_(ActivityLog.action.ilike(f"%{what}%"), ActivityLog.detail.ilike(f"%{what}%")))
    if entity:
        q = q.filter(ActivityLog.entity == entity)
    entities = [e for (e,) in db.session.query(ActivityLog.entity).distinct().order_by(ActivityLog.entity).all() if e]
    page = page_of(q.order_by(ActivityLog.at.desc(), ActivityLog.id.desc()), per_page=50)
    return render_template("activity.html", page=page, entities=entities)
