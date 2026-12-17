"""Business rules: stock, the order cycle, production, purchasing, payroll.

Views call these functions; the seed script calls the same ones, so demo data
goes through exactly the paths a user's clicks do.
"""
import math
from collections import defaultdict
from datetime import date, datetime, timedelta

from flask import g, has_request_context
from sqlalchemy import func

from .i18n import _
from .models import (
    ActivityLog, BomLine, Customer, Employee, Location, Payment, PayrollRun, Payslip,
    Product, ProductionOrder, PurchaseOrder, PurchaseOrderLine, SalesOrder, SalesOrderLine,
    Sequence, Setting, StockLevel, StockMovement, SupplierPayment, db, now, today,
)

IVA_RATE = 0.19
LABOR_FACTOR = 2.2  # material cost -> standard cost (adds plant labour + overhead)
PLANT_DEPARTMENTS = ("Production", "Logistics", "Installations")  # payroll absorbed into standard cost

ORDER_STATUSES = ["Quote", "Confirmed", "In Production", "Ready", "Delivered", "Cancelled"]
OPEN_ORDER_STATUSES = ("Confirmed", "In Production", "Ready")
PRODUCTION_STATUSES = ["Planned", "In Progress", "Quality Check", "Completed", "Cancelled"]
PRODUCTION_STAGES = [
    "Aluminium cutting", "Powder coating", "Glass lamination", "Carpentry",
    "Stone fabrication", "Upholstery", "Assembly", "Quality check", "Packing",
]
PO_STATUSES = ["Draft", "Ordered", "Partially Received", "Received", "Cancelled"]
PAYMENT_METHODS = ["Bank transfer", "PSE", "Credit card", "Debit card", "Cash", "Cheque"]

DEFAULT_SETTINGS = {
    "company_name": "ALTEK S.A.S.",
    "company_nit": "900.000.000-0 (demo)",
    "smmlv": "1750905",
    "transport_allowance": "249095",
    "monthly_hours": "210",
    "overtime_surcharge": "25",
    "commission_rate": "1.5",
}

ARL_RATES = {1: 0.00522, 2: 0.01044, 3: 0.02436, 4: 0.0435, 5: 0.0696}


class BusinessError(Exception):
    """A rule stopped the action; the message is shown to the user."""


# --------------------------------------------------------------------------- helpers

def current_user_name():
    if has_request_context() and getattr(g, "user", None) is not None:
        return g.user.full_name
    return getattr(g, "acting_as", None) or "System"


def log(action, entity, entity_id=None, detail="", at=None):
    db.session.add(ActivityLog(
        at=at or now(), user_name=current_user_name(), action=action,
        entity=entity, entity_id=entity_id, detail=(detail or "")[:400],
    ))


def next_number(name, prefix, width=5):
    seq = db.session.get(Sequence, name)
    if seq is None:
        seq = Sequence(name=name, value=0)
        db.session.add(seq)
    seq.value += 1
    return f"{prefix}{seq.value:0{width}d}"


def get_setting(key, default=None):
    row = db.session.get(Setting, key)
    if row is None:
        return DEFAULT_SETTINGS.get(key, default)
    return row.value


def get_float(key):
    try:
        return float(get_setting(key))
    except (TypeError, ValueError):
        return float(DEFAULT_SETTINGS[key])


def set_setting(key, value):
    row = db.session.get(Setting, key)
    if row is None:
        db.session.add(Setting(key=key, value=str(value)))
    else:
        row.value = str(value)


def as_dt(at):
    if at is None:
        return now()
    if isinstance(at, datetime):
        return at
    return datetime(at.year, at.month, at.day, 10, 0)


def as_date(at):
    if at is None:
        return today()
    if isinstance(at, datetime):
        return at.date()
    return at


def plant():
    return Location.query.filter_by(kind="plant").first()


# --------------------------------------------------------------------------- stock

def stock_qty(product_id, location_id=None):
    q = db.session.query(func.coalesce(func.sum(StockLevel.qty), 0)).filter(
        StockLevel.product_id == product_id)
    if location_id:
        q = q.filter(StockLevel.location_id == location_id)
    return float(q.scalar() or 0)


