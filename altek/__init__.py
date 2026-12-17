"""ALTEK ERP — Flask application factory."""
import os
import secrets
from datetime import timedelta

from flask import Flask, abort, g, make_response, redirect, render_template, request, session, url_for

from .i18n import LANGS, _, get_lang
from .models import User, db
from .ui import register_filters

ROLES = {
    "admin": "Administrator",
    "manager": "General manager",
    "sales": "Sales advisor",
    "production": "Production",
    "warehouse": "Warehouse & purchasing",
    "hr": "HR & payroll",
    "finance": "Finance",
}

# blueprint name -> roles allowed in
ACCESS = {
    "sales": {"admin", "manager", "sales", "finance"},
    "inventory": {"admin", "manager", "sales", "production", "warehouse", "finance"},
    "production": {"admin", "manager", "production", "warehouse"},
    "purchasing": {"admin", "manager", "warehouse", "finance"},
    "hr": {"admin", "manager", "hr"},
    "finance": {"admin", "manager", "finance"},
    "reports": {"admin", "manager", "finance", "sales"},
    "admin": {"admin"},
}

PUBLIC_ENDPOINTS = {"auth.login", "static", "health", "set_lang"}


def can(module):
    user = getattr(g, "user", None)
    if user is None:
        return False
    allowed = ACCESS.get(module)
    return allowed is None or user.role in allowed


def _secret_key(app):
    env = os.environ.get("SECRET_KEY")
    if env:
        return env
    path = os.path.join(app.instance_path, "secret_key")
    if os.path.exists(path):
        with open(path) as fh:
            return fh.read().strip()
    key = secrets.token_hex(32)
    with open(path, "w") as fh:
        fh.write(key)
    return key


def _add_missing_columns():
    """Tiny forward-only migration for columns added after a database was created."""
    from sqlalchemy import inspect, text
    wanted = {"product": {"image_url": "VARCHAR(300)"}}
    insp = inspect(db.engine)
    with db.engine.begin() as conn:
        for table, cols in wanted.items():
            have = {c["name"] for c in insp.get_columns(table)}
            for name, ddl in cols.items():
                if name not in have:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)

    db_url = os.environ.get("DATABASE_URL", "")
    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql://", 1)
    if not db_url:
        db_url = "sqlite:///" + os.path.join(app.instance_path, "altek.db")

    app.config.update(
        SECRET_KEY=_secret_key(app),
        SQLALCHEMY_DATABASE_URI=db_url,
        SQLALCHEMY_ENGINE_OPTIONS={"pool_pre_ping": True},
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=bool(os.environ.get("RENDER")),
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        SEED_DEMO_DATA=os.environ.get("SEED_DEMO_DATA", "1") != "0",
    )
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    register_filters(app)

    from .views import admin, auth, dashboard, finance, hr, inventory, production, purchasing, reports, sales
    for mod in (auth, dashboard, sales, inventory, production, purchasing, hr, finance, reports, admin):
        app.register_blueprint(mod.bp)

    @app.get("/healthz")
    def health():
        return {"ok": True}

    @app.get("/lang/<code>")
    def set_lang(code):
        target = request.args.get("next") or request.referrer or "/"
        if not target.startswith("/") or target.startswith("//"):
            from urllib.parse import urlparse
            parts = urlparse(target)
            target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        resp = make_response(redirect(target))
        if code in LANGS:
            resp.set_cookie("lang", code, max_age=365 * 24 * 3600, samesite="Lax", httponly=True,
                            secure=bool(os.environ.get("RENDER")))
        return resp

    @app.before_request
    def load_user_and_guard():
        g.user = None
        uid = session.get("uid")
        if uid:
            user = db.session.get(User, uid)
            if user and user.active:
                g.user = user
            else:
                session.clear()
        if request.endpoint in PUBLIC_ENDPOINTS or request.endpoint is None:
            pass
        elif g.user is None:
            return redirect(url_for("auth.login", next=request.full_path if request.query_string else request.path))
        if request.method == "POST":
            token = session.get("csrf")
            if not token or request.form.get("csrf_token") != token:
                abort(400, "Your form expired. Go back, reload the page and try again.")  # translated in the 400 handler
        if g.user is not None and request.blueprints:
            module = request.blueprints[0]
            if module in ACCESS and not can(module):
                abort(403)

    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return session["csrf"]

    ENTITY_URLS = {
        "sales_order": ("sales.order_detail", "oid"), "customer": ("sales.customer_detail", "cid"),
        "production_order": ("production.detail", "pid"), "purchase_order": ("purchasing.po_detail", "pid"),
        "supplier": ("purchasing.supplier_detail", "sid"), "product": ("inventory.product_detail", "pid"),
        "employee": ("hr.employee_detail", "eid"), "payroll_run": ("hr.run_detail", "rid"),
        "expense": ("finance.expense_edit", "xid"),
    }

    def entity_url(entity, eid):
        target = ENTITY_URLS.get(entity)
        if not target or not eid:
            return None
        return url_for(target[0], **{target[1]: eid})

    @app.context_processor
    def inject():
        from .models import now
        return dict(csrf_token=csrf_token, can=can, ROLES=ROLES, entity_url=entity_url, now_hour=now().hour,
                    lang=get_lang())

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("error.html", code=403, title=_("No access"),
                               message=_("Your role doesn't include this part of the ERP. Ask an administrator if you need it.")), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("error.html", code=404, title=_("Not found"),
                               message=_("That page or record doesn't exist.")), 404

    @app.errorhandler(400)
    def bad_request(e):
        return render_template("error.html", code=400, title=_("Something was off with that request"),
                               message=_(getattr(e, "description", "") or "")), 400

    with app.app_context():
        db.create_all()
        _add_missing_columns()
        from .seed import ensure_admin, seed_if_empty
        if app.config["SEED_DEMO_DATA"]:
            seed_if_empty()
        ensure_admin()

    return app
