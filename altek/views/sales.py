from datetime import timedelta

from flask import Blueprint, flash, redirect, render_template, request, url_for
from sqlalchemy import or_

from .. import services as S
from ..i18n import _
from ..models import Customer, Employee, Location, Product, SalesOrder, db, today
from ..ui import Col, Field, bind_form, parse_date, to_float
from .common import get_or_404, location_choices, page_of, run

bp = Blueprint("sales", __name__, url_prefix="/sales")

CUSTOMER_TYPES = ["Residential", "Architect / Designer", "Contract (hotel / builder)", "Corporate",
                  "Export distributor"]
CHANNELS = ["Showroom", "Designer trade", "Contract", "Export", "Online"]
ID_TYPES = ["CC", "NIT", "CE", "Passport", "Tax ID"]  # Colombian codes stay as they are


def id_type_label(t):
    """CC / NIT / CE are Colombian codes; only the English ones get translated."""
    return _(t) if t in ("Passport", "Tax ID") else t


def customer_fields():
    return [
        Field("name", _("Name / company"), required=True, full=True),
        Field("ctype", _("Customer type"), "select", [(t, _(t)) for t in CUSTOMER_TYPES], required=True),
        Field("location_id", _("Home showroom"), "select_int", lambda: location_choices(False)),
        Field("id_type", _("ID type"), "select", [(t, id_type_label(t)) for t in ID_TYPES]),
        Field("id_number", _("ID / NIT number")),
        Field("contact_name", _("Contact person")),
        Field("email", _("Email"), "email"),
        Field("phone", _("Phone")),
        Field("city", _("City")),
        Field("address", _("Address"), full=True),
        Field("payment_terms", _("Payment terms (days)"), "number", min=0,
              help=_("0 = 50% deposit on confirmation, balance before delivery")),
        Field("credit_limit", _("Credit limit (COP)"), "money", min=0),
        Field("notes", _("Notes"), "textarea", full=True),
    ]


# --------------------------------------------------------------------------- orders

@bp.route("/orders")
def orders():
    q = SalesOrder.query.join(Customer)
    f = request.args
    if f.get("q"):
        like = f"%{f['q'].strip()}%"
        q = q.filter(or_(SalesOrder.number.ilike(like), SalesOrder.invoice_number.ilike(like), Customer.name.ilike(like)))
    if f.get("status"):
        if f["status"] == "open":
            q = q.filter(SalesOrder.status.in_(S.OPEN_ORDER_STATUSES))
        else:
            q = q.filter(SalesOrder.status == f["status"])
    if f.get("location"):
        q = q.filter(SalesOrder.location_id == int(f["location"]))
    if f.get("channel"):
        q = q.filter(SalesOrder.channel == f["channel"])
    if f.get("from"):
        q = q.filter(SalesOrder.order_date >= parse_date(f["from"], today()))
    if f.get("to"):
        q = q.filter(SalesOrder.order_date <= parse_date(f["to"], today()))
    page = page_of(q.order_by(SalesOrder.order_date.desc(), SalesOrder.id.desc()))
    cols = [
        Col(_("Order"), lambda o: o.number, link=lambda o: url_for("sales.order_detail", oid=o.id)),
        Col(_("Date"), lambda o: o.order_date, "date"),
        Col(_("Customer"), lambda o: o.customer.name, link=lambda o: url_for("sales.customer_detail", cid=o.customer_id)),
        Col(_("Showroom"), lambda o: o.location.code if o.location else "—"),
        Col(_("Channel"), lambda o: _(o.channel)),
        Col(_("Status"), lambda o: o.status, "badge"),
        Col(_("Payment"), lambda o: o.payment_status, "badge"),
        Col(_("Total"), lambda o: o.total, "cop"),
        Col(_("Balance"), lambda o: o.balance if o.status not in ("Quote", "Cancelled") else None, "cop"),
    ]
    filters = [
        dict(name="q", label=_("Search"), type="search", placeholder=_("Order, invoice or customer")),
        dict(name="status", label=_("Status"), type="select",
             options=[("", _("All statuses")), ("open", _("Open (confirmed → ready)"))]
             + [(s, _(s)) for s in S.ORDER_STATUSES]),
        dict(name="location", label=_("Showroom"), type="select", options=location_choices()),
        dict(name="channel", label=_("Channel"), type="select",
             options=[("", _("All channels"))] + [(c, _(c)) for c in CHANNELS]),
        dict(name="from", label=_("From"), type="date"),
        dict(name="to", label=_("To"), type="date"),
    ]
    return render_template("list.html", title=_("Sales orders"), page=page, cols=cols, filters=filters,
                           actions=[(_("New quote"), url_for("sales.order_new"), "primary")],
                           export=url_for("reports.export", what="orders"))