def _level(product_id, location_id):
    lvl = StockLevel.query.filter_by(product_id=product_id, location_id=location_id).first()
    if lvl is None:
        lvl = StockLevel(product_id=product_id, location_id=location_id, qty=0)
        db.session.add(lvl)
        db.session.flush()
    return lvl


def move_stock(product, location, qty, kind, reference="", lot="", note="", at=None,
               unit_cost=None, allow_negative=False):
    if qty == 0:
        return None
    lvl = _level(product.id, location.id)
    new_qty = round((lvl.qty or 0) + qty, 4)
    if new_qty < -1e-9 and not allow_negative:
        raise BusinessError(_("Not enough {product} at {location}: {have} {uom} on hand, {need} needed.",
                              product=product.name, location=location.name, have=fmt_qty(lvl.qty),
                              uom=product.uom, need=fmt_qty(-qty)))
    lvl.qty = new_qty
    mv = StockMovement(
        at=as_dt(at), product_id=product.id, location_id=location.id, qty=qty, kind=kind,
        reference=reference, lot=lot, note=note,
        unit_cost=product.unit_cost if unit_cost is None else unit_cost,
        user_name=current_user_name(),
    )
    db.session.add(mv)
    return mv


def fmt_qty(v):
    from .ui import num
    return num(v or 0)


def _money(v):
    from .ui import cop
    return cop(v)


def pending_production_by_product():
    """Units still to be produced for open sales orders, per product."""
    rows = (db.session.query(ProductionOrder.product_id, func.sum(ProductionOrder.qty))
            .join(SalesOrder, ProductionOrder.sales_order_id == SalesOrder.id)
            .filter(SalesOrder.status.in_(OPEN_ORDER_STATUSES))
            .filter(ProductionOrder.status.in_(("Planned", "In Progress", "Quality Check")))
            .group_by(ProductionOrder.product_id).all())
    return {pid: float(q or 0) for pid, q in rows}


def committed_by_product():
    """Units promised to open sales orders that must come out of stock."""
    rows = (db.session.query(SalesOrderLine.product_id, func.sum(SalesOrderLine.qty))
            .join(SalesOrder).filter(SalesOrder.status.in_(OPEN_ORDER_STATUSES))
            .group_by(SalesOrderLine.product_id).all())
    pending = pending_production_by_product()
    return {pid: max(float(q or 0) - pending.get(pid, 0), 0) for pid, q in rows}


def free_qty(product_id, committed=None):
    committed = committed if committed is not None else committed_by_product()
    return stock_qty(product_id) - committed.get(product_id, 0)


def transfer_stock(product, from_loc, to_loc, qty, note="", at=None):
    if qty <= 0:
        raise BusinessError(_("Quantity must be greater than zero."))
    if from_loc.id == to_loc.id:
        raise BusinessError(_("Choose two different locations."))
    ref = next_number("transfer", "TR-")
    move_stock(product, from_loc, -qty, "transfer_out", ref, note=note, at=at)
    move_stock(product, to_loc, qty, "transfer_in", ref, note=note, at=at)
    log("Transferred stock", "product", product.id,
        f"{ref}: {fmt_qty(qty)} {product.uom} {product.name} {from_loc.code} → {to_loc.code}", at=as_dt(at))
    return ref


def adjust_stock(product, location, counted_qty, reason, at=None):
    current = stock_qty(product.id, location.id)
    delta = round(counted_qty - current, 4)
    if delta == 0:
        raise BusinessError(_("The count matches the system — nothing to adjust."))
    ref = next_number("adjustment", "AJ-")
    move_stock(product, location, delta, "adjustment", ref, note=reason, at=at, allow_negative=True)
    log("Adjusted stock", "product", product.id,
        f"{ref}: {product.name} at {location.code} {fmt_qty(current)} → {fmt_qty(counted_qty)} ({reason})",
        at=as_dt(at))
    return ref


# --------------------------------------------------------------------------- products

def bom_cost(product):
    return sum(b.qty * (b.component.unit_cost or 0) for b in product.bom_lines)


# --------------------------------------------------------------------------- sales orders

def recalc_order(order):
    subtotal = sum(l.line_total for l in order.lines)
    order.subtotal = round(subtotal, 2)
    order.iva = round(subtotal * IVA_RATE, 2)
    order.total = round(order.subtotal + order.iva, 2)


