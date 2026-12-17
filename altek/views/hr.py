from flask import Blueprint, flash, redirect, render_template, request, url_for
from sqlalchemy import or_

from .. import services as S
from ..models import Employee, PayrollRun, Payslip, db, today
from ..ui import Col, Field, bind_form, to_float
from .common import csv_response, get_or_404, location_choices, page_of, run

bp = Blueprint("hr", __name__, url_prefix="/hr")

DEPARTMENTS = ["Administration", "Sales", "Design", "Production", "Logistics", "Installations"]
CONTRACTS = ["Indefinido", "Término fijo", "Obra o labor", "Salario integral", "Aprendizaje SENA"]


def employee_fields():
    return [
        Field("first_name", "First name(s)", required=True),
        Field("last_name", "Last name(s)", required=True),
        Field("doc_id", "Cédula", required=True),
        Field("position", "Position", required=True),
        Field("department", "Department", "select", DEPARTMENTS, required=True),
        Field("location_id", "Work location", "select_int", lambda: location_choices(False)),
        Field("hire_date", "Hire date", "date", required=True),
        Field("contract_type", "Contract", "select", CONTRACTS),
        Field("base_salary", "Monthly base salary (COP)", "money", required=True, min=0),
        Field("arl_class", "ARL risk class", "select_int",
              [("1", "I — office"), ("2", "II"), ("3", "III — warehouse / upholstery"),
               ("4", "IV — plant / installation"), ("5", "V")]),
        Field("eps", "EPS (health)"),
        Field("pension_fund", "Pension fund"),
        Field("bank", "Bank"),
        Field("bank_account", "Bank account"),
        Field("email", "Email", "email"),
        Field("phone", "Phone"),
        Field("status", "Status", "select", ["Active", "Inactive"]),
    ]


@bp.route("/employees")
def employees():
    q = Employee.query
    f = request.args
    if f.get("q"):
        like = f"%{f['q'].strip()}%"
        q = q.filter(or_(Employee.first_name.ilike(like), Employee.last_name.ilike(like), Employee.code.ilike(like),
                         Employee.position.ilike(like), Employee.doc_id.ilike(like)))
    if f.get("department"):
        q = q.filter(Employee.department == f["department"])
    if f.get("location"):
        q = q.filter(Employee.location_id == int(f["location"]))
    status = f.get("status", "Active")
    if status:
        q = q.filter(Employee.status == status)
    page = page_of(q.order_by(Employee.department, Employee.last_name), per_page=40)
    cols = [
        Col("Code", lambda e: e.code),
        Col("Name", lambda e: e.full_name, link=lambda e: url_for("hr.employee_detail", eid=e.id)),
        Col("Position", lambda e: e.position),
        Col("Department", lambda e: e.department),
        Col("Location", lambda e: e.location.code if e.location else "—"),
        Col("Hired", lambda e: e.hire_date, "date"),
        Col("Contract", lambda e: e.contract_type),
        Col("Base salary", lambda e: e.base_salary, "cop"),
        Col("Status", lambda e: e.status, "badge"),
    ]
    filters = [
        dict(name="q", label="Search", type="search", placeholder="Name, code, position, cédula"),
        dict(name="department", label="Department", type="select", options=[("", "All departments")] + [(d, d) for d in DEPARTMENTS]),
        dict(name="location", label="Location", type="select", options=location_choices()),
        dict(name="status", label="Status", type="select", options=[("Active", "Active"), ("Inactive", "Inactive"), ("", "All")]),
    ]
    headcount = Employee.query.filter_by(status="Active").count()
    payroll = sum(e.base_salary for e in Employee.query.filter_by(status="Active").all())
    return render_template("list.html", title="Employees", page=page, cols=cols, filters=filters,
                           defaults={"status": "Active"},
                           subtitle=f"{headcount} active employees · base payroll ${payroll:,.0f} / month",
                           actions=[("New employee", url_for("hr.employee_new"), "primary")])


@bp.route("/employees/new", methods=["GET", "POST"])
def employee_new():
    e = Employee(status="Active", contract_type="Indefinido", arl_class=1, hire_date=today())
    fields = employee_fields()
    errors = {}
    if request.method == "POST":
        errors = bind_form(fields, e)
        if not errors:
            db.session.add(e)
            db.session.flush()
            e.code = f"EMP-{e.id:03d}"
            S.log("Created employee", "employee", e.id, f"{e.full_name}, {e.position}")
            db.session.commit()
            flash(f"{e.full_name} added.", "ok")
            return redirect(url_for("hr.employee_detail", eid=e.id))
    return render_template("form.html", title="New employee", fields=fields, obj=e, errors=errors,
                           cancel=url_for("hr.employees"))


