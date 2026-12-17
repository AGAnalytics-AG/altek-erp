"""Small helpers for forms, tables and template filters."""
from datetime import date, datetime

from flask import request
from markupsafe import Markup, escape


class Field:
    def __init__(self, name, label, type="text", choices=None, required=False, help="",
                 step=None, full=False, placeholder="", min=None):
        self.name, self.label, self.type = name, label, type
        self._choices = choices
        self.required, self.help, self.step = required, help, step
        self.full, self.placeholder, self.min = full, placeholder, min

    @property
    def choices(self):
        c = self._choices() if callable(self._choices) else (self._choices or [])
        return [(x, x) if not isinstance(x, (tuple, list)) else (x[0], x[1]) for x in c]

    def value_for(self, obj, form=None):
        if form is not None and self.name in form:
            return form.get(self.name)
        v = getattr(obj, self.name, None) if obj is not None else None
        if v is None:
            return ""
        if self.type == "date" and isinstance(v, (date, datetime)):
            return v.strftime("%Y-%m-%d")
        if self.type in ("number", "money") and isinstance(v, float) and v.is_integer():
            return str(int(v))
        return v


class Col:
    def __init__(self, label, value, fmt=None, link=None, cls=""):
        self.label, self.value, self.fmt, self.link, self.cls = label, value, fmt, link, cls
        if fmt in ("cop", "num", "pct") and not cls:
            self.cls = "num"
        elif fmt in ("date", "datetime") and not cls:
            self.cls = "nowrap"


def parse_value(field, raw):
    raw = (raw or "").strip() if isinstance(raw, str) else raw
    if field.type == "checkbox":
        return raw in ("on", "1", "true", True)
    if raw in ("", None):
        return None
    if field.type in ("number", "money"):
        return float(str(raw).replace(",", ""))
    if field.type == "int":
        return int(raw)
    if field.type == "date":
        return datetime.strptime(raw, "%Y-%m-%d").date()
    if field.type == "select_int":
        return int(raw)
    return raw


def bind_form(fields, obj, form=None):
    """Copy submitted values onto obj. Returns a dict of field errors."""
    form = form if form is not None else request.form
    errors = {}
    for f in fields:
        raw = form.get(f.name)
        if f.type == "checkbox":
            setattr(obj, f.name, parse_value(f, raw))
            continue
        try:
            v = parse_value(f, raw)
        except (ValueError, TypeError):
            errors[f.name] = "Invalid value"
            continue
        if f.required and v in (None, ""):
            errors[f.name] = "Required"
            continue
        if f.min is not None and v is not None and v < f.min:
            errors[f.name] = f"Must be at least {f.min}"
            continue
        if f.type in ("number", "money") and v is None:
            v = 0
        setattr(obj, f.name, v)
    return errors


def to_float(v, default=0.0):
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def parse_date(v, default=None):
    try:
        return datetime.strptime(v, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return default


# --------------------------------------------------------------------------- filters

def cop(v, compact=False):
    if v is None or v == "":
        return "—"
    v = float(v)
    if compact:
        a = abs(v)
        if a >= 1e9:
            return f"${v / 1e9:,.2f}B"
        if a >= 1e6:
            return f"${v / 1e6:,.1f}M"
        if a >= 1e3:
            return f"${v / 1e3:,.0f}k"
    s = f"${abs(v):,.0f}"
    return "-" + s if v < 0 else s


def num(v, digits=None):
    if v is None or v == "":
        return "—"
    v = float(v)
    if digits is None:
        return f"{v:,.0f}" if abs(v - round(v)) < 1e-9 else f"{v:,.2f}"
    return f"{v:,.{digits}f}"


def fdate(v, fmt="%d %b %Y"):
    if not v:
        return "—"
    return v.strftime(fmt)


def fdatetime(v):
    if not v:
        return "—"
    return v.strftime("%d %b %Y %H:%M")


STATUS_TONES = {
    "Quote": "neutral", "Draft": "neutral", "Planned": "neutral",
    "Confirmed": "info", "Ordered": "info", "Approved": "info", "In Progress": "info",
    "In Production": "warn", "Quality Check": "warn", "Partially Received": "warn", "Partial": "warn",
    "Ready": "accent", "Delivered": "good", "Received": "good", "Completed": "good", "Paid": "good",
    "Active": "good", "Cancelled": "muted", "Inactive": "muted", "Unpaid": "bad", "Overdue": "bad",
    "Low": "bad", "OK": "good",
}


def badge(v):
    if v in (None, "", "—"):
        return Markup('<span class="muted">—</span>')
    tone = STATUS_TONES.get(v, "neutral")
    return Markup(f'<span class="badge badge-{tone}">{escape(v)}</span>')


def render_cell(col, row):
    v = col.value(row)
    if col.fmt == "cop":
        out = cop(v)
    elif col.fmt == "num":
        out = num(v)
    elif col.fmt == "pct":
        out = "—" if v is None else f"{v:,.1f}%"
    elif col.fmt == "date":
        out = fdate(v)
    elif col.fmt == "datetime":
        out = fdatetime(v)
    elif col.fmt == "badge":
        return badge(v)
    elif col.fmt == "bool":
        out = "Yes" if v else "No"
    elif col.fmt == "html":
        return Markup(v)
    else:
        out = "—" if v in (None, "") else v
    if col.link:
        href = col.link(row)
        if href:
            return Markup(f'<a href="{escape(href)}">{escape(out)}</a>')
    return out


def register_filters(app):
    app.jinja_env.filters.update(cop=cop, num=num, fdate=fdate, fdatetime=fdatetime, badge=badge)
    app.jinja_env.globals.update(render_cell=render_cell)