def set_order_lines(order, lines):
    """lines: list of dicts with product, qty, unit_price, discount_pct."""
    if not lines:
        raise BusinessError(_("Add at least one product line."))
    for l in list(order.lines):
        order.lines.remove(l)
    for l in lines:
        if l["qty"] <= 0:
            raise BusinessError(_("Quantities must be greater than zero."))
        p = l["product"]
        order.lines.append(SalesOrderLine(
            product_id=p.id, product=p, qty=l["qty"], unit_price=l["unit_price"],
            discount_pct=l.get("discount_pct") or 0, unit_cost=p.unit_cost or 0,
        ))
    recalc_order(order)


def create_order(customer, location, lines, channel="Showroom", sales_rep=None,
                 promised_date=None, installation=False, install_address="", notes="", at=None):
    d = as_date(at)
    order = SalesOrder(
        number=next_number("sales_order", "PV-"), customer=customer, location=location,
        channel=channel, sales_rep=sales_rep, status="Quote", order_date=d,
        promised_date=promised_date or d + timedelta(days=21), installation=installation,
        install_address=install_address, notes=notes, created_by=current_user_name(),
        created_at=as_dt(at),
    )
    db.session.add(order)
    set_order_lines(order, lines)
    db.session.flush()
    log("Created quote", "sales_order", order.id,
        f"{order.number} for {customer.name}, total ${order.total:,.0f}", at=as_dt(at))
    return order


def confirm_order(order, at=None):
    if order.status != "Quote":
        raise BusinessError(_("Only quotes can be confirmed (this order is {status}).", status=_(order.status)))
    committed = committed_by_product()
    created = []
    for line in order.lines:
        p = line.product
        free = max(free_qty(p.id, committed), 0)
        from_stock = 0 if p.made_to_order else min(line.qty, free)
        to_make = round(line.qty - from_stock, 4)
        line.from_stock_qty = from_stock
        line.to_produce_qty = to_make
        committed[p.id] = committed.get(p.id, 0) + from_stock
        if to_make > 0:
            created.append(create_production_order(
                p, math.ceil(to_make) if p.uom == "und" else to_make, sales_order=order,
                due=(order.promised_date or as_date(at) + timedelta(days=21)) - timedelta(days=3),
                at=at, notes=f"For {order.number} — {order.customer.name}"))
    order.confirmed_at = as_date(at)
    order.status = "In Production" if created else "Ready"
    log("Confirmed order", "sales_order", order.id,
        f"{order.number}: {len(created)} production order(s) created" if created
        else f"{order.number}: all items available from stock", at=as_dt(at))
    return created


def refresh_order_status(order, at=None):
    if order.status != "In Production":
        return
    open_pos = [p for p in order.production_orders if p.status not in ("Completed", "Cancelled")]
    if not open_pos:
        order.status = "Ready"
        log("Order ready", "sales_order", order.id,
            f"{order.number}: all production complete, ready to deliver", at=as_dt(at))


def deliver_order(order, at=None):
    if order.status != "Ready":
        raise BusinessError(_("Only orders that are Ready can be delivered (this one is {status}).", status=_(order.status)))
    locs = [order.location] if order.location else []
    p_loc = plant()
    if p_loc and p_loc not in locs:
        locs.append(p_loc)
    locs += [l for l in Location.query.order_by(Location.id).all() if l not in locs]
    # check first so a shortage never leaves a half-delivered order
    need = defaultdict(float)
    for line in order.lines:
        need[line.product_id] += line.qty
    for pid, qty in need.items():
        have = stock_qty(pid)
        if have + 1e-9 < qty:
            p = db.session.get(Product, pid)
            raise BusinessError(_("Cannot deliver: {product} needs {need}, only {have} in stock.", product=p.name, need=fmt_qty(qty), have=fmt_qty(have)))
    for line in order.lines:
        remaining = line.qty
        for loc in locs:
            if remaining <= 0:
                break
            here = stock_qty(line.product_id, loc.id)
            take = min(here, remaining)
            if take > 0:
                move_stock(line.product, loc, -take, "sale", order.number, at=at,
                           note=f"Delivered to {order.customer.name}")
                remaining = round(remaining - take, 4)
    order.status = "Delivered"
    order.delivered_at = as_date(at)
    if not order.invoice_number:
        invoice_order(order, at=at)
    log("Delivered order", "sales_order", order.id,
        f"{order.number} delivered to {order.customer.name}", at=as_dt(at))