@bp.route("/employees/<int:eid>/edit", methods=["GET", "POST"])
def employee_edit(eid):
    e = get_or_404(Employee, eid)
    fields = employee_fields()
    errors = {}
    if request.method == "POST":
        old_salary = e.base_salary
        errors = bind_form(fields, e)
        if not errors:
            detail = e.full_name
            if e.base_salary != old_salary:
                detail += f": salary ${old_salary:,.0f} → ${e.base_salary:,.0f}"
            S.log("Edited employee", "employee", e.id, detail)
            db.session.commit()
            flash("Employee saved.", "ok")
            return redirect(url_for("hr.employee_detail", eid=e.id))
        db.session.rollback()
    return render_template("form.html", title=f"Edit {e.full_name}", fields=fields, obj=e, errors=errors,
                           cancel=url_for("hr.employee_detail", eid=e.id))


@bp.route("/employees/<int:eid>")
def employee_detail(eid):
    e = get_or_404(Employee, eid)
    slips = (Payslip.query.join(PayrollRun).filter(Payslip.employee_id == e.id)
             .order_by(PayrollRun.period.desc()).all())
    tenure_years = (today() - e.hire_date).days / 365.25 if e.hire_date else 0
    return render_template("employee_detail.html", e=e, slips=slips, tenure=tenure_years)


# --------------------------------------------------------------------------- payroll

@bp.route("/payroll")
def payroll():
    runs = PayrollRun.query.order_by(PayrollRun.period.desc()).all()
    T = today()
    existing = {r.period for r in runs}
    options = []
    y, m = T.year, T.month
    for _ in range(4):
        key = f"{y:04d}-{m:02d}"
        if key not in existing:
            options.append(key)
        m += 1
        if m > 12:
            y, m = y + 1, 1
    cfg = S.payroll_config()
    return render_template("payroll.html", runs=runs, options=options, cfg=cfg)


@bp.post("/payroll/new")
def payroll_new():
    period = request.form.get("period", "")
    try:
        y, m = (int(x) for x in period.split("-"))
    except ValueError:
        flash("Choose a month.", "error")
        return redirect(url_for("hr.payroll"))
    ok, r = run(S.create_payroll_run, y, m)
    if ok:
        flash(f"Payroll for {period} created as a draft — review hours and commissions, then approve.", "ok")
        return redirect(url_for("hr.run_detail", rid=r.id))
    return redirect(url_for("hr.payroll"))


@bp.route("/payroll/<int:rid>", methods=["GET", "POST"])
def run_detail(rid):
    r = get_or_404(PayrollRun, rid)
    if request.method == "POST":
        if r.status != "Draft":
            flash("Only draft runs can be edited.", "error")
        else:
            for s in r.slips:
                s.days = min(max(to_float(request.form.get(f"days_{s.id}"), s.days), 0), 30)
                s.overtime_hours = max(to_float(request.form.get(f"ot_{s.id}"), s.overtime_hours), 0)
                s.commission = max(to_float(request.form.get(f"com_{s.id}"), s.commission), 0)
                s.other_deductions = max(to_float(request.form.get(f"ded_{s.id}"), s.other_deductions), 0)
            S.recalc_run(r)
            S.log("Edited payroll", "payroll_run", r.id, f"{r.period}: net ${r.total_net:,.0f}")
            db.session.commit()
            flash("Payroll recalculated.", "ok")
        return redirect(url_for("hr.run_detail", rid=rid))
    slips = sorted(r.slips, key=lambda s: (s.employee.department, s.employee.last_name))
    totals = {k: sum(getattr(s, k) or 0 for s in r.slips) for k in (
        "salary_earned", "transport", "overtime_pay", "commission", "gross", "health_emp", "pension_emp", "solidarity",
        "other_deductions", "net", "health_er", "pension_er", "arl", "ccf", "icbf", "sena", "prima", "cesantias",
        "int_cesantias", "vacaciones", "employer_cost")}
    by_dept = {}
    for s in r.slips:
        d = by_dept.setdefault(s.employee.department, dict(n=0, gross=0, cost=0))
        d["n"] += 1
        d["gross"] += s.gross
        d["cost"] += s.employer_cost
    return render_template("payroll_run.html", r=r, slips=slips, totals=totals,
                           by_dept=sorted(by_dept.items(), key=lambda kv: -kv[1]["cost"]))


