"""Database models for the ALTEK ERP."""
from datetime import datetime, timedelta, timezone

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

# Colombia is UTC-5 all year (no daylight saving), so a fixed offset is exact.
COT = timezone(timedelta(hours=-5))


def now():
    return datetime.now(COT).replace(tzinfo=None, microsecond=0)


def today():
    return now().date()


# --------------------------------------------------------------------------- users & system

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(60), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(30), nullable=False, default="sales")
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=now)
    last_login = db.Column(db.DateTime)


class Setting(db.Model):
    key = db.Column(db.String(60), primary_key=True)
    value = db.Column(db.String(255))


class Sequence(db.Model):
    name = db.Column(db.String(30), primary_key=True)
    value = db.Column(db.Integer, default=0)


class ActivityLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    at = db.Column(db.DateTime, default=now, index=True)
    user_name = db.Column(db.String(120))
    action = db.Column(db.String(60))
    entity = db.Column(db.String(40))
    entity_id = db.Column(db.Integer)
    detail = db.Column(db.String(400))


# --------------------------------------------------------------------------- master data

class Location(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(10), unique=True)
    name = db.Column(db.String(80))
    kind = db.Column(db.String(20))  # plant | showroom
    city = db.Column(db.String(60))
    address = db.Column(db.String(160))
    phone = db.Column(db.String(30))


class Supplier(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    nit = db.Column(db.String(30))
    category = db.Column(db.String(40))
    contact_name = db.Column(db.String(80))
    email = db.Column(db.String(120))
    phone = db.Column(db.String(30))
    city = db.Column(db.String(60))
    country = db.Column(db.String(40), default="Colombia")
    payment_terms = db.Column(db.Integer, default=30)
    notes = db.Column(db.Text)
    active = db.Column(db.Boolean, default=True)


class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    sku = db.Column(db.String(30), unique=True, nullable=False)
    name = db.Column(db.String(140), nullable=False)
    kind = db.Column(db.String(10), nullable=False, default="finished")  # finished | raw
    line = db.Column(db.String(30))  # Outdoor, Indoor, House & Pergola, Infinity
    category = db.Column(db.String(60))
    uom = db.Column(db.String(15), default="und")
    unit_cost = db.Column(db.Float, default=0)
    price = db.Column(db.Float, default=0)
    reorder_point = db.Column(db.Float, default=0)
    made_to_order = db.Column(db.Boolean, default=False)
    lead_time_days = db.Column(db.Integer, default=10)
    supplier_id = db.Column(db.Integer, db.ForeignKey("supplier.id"))
    description = db.Column(db.Text)
    image_url = db.Column(db.String(300))
    active = db.Column(db.Boolean, default=True)

    supplier = db.relationship("Supplier")
    bom_lines = db.relationship(
        "BomLine", foreign_keys="BomLine.product_id", cascade="all, delete-orphan",
        back_populates="product",
    )
    stock_levels = db.relationship("StockLevel", back_populates="product")

    @property
    def on_hand(self):
        return sum(s.qty for s in self.stock_levels)

    @property
    def photo(self):
        from .photos import photo_for
        return photo_for(self)

    @property
    def margin_pct(self):
        if not self.price:
            return None
        return (self.price - self.unit_cost) / self.price * 100


class BomLine(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False)
    component_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False)
    qty = db.Column(db.Float, nullable=False)

    product = db.relationship("Product", foreign_keys=[product_id], back_populates="bom_lines")
    component = db.relationship("Product", foreign_keys=[component_id])


class StockLevel(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False)
    location_id = db.Column(db.Integer, db.ForeignKey("location.id"), nullable=False)
    qty = db.Column(db.Float, default=0)
    __table_args__ = (db.UniqueConstraint("product_id", "location_id"),)

    product = db.relationship("Product", back_populates="stock_levels")
    location = db.relationship("Location")


class StockMovement(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    at = db.Column(db.DateTime, default=now, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False)
    location_id = db.Column(db.Integer, db.ForeignKey("location.id"), nullable=False)
    qty = db.Column(db.Float, nullable=False)
    kind = db.Column(db.String(30))
    reference = db.Column(db.String(40))
    lot = db.Column(db.String(40))
    unit_cost = db.Column(db.Float)
    user_name = db.Column(db.String(120))
    note = db.Column(db.String(200))

    product = db.relationship("Product")
    location = db.relationship("Location")


# --------------------------------------------------------------------------- sales

class Customer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), unique=True)
    name = db.Column(db.String(140), nullable=False)
    ctype = db.Column(db.String(40))
    id_type = db.Column(db.String(10), default="CC")
    id_number = db.Column(db.String(30))
    contact_name = db.Column(db.String(100))
    email = db.Column(db.String(120))
    phone = db.Column(db.String(30))
    city = db.Column(db.String(60))
    address = db.Column(db.String(160))
    location_id = db.Column(db.Integer, db.ForeignKey("location.id"))
    credit_limit = db.Column(db.Float, default=0)
    payment_terms = db.Column(db.Integer, default=0)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=now)
    active = db.Column(db.Boolean, default=True)

    location = db.relationship("Location")
    orders = db.relationship("SalesOrder", back_populates="customer")