def invoice_order(order, at=None):
    if order.invoice_number:
        raise BusinessError(_("{order} is already invoiced ({invoice}).", order=order.number, invoice=order.invoice_number))
    if order.status in ("Quote", "Cancelled"):
        raise BusinessError(_("Confirm the order before invoicing it."))
    d = as_date(at)
    order.invoice_number = next_number("invoice", "FE-")
    order.invoice_date = d
    order.due_date = d + timedelta(days=order.customer.payment_terms or 0)
    log("Issued invoice", "sales_order", order.id,
        f"{order.invoice_number} for {order.number}, ${order.total:,.0f}", at=as_dt(at))


def add_payment(order, amount, method, reference="", at=None):
    if order.status in ("Quote", "Cancelled"):
        raise BusinessError(_("Payments can only be recorded on confirmed orders."))
    if amount <= 0:
        raise BusinessError(_("Payment amount must be greater than zero."))
    if amount > order.balance + 1:
        raise BusinessError(_("Payment exceeds the balance due ({amount}).", amount=_money(order.balance)))
    p = Payment(order=order, at=as_date(at), amount=round(amount, 2), method=method,
                reference=reference, user_name=current_user_name())
    db.session.add(p)
    log("Recorded payment", "sales_order", order.id,
        f"${amount:,.0f} by {method} on {order.number}", at=as_dt(at))
    return p


def cancel_order(order, reason=""):
    if order.status in ("Delivered", "Cancelled"):
        raise BusinessError(_("This order is {status} and can no longer be cancelled.", status=_(order.status)))
    for po in order.production_orders:
        if po.status == "Planned":
            po.status = "Cancelled"
        elif po.status in ("In Progress", "Quality Check"):
            po.notes = (po.notes or "") + f"\nSales order {order.number} cancelled — output goes to stock."
            po.sales_order_id = None
    order.status = "Cancelled"
    order.cancel_reason = reason
    log("Cancelled order", "sales_order", order.id, f"{order.number}: {reason}")


# --------------------------------------------------------------------------- production

def create_production_order(product, qty, sales_order=None, due=None, at=None, notes=""):
    if product.kind != "finished":
        raise BusinessError(_("Production orders are for finished products."))
    if qty <= 0:
        raise BusinessError(_("Quantity must be greater than zero."))
    d = as_date(at)
    po = ProductionOrder(
        number=next_number("production", "OP-"), product=product, qty=qty,
        sales_order=sales_order, status="Planned", planned_start=d + timedelta(days=1),
        due_date=due or d + timedelta(days=product.lead_time_days or 10), notes=notes,
        created_by=current_user_name(), created_at=as_dt(at),
    )
    db.session.add(po)
    db.session.flush()
    log("Planned production", "production_order", po.id,
        f"{po.number}: {fmt_qty(qty)} × {product.name}", at=as_dt(at))
    return po


def material_needs(po):
    return [(b.component, b.qty * po.qty) for b in po.product.bom_lines]


def start_production(po, at=None):
    if po.status != "Planned":
        raise BusinessError(_("Only planned orders can be started (this one is {status}).", status=_(po.status)))
    loc = plant()
    short = []
    for comp, need in material_needs(po):
        have = stock_qty(comp.id, loc.id)
        if have + 1e-9 < need:
            short.append(_("{item}: need {need} {uom}, have {have}", item=comp.name, need=fmt_qty(need), uom=comp.uom, have=fmt_qty(have)))
    if short:
        raise BusinessError(_("Material shortage at the plant — {items}", items="; ".join(short)))
    cost = 0
    for comp, need in material_needs(po):
        move_stock(comp, loc, -need, "production_issue", po.number, at=at,
                   note=f"Issued to {po.product.name}")
        cost += need * (comp.unit_cost or 0)
    po.material_cost = round(cost, 2)
    po.status = "In Progress"
    po.stage = first_stage(po.product)
    po.started_at = as_dt(at)
    log("Started production", "production_order", po.id,
        f"{po.number}: materials issued (${cost:,.0f})", at=as_dt(at))


