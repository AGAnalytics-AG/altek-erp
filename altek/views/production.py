from collections import defaultdict
from datetime import timedelta

from flask import Blueprint, flash, redirect, render_template, request, url_for

from .. import services as S
from ..models import Product, ProductionOrder, PurchaseOrder, PurchaseOrderLine, Supplier, db, now, today
from ..ui import parse_date, to_float
from .common import get_or_404, run

bp = Blueprint("production", __name__, url_prefix="/production")


@bp.route("/")
def board():
    T = today()
    open_pos = (ProductionOrder.query.filter(ProductionOrder.status.in_(("Planned", "In Progress", "Quality Check")))
                .order_by(ProductionOrder.due_date).all())
    done = (ProductionOrder.query.filter(ProductionOrder.status == "Completed",
                                         ProductionOrder.completed_at >= now() - timedelta(days=14))
            .order_by(ProductionOrder.completed_at.desc()).all())
    columns = [("Planned", [p for p in open_pos if p.status == "Planned"]),
               ("In Progress", [p for p in open_pos if p.status == "In Progress"]),
               ("Quality Check", [p for p in open_pos if p.status == "Quality Check"]),
               ("Completed", done)]
    by_stage = defaultdict(int)
    for p in open_pos:
        if p.status == "In Progress":
            by_stage[p.stage] += 1
    late = [p for p in open_pos if p.due_date and p.due_date < T]
    return render_template("production_board.html", columns=columns, T=T, late=late, by_stage=by_stage,
                           stages=S.PRODUCTION_STAGES, open_count=len(open_pos))


@bp.route("/all")
def history():
    from ..ui import Col
    from .common import page_of
    status = request.args.get("status", "")
    q = ProductionOrder.query
    if status:
        q = q.filter(ProductionOrder.status == status)
    page = page_of(q.order_by(ProductionOrder.created_at.desc()))
    cols = [
        Col("Order", lambda p: p.number, link=lambda p: url_for("production.detail", pid=p.id)),
        Col("Product", lambda p: p.product.name),
        Col("Qty", lambda p: p.qty, "num"),
        Col("For", lambda p: p.sales_order.number if p.sales_order else "Stock",
            link=lambda p: url_for("sales.order_detail", oid=p.sales_order_id) if p.sales_order_id else None),
        Col("Status", lambda p: p.status, "badge"),
        Col("Stage", lambda p: p.stage),
        Col("Due", lambda p: p.due_date, "date"),
        Col("Completed", lambda p: p.completed_at, "datetime"),
        Col("Lot", lambda p: p.lot_code, link=lambda p: url_for("inventory.trace", q=p.lot_code) if p.lot_code else None),
        Col("Material cost", lambda p: p.material_cost, "cop"),
    ]
    filters = [dict(name="status", label="Status", type="select",
                    options=[("", "All statuses")] + [(s, s) for s in S.PRODUCTION_STATUSES])]
    return render_template("list.html", title="All production orders", page=page, cols=cols, filters=filters,
                           actions=[("Board", url_for("production.board"), ""),
                                    ("New production order", url_for("production.new"), "primary")])


@bp.route("/new", methods=["GET", "POST"])
def new():
    products = Product.query.filter_by(kind="finished", active=True).order_by(Product.line, Product.name).all()
    if request.method == "POST":
        p = db.session.get(Product, request.form.get("product_id", type=int) or 0)
        if not p:
            flash("Choose a product.", "error")
        else:
            ok, po = run(S.create_production_order, p, to_float(request.form.get("qty")),
                         due=parse_date(request.form.get("due_date")), notes=request.form.get("notes", ""))
            if ok:
                flash(f"{po.number} planned.", "ok")
                return redirect(url_for("production.detail", pid=po.id))
    return render_template("production_new.html", products=products, T=today(),
                           preselect=request.args.get("product", type=int))


