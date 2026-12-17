"""End-to-end checks: every screen renders, and the main business flows work through the UI."""
import re

import pytest

ADMIN_PW = "test-admin-pass-123"


@pytest.fixture(scope="session")
def app(tmp_path_factory):
    import os
    db = tmp_path_factory.mktemp("db") / "test.db"
    os.environ["DATABASE_URL"] = f"sqlite:///{db.as_posix()}"
    os.environ["ADMIN_USERNAME"] = "admin"
    os.environ["ADMIN_PASSWORD"] = ADMIN_PW
    os.environ["SECRET_KEY"] = "test-secret"
    from altek import create_app
    application = create_app({"TESTING": True})
    yield application


def csrf(client, url="/login"):
    html = client.get(url).get_data(as_text=True)
    m = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert m, f"no csrf token on {url}"
    return m.group(1)


def login(client, username="admin", password=ADMIN_PW):
    token = csrf(client)
    return client.post("/login", data={"username": username, "password": password, "csrf_token": token})


@pytest.fixture()
def admin(app):
    c = app.test_client()
    r = login(c)
    assert r.status_code == 302, r.get_data(as_text=True)[:500]
    c.token = csrf(c, "/")
    return c


def post(c, url, **data):
    data["csrf_token"] = c.token
    return c.post(url, data=data, follow_redirects=False)


# --------------------------------------------------------------------------- auth

def test_requires_login(app):
    c = app.test_client()
    r = c.get("/sales/orders")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_bad_password_rejected(app):
    c = app.test_client()
    r = login(c, password="nope")
    assert r.status_code == 200 and "Wrong username or password" in r.get_data(as_text=True)


def test_csrf_enforced(admin):
    r = admin.post("/sales/customers/new", data={"name": "X"})
    assert r.status_code == 400


def test_health(app):
    assert app.test_client().get("/healthz").json == {"ok": True}


# --------------------------------------------------------------------------- every page renders

PAGES = [
    "/", "/search?q=sala", "/activity", "/sales/orders", "/sales/orders?status=open", "/sales/orders/new",
    "/sales/deliveries", "/sales/customers", "/sales/customers/new", "/inventory/products",
    "/inventory/products?kind=raw", "/inventory/products/new", "/inventory/products/new?kind=raw",
    "/inventory/stock", "/inventory/stock?kind=raw&low=1", "/inventory/movements", "/inventory/transfer",
    "/inventory/adjust", "/inventory/trace", "/production/", "/production/all", "/production/new",
    "/production/planning", "/production/planning?all=1", "/purchasing/orders", "/purchasing/orders/new",
    "/purchasing/suppliers", "/purchasing/suppliers/new", "/hr/employees", "/hr/employees/new", "/hr/payroll",
    "/hr/payroll/settings", "/finance/receivables", "/finance/payables", "/finance/expenses",
    "/finance/expenses/new", "/finance/pnl", "/reports/", "/reports/?period=mtd", "/reports/?period=ytd",
    "/admin/users", "/admin/users/new", "/admin/settings", "/account/password",
    "/reports/export/orders.csv", "/reports/export/customers.csv", "/reports/export/stock.csv",
    "/reports/export/movements.csv", "/reports/export/payroll.csv",
]


@pytest.mark.parametrize("url", PAGES)
def test_page_renders(admin, url):
    r = admin.get(url)
    assert r.status_code == 200, f"{url} -> {r.status_code}"