def first_stage(product):
    cat = (product.category or "").lower()
    if "piedra" in cat or product.line == "Infinity" or "revestimiento" in cat:
        return "Stone fabrication"
    if "closet" in cat or "cocina" in cat or "bibliotec" in cat or "entreten" in cat or "baño" in cat:
        return "Carpentry"
    return "Aluminium cutting"


def set_stage(po, stage):
    if po.status != "In Progress":
        raise BusinessError(_("The stage can only change while the order is in progress."))
    po.stage = stage
    log("Moved production stage", "production_order", po.id, f"{po.number} → {stage}")


def send_to_qc(po, at=None):
    if po.status != "In Progress":
        raise BusinessError(_("Only orders in progress can go to quality check."))
    po.status = "Quality Check"
    po.stage = "Quality check"
    log("Sent to quality check", "production_order", po.id, po.number, at=as_dt(at))


def complete_production(po, at=None):
    if po.status not in ("In Progress", "Quality Check"):
        raise BusinessError(_("Only orders in progress or in QC can be completed (this one is {status}).", status=_(po.status)))
    d = as_dt(at)
    po.lot_code = f"L{d:%y%m%d}-{po.id:04d}"
    unit_cost = (po.material_cost / po.qty * LABOR_FACTOR) if po.qty else po.product.unit_cost
    move_stock(po.product, plant(), po.qty, "production_output", po.number, lot=po.lot_code,
               at=at, unit_cost=round(unit_cost, 2), note="Finished goods into plant stock")
    po.status = "Completed"
    po.stage = "Packing"
    po.completed_at = d
    log("Completed production", "production_order", po.id,
        f"{po.number}: {fmt_qty(po.qty)} × {po.product.name}, lot {po.lot_code}", at=d)
    if po.sales_order:
        refresh_order_status(po.sales_order, at=at)


def cancel_production(po):
    if po.status != "Planned":
        raise BusinessError(_("Only planned orders can be cancelled (materials have already been issued)."))
    po.status = "Cancelled"
    log("Cancelled production", "production_order", po.id, po.number)
    if po.sales_order:
        refresh_order_status(po.sales_order)


def material_requirements():
    """MRP: raw materials needed by planned production vs plant stock and open POs."""
    loc = plant()
    need = defaultdict(float)
    for po in ProductionOrder.query.filter_by(status="Planned").all():
        for comp, qty in material_needs(po):
            need[comp.id] += qty
    incoming = defaultdict(float)
    for line in (PurchaseOrderLine.query.join(PurchaseOrder)
                 .filter(PurchaseOrder.status.in_(("Ordered", "Partially Received"))).all()):
        incoming[line.product_id] += line.remaining
    rows = []
    raws = Product.query.filter_by(kind="raw").order_by(Product.category, Product.name).all()
    for p in raws:
        on_hand = stock_qty(p.id, loc.id)
        required = need.get(p.id, 0)
        inc = incoming.get(p.id, 0)
        projected = on_hand + inc - required
        shortage = max(-projected, 0)
        below_reorder = projected < (p.reorder_point or 0)
        suggested = 0
        if shortage > 0 or below_reorder:
            suggested = max(shortage, (p.reorder_point or 0) * 1.5 - projected)
            suggested = math.ceil(suggested)
        rows.append(dict(product=p, required=required, on_hand=on_hand, incoming=inc,
                         projected=projected, shortage=shortage, suggested=suggested))
    return rows


# --------------------------------------------------------------------------- purchasing

def recalc_po(po):
    po.total = round(sum(l.qty * l.unit_cost for l in po.lines), 2)


def mark_po_ordered(po, at=None):
    if po.status != "Draft":
        raise BusinessError(_("Only draft purchase orders can be sent."))
    if not po.lines:
        raise BusinessError(_("Add at least one line before sending."))
    po.status = "Ordered"
    po.order_date = as_date(at)
    log("Sent purchase order", "purchase_order", po.id,
        f"{po.number} to {po.supplier.name}, ${po.total:,.0f}", at=as_dt(at))


