from collections import defaultdict

from flask import Blueprint, flash, redirect, render_template, request, url_for
from sqlalchemy import or_

from .. import services as S
from ..models import (
    BomLine, Location, Product, ProductionOrder, PurchaseOrder, SalesOrder, SalesOrderLine,
    StockLevel, StockMovement, Supplier, db, today,
)
from ..ui import Col, Field, bind_form, parse_date, to_float
from .common import get_or_404, location_choices, page_of, run

bp = Blueprint("inventory", __name__, url_prefix="/inventory")

LINES = ["Outdoor", "Indoor", "House & Pergola", "Infinity"]
MOVE_KINDS = [("opening", "Opening balance"), ("receipt", "Purchase receipt"),
              ("production_issue", "Issued to production"), ("production_output", "Production output"),
              ("sale", "Sale / delivery"), ("transfer_in", "Transfer in"), ("transfer_out", "Transfer out"),
              ("adjustment", "Count adjustment")]
KIND_LABEL = dict(MOVE_KINDS)


def product_fields(kind):
    fields = [
        Field("sku", "SKU", required=True),
        Field("name", "Name", required=True, full=True),
    ]
    if kind == "finished":
        fields += [
            Field("line", "Product line", "select", LINES, required=True),
            Field("category", "Category", required=True),
            Field("uom", "Unit", "select", ["und", "m", "m²", "lámina", "set"]),
            Field("price", "List price ex-IVA (COP)", "money", required=True, min=0),
            Field("unit_cost", "Standard cost (COP)", "money", min=0,
                  help="Recomputed from the bill of materials when you add components"),
            Field("made_to_order", "Made to order (never sold from stock)", "checkbox"),
            Field("lead_time_days", "Production lead time (days)", "number", min=0),
            Field("reorder_point", "Minimum stock (units)", "number", min=0),
        ]
    else:
        fields += [
            Field("category", "Category", "select",
                  ["Aluminium", "Glass", "Wood", "Sintered stone", "Textiles", "Hardware", "Coatings",
                   "Motors & electrical", "Appliances", "Packaging"], required=True),
            Field("uom", "Unit", "select", ["m", "m²", "kg", "und", "kit", "par", "lámina", "pie tablar"]),
            Field("unit_cost", "Unit cost (COP)", "money", required=True, min=0),
            Field("reorder_point", "Reorder point (at plant)", "number", min=0),
            Field("supplier_id", "Preferred supplier", "select_int",
                  lambda: [("", "—")] + [(str(s.id), s.name) for s in Supplier.query.order_by(Supplier.name)]),
            Field("lead_time_days", "Supplier lead time (days)", "number", min=0),
        ]
    fields.append(Field("description", "Description", "textarea", full=True))
    return fields


def stock_matrix():
    levels = defaultdict(dict)
    for pid, lid, qty in db.session.query(StockLevel.product_id, StockLevel.location_id, StockLevel.qty).all():
        levels[pid][lid] = qty
    return levels


@bp.route("/products")
def products():
    f = request.args
    kind = f.get("kind", "finished")
    q = Product.query.filter(Product.kind == kind)
    if f.get("q"):
        like = f"%{f['q'].strip()}%"
        q = q.filter(or_(Product.name.ilike(like), Product.sku.ilike(like), Product.category.ilike(like)))
    if f.get("line"):
        q = q.filter(Product.line == f["line"])
    if f.get("category"):
        q = q.filter(Product.category == f["category"])
    page = page_of(q.order_by(Product.line, Product.category, Product.name), per_page=40)
    levels = stock_matrix()
    committed = S.committed_by_product()

    def on_hand(p):
        return sum(levels[p.id].values())

    cols = [
        Col("SKU", lambda p: p.sku, link=lambda p: url_for("inventory.product_detail", pid=p.id)),
        Col("Name", lambda p: p.name, link=lambda p: url_for("inventory.product_detail", pid=p.id)),
    ]
    if kind == "finished":
        cols += [
            Col("Line", lambda p: p.line),
            Col("Category", lambda p: p.category),
            Col("Price", lambda p: p.price, "cop"),
            Col("Cost", lambda p: p.unit_cost, "cop"),
            Col("Margin", lambda p: p.margin_pct, "pct"),
            Col("On hand", lambda p: "MTO" if p.made_to_order and not on_hand(p) else S.fmt_qty(on_hand(p)), cls="num"),
            Col("Committed", lambda p: committed.get(p.id, 0), "num"),
        ]
    else:
        cols += [
            Col("Category", lambda p: p.category),
            Col("Unit", lambda p: p.uom),
            Col("Unit cost", lambda p: p.unit_cost, "cop"),
            Col("On hand", lambda p: on_hand(p), "num"),
            Col("Reorder at", lambda p: p.reorder_point, "num"),
            Col("Status", lambda p: "Low" if on_hand(p) < (p.reorder_point or 0) else "OK", "badge"),
            Col("Supplier", lambda p: p.supplier.name if p.supplier else "—"),
        ]
    cats = sorted({c for (c,) in db.session.query(Product.category).filter(Product.kind == kind).distinct() if c})
    filters = [
        dict(name="kind", label="Type", type="select",
             options=[("finished", "Finished products"), ("raw", "Raw materials")]),
        dict(name="q", label="Search", type="search", placeholder="Name, SKU, category"),
        dict(name="category", label="Category", type="select", options=[("", "All categories")] + [(c, c) for c in cats]),
    ]
    if kind == "finished":
        filters.insert(2, dict(name="line", label="Line", type="select", options=[("", "All lines")] + [(l, l) for l in LINES]))
    title = "Products" if kind == "finished" else "Raw materials"
    return render_template("list.html", title=title, page=page, cols=cols, filters=filters,
                           defaults={"kind": "finished"},
                           actions=[(f"New {'product' if kind == 'finished' else 'material'}",
                                     url_for("inventory.product_new", kind=kind), "primary")],
                           export=url_for("reports.export", what="stock"))


