"""Helpers shared by the view modules."""
import csv
import io
from datetime import timedelta

from flask import Response, abort, flash, request

from .. import services as S
from ..i18n import _
from ..models import Location, db, today


def run(fn, *args, success=None, **kwargs):
    """Run a business action; commit on success, flash the rule that stopped it otherwise."""
    try:
        result = fn(*args, **kwargs)
        db.session.commit()
        if success:
            flash(success, "ok")
        return True, result
    except S.BusinessError as e:
        db.session.rollback()
        flash(str(e), "error")
        return False, None


def get_or_404(model, ident):
    obj = db.session.get(model, ident)
    if obj is None:
        abort(404)
    return obj


def page_of(query, per_page=25):
    page = request.args.get("page", 1, type=int)
    return query.paginate(page=page, per_page=per_page, error_out=False)


def location_choices(include_blank=True, blank="All locations"):
    rows = [(str(l.id), l.name) for l in Location.query.order_by(Location.id).all()]
    return ([("", _(blank))] if include_blank else []) + rows


def period_range(key):
    """Translate a period key into (start, end, label)."""
    T = today()
    if key == "mtd":
        return T.replace(day=1), T, _("Month to date")
    if key == "30d":
        return T - timedelta(days=29), T, _("Last 30 days")
    if key == "90d":
        return T - timedelta(days=89), T, _("Last 90 days")
    if key == "ytd":
        return T.replace(month=1, day=1), T, _("Year to date")
    start = (T.replace(day=1) - timedelta(days=335)).replace(day=1)
    return start, T, _("Last 12 months")


# labels are translated where they are shown (reports.html)
PERIODS = [("mtd", "Month to date"), ("30d", "Last 30 days"), ("90d", "Last 90 days"),
           ("ytd", "Year to date"), ("12m", "Last 12 months")]


def last_n_months(n=12):
    T = today()
    m = T.replace(day=1)
    out = []
    for _i in range(n):
        out.append(m)
        m = (m - timedelta(days=1)).replace(day=1)
    return list(reversed(out))


def csv_response(filename, header, rows):
    buf = io.StringIO()
    buf.write("﻿")  # so Excel opens accents correctly
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})