def receive_po(po, quantities, at=None):
    """quantities: {line_id: qty received now}."""
    if po.status not in ("Ordered", "Partially Received"):
        raise BusinessError(_("Only ordered purchase orders can be received (this one is {status}).", status=_(po.status)))
    loc = po.location or plant()
    got = 0
    for line in po.lines:
        q = float(quantities.get(line.id, 0) or 0)
        if q <= 0:
            continue
        if q > line.remaining + 1e-9:
            raise BusinessError(_("{item}: receiving {qty} but only {left} outstanding.", item=line.product.name, qty=fmt_qty(q), left=fmt_qty(line.remaining)))
        move_stock(line.product, loc, q, "receipt", po.number, at=at, unit_cost=line.unit_cost,
                   note=f"From {po.supplier.name}")
        # moving weighted-average cost
        p = line.product
        on_hand_before = max(stock_qty(p.id) - q, 0)
        p.unit_cost = round(((p.unit_cost or 0) * on_hand_before + line.unit_cost * q)
                            / (on_hand_before + q), 2)
        line.received_qty = (line.received_qty or 0) + q
        got += q
    if got == 0:
        raise BusinessError(_("Enter a quantity for at least one line."))
    po.status = "Received" if all(l.remaining <= 1e-9 for l in po.lines) else "Partially Received"
    po.received_date = as_date(at)
    po.due_date = as_date(at) + timedelta(days=po.supplier.payment_terms or 30)
    log("Received goods", "purchase_order", po.id, f"{po.number}: {po.status.lower()}", at=as_dt(at))


def add_supplier_payment(po, amount, method, reference="", at=None):
    if amount <= 0:
        raise BusinessError(_("Payment amount must be greater than zero."))
    if amount > po.balance + 1:
        raise BusinessError(_("Payment exceeds the amount owed ({amount}).", amount=_money(po.balance)))
    sp = SupplierPayment(po=po, at=as_date(at), amount=round(amount, 2), method=method,
                         reference=reference, user_name=current_user_name())
    db.session.add(sp)
    log("Paid supplier", "purchase_order", po.id,
        f"${amount:,.0f} to {po.supplier.name} on {po.number}", at=as_dt(at))
    return sp


def cancel_po(po):
    if po.status not in ("Draft", "Ordered"):
        raise BusinessError(_("Only draft or ordered purchase orders with nothing received can be cancelled."))
    po.status = "Cancelled"
    log("Cancelled purchase order", "purchase_order", po.id, po.number)


# --------------------------------------------------------------------------- payroll (Colombia)

def payroll_config():
    return dict(
        smmlv=get_float("smmlv"),
        transport=get_float("transport_allowance"),
        monthly_hours=get_float("monthly_hours"),
        ot_surcharge=get_float("overtime_surcharge") / 100,
        commission_rate=get_float("commission_rate") / 100,
    )


def solidarity_rate(ibc, smmlv):
    ratio = ibc / smmlv if smmlv else 0
    if ratio < 4:
        return 0
    if ratio < 16:
        return 0.01
    if ratio < 17:
        return 0.012
    if ratio < 18:
        return 0.014
    if ratio < 19:
        return 0.016
    if ratio < 20:
        return 0.018
    return 0.02


def compute_payslip(s, cfg=None):
    cfg = cfg or payroll_config()
    emp = s.employee
    smmlv = cfg["smmlv"]
    integral = emp.contract_type == "Salario integral"
    days = max(min(s.days or 0, 30), 0)
    base = s.base_salary or 0
    s.salary_earned = round(base * days / 30)
    s.transport = round(cfg["transport"] * days / 30) if base <= 2 * smmlv else 0
    hourly = base / cfg["monthly_hours"] if cfg["monthly_hours"] else 0
    s.overtime_pay = round(hourly * (1 + cfg["ot_surcharge"]) * (s.overtime_hours or 0))
    commission = s.commission or 0
    s.gross = s.salary_earned + s.transport + s.overtime_pay + commission
    ibc = s.salary_earned + s.overtime_pay + commission
    if integral:
        ibc *= 0.7
    ibc = min(max(ibc, smmlv * days / 30), 25 * smmlv)
    s.ibc = round(ibc)
    s.health_emp = round(ibc * 0.04)
    s.pension_emp = round(ibc * 0.04)
    s.solidarity = round(ibc * solidarity_rate(ibc, smmlv))
    s.net = s.gross - s.health_emp - s.pension_emp - s.solidarity - (s.other_deductions or 0)
    # Employers are exonerated from health (8.5%), ICBF and SENA for staff under 10 SMMLV (Art. 114-1 E.T.)
    exempt = ibc < 10 * smmlv and not integral
    s.health_er = 0 if exempt else round(ibc * 0.085)
    s.pension_er = round(ibc * 0.12)
    s.arl = round(ibc * ARL_RATES.get(emp.arl_class or 1, ARL_RATES[1]))
    s.ccf = round(ibc * 0.04)
    s.icbf = 0 if exempt else round(ibc * 0.03)
    s.sena = 0 if exempt else round(ibc * 0.02)
    prov_base = s.salary_earned + s.transport + s.overtime_pay + commission
    s.prima = 0 if integral else round(prov_base * 0.0833)
    s.cesantias = 0 if integral else round(prov_base * 0.0833)
    s.int_cesantias = round(s.cesantias * 0.12)
    s.vacaciones = round(s.salary_earned * 0.0417)
    s.employer_cost = (s.gross + s.health_er + s.pension_er + s.arl + s.ccf + s.icbf + s.sena
                       + s.prima + s.cesantias + s.int_cesantias + s.vacaciones)
    return s


