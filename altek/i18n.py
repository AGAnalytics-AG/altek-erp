"""English / Spanish.

English strings are the keys. Spanish lives in altek/translations/es*.json (every file
there is merged). Wrap every user-facing English string in _() — in templates as
{{ _('Save') }}, in Python as _("Save"). Placeholders use str.format names:
_("{n} open orders", n=5). The chosen language is a cookie set by /lang/<code>.
"""
import glob
import json
import os

from flask import has_request_context, request

LANGS = ("en", "es")
_DIR = os.path.join(os.path.dirname(__file__), "translations")
_catalog = None
MISSES = set()  # English strings asked for in Spanish with no translation (checked by the tests)


class T(str):
    """A string that is already in the user's language; _() passes it through untouched."""


def catalog():
    global _catalog
    if _catalog is None:
        merged = {}
        for path in sorted(glob.glob(os.path.join(_DIR, "es*.json"))):
            with open(path, encoding="utf-8") as fh:
                merged.update(json.load(fh))
        _catalog = merged
    return _catalog


def get_lang():
    if not has_request_context():
        return "en"
    lang = request.cookies.get("lang")
    return lang if lang in LANGS else "en"


def _(text, **kwargs):
    if text is None:
        return text
    if isinstance(text, T):
        out = text
    elif get_lang() == "es":
        es = catalog().get(text)
        if es is None:
            if any(c.isalpha() for c in text):
                MISSES.add(text)
            es = text
        out = es
    else:
        out = text
    if kwargs:
        out = out.format(**kwargs)
    return T(out)


MONTHS_ES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
             "octubre", "noviembre", "diciembre"]
MONTHS_ES_ABBR = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
DAYS_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def strftime(v, fmt):
    """Locale-aware strftime for the month and weekday names we use."""
    if get_lang() == "es":
        fmt = (fmt.replace("%B", MONTHS_ES[v.month - 1]).replace("%b", MONTHS_ES_ABBR[v.month - 1])
               .replace("%A", DAYS_ES[v.weekday()]))
    return v.strftime(fmt)


def group(s):
    """Turn an en-US formatted number ('1,234.5') into Colombian style ('1.234,5') in Spanish."""
    if get_lang() != "es":
        return s
    return s.replace(",", "\0").replace(".", ",").replace("\0", ".")