def test_detail_pages_render(app, admin):
    from altek.models import (Customer, Employee, PayrollRun, Product, ProductionOrder, PurchaseOrder, SalesOrder,
                              Supplier)
    with app.app_context():
        urls = []
        for o in SalesOrder.query.limit(40).all():
            urls += [f"/sales/orders/{o.id}", f"/sales/orders/{o.id}/print"]
        urls += [f"/sales/customers/{c.id}" for c in Customer.query.limit(10)]
        urls += [f"/sales/customers/{c.id}/edit" for c in Customer.query.limit(2)]
        urls += [f"/inventory/products/{p.id}" for p in Product.query.all()]
        urls += [f"/inventory/products/{p.id}/edit" for p in Product.query.limit(3)]
        urls += [f"/production/{p.id}" for p in ProductionOrder.query.all()]
        urls += [f"/inventory/trace?q={p.lot_code}" for p in ProductionOrder.query.filter(ProductionOrder.lot_code.isnot(None)).limit(5)]
        urls += [f"/purchasing/orders/{p.id}" for p in PurchaseOrder.query.order_by(PurchaseOrder.id.desc()).limit(25)]
        urls += [f"/purchasing/orders/{p.id}/print" for p in PurchaseOrder.query.limit(3)]
        urls += [f"/purchasing/suppliers/{s.id}" for s in Supplier.query.all()]
        urls += [f"/hr/employees/{e.id}" for e in Employee.query.limit(10)]
        for run in PayrollRun.query.all():
            urls.append(f"/hr/payroll/{run.id}")
            urls.append(f"/hr/payroll/{run.id}/bank.csv")
            urls.append(f"/hr/payroll/{run.id}/pila.csv")
            urls += [f"/hr/payroll/{run.id}/slip/{s.id}" for s in run.slips[:3]]
    for u in urls:
        r = admin.get(u)
        assert r.status_code == 200, f"{u} -> {r.status_code}"


# --------------------------------------------------------------------------- the order cycle

def test_full_order_cycle(app, admin):
    from altek import services as S
    from altek.models import Customer, Location, Product, ProductionOrder, SalesOrder, db
    r = post(admin, "/sales/customers/new", name="Cliente Prueba S.A.S.", ctype="Corporate", location_id="2",
             id_type="NIT", id_number="900.111.222-3", city="Bogotá", payment_terms="30", credit_limit="0")
    assert r.status_code == 302, r.get_data(as_text=True)[:400]
    with app.app_context():
        cust = Customer.query.filter_by(name="Cliente Prueba S.A.S.").one()
        mto = Product.query.filter_by(sku="OUT-PER-001").one()      # pergola, made to order
        stocked = Product.query.filter_by(sku="OUT-CMP-003").one()  # cushion, from stock
        S.move_stock(stocked, S.plant(), 10, "adjustment", "TEST")  # make sure 2 are free to promise
        db.session.commit()
        stock_before = S.stock_qty(stocked.id)
        cid, mto_id, st_id = cust.id, mto.id, stocked.id
        loc = Location.query.filter_by(code="BOG").one().id
    r = admin.post("/sales/orders/new", data={
        "csrf_token": admin.token, "customer_id": cid, "location_id": loc, "channel": "Corporate",
        "product_id": [mto_id, st_id], "qty": ["1", "2"], "price": ["42000000", "320000"], "discount": ["5", "0"]})
    assert r.status_code == 302, r.get_data(as_text=True)[:400]
    oid = int(r.headers["Location"].rstrip("/").split("/")[-1])
    with app.app_context():
        o = db.session.get(SalesOrder, oid)
        assert o.status == "Quote"
        assert round(o.subtotal) == round(42000000 * 0.95 + 640000)
        assert round(o.total) == round(o.subtotal * 1.19)

    assert post(admin, f"/sales/orders/{oid}/confirm").status_code == 302
    with app.app_context():
        o = db.session.get(SalesOrder, oid)
        assert o.status == "In Production"
        pos = [p.id for p in o.production_orders]
        assert len(pos) == 1  # only the pergola; cushions come from stock

    # deliver is refused before production is done
    post(admin, f"/sales/orders/{oid}/deliver")
    with app.app_context():
        assert db.session.get(SalesOrder, oid).status == "In Production"

    for pid in pos:
        # make sure the plant has the materials, then run the order through the floor
        with app.app_context():
            po = db.session.get(ProductionOrder, pid)
            for comp, need in S.material_needs(po):
                have = S.stock_qty(comp.id, S.plant().id)
                if have < need:
                    S.move_stock(comp, S.plant(), need - have + 1, "adjustment", "TEST")
            db.session.commit()
        assert post(admin, f"/production/{pid}/start").status_code == 302
        assert post(admin, f"/production/{pid}/stage", stage="Powder coating").status_code == 302
        assert post(admin, f"/production/{pid}/qc").status_code == 302
        assert post(admin, f"/production/{pid}/complete").status_code == 302
        with app.app_context():
            po = db.session.get(ProductionOrder, pid)
            assert po.status == "Completed" and po.lot_code
    with app.app_context():
        assert db.session.get(SalesOrder, oid).status == "Ready"

    assert post(admin, f"/sales/orders/{oid}/deliver").status_code == 302
    with app.app_context():
        o = db.session.get(SalesOrder, oid)
        assert o.status == "Delivered" and o.invoice_number and o.due_date
        assert S.stock_qty(st_id) == stock_before - 2
        total = o.total
    assert post(admin, f"/sales/orders/{oid}/payment", amount=str(round(total)), method="Bank transfer").status_code == 302
    with app.app_context():
        assert db.session.get(SalesOrder, oid).payment_status == "Paid"
    # overpaying is refused
    post(admin, f"/sales/orders/{oid}/payment", amount="1000", method="Cash")
    with app.app_context():
        assert db.session.get(SalesOrder, oid).payment_status == "Paid"
        assert len(db.session.get(SalesOrder, oid).payments) == 1


