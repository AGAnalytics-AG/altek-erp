from collections import defaultdict
from datetime import timedelta

from flask import Blueprint, flash, redirect, render_template, request, url_for
from sqlalchemy import or_

from .. import services as S
from ..i18n import _, strftime
from ..models import (
    Expense, Location, Payment, PayrollRun, PurchaseOrder, SalesOrder, SupplierPayment, db, today,
)
from ..ui import Col, Field, bind_form, cop, parse_date
from .common import get_or_404, last_n_months, location_choices, page_of

bp = Blueprint("finance", __name__, url_prefix="/finance")

EXPENSE_CATEGORIES = ["Rent", "Utilities", "Marketing", "Freight & logistics", "Maintenance", "Software & IT",
                      "Professional services", "Travel", "Insurance", "Taxes & fees", "Other"]
BUCKETS = ["Current", "1–30", "31–60", "61–90", "90+"]  # "Current" is translated in the templates


def bucket(days_overdue):
    if days_overdue <= 0:
        return "Current"
    if days_overdue <= 30:
        return "1–30"
    if days_overdue <= 60:
        return "31–60"
    if days_overdue <= 90:
        return "61–90"
    return "90+"


@bp.route("/receivables")
def receivables():
    T = today()
    invoices = [o for o in SalesOrder.query.filter(SalesOrder.invoice_number.isnot(None),
                                                   SalesOrder.status != "Cancelled")
                .order_by(SalesOrder.due_date).all() if o.balance > 1]
    by_cust = {}
    totals = dict.fromkeys(BUCKETS, 0)
    for o in invoices:
        b = bucket((T - o.due_date).days if o.due_date else 0)
        row = by_cust.setdefault(o.customer_id, dict(c=o.customer, total=0, **dict.fromkeys(BUCKETS, 0)))
        row[b] += o.balance
        row["total"] += o.balance
        totals[b] += o.balance
    deposits = [o for o in SalesOrder.query.filter(SalesOrder.status.in_(S.OPEN_ORDER_STATUSES)).all() if o.amount_paid > 0]
    return render_template("receivables.html", invoices=invoices, rows=sorted(by_cust.values(), key=lambda r: -r["total"]),
                           totals=totals, grand=sum(totals.values()), buckets=BUCKETS, T=T,
                           deposits=sum(o.amount_paid for o in deposits), deposit_count=len(deposits))


@bp.route("/payables")
def payables():
    T = today()
    pos = [p for p in PurchaseOrder.query.filter(PurchaseOrder.status.in_(("Received", "Partially Received")))
           .order_by(PurchaseOrder.due_date).all() if p.balance > 1]
    totals = dict.fromkeys(BUCKETS, 0)
    for p in pos:
        totals[bucket((T - p.due_date).days if p.due_date else 0)] += p.balance
    upcoming = sum(p.balance for p in pos if p.due_date and T <= p.due_date <= T + timedelta(days=14))
    return render_template("payables.html", pos=pos, totals=totals, grand=sum(totals.values()), buckets=BUCKETS,
                           T=T, upcoming=upcoming, bucket=bucket)


def expense_fields():
    return [
        Field("at", _("Date"), "date", required=True),
        Field("category", _("Category"), "select", [(c, _(c)) for c in EXPENSE_CATEGORIES], required=True),
        Field("location_id", _("Cost centre"), "select_int", lambda: location_choices(False)),
        Field("amount", _("Amount (COP)"), "money", required=True, min=1),
        Field("vendor", _("Paid to")),
        Field("description", _("Description"), full=True),
    ]


@bp.route("/expenses")
def expenses():
    q = Expense.query
    f = request.args
    if f.get("q"):
        like = f"%{f['q'].strip()}%"
        q = q.filter(or_(Expense.description.ilike(like), Expense.vendor.ilike(like)))
    if f.get("category"):
        q = q.filter(Expense.category == f["category"])
    if f.get("location"):
        q = q.filter(Expense.location_id == int(f["location"]))
    if f.get("from"):
        q = q.filter(Expense.at >= parse_date(f["from"], today()))
    total = sum(e.amount for e in q.all())
    page = page_of(q.order_by(Expense.at.desc(), Expense.id.desc()), per_page=40)
    cols = [
        Col(_("Date"), lambda e: e.at, "date"),
        Col(_("Category"), lambda e: _(e.category)),
        Col(_("Cost centre"), lambda e: e.location.code if e.location else "—"),
        Col(_("Paid to"), lambda e: e.vendor),
        Col(_("Description"), lambda e: e.description),
        Col(_("Amount"), lambda e: e.amount, "cop"),
        Col("", lambda e: _("Edit"), link=lambda e: url_for("finance.expense_edit", xid=e.id)),
    ]
    filters = [
        dict(name="q", label=_("Search"), type="search", placeholder=_("Description or vendor")),
        dict(name="category", label=_("Category"), type="select",
             options=[("", _("All categories"))] + [(c, _(c)) for c in EXPENSE_CATEGORIES]),
        dict(name="location", label=_("Cost centre"), type="select", options=location_choices()),
        dict(name="from", label=_("Since"), type="date"),
    ]
    return render_template("list.html", title=_("Operating expenses"), page=page, cols=cols, filters=filters,
                           subtitle=_("Total for this filter: {amount}", amount=cop(total)),
                           actions=[(_("Record expense"), url_for("finance.expense_new"), "primary")])