@bp.route("/products/new", methods=["GET", "POST"])
def product_new():
    kind = request.args.get("kind", "finished")
    kind = kind if kind in ("finished", "raw") else "finished"
    p = Product(kind=kind, uom="und" if kind == "finished" else "m", lead_time_days=10, reorder_point=0, price=0, unit_cost=0)
    fields = product_fields(kind)
    errors = {}
    if request.method == "POST":
        errors = bind_form(fields, p)
        if not errors and Product.query.filter_by(sku=p.sku).first():
            errors["sku"] = "That SKU is already used."
        if not errors:
            db.session.add(p)
            db.session.flush()
            S.log("Created product", "product", p.id, f"{p.sku} {p.name}")
            db.session.commit()
            flash(f"{p.name} created.", "ok")
            return redirect(url_for("inventory.product_detail", pid=p.id))
    return render_template("form.html", title="New product" if kind == "finished" else "New raw material",
                           fields=fields, obj=p, errors=errors, cancel=url_for("inventory.products", kind=kind))


@bp.route("/products/<int:pid>/edit", methods=["GET", "POST"])
def product_edit(pid):
    p = get_or_404(Product, pid)
    fields = product_fields(p.kind) + [Field("active", "Active", "checkbox")]
    errors = {}
    if request.method == "POST":
        old_sku = p.sku
        errors = bind_form(fields, p)
        with db.session.no_autoflush:
            if not errors and p.sku != old_sku and Product.query.filter(Product.sku == p.sku, Product.id != p.id).first():
                errors["sku"] = "That SKU is already used."
        if not errors:
            S.log("Edited product", "product", p.id, f"{p.sku} {p.name}")
            db.session.commit()
            flash("Product saved.", "ok")
            return redirect(url_for("inventory.product_detail", pid=p.id))
        db.session.rollback()
    return render_template("form.html", title=f"Edit {p.name}", fields=fields, obj=p, errors=errors,
                           cancel=url_for("inventory.product_detail", pid=p.id))


@bp.route("/products/<int:pid>")
def product_detail(pid):
    p = get_or_404(Product, pid)
    locations = Location.query.order_by(Location.id).all()
    levels = stock_matrix()[p.id]
    moves = StockMovement.query.filter_by(product_id=p.id).order_by(StockMovement.at.desc(), StockMovement.id.desc()).limit(30).all()
    committed = S.committed_by_product().get(p.id, 0)
    used_in = BomLine.query.filter_by(component_id=p.id).all() if p.kind == "raw" else []
    open_po_lines = []
    if p.kind == "raw":
        from ..models import PurchaseOrderLine
        open_po_lines = (PurchaseOrderLine.query.join(PurchaseOrder)
                         .filter(PurchaseOrderLine.product_id == p.id,
                                 PurchaseOrder.status.in_(("Draft", "Ordered", "Partially Received"))).all())
    sales_12m = (db.session.query(SalesOrderLine).join(SalesOrder)
                 .filter(SalesOrderLine.product_id == p.id, SalesOrder.status == "Delivered").all()) if p.kind == "finished" else []
    raws = Product.query.filter_by(kind="raw", active=True).order_by(Product.category, Product.name).all() if p.kind == "finished" else []
    return render_template("product_detail.html", p=p, locations=locations, levels=levels, moves=moves,
                           committed=committed, used_in=used_in, open_po_lines=open_po_lines, raws=raws,
                           units_sold=sum(l.qty for l in sales_12m), bom_cost=S.bom_cost(p), kind_label=KIND_LABEL,
                           labor_factor=S.LABOR_FACTOR,
                           open_production=ProductionOrder.query.filter(
                               ProductionOrder.product_id == p.id,
                               ProductionOrder.status.in_(("Planned", "In Progress", "Quality Check"))).all())