class Employee(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), unique=True)
    first_name = db.Column(db.String(60), nullable=False)
    last_name = db.Column(db.String(60), nullable=False)
    doc_id = db.Column(db.String(20))
    position = db.Column(db.String(80))
    department = db.Column(db.String(40))
    location_id = db.Column(db.Integer, db.ForeignKey("location.id"))
    hire_date = db.Column(db.Date)
    contract_type = db.Column(db.String(30), default="Indefinido")
    base_salary = db.Column(db.Float, default=0)
    arl_class = db.Column(db.Integer, default=1)
    eps = db.Column(db.String(40))
    pension_fund = db.Column(db.String(40))
    bank = db.Column(db.String(40))
    bank_account = db.Column(db.String(30))
    email = db.Column(db.String(120))
    phone = db.Column(db.String(30))
    status = db.Column(db.String(15), default="Active")

    location = db.relationship("Location")

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"


class SalesOrder(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(20), unique=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False)
    location_id = db.Column(db.Integer, db.ForeignKey("location.id"))
    channel = db.Column(db.String(30), default="Showroom")
    sales_rep_id = db.Column(db.Integer, db.ForeignKey("employee.id"))
    status = db.Column(db.String(20), default="Quote", index=True)
    order_date = db.Column(db.Date, index=True)
    confirmed_at = db.Column(db.Date)
    promised_date = db.Column(db.Date)
    delivered_at = db.Column(db.Date, index=True)
    installation = db.Column(db.Boolean, default=False)
    install_address = db.Column(db.String(200))
    notes = db.Column(db.Text)
    subtotal = db.Column(db.Float, default=0)
    iva = db.Column(db.Float, default=0)
    total = db.Column(db.Float, default=0)
    invoice_number = db.Column(db.String(20))
    invoice_date = db.Column(db.Date)
    due_date = db.Column(db.Date)
    cancel_reason = db.Column(db.String(200))
    created_by = db.Column(db.String(120))
    created_at = db.Column(db.DateTime, default=now)

    customer = db.relationship("Customer", back_populates="orders")
    location = db.relationship("Location")
    sales_rep = db.relationship("Employee")
    lines = db.relationship("SalesOrderLine", back_populates="order", cascade="all, delete-orphan")
    payments = db.relationship("Payment", back_populates="order", cascade="all, delete-orphan")
    production_orders = db.relationship("ProductionOrder", back_populates="sales_order")

    @property
    def amount_paid(self):
        return sum(p.amount for p in self.payments)

    @property
    def balance(self):
        if self.status == "Cancelled":
            return 0
        return round(self.total - self.amount_paid, 2)

    @property
    def payment_status(self):
        if self.status in ("Quote", "Cancelled"):
            return "—"
        paid = self.amount_paid
        if paid <= 0:
            return "Unpaid"
        if paid + 0.5 >= self.total:
            return "Paid"
        return "Partial"


class SalesOrderLine(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("sales_order.id"), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False)
    qty = db.Column(db.Float, nullable=False)
    unit_price = db.Column(db.Float, nullable=False)
    discount_pct = db.Column(db.Float, default=0)
    unit_cost = db.Column(db.Float, default=0)
    from_stock_qty = db.Column(db.Float, default=0)
    to_produce_qty = db.Column(db.Float, default=0)

    order = db.relationship("SalesOrder", back_populates="lines")
    product = db.relationship("Product")

    @property
    def line_total(self):
        return round(self.qty * self.unit_price * (1 - (self.discount_pct or 0) / 100), 2)


class Payment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("sales_order.id"), nullable=False)
    at = db.Column(db.Date, index=True)
    amount = db.Column(db.Float, nullable=False)
    method = db.Column(db.String(30))
    reference = db.Column(db.String(60))
    user_name = db.Column(db.String(120))

    order = db.relationship("SalesOrder", back_populates="payments")


# --------------------------------------------------------------------------- production

class ProductionOrder(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(20), unique=True)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False)
    qty = db.Column(db.Float, nullable=False)
    sales_order_id = db.Column(db.Integer, db.ForeignKey("sales_order.id"))
    status = db.Column(db.String(20), default="Planned", index=True)
    stage = db.Column(db.String(40))
    planned_start = db.Column(db.Date)
    due_date = db.Column(db.Date)
    started_at = db.Column(db.DateTime)
    completed_at = db.Column(db.DateTime)
    lot_code = db.Column(db.String(30))
    material_cost = db.Column(db.Float, default=0)
    notes = db.Column(db.Text)
    created_by = db.Column(db.String(120))
    created_at = db.Column(db.DateTime, default=now)

    product = db.relationship("Product")
    sales_order = db.relationship("SalesOrder", back_populates="production_orders")