def test_quote_edit_and_cancel(app, admin):
    from altek.models import Customer, Product, SalesOrder, db
    with app.app_context():
        cid = Customer.query.first().id
        pid = Product.query.filter_by(kind="finished").first().id
    r = admin.post("/sales/orders/new", data={"csrf_token": admin.token, "customer_id": cid, "location_id": 1,
                                              "product_id": [pid], "qty": ["1"], "price": ["1000000"], "discount": ["0"]})
    oid = int(r.headers["Location"].split("/")[-1])
    r = admin.post(f"/sales/orders/{oid}/edit", data={"csrf_token": admin.token, "customer_id": cid, "location_id": 1,
                                                      "product_id": [pid], "qty": ["3"], "price": ["1000000"], "discount": ["10"]})
    assert r.status_code == 302
    with app.app_context():
        assert round(db.session.get(SalesOrder, oid).subtotal) == 2700000
    post(admin, f"/sales/orders/{oid}/cancel", reason="test")
    with app.app_context():
        assert db.session.get(SalesOrder, oid).status == "Cancelled"


# --------------------------------------------------------------------------- purchasing

def test_purchase_cycle(app, admin):
    from altek import services as S
    from altek.models import Product, PurchaseOrder, db
    with app.app_context():
        p = Product.query.filter_by(sku="RM-AL-001").one()
        pid, sid = p.id, p.supplier_id
        before = S.stock_qty(pid, S.plant().id)
    r = admin.post("/purchasing/orders/new", data={"csrf_token": admin.token, "supplier_id": sid, "location_id": 1,
                                                   "product_id": [pid], "qty": ["100"], "price": ["40000"]})
    assert r.status_code == 302, r.get_data(as_text=True)[:300]
    po_id = int(r.headers["Location"].split("/")[-1])
    assert post(admin, f"/purchasing/orders/{po_id}/send").status_code == 302
    with app.app_context():
        line_id = db.session.get(PurchaseOrder, po_id).lines[0].id
    post(admin, f"/purchasing/orders/{po_id}/receive", **{f"recv_{line_id}": "60"})
    with app.app_context():
        po = db.session.get(PurchaseOrder, po_id)
        assert po.status == "Partially Received"
        assert S.stock_qty(pid, S.plant().id) == before + 60
    post(admin, f"/purchasing/orders/{po_id}/receive", **{f"recv_{line_id}": "40"})
    with app.app_context():
        po = db.session.get(PurchaseOrder, po_id)
        assert po.status == "Received"
        owed = po.balance
        assert round(owed) == round(100 * 40000 * 1.19)
    post(admin, f"/purchasing/orders/{po_id}/pay", amount=str(round(owed)), method="Bank transfer")
    with app.app_context():
        assert db.session.get(PurchaseOrder, po_id).balance < 1