@bp.route("/<int:pid>")
def detail(pid):
    po = get_or_404(ProductionOrder, pid)
    plant = S.plant()
    materials = []
    for comp, need in S.material_needs(po):
        have = S.stock_qty(comp.id, plant.id)
        materials.append(dict(comp=comp, need=need, have=have, short=max(need - have, 0) if po.status == "Planned" else 0,
                              cost=need * (comp.unit_cost or 0)))
    return render_template("production_detail.html", po=po, materials=materials, stages=S.PRODUCTION_STAGES,
                           any_short=any(m["short"] > 0 for m in materials), T=today())


@bp.post("/<int:pid>/start")
def start(pid):
    po = get_or_404(ProductionOrder, pid)
    run(S.start_production, po, success=f"{po.number} started — materials issued from the plant.")
    return redirect(url_for("production.detail", pid=pid))


@bp.post("/<int:pid>/stage")
def stage(pid):
    po = get_or_404(ProductionOrder, pid)
    st = request.form.get("stage")
    if st not in S.PRODUCTION_STAGES:
        flash("Unknown stage.", "error")
    else:
        run(S.set_stage, po, st, success=f"Moved to {st}.")
    return redirect(request.referrer or url_for("production.detail", pid=pid))


@bp.post("/<int:pid>/qc")
def qc(pid):
    po = get_or_404(ProductionOrder, pid)
    run(S.send_to_qc, po, success="Sent to quality check.")
    return redirect(request.referrer or url_for("production.detail", pid=pid))


@bp.post("/<int:pid>/complete")
def complete(pid):
    po = get_or_404(ProductionOrder, pid)
    ok, _ = run(S.complete_production, po)
    if ok:
        msg = f"{po.number} completed — lot {po.lot_code} added to plant stock."
        if po.sales_order and po.sales_order.status == "Ready":
            msg += f" Sales order {po.sales_order.number} is now ready to deliver."
        flash(msg, "ok")
    return redirect(request.referrer or url_for("production.detail", pid=pid))


@bp.post("/<int:pid>/cancel")
def cancel(pid):
    po = get_or_404(ProductionOrder, pid)
    run(S.cancel_production, po, success=f"{po.number} cancelled.")
    return redirect(url_for("production.detail", pid=pid))


@bp.route("/planning")
def planning():
    rows = S.material_requirements()
    planned = ProductionOrder.query.filter_by(status="Planned").order_by(ProductionOrder.due_date).all()
    shortages = [r for r in rows if r["suggested"] > 0]
    return render_template("planning.html", rows=rows, planned=planned, shortages=shortages,
                           show_all=request.args.get("all") == "1")


@bp.post("/planning/purchase")
def planning_purchase():
    """Turn the MRP suggestions into draft purchase orders, one per preferred supplier."""
    if g_cannot_purchase():
        flash("Your role can't create purchase orders.", "error")
        return redirect(url_for("production.planning"))
    selected = set(request.form.getlist("product_id", type=int))
    by_supplier = defaultdict(list)
    for r in S.material_requirements():
        if r["suggested"] > 0 and r["product"].id in selected:
            by_supplier[r["product"].supplier_id].append(r)
    created = []
    for sid, rows in by_supplier.items():
        sup = db.session.get(Supplier, sid) if sid else None
        if sup is None:
            continue
        po = PurchaseOrder(number=S.next_number("purchase", "OC-"), supplier=sup, location=S.plant(), status="Draft",
                           expected_date=today() + timedelta(days=max(r["product"].lead_time_days or 7 for r in rows)),
                           notes="Generated from material planning", created_by=S.current_user_name())
        for r in rows:
            po.lines.append(PurchaseOrderLine(product=r["product"], qty=r["suggested"], unit_cost=r["product"].unit_cost))
        S.recalc_po(po)
        db.session.add(po)
        db.session.flush()
        S.log("Created purchase order", "purchase_order", po.id, f"{po.number} from planning, ${po.total:,.0f}")
        created.append(po)
    db.session.commit()
    if created:
        flash(f"{len(created)} draft purchase order(s) created: " + ", ".join(p.number for p in created)
              + ". Review and send them from Purchasing.", "ok")
        return redirect(url_for("purchasing.orders", status="Draft"))
    flash("Nothing selected to order.", "error")
    return redirect(url_for("production.planning"))


def g_cannot_purchase():
    from .. import can
    return not can("purchasing")