# --------------------------------------------------------------------------- purchasing

class PurchaseOrder(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(20), unique=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey("supplier.id"), nullable=False)
    location_id = db.Column(db.Integer, db.ForeignKey("location.id"))
    status = db.Column(db.String(20), default="Draft", index=True)
    order_date = db.Column(db.Date)
    expected_date = db.Column(db.Date)
    received_date = db.Column(db.Date)
    due_date = db.Column(db.Date)
    notes = db.Column(db.Text)
    total = db.Column(db.Float, default=0)
    created_by = db.Column(db.String(120))
    created_at = db.Column(db.DateTime, default=now)

    supplier = db.relationship("Supplier")
    location = db.relationship("Location")
    lines = db.relationship("PurchaseOrderLine", back_populates="po", cascade="all, delete-orphan")
    payments = db.relationship("SupplierPayment", back_populates="po", cascade="all, delete-orphan")

    @property
    def amount_paid(self):
        return sum(p.amount for p in self.payments)

    @property
    def received_value(self):
        return sum(l.received_qty * l.unit_cost for l in self.lines)

    @property
    def balance(self):
        if self.status in ("Draft", "Cancelled"):
            return 0
        return round(self.received_value * 1.19 - self.amount_paid, 2)


class PurchaseOrderLine(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    po_id = db.Column(db.Integer, db.ForeignKey("purchase_order.id"), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False)
    qty = db.Column(db.Float, nullable=False)
    unit_cost = db.Column(db.Float, nullable=False)
    received_qty = db.Column(db.Float, default=0)

    po = db.relationship("PurchaseOrder", back_populates="lines")
    product = db.relationship("Product")

    @property
    def remaining(self):
        return max(self.qty - (self.received_qty or 0), 0)


class SupplierPayment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    po_id = db.Column(db.Integer, db.ForeignKey("purchase_order.id"), nullable=False)
    at = db.Column(db.Date)
    amount = db.Column(db.Float, nullable=False)
    method = db.Column(db.String(30))
    reference = db.Column(db.String(60))
    user_name = db.Column(db.String(120))

    po = db.relationship("PurchaseOrder", back_populates="payments")


# --------------------------------------------------------------------------- finance & payroll

class Expense(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    at = db.Column(db.Date, index=True)
    category = db.Column(db.String(40))
    location_id = db.Column(db.Integer, db.ForeignKey("location.id"))
    description = db.Column(db.String(200))
    vendor = db.Column(db.String(120))
    amount = db.Column(db.Float, nullable=False)
    user_name = db.Column(db.String(120))

    location = db.relationship("Location")


class PayrollRun(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    period = db.Column(db.String(7), unique=True)  # YYYY-MM
    period_start = db.Column(db.Date)
    period_end = db.Column(db.Date)
    status = db.Column(db.String(15), default="Draft")
    created_at = db.Column(db.DateTime, default=now)
    approved_at = db.Column(db.DateTime)
    paid_at = db.Column(db.DateTime)
    user_name = db.Column(db.String(120))
    total_gross = db.Column(db.Float, default=0)
    total_net = db.Column(db.Float, default=0)
    total_employer_cost = db.Column(db.Float, default=0)

    slips = db.relationship("Payslip", back_populates="run", cascade="all, delete-orphan")


class Payslip(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.Integer, db.ForeignKey("payroll_run.id"), nullable=False)
    employee_id = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=False)
    base_salary = db.Column(db.Float, default=0)
    days = db.Column(db.Float, default=30)
    overtime_hours = db.Column(db.Float, default=0)
    commission = db.Column(db.Float, default=0)
    other_deductions = db.Column(db.Float, default=0)
    salary_earned = db.Column(db.Float, default=0)
    transport = db.Column(db.Float, default=0)
    overtime_pay = db.Column(db.Float, default=0)
    gross = db.Column(db.Float, default=0)
    ibc = db.Column(db.Float, default=0)
    health_emp = db.Column(db.Float, default=0)
    pension_emp = db.Column(db.Float, default=0)
    solidarity = db.Column(db.Float, default=0)
    net = db.Column(db.Float, default=0)
    health_er = db.Column(db.Float, default=0)
    pension_er = db.Column(db.Float, default=0)
    arl = db.Column(db.Float, default=0)
    ccf = db.Column(db.Float, default=0)
    icbf = db.Column(db.Float, default=0)
    sena = db.Column(db.Float, default=0)
    prima = db.Column(db.Float, default=0)
    cesantias = db.Column(db.Float, default=0)
    int_cesantias = db.Column(db.Float, default=0)
    vacaciones = db.Column(db.Float, default=0)
    employer_cost = db.Column(db.Float, default=0)

    run = db.relationship("PayrollRun", back_populates="slips")
    employee = db.relationship("Employee")

    @property
    def total_deductions(self):
        return self.health_emp + self.pension_emp + self.solidarity + (self.other_deductions or 0)