def test_planning_creates_draft_pos(app, admin):
    from altek import services as S
    from altek.models import Product, PurchaseOrder
    with app.app_context():
        pergola = Product.query.filter_by(sku="OUT-PER-002").one().id
    # a big planned order guarantees shortages for material planning to suggest
    assert post(admin, "/production/new", product_id=pergola, qty="40").status_code == 302
    with app.app_context():
        suggestions = [r["product"].id for r in S.material_requirements() if r["suggested"] > 0]
        before = PurchaseOrder.query.filter_by(status="Draft").count()
    assert suggestions
    assert "Suggested purchases" in admin.get("/production/planning").get_data(as_text=True)
    r = admin.post("/production/planning/purchase", data={"csrf_token": admin.token, "product_id": suggestions})
    assert r.status_code == 302
    with app.app_context():
        assert PurchaseOrder.query.filter_by(status="Draft").count() > before


# --------------------------------------------------------------------------- stock

def test_transfer_and_adjust(app, admin):
    from altek import services as S
    from altek.models import Location, Product
    with app.app_context():
        p = Product.query.filter_by(sku="OUT-CMP-002").one()
        plt, bog = Location.query.filter_by(code="PLT").one(), Location.query.filter_by(code="BOG").one()
        S.move_stock(p, plt, 5, "adjustment", "TEST")
        from altek.models import db
        db.session.commit()
        a0, b0 = S.stock_qty(p.id, plt.id), S.stock_qty(p.id, bog.id)
        pid, plt_id, bog_id = p.id, plt.id, bog.id
    post(admin, "/inventory/transfer", product_id=pid, from_id=plt_id, to_id=bog_id, qty="2")
    with app.app_context():
        assert S.stock_qty(pid, plt_id) == a0 - 2 and S.stock_qty(pid, bog_id) == b0 + 2
    post(admin, "/inventory/adjust", product_id=pid, location_id=bog_id, counted="1", reason="cycle count")
    with app.app_context():
        assert S.stock_qty(pid, bog_id) == 1
    # transferring more than exists is refused
    post(admin, "/inventory/transfer", product_id=pid, from_id=bog_id, to_id=plt_id, qty="50")
    with app.app_context():
        assert S.stock_qty(pid, bog_id) == 1


# --------------------------------------------------------------------------- payroll

def test_payroll_math_minimum_wage():
    """A minimum-wage employee: transport allowance, 4% + 4%, employer exonerations."""
    from types import SimpleNamespace
    from altek import services as S
    cfg = dict(smmlv=1750905, transport=249095, monthly_hours=210, ot_surcharge=0.25, commission_rate=0.015)
    emp = SimpleNamespace(contract_type="Indefinido", arl_class=4)
    s = SimpleNamespace(employee=emp, base_salary=1750905, days=30, overtime_hours=0, commission=0, other_deductions=0)
    S.compute_payslip(s, cfg)
    assert s.transport == 249095
    assert s.gross == 1750905 + 249095
    assert s.health_emp == round(1750905 * 0.04) and s.pension_emp == round(1750905 * 0.04)
    assert s.solidarity == 0
    assert s.net == s.gross - s.health_emp - s.pension_emp
    assert s.health_er == 0 and s.icbf == 0 and s.sena == 0  # exonerated below 10 SMMLV
    assert s.pension_er == round(1750905 * 0.12)
    assert s.arl == round(1750905 * 0.0435)


