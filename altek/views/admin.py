from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import generate_password_hash

from .. import ROLES
from .. import services as S
from ..i18n import _
from ..models import User, db
from .common import get_or_404

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/users")
def users():
    return render_template("users.html", users=User.query.order_by(User.active.desc(), User.full_name).all())


@bp.route("/users/new", methods=["GET", "POST"])
@bp.route("/users/<int:uid>", methods=["GET", "POST"])
def user_form(uid=None):
    user = get_or_404(User, uid) if uid else None
    errors = {}
    form = request.form
    if request.method == "POST":
        username = form.get("username", "").strip()
        full_name = form.get("full_name", "").strip()
        role = form.get("role")
        password = form.get("password", "")
        active = bool(form.get("active"))
        if not username:
            errors["username"] = _("Required")
        elif User.query.filter(User.username.ilike(username), User.id != (uid or 0)).first():
            errors["username"] = _("That username is taken.")
        if not full_name:
            errors["full_name"] = _("Required")
        if role not in ROLES:
            errors["role"] = _("Choose a role")
        if (not user or password) and len(password) < 8:
            errors["password"] = _("Use at least 8 characters.")
        if user and user.id == g.user.id and (role != "admin" or not active):
            errors["role"] = _("You can't remove your own administrator access.")
        if not errors:
            if user is None:
                user = User(username=username, full_name=full_name, role=role, active=active,
                            password_hash=generate_password_hash(password))
                db.session.add(user)
                db.session.flush()
                S.log("Created user", "user", user.id, f"{username} ({ROLES[role]})")
                flash(_("User {username} created. Share the password with them privately.", username=username), "ok")
            else:
                user.username, user.full_name, user.role, user.active = username, full_name, role, active
                if password:
                    user.password_hash = generate_password_hash(password)
                S.log("Edited user", "user", user.id, f"{username} ({ROLES[role]}){' — password reset' if password else ''}")
                flash(_("User saved."), "ok")
            db.session.commit()
            return redirect(url_for("admin.users"))
    return render_template("user_form.html", user=user, errors=errors, roles=ROLES)


@bp.route("/settings", methods=["GET", "POST"])
def settings():
    keys = [("company_name", _("Company name")), ("company_nit", _("Company NIT"))]
    if request.method == "POST":
        for k, _label in keys:
            S.set_setting(k, request.form.get(k, "").strip())
        S.log("Changed settings", "setting", None, "Company details")
        db.session.commit()
        flash(_("Settings saved."), "ok")
        return redirect(url_for("admin.settings"))
    return render_template("settings.html", keys=keys, values={k: S.get_setting(k) for k, _label in keys})


@bp.post("/reset-demo")
def reset_demo():
    if request.form.get("confirm") != "RESET":
        flash(_("Type RESET to confirm."), "error")
        return redirect(url_for("admin.settings"))
    from ..seed import reset_demo_data
    username = g.user.username
    reset_demo_data()
    g.user = User.query.filter_by(username=username).first()
    session["uid"] = g.user.id
    S.log("Reset demo data", "system", None, "All business data regenerated")
    db.session.commit()
    flash(_("Demo data regenerated. User accounts were kept."), "ok")
    return redirect(url_for("dashboard.index"))