def _order_form_context(order=None, customer_id=None):
    products = Product.query.filter_by(kind="finished", active=True).order_by(Product.line, Product.category, Product.name).all()
    return dict(
        order=order,
        customers=Customer.query.filter_by(active=True).order_by(Customer.name).all(),
        locations=Location.query.order_by(Location.id).all(),
        reps=Employee.query.filter(Employee.department == "Sales", Employee.status == "Active").order_by(Employee.first_name).all(),
        products=products, channels=CHANNELS, customer_id=customer_id,
        product_json=[dict(id=p.id, name=p.name, sku=p.sku, price=p.price, uom=p.uom, line=p.line,
                           mto=p.made_to_order) for p in products],
        T=today(),
    )


def _parse_lines():
    pids = request.form.getlist("product_id")
    qtys = request.form.getlist("qty")
    prices = request.form.getlist("price")
    discs = request.form.getlist("discount")
    lines = []
    for i, pid in enumerate(pids):
        if not pid:
            continue
        p = db.session.get(Product, int(pid))
        if p is None:
            continue
        qty = to_float(qtys[i] if i < len(qtys) else 0)
        price = to_float(prices[i] if i < len(prices) else p.price, p.price)
        disc = min(max(to_float(discs[i] if i < len(discs) else 0), 0), 100)
        lines.append(dict(product=p, qty=qty, unit_price=price, discount_pct=disc))
    return lines


@bp.route("/orders/new", methods=["GET", "POST"])
def order_new():
    if request.method == "POST":
        customer = db.session.get(Customer, request.form.get("customer_id", type=int) or 0)
        location = db.session.get(Location, request.form.get("location_id", type=int) or 0)
        if not customer or not location:
            flash(_("Choose a customer and a showroom."), "error")
            return render_template("order_form.html", **_order_form_context(customer_id=request.form.get("customer_id", type=int)))
        rep = db.session.get(Employee, request.form.get("sales_rep_id", type=int) or 0)
        ok, order = run(S.create_order, customer, location, _parse_lines(),
                        channel=request.form.get("channel") or "Showroom", sales_rep=rep,
                        promised_date=parse_date(request.form.get("promised_date")),
                        installation=bool(request.form.get("installation")),
                        install_address=request.form.get("install_address", ""),
                        notes=request.form.get("notes", ""))
        if ok:
            flash(_("Quote {number} created.", number=order.number), "ok")
            return redirect(url_for("sales.order_detail", oid=order.id))
    return render_template("order_form.html", **_order_form_context(customer_id=request.args.get("customer", type=int)))


@bp.route("/orders/<int:oid>/edit", methods=["GET", "POST"])
def order_edit(oid):
    order = get_or_404(SalesOrder, oid)
    if order.status != "Quote":
        flash(_("Only quotes can be edited. Cancel and re-quote to change a confirmed order."), "error")
        return redirect(url_for("sales.order_detail", oid=oid))
    if request.method == "POST":
        try:
            order.customer = db.session.get(Customer, request.form.get("customer_id", type=int)) or order.customer
            order.location = db.session.get(Location, request.form.get("location_id", type=int)) or order.location
            order.sales_rep = db.session.get(Employee, request.form.get("sales_rep_id", type=int) or 0)
            order.channel = request.form.get("channel") or order.channel
            order.promised_date = parse_date(request.form.get("promised_date"), order.promised_date)
            order.installation = bool(request.form.get("installation"))
            order.install_address = request.form.get("install_address", "")
            order.notes = request.form.get("notes", "")
            S.set_order_lines(order, _parse_lines())
            S.log("Edited quote", "sales_order", order.id, f"{order.number}, total ${order.total:,.0f}")
            db.session.commit()
            flash(_("Quote updated."), "ok")
            return redirect(url_for("sales.order_detail", oid=oid))
        except S.BusinessError as e:
            db.session.rollback()
            flash(str(e), "error")
            order = get_or_404(SalesOrder, oid)
    return render_template("order_form.html", **_order_form_context(order=order))


