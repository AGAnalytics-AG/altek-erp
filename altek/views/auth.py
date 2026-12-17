import time

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy import func
from werkzeug.security import check_password_hash, generate_password_hash

from .. import services as S
from ..models import User, db, now

bp = Blueprint("auth", __name__)

_FAILS = {}
MAX_FAILS, WINDOW = 5, 600


def _safe_next(target):
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("dashboard.index")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("dashboard.index"))
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        key = (request.remote_addr, username.lower())
        recent = [t for t in _FAILS.get(key, []) if time.time() - t < WINDOW]
        if len(recent) >= MAX_FAILS:
            error = "Too many failed attempts. Wait 10 minutes and try again."
        else:
            user = User.query.filter(func.lower(User.username) == username.lower()).first()
            if user and user.active and check_password_hash(user.password_hash, password):
                _FAILS.pop(key, None)
                session.clear()
                session["uid"] = user.id
                session.permanent = True
                user.last_login = now()
                g.user = user
                S.log("Signed in", "user", user.id, user.username)
                db.session.commit()
                return redirect(_safe_next(request.args.get("next")))
            recent.append(time.time())
            _FAILS[key] = recent
            error = "Wrong username or password."
    return render_template("login.html", error=error)


@bp.post("/logout")
def logout():
    session.clear()
    flash("You're signed out.", "ok")
    return redirect(url_for("auth.login"))


@bp.route("/account/password", methods=["GET", "POST"])
def change_password():
    errors = {}
    if request.method == "POST":
        current = request.form.get("current", "")
        new = request.form.get("new", "")
        confirm = request.form.get("confirm", "")
        if not check_password_hash(g.user.password_hash, current):
            errors["current"] = "That isn't your current password."
        if len(new) < 8:
            errors["new"] = "Use at least 8 characters."
        elif new != confirm:
            errors["confirm"] = "The two new passwords don't match."
        if not errors:
            g.user.password_hash = generate_password_hash(new)
            S.log("Changed password", "user", g.user.id, g.user.username)
            db.session.commit()
            flash("Password changed.", "ok")
            return redirect(url_for("dashboard.index"))
    return render_template("account_password.html", errors=errors)
