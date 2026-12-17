from datetime import timedelta

from flask import Blueprint, flash, redirect, render_template, request, url_for
from sqlalchemy import or_

from .. import services as S
from ..i18n import _
from ..models import Location, Product, PurchaseOrder, PurchaseOrderLine, Supplier, db, today
from ..ui import Col, Field, bind_form, parse_date, to_float
from .common import get_or_404, page_of, run

bp = Blueprint("purchasing", __name__, url_prefix="/purchasing")

SUPPLIER_CATEGORIES = ["Aluminium", "Glass", "Wood", "Sintered stone", "Textiles", "Hardware", "Coatings",
                       "Motors & electrical", "Appliances", "Packaging", "Services"]


def supplier_fields():
    return [
        Field("name", _("Supplier name"), required=True, full=True),
        Field("nit", "NIT"),
        Field("category", _("Category"), "select", [(c, _(c)) for c in SUPPLIER_CATEGORIES]),
        Field("contact_name", _("Contact person")),
        Field("email", _("Email"), "email"),
        Field("phone", _("Phone")),
        Field("city", _("City")),
        Field("country", _("Country")),
        Field("payment_terms", _("Payment terms (days)"), "number", min=0),
        Field("notes", _("Notes"), "textarea", full=True),
    ]


@bp.route("/orders")
def orders():
    q = PurchaseOrder.query.join(Supplier)
    f = request.args
    if f.get("q"):
        like = f"%{f['q'].strip()}%"
        q = q.filter(or_(PurchaseOrder.number.ilike(like), Supplier.name.ilike(like)))
    if f.get("status"):
        q = q.filter(PurchaseOrder.status == f["status"])
    if f.get("supplier"):
        q = q.filter(PurchaseOrder.supplier_id == int(f["supplier"]))
    page = page_of(q.order_by(PurchaseOrder.created_at.desc(), PurchaseOrder.id.desc()))
    cols = [
        Col(_("PO"), lambda p: p.number, link=lambda p: url_for("purchasing.po_detail", pid=p.id)),
        Col(_("Supplier"), lambda p: p.supplier.name, link=lambda p: url_for("purchasing.supplier_detail", sid=p.supplier_id)),
        Col(_("Ordered"), lambda p: p.order_date, "date"),
        Col(_("Expected"), lambda p: p.expected_date, "date"),
        Col(_("Status"), lambda p: p.status, "badge"),
        Col(_("Total ex-IVA"), lambda p: p.total, "cop"),
        Col(_("Owed"), lambda p: p.balance, "cop"),
        Col(_("Due"), lambda p: p.due_date, "date"),
    ]
    filters = [
        dict(name="q", label=_("Search"), type="search", placeholder=_("PO number or supplier")),
        dict(name="status", label=_("Status"), type="select",
             options=[("", _("All statuses"))] + [(s, _(s)) for s in S.PO_STATUSES]),
        dict(name="supplier", label=_("Supplier"), type="select",
             options=[("", _("All suppliers"))] + [(str(s.id), s.name) for s in Supplier.query.order_by(Supplier.name)]),
    ]
    return render_template("list.html", title=_("Purchase orders"), page=page, cols=cols, filters=filters,
                           actions=[(_("Material planning"), url_for("production.planning"), ""),
                                    (_("New purchase order"), url_for("purchasing.po_new"), "primary")])


def _po_ctx(po=None):
    raws = Product.query.filter_by(kind="raw", active=True).order_by(Product.category, Product.name).all()
    return dict(po=po, suppliers=Supplier.query.filter_by(active=True).order_by(Supplier.name).all(),
                locations=Location.query.order_by(Location.id).all(), T=today(),
                product_json=[dict(id=p.id, name=p.name, sku=p.sku, price=p.unit_cost, uom=p.uom,
                                   supplier=p.supplier_id) for p in raws],
                preselect_supplier=request.args.get("supplier", type=int))