@bp.post("/products/<int:pid>/bom")
def bom_add(pid):
    p = get_or_404(Product, pid)
    comp = db.session.get(Product, request.form.get("component_id", type=int) or 0)
    qty = to_float(request.form.get("qty"))
    if not comp or comp.kind != "raw" or qty <= 0:
        flash("Choose a raw material and a quantity above zero.", "error")
    else:
        existing = next((b for b in p.bom_lines if b.component_id == comp.id), None)
        if existing:
            existing.qty = qty
        else:
            p.bom_lines.append(BomLine(component=comp, qty=qty))
        db.session.flush()
        p.unit_cost = round(S.bom_cost(p) * S.LABOR_FACTOR, -3)
        S.log("Edited bill of materials", "product", p.id, f"{p.name}: {comp.name} × {qty}")
        db.session.commit()
        flash("Bill of materials updated; standard cost recalculated.", "ok")
    return redirect(url_for("inventory.product_detail", pid=pid) + "#bom")


@bp.post("/products/<int:pid>/bom/<int:bid>/delete")
def bom_delete(pid, bid):
    p = get_or_404(Product, pid)
    b = get_or_404(BomLine, bid)
    if b.product_id == p.id:
        p.bom_lines.remove(b)
        db.session.flush()
        p.unit_cost = round(S.bom_cost(p) * S.LABOR_FACTOR, -3)
        S.log("Edited bill of materials", "product", p.id, f"{p.name}: removed {b.component.name}")
        db.session.commit()
        flash("Component removed.", "ok")
    return redirect(url_for("inventory.product_detail", pid=pid) + "#bom")


@bp.route("/stock")
def stock():
    f = request.args
    kind = f.get("kind", "finished")
    q = Product.query.filter(Product.kind == kind, Product.active.is_(True))
    if f.get("q"):
        like = f"%{f['q'].strip()}%"
        q = q.filter(or_(Product.name.ilike(like), Product.sku.ilike(like)))
    if f.get("line"):
        q = q.filter(Product.line == f["line"])
    products = q.order_by(Product.line, Product.category, Product.name).all()
    locations = Location.query.order_by(Location.id).all()
    levels = stock_matrix()
    committed = S.committed_by_product()
    plant = S.plant()
    rows = []
    for p in products:
        lv = levels[p.id]
        total = sum(lv.values())
        basis = lv.get(plant.id, 0) if (p.kind == "raw" and plant) else total
        low = (p.reorder_point or 0) > 0 and basis < p.reorder_point
        if f.get("low") and not low:
            continue
        rows.append(dict(p=p, levels=lv, total=total, committed=committed.get(p.id, 0),
                         free=total - committed.get(p.id, 0), value=total * (p.unit_cost or 0), low=low))
    totals = {l.id: sum(r["levels"].get(l.id, 0) * (r["p"].unit_cost or 0) for r in rows) for l in locations}
    return render_template("stock.html", rows=rows, locations=locations, kind=kind, totals=totals,
                           grand=sum(r["value"] for r in rows), lines=LINES)