@bp.route("/orders/<int:oid>")
def order_detail(oid):
    order = get_or_404(SalesOrder, oid)
    committed = S.committed_by_product()
    availability = {}
    for l in order.lines:
        availability[l.id] = dict(on_hand=S.stock_qty(l.product_id),
                                  free=S.stock_qty(l.product_id) - committed.get(l.product_id, 0))
    return render_template("order_detail.html", o=order, availability=availability,
                           methods=S.PAYMENT_METHODS, T=today())


@bp.post("/orders/<int:oid>/confirm")
def order_confirm(oid):
    order = get_or_404(SalesOrder, oid)
    ok, created = run(S.confirm_order, order)
    if ok:
        flash(_("{order} confirmed — {n} production order(s) created.", order=order.number, n=len(created)) if created
              else _("{order} confirmed — everything is in stock and ready to deliver.", order=order.number), "ok")
    return redirect(url_for("sales.order_detail", oid=oid))


@bp.post("/orders/<int:oid>/deliver")
def order_deliver(oid):
    order = get_or_404(SalesOrder, oid)
    run(S.deliver_order, order, success=_("{order} delivered and invoiced.", order=order.number))
    return redirect(url_for("sales.order_detail", oid=oid))


@bp.post("/orders/<int:oid>/invoice")
def order_invoice(oid):
    order = get_or_404(SalesOrder, oid)
    run(S.invoice_order, order, success=_("Invoice issued."))
    return redirect(url_for("sales.order_detail", oid=oid))


@bp.post("/orders/<int:oid>/payment")
def order_payment(oid):
    order = get_or_404(SalesOrder, oid)
    run(S.add_payment, order, to_float(request.form.get("amount")), request.form.get("method") or "Bank transfer",
        request.form.get("reference", ""), at=parse_date(request.form.get("date")), success=_("Payment recorded."))
    return redirect(url_for("sales.order_detail", oid=oid))


@bp.post("/orders/<int:oid>/cancel")
def order_cancel(oid):
    order = get_or_404(SalesOrder, oid)
    # the default reason is stored in English and translated where it is shown
    run(S.cancel_order, order, request.form.get("reason") or "Cancelled by user",
        success=_("{order} cancelled.", order=order.number))
    return redirect(url_for("sales.order_detail", oid=oid))


@bp.route("/orders/<int:oid>/print")
def order_print(oid):
    order = get_or_404(SalesOrder, oid)
    return render_template("order_print.html", o=order, company=S.get_setting("company_name"),
                           nit=S.get_setting("company_nit"), T=today())


@bp.route("/deliveries")
def deliveries():
    T = today()
    open_orders = (SalesOrder.query.filter(SalesOrder.status.in_(S.OPEN_ORDER_STATUSES))
                   .order_by(SalesOrder.promised_date).all())
    recent = (SalesOrder.query.filter(SalesOrder.status == "Delivered", SalesOrder.delivered_at >= T - timedelta(days=14))
              .order_by(SalesOrder.delivered_at.desc()).all())
    return render_template("deliveries.html", open_orders=open_orders, recent=recent, T=T)


# --------------------------------------------------------------------------- customers