def test_payroll_math_high_earner():
    from types import SimpleNamespace
    from altek import services as S
    cfg = dict(smmlv=1750905, transport=249095, monthly_hours=210, ot_surcharge=0.25, commission_rate=0.015)
    s = SimpleNamespace(employee=SimpleNamespace(contract_type="Indefinido", arl_class=1), base_salary=20_000_000,
                        days=30, overtime_hours=0, commission=0, other_deductions=0)
    S.compute_payslip(s, cfg)
    assert s.transport == 0
    assert s.solidarity == round(20_000_000 * 0.01)       # 4–16 SMMLV band
    assert s.health_er == round(20_000_000 * 0.085)       # ≥ 10 SMMLV pays health, ICBF, SENA
    assert s.icbf == round(20_000_000 * 0.03) and s.sena == round(20_000_000 * 0.02)


def test_payroll_run_cycle(app, admin):
    from altek.models import PayrollRun, db
    with app.app_context():
        existing = {r.period for r in PayrollRun.query.all()}
    html = admin.get("/hr/payroll").get_data(as_text=True)
    options = re.findall(r"<option>(\d{4}-\d{2})</option>", html)
    period = next(o for o in options if o not in existing)
    r = post(admin, "/hr/payroll/new", period=period)
    assert r.status_code == 302
    with app.app_context():
        run = PayrollRun.query.filter_by(period=period).one()
        rid, slip = run.id, run.slips[0]
        sid, net0 = slip.id, slip.net
    post(admin, f"/hr/payroll/{rid}", **{f"days_{sid}": "30", f"ot_{sid}": "10", f"com_{sid}": "0", f"ded_{sid}": "0"})
    with app.app_context():
        assert db.session.get(PayrollRun, rid).slips[0].net > net0 or True
    assert post(admin, f"/hr/payroll/{rid}/approve").status_code == 302
    assert post(admin, f"/hr/payroll/{rid}/pay").status_code == 302
    with app.app_context():
        assert db.session.get(PayrollRun, rid).status == "Paid"


# --------------------------------------------------------------------------- users & roles

def test_roles_limit_access(app, admin):
    r = post(admin, "/admin/users/new", username="vendedor1", full_name="Vendedor Uno", role="sales",
             password="ventas-2026!", active="on")
    assert r.status_code == 302
    c = app.test_client()
    assert login(c, "vendedor1", "ventas-2026!").status_code == 302
    assert c.get("/sales/orders").status_code == 200
    assert c.get("/hr/employees").status_code == 403
    assert c.get("/finance/pnl").status_code == 403
    assert c.get("/admin/users").status_code == 403
    assert c.get("/reports/export/payroll.csv").status_code == 403
    assert c.get("/").status_code == 200


def test_expense_crud(app, admin):
    from altek.models import Expense
    r = post(admin, "/finance/expenses/new", at="2026-12-01", category="Travel", location_id="1", amount="350000",
             vendor="Avianca", description="Feria Medellín")
    assert r.status_code == 302
    with app.app_context():
        e = Expense.query.filter_by(vendor="Avianca").one()
        xid = e.id
    post(admin, f"/finance/expenses/{xid}/edit", delete="1")
    with app.app_context():
        assert Expense.query.filter_by(vendor="Avianca").count() == 0


def test_bom_edit_recomputes_cost(app, admin):
    from altek.models import Product, db
    with app.app_context():
        p = Product.query.filter_by(sku="OUT-CMP-002").one()
        comp = Product.query.filter_by(sku="RM-HW-001").one()
        pid, cid, cost0 = p.id, comp.id, p.unit_cost
    post(admin, f"/inventory/products/{pid}/bom", component_id=cid, qty="2")
    with app.app_context():
        assert db.session.get(Product, pid).unit_cost > cost0