def _apply_po_form(po):
    po.supplier = db.session.get(Supplier, request.form.get("supplier_id", type=int) or 0)
    po.location = db.session.get(Location, request.form.get("location_id", type=int) or 0) or S.plant()
    po.expected_date = parse_date(request.form.get("expected_date"), today() + timedelta(days=7))
    po.notes = request.form.get("notes", "")
    if not po.supplier:
        raise S.BusinessError(_("Choose a supplier."))
    for l in list(po.lines):
        po.lines.remove(l)
    pids, qtys, costs = (request.form.getlist("product_id"), request.form.getlist("qty"), request.form.getlist("price"))
    for i, pid in enumerate(pids):
        if not pid:
            continue
        p = db.session.get(Product, int(pid))
        qty = to_float(qtys[i] if i < len(qtys) else 0)
        if not p or qty <= 0:
            continue
        po.lines.append(PurchaseOrderLine(product=p, qty=qty, unit_cost=to_float(costs[i] if i < len(costs) else p.unit_cost, p.unit_cost)))
    if not po.lines:
        raise S.BusinessError(_("Add at least one line with a quantity."))
    S.recalc_po(po)


@bp.route("/orders/new", methods=["GET", "POST"])
def po_new():
    if request.method == "POST":
        po = PurchaseOrder(status="Draft", created_by=S.current_user_name())
        try:
            with db.session.no_autoflush:
                _apply_po_form(po)
            po.number = S.next_number("purchase", "OC-")
            db.session.add(po)
            db.session.flush()
            S.log("Created purchase order", "purchase_order", po.id, f"{po.number} to {po.supplier.name}, ${po.total:,.0f}")
            db.session.commit()
            flash(_("Draft {number} created.", number=po.number), "ok")
            return redirect(url_for("purchasing.po_detail", pid=po.id))
        except S.BusinessError as e:
            db.session.rollback()
            flash(str(e), "error")
    return render_template("po_form.html", **_po_ctx())


@bp.route("/orders/<int:pid>/edit", methods=["GET", "POST"])
def po_edit(pid):
    po = get_or_404(PurchaseOrder, pid)
    if po.status != "Draft":
        flash(_("Only draft purchase orders can be edited."), "error")
        return redirect(url_for("purchasing.po_detail", pid=pid))
    if request.method == "POST":
        try:
            _apply_po_form(po)
            S.log("Edited purchase order", "purchase_order", po.id, f"{po.number}, ${po.total:,.0f}")
            db.session.commit()
            flash(_("Purchase order saved."), "ok")
            return redirect(url_for("purchasing.po_detail", pid=pid))
        except S.BusinessError as e:
            db.session.rollback()
            flash(str(e), "error")
            po = get_or_404(PurchaseOrder, pid)
    return render_template("po_form.html", **_po_ctx(po))


@bp.route("/orders/<int:pid>")
def po_detail(pid):
    po = get_or_404(PurchaseOrder, pid)
    return render_template("po_detail.html", po=po, methods=S.PAYMENT_METHODS, T=today())


@bp.post("/orders/<int:pid>/send")
def po_send(pid):
    po = get_or_404(PurchaseOrder, pid)
    run(S.mark_po_ordered, po, success=_("{number} marked as sent to {supplier}.", number=po.number,
                                         supplier=po.supplier.name))
    return redirect(url_for("purchasing.po_detail", pid=pid))


@bp.post("/orders/<int:pid>/receive")
def po_receive(pid):
    po = get_or_404(PurchaseOrder, pid)
    qtys = {l.id: to_float(request.form.get(f"recv_{l.id}")) for l in po.lines}
    run(S.receive_po, po, qtys, success=_("Goods received into stock."))
    return redirect(url_for("purchasing.po_detail", pid=pid))


@bp.post("/orders/<int:pid>/pay")
def po_pay(pid):
    po = get_or_404(PurchaseOrder, pid)
    run(S.add_supplier_payment, po, to_float(request.form.get("amount")), request.form.get("method") or "Bank transfer",
        request.form.get("reference", ""), at=parse_date(request.form.get("date")),
        success=_("Supplier payment recorded."))
    return redirect(url_for("purchasing.po_detail", pid=pid))


@bp.post("/orders/<int:pid>/cancel")
def po_cancel(pid):
    po = get_or_404(PurchaseOrder, pid)
    if any((l.received_qty or 0) > 0 for l in po.lines):
        flash(_("Goods have already been received on this order."), "error")
    else:
        run(S.cancel_po, po, success=_("{number} cancelled.", number=po.number))
    return redirect(url_for("purchasing.po_detail", pid=pid))