@bp.route("/customers")
def customers():
    q = Customer.query
    f = request.args
    if f.get("q"):
        like = f"%{f['q'].strip()}%"
        q = q.filter(or_(Customer.name.ilike(like), Customer.code.ilike(like), Customer.id_number.ilike(like),
                         Customer.city.ilike(like), Customer.contact_name.ilike(like)))
    if f.get("type"):
        q = q.filter(Customer.ctype == f["type"])
    if f.get("location"):
        q = q.filter(Customer.location_id == int(f["location"]))
    page = page_of(q.order_by(Customer.name))
    ids = [c.id for c in page.items]
    stats = {}
    if ids:
        for o in SalesOrder.query.filter(SalesOrder.customer_id.in_(ids), SalesOrder.status != "Cancelled").all():
            s = stats.setdefault(o.customer_id, dict(revenue=0, orders=0, balance=0, last=None))
            s["orders"] += 1
            if o.invoice_number:
                s["revenue"] += o.subtotal
                s["balance"] += o.balance
            if not s["last"] or o.order_date > s["last"]:
                s["last"] = o.order_date
    blank = dict(revenue=0, orders=0, balance=0, last=None)
    cols = [
        Col(_("Code"), lambda c: c.code),
        Col(_("Customer"), lambda c: c.name, link=lambda c: url_for("sales.customer_detail", cid=c.id)),
        Col(_("Type"), lambda c: _(c.ctype)),
        Col(_("City"), lambda c: c.city),
        Col(_("Showroom"), lambda c: c.location.code if c.location else "—"),
        Col(_("Orders"), lambda c: stats.get(c.id, blank)["orders"], "num"),
        Col(_("Last order"), lambda c: stats.get(c.id, blank)["last"], "date"),
        Col(_("Invoiced (ex-IVA)"), lambda c: stats.get(c.id, blank)["revenue"], "cop"),
        Col(_("Balance due"), lambda c: stats.get(c.id, blank)["balance"], "cop"),
    ]
    filters = [
        dict(name="q", label=_("Search"), type="search", placeholder=_("Name, code, ID, city")),
        dict(name="type", label=_("Type"), type="select",
             options=[("", _("All types"))] + [(t, _(t)) for t in CUSTOMER_TYPES]),
        dict(name="location", label=_("Showroom"), type="select", options=location_choices()),
    ]
    return render_template("list.html", title=_("Customers"), page=page, cols=cols, filters=filters,
                           actions=[(_("New customer"), url_for("sales.customer_new"), "primary")],
                           export=url_for("reports.export", what="customers"))


@bp.route("/customers/new", methods=["GET", "POST"])
def customer_new():
    c = Customer(id_type="CC", payment_terms=0, credit_limit=0)
    fields = customer_fields()
    errors = {}
    if request.method == "POST":
        errors = bind_form(fields, c)
        if not errors:
            db.session.add(c)
            db.session.flush()
            c.code = f"CL-{c.id:04d}"
            S.log("Created customer", "customer", c.id, c.name)
            db.session.commit()
            flash(_("Customer {name} created.", name=c.name), "ok")
            return redirect(url_for("sales.customer_detail", cid=c.id))
    return render_template("form.html", title=_("New customer"), fields=fields, obj=c, errors=errors,
                           cancel=url_for("sales.customers"))


@bp.route("/customers/<int:cid>/edit", methods=["GET", "POST"])
def customer_edit(cid):
    c = get_or_404(Customer, cid)
    fields = customer_fields() + [Field("active", _("Active customer"), "checkbox")]
    errors = {}
    if request.method == "POST":
        errors = bind_form(fields, c)
        if not errors:
            S.log("Edited customer", "customer", c.id, c.name)
            db.session.commit()
            flash(_("Customer saved."), "ok")
            return redirect(url_for("sales.customer_detail", cid=c.id))
        db.session.rollback()
    return render_template("form.html", title=_("Edit {name}", name=c.name), fields=fields, obj=c, errors=errors,
                           cancel=url_for("sales.customer_detail", cid=c.id))


@bp.route("/customers/<int:cid>")
def customer_detail(cid):
    c = get_or_404(Customer, cid)
    orders = SalesOrder.query.filter_by(customer_id=c.id).order_by(SalesOrder.order_date.desc()).all()
    live = [o for o in orders if o.status != "Cancelled"]
    revenue = sum(o.subtotal for o in live if o.invoice_number)
    balance = sum(o.balance for o in live if o.invoice_number)
    overdue = sum(o.balance for o in live if o.invoice_number and o.due_date and o.due_date < today())
    open_value = sum(o.total for o in live if o.status in S.OPEN_ORDER_STATUSES)
    return render_template("customer_detail.html", c=c, orders=orders, revenue=revenue, balance=balance,
                           overdue=overdue, open_value=open_value, T=today())