@bp.route("/expenses/new", methods=["GET", "POST"])
def expense_new():
    e = Expense(at=today(), location_id=S.plant().id)
    fields = expense_fields()
    errors = {}
    if request.method == "POST":
        errors = bind_form(fields, e)
        if not errors:
            e.user_name = S.current_user_name()
            db.session.add(e)
            db.session.flush()
            S.log("Recorded expense", "expense", e.id, f"{e.category}: ${e.amount:,.0f} {e.vendor or ''}")
            db.session.commit()
            flash(_("Expense recorded."), "ok")
            return redirect(url_for("finance.expenses"))
    return render_template("form.html", title=_("Record expense"), fields=fields, obj=e, errors=errors,
                           cancel=url_for("finance.expenses"))


@bp.route("/expenses/<int:xid>/edit", methods=["GET", "POST"])
def expense_edit(xid):
    e = get_or_404(Expense, xid)
    fields = expense_fields()
    errors = {}
    if request.method == "POST":
        if request.form.get("delete"):
            S.log("Deleted expense", "expense", e.id, f"{e.category}: ${e.amount:,.0f}")
            db.session.delete(e)
            db.session.commit()
            flash(_("Expense deleted."), "ok")
            return redirect(url_for("finance.expenses"))
        errors = bind_form(fields, e)
        if not errors:
            S.log("Edited expense", "expense", e.id, f"{e.category}: ${e.amount:,.0f}")
            db.session.commit()
            flash(_("Expense saved."), "ok")
            return redirect(url_for("finance.expenses"))
        db.session.rollback()
    return render_template("form.html", title=_("Edit expense"), fields=fields, obj=e, errors=errors,
                           cancel=url_for("finance.expenses"), allow_delete=True)


def pnl_by_month(months):
    first = months[0]
    keys = {m: dict(revenue=0, cogs=0, payroll=0, expenses=0, cash_in=0, cash_out=0) for m in months}

    def k(d):
        return d.replace(day=1) if d else None

    for o in SalesOrder.query.filter(SalesOrder.invoice_number.isnot(None), SalesOrder.status != "Cancelled",
                                     SalesOrder.invoice_date >= first).all():
        row = keys.get(k(o.invoice_date))
        if row:
            row["revenue"] += o.subtotal
            row["cogs"] += sum(l.qty * (l.unit_cost or 0) for l in o.lines)
    for r in PayrollRun.query.filter(PayrollRun.period_start >= first).all():
        row = keys.get(k(r.period_start))
        if row:
            # plant, logistics and installation payroll is already inside standard cost (COGS)
            row["payroll"] += sum(s.employer_cost for s in r.slips
                                  if s.employee.department not in S.PLANT_DEPARTMENTS)
    for e in Expense.query.filter(Expense.at >= first).all():
        row = keys.get(k(e.at))
        if row:
            row["expenses"] += e.amount
            row["cash_out"] += e.amount
    for p in Payment.query.filter(Payment.at >= first).all():
        row = keys.get(k(p.at))
        if row:
            row["cash_in"] += p.amount
    for p in SupplierPayment.query.filter(SupplierPayment.at >= first).all():
        row = keys.get(k(p.at))
        if row:
            row["cash_out"] += p.amount
    for r in PayrollRun.query.filter(PayrollRun.status == "Paid", PayrollRun.period_start >= first).all():
        row = keys.get(k(r.period_start))
        if row:
            row["cash_out"] += r.total_employer_cost
    out = []
    for m in months:
        r = keys[m]
        r["gross"] = r["revenue"] - r["cogs"]
        r["operating"] = r["gross"] - r["payroll"] - r["expenses"]
        r["margin"] = (r["gross"] / r["revenue"] * 100) if r["revenue"] else None
        r["net_cash"] = r["cash_in"] - r["cash_out"]
        out.append((m, r))
    return out


@bp.route("/pnl")
def pnl():
    months = last_n_months(12)
    rows = pnl_by_month(months)
    totals = {k: sum(r[k] for _m, r in rows) for k in ("revenue", "cogs", "gross", "payroll", "expenses", "operating",
                                                      "cash_in", "cash_out", "net_cash")}
    pnl_chart = dict(labels=[strftime(m, "%b %y") for m, _r in rows], values=[round(r["operating"]) for _m, r in rows],
                 fmt="cop")
    return render_template("pnl.html", rows=rows, totals=totals, pnl_chart=pnl_chart)