@bp.route("/orders/<int:pid>/print")
def po_print(pid):
    po = get_or_404(PurchaseOrder, pid)
    return render_template("po_print.html", po=po, company=S.get_setting("company_name"),
                           nit=S.get_setting("company_nit"), T=today())


# --------------------------------------------------------------------------- suppliers

@bp.route("/suppliers")
def suppliers():
    q = Supplier.query
    f = request.args
    if f.get("q"):
        like = f"%{f['q'].strip()}%"
        q = q.filter(or_(Supplier.name.ilike(like), Supplier.nit.ilike(like), Supplier.city.ilike(like)))
    if f.get("category"):
        q = q.filter(Supplier.category == f["category"])
    page = page_of(q.order_by(Supplier.name))
    owed = {}
    for po in PurchaseOrder.query.filter(PurchaseOrder.status.in_(("Received", "Partially Received"))).all():
        owed[po.supplier_id] = owed.get(po.supplier_id, 0) + po.balance
    cols = [
        Col(_("Supplier"), lambda s: s.name, link=lambda s: url_for("purchasing.supplier_detail", sid=s.id)),
        Col(_("Category"), lambda s: _(s.category)),
        Col(_("City"), lambda s: s.city),
        Col(_("Contact"), lambda s: s.contact_name),
        Col(_("Phone"), lambda s: s.phone),
        Col(_("Terms"), lambda s: _("{n} days", n=s.payment_terms)),
        Col(_("Owed"), lambda s: owed.get(s.id, 0), "cop"),
    ]
    filters = [dict(name="q", label=_("Search"), type="search", placeholder=_("Name, NIT, city")),
               dict(name="category", label=_("Category"), type="select",
                    options=[("", _("All categories"))] + [(c, _(c)) for c in SUPPLIER_CATEGORIES])]
    return render_template("list.html", title=_("Suppliers"), page=page, cols=cols, filters=filters,
                           actions=[(_("New supplier"), url_for("purchasing.supplier_new"), "primary")])


@bp.route("/suppliers/new", methods=["GET", "POST"])
def supplier_new():
    s = Supplier(country="Colombia", payment_terms=30)
    fields = supplier_fields()
    errors = {}
    if request.method == "POST":
        errors = bind_form(fields, s)
        if not errors:
            db.session.add(s)
            db.session.flush()
            S.log("Created supplier", "supplier", s.id, s.name)
            db.session.commit()
            flash(_("{name} added.", name=s.name), "ok")
            return redirect(url_for("purchasing.supplier_detail", sid=s.id))
    return render_template("form.html", title=_("New supplier"), fields=fields, obj=s, errors=errors,
                           cancel=url_for("purchasing.suppliers"))


@bp.route("/suppliers/<int:sid>/edit", methods=["GET", "POST"])
def supplier_edit(sid):
    s = get_or_404(Supplier, sid)
    fields = supplier_fields() + [Field("active", _("Active supplier"), "checkbox")]
    errors = {}
    if request.method == "POST":
        errors = bind_form(fields, s)
        if not errors:
            S.log("Edited supplier", "supplier", s.id, s.name)
            db.session.commit()
            flash(_("Supplier saved."), "ok")
            return redirect(url_for("purchasing.supplier_detail", sid=s.id))
        db.session.rollback()
    return render_template("form.html", title=_("Edit {name}", name=s.name), fields=fields, obj=s, errors=errors,
                           cancel=url_for("purchasing.supplier_detail", sid=s.id))


@bp.route("/suppliers/<int:sid>")
def supplier_detail(sid):
    s = get_or_404(Supplier, sid)
    pos = PurchaseOrder.query.filter_by(supplier_id=s.id).order_by(PurchaseOrder.created_at.desc()).all()
    materials = Product.query.filter_by(supplier_id=s.id).order_by(Product.name).all()
    spend = sum(p.received_value for p in pos if p.status != "Cancelled")
    owed = sum(p.balance for p in pos if p.status in ("Received", "Partially Received"))
    return render_template("supplier_detail.html", s=s, pos=pos, materials=materials, spend=spend, owed=owed, T=today())