@bp.post("/payroll/<int:rid>/approve")
def run_approve(rid):
    r = get_or_404(PayrollRun, rid)
    run(S.approve_run, r, success=f"Payroll {r.period} approved.")
    return redirect(url_for("hr.run_detail", rid=rid))


@bp.post("/payroll/<int:rid>/reopen")
def run_reopen(rid):
    r = get_or_404(PayrollRun, rid)
    run(S.reopen_run, r, success=f"Payroll {r.period} reopened for changes.")
    return redirect(url_for("hr.run_detail", rid=rid))


@bp.post("/payroll/<int:rid>/pay")
def run_pay(rid):
    r = get_or_404(PayrollRun, rid)
    run(S.pay_run, r, success=f"Payroll {r.period} marked as paid.")
    return redirect(url_for("hr.run_detail", rid=rid))


@bp.post("/payroll/<int:rid>/delete")
def run_delete(rid):
    r = get_or_404(PayrollRun, rid)
    if r.status != "Draft":
        flash("Only draft runs can be deleted.", "error")
        return redirect(url_for("hr.run_detail", rid=rid))
    S.log("Deleted payroll draft", "payroll_run", r.id, r.period)
    db.session.delete(r)
    db.session.commit()
    flash("Draft deleted.", "ok")
    return redirect(url_for("hr.payroll"))


@bp.route("/payroll/<int:rid>/bank.csv")
def run_bank_file(rid):
    r = get_or_404(PayrollRun, rid)
    rows = [(s.employee.code, s.employee.full_name, s.employee.doc_id, s.employee.bank, s.employee.bank_account,
             round(s.net)) for s in sorted(r.slips, key=lambda s: s.employee.last_name)]
    return csv_response(f"payroll-{r.period}-bank.csv", ["Code", "Name", "Cédula", "Bank", "Account", "Net pay"], rows)


@bp.route("/payroll/<int:rid>/pila.csv")
def run_pila_file(rid):
    r = get_or_404(PayrollRun, rid)
    rows = [(s.employee.code, s.employee.full_name, s.employee.doc_id, s.employee.eps, s.employee.pension_fund,
             s.employee.arl_class, round(s.ibc), round(s.health_emp + s.health_er), round(s.pension_emp + s.pension_er),
             round(s.solidarity), round(s.arl), round(s.ccf), round(s.icbf), round(s.sena))
            for s in sorted(r.slips, key=lambda s: s.employee.last_name)]
    return csv_response(f"payroll-{r.period}-social-security.csv",
                        ["Code", "Name", "Cédula", "EPS", "Pension fund", "ARL class", "IBC", "Health", "Pension",
                         "Solidarity fund", "ARL", "CCF", "ICBF", "SENA"], rows)


@bp.route("/payroll/<int:rid>/slip/<int:sid>")
def payslip(rid, sid):
    s = get_or_404(Payslip, sid)
    if s.run_id != rid:
        return redirect(url_for("hr.payslip", rid=s.run_id, sid=sid))
    return render_template("payslip.html", s=s, r=s.run, e=s.employee, company=S.get_setting("company_name"),
                           nit=S.get_setting("company_nit"))


@bp.route("/payroll/settings", methods=["GET", "POST"])
def payroll_settings():
    keys = [("smmlv", "Minimum monthly wage — SMMLV (COP)"),
            ("transport_allowance", "Transport allowance (COP / month)"),
            ("monthly_hours", "Ordinary hours per month (hourly-rate divisor)"),
            ("overtime_surcharge", "Daytime overtime surcharge (%)"),
            ("commission_rate", "Sales commission (% of delivered sales ex-IVA)")]
    if request.method == "POST":
        for k, _ in keys:
            v = to_float(request.form.get(k), -1)
            if v < 0:
                flash(f"Invalid value for {k}.", "error")
                return redirect(url_for("hr.payroll_settings"))
            S.set_setting(k, f"{v:g}")
        S.log("Changed payroll settings", "setting", None, ", ".join(f"{k}={request.form.get(k)}" for k, _ in keys))
        db.session.commit()
        flash("Payroll settings saved. Draft runs pick them up the next time they're recalculated.", "ok")
        return redirect(url_for("hr.payroll"))
    return render_template("payroll_settings.html", keys=keys, values={k: S.get_setting(k) for k, _ in keys})