@bp.route("/movements")
def movements():
    f = request.args
    q = StockMovement.query.join(Product)
    if f.get("q"):
        like = f"%{f['q'].strip()}%"
        q = q.filter(or_(Product.name.ilike(like), Product.sku.ilike(like), StockMovement.reference.ilike(like),
                         StockMovement.lot.ilike(like)))
    if f.get("kind"):
        q = q.filter(StockMovement.kind == f["kind"])
    if f.get("location"):
        q = q.filter(StockMovement.location_id == int(f["location"]))
    if f.get("from"):
        q = q.filter(StockMovement.at >= parse_date(f["from"], today()))
    page = page_of(q.order_by(StockMovement.at.desc(), StockMovement.id.desc()), per_page=50)
    cols = [
        Col("When", lambda m: m.at, "datetime"),
        Col("Product", lambda m: m.product.name, link=lambda m: url_for("inventory.product_detail", pid=m.product_id)),
        Col("Location", lambda m: m.location.code),
        Col("Type", lambda m: KIND_LABEL.get(m.kind, m.kind)),
        Col("Qty", lambda m: f"{'+' if m.qty > 0 else ''}{S.fmt_qty(m.qty)} {m.product.uom}", cls="num"),
        Col("Reference", lambda m: m.reference, link=lambda m: ref_url(m.reference)),
        Col("Lot", lambda m: m.lot, link=lambda m: url_for("inventory.trace", q=m.lot) if m.lot else None),
        Col("By", lambda m: m.user_name),
        Col("Note", lambda m: m.note),
    ]
    filters = [
        dict(name="q", label="Search", type="search", placeholder="Product, reference, lot"),
        dict(name="kind", label="Type", type="select", options=[("", "All movement types")] + MOVE_KINDS),
        dict(name="location", label="Location", type="select", options=location_choices()),
        dict(name="from", label="Since", type="date"),
    ]
    return render_template("list.html", title="Stock movements", page=page, cols=cols, filters=filters,
                           subtitle="Every unit in or out, with who did it and why.",
                           actions=[("Transfer", url_for("inventory.transfer"), ""),
                                    ("Count adjustment", url_for("inventory.adjust"), "")],
                           export=url_for("reports.export", what="movements"))


def ref_url(ref):
    if not ref:
        return None
    if ref.startswith("PV-"):
        o = SalesOrder.query.filter_by(number=ref).first()
        return url_for("sales.order_detail", oid=o.id) if o else None
    if ref.startswith("OP-"):
        po = ProductionOrder.query.filter_by(number=ref).first()
        return url_for("production.detail", pid=po.id) if po else None
    if ref.startswith("OC-"):
        po = PurchaseOrder.query.filter_by(number=ref).first()
        return url_for("purchasing.po_detail", pid=po.id) if po else None
    return None


def _stock_form_ctx():
    return dict(products=Product.query.filter_by(active=True).order_by(Product.kind, Product.name).all(),
                locations=Location.query.order_by(Location.id).all(), levels=stock_matrix(),
                pre=request.args.get("product", type=int) or request.form.get("product_id", type=int))


@bp.route("/transfer", methods=["GET", "POST"])
def transfer():
    if request.method == "POST":
        p = db.session.get(Product, request.form.get("product_id", type=int) or 0)
        a = db.session.get(Location, request.form.get("from_id", type=int) or 0)
        b = db.session.get(Location, request.form.get("to_id", type=int) or 0)
        if not (p and a and b):
            flash("Choose a product and both locations.", "error")
        else:
            ok, ref = run(S.transfer_stock, p, a, b, to_float(request.form.get("qty")), request.form.get("note", ""))
            if ok:
                flash(f"Transfer {ref} recorded.", "ok")
                return redirect(url_for("inventory.movements"))
    return render_template("stock_form.html", mode="transfer", **_stock_form_ctx())


@bp.route("/adjust", methods=["GET", "POST"])
def adjust():
    if request.method == "POST":
        p = db.session.get(Product, request.form.get("product_id", type=int) or 0)
        loc = db.session.get(Location, request.form.get("location_id", type=int) or 0)
        reason = request.form.get("reason", "").strip()
        if not (p and loc):
            flash("Choose a product and a location.", "error")
        elif not reason:
            flash("Give a reason for the adjustment.", "error")
        else:
            ok, ref = run(S.adjust_stock, p, loc, to_float(request.form.get("counted"), -1), reason)
            if ok:
                flash(f"Adjustment {ref} recorded.", "ok")
                return redirect(url_for("inventory.movements"))
    return render_template("stock_form.html", mode="adjust", **_stock_form_ctx())


@bp.route("/trace")
def trace():
    """Lot traceability: a lot code or production order → materials in, finished goods out, customer."""
    qs = request.args.get("q", "").strip()
    po = None
    if qs:
        po = ProductionOrder.query.filter(or_(ProductionOrder.lot_code == qs, ProductionOrder.number == qs)).first()
    issues, outputs, sales_moves = [], [], []
    if po:
        issues = StockMovement.query.filter_by(reference=po.number, kind="production_issue").all()
        outputs = StockMovement.query.filter_by(reference=po.number, kind="production_output").all()
        if po.sales_order:
            sales_moves = StockMovement.query.filter_by(reference=po.sales_order.number, product_id=po.product_id).all()
    recent_lots = (ProductionOrder.query.filter(ProductionOrder.lot_code.isnot(None))
                   .order_by(ProductionOrder.completed_at.desc()).limit(12).all())
    return render_template("trace.html", q=qs, po=po, issues=issues, outputs=outputs, sales_moves=sales_moves,
                           recent_lots=recent_lots)