def recalc_run(run):
    cfg = payroll_config()
    for s in run.slips:
        compute_payslip(s, cfg)
    run.total_gross = sum(s.gross for s in run.slips)
    run.total_net = sum(s.net for s in run.slips)
    run.total_employer_cost = sum(s.employer_cost for s in run.slips)


def month_bounds(year, month):
    start = date(year, month, 1)
    end = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1))
    return start, end


def commissions_for(start, end):
    rows = (db.session.query(SalesOrder.sales_rep_id, func.sum(SalesOrder.subtotal))
            .filter(SalesOrder.status == "Delivered")
            .filter(SalesOrder.delivered_at >= start, SalesOrder.delivered_at <= end)
            .group_by(SalesOrder.sales_rep_id).all())
    return {rid: float(v or 0) for rid, v in rows if rid}


def create_payroll_run(year, month, at=None):
    period = f"{year:04d}-{month:02d}"
    if PayrollRun.query.filter_by(period=period).first():
        raise BusinessError(_("A payroll run for {period} already exists.", period=period))
    start, end = month_bounds(year, month)
    run = PayrollRun(period=period, period_start=start, period_end=end, status="Draft",
                     user_name=current_user_name(), created_at=as_dt(at))
    db.session.add(run)
    cfg = payroll_config()
    sales = commissions_for(start, end)
    emps = (Employee.query.filter(Employee.status == "Active")
            .filter((Employee.hire_date == None) | (Employee.hire_date <= end))  # noqa: E711
            .order_by(Employee.department, Employee.last_name).all())
    with db.session.no_autoflush:
        for e in emps:
            days = 30
            if e.hire_date and e.hire_date > start:
                days = max(30 - (e.hire_date - start).days, 0)
            s = Payslip(employee=e, base_salary=e.base_salary, days=days,
                        commission=round(sales.get(e.id, 0) * cfg["commission_rate"]))
            run.slips.append(s)
        recalc_run(run)
    db.session.flush()
    log("Created payroll run", "payroll_run", run.id,
        f"{period}: {len(run.slips)} employees, net ${run.total_net:,.0f}", at=as_dt(at))
    return run


def approve_run(run, at=None):
    if run.status != "Draft":
        raise BusinessError(_("Only draft runs can be approved."))
    recalc_run(run)
    run.status = "Approved"
    run.approved_at = as_dt(at)
    log("Approved payroll", "payroll_run", run.id, f"{run.period}: net ${run.total_net:,.0f}", at=as_dt(at))


def pay_run(run, at=None):
    if run.status != "Approved":
        raise BusinessError(_("Approve the run before marking it paid."))
    run.status = "Paid"
    run.paid_at = as_dt(at)
    log("Paid payroll", "payroll_run", run.id, f"{run.period}: ${run.total_net:,.0f} to bank", at=as_dt(at))


def reopen_run(run):
    if run.status != "Approved":
        raise BusinessError(_("Only approved (unpaid) runs can be reopened."))
    run.status = "Draft"
    run.approved_at = None
    log("Reopened payroll", "payroll_run", run.id, run.period)
