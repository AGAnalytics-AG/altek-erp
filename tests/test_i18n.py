"""Spanish: every screen renders in Spanish and every English string asked for has a translation."""
from conftest import ADMIN_PW, csrf, login, post  # noqa: F401
from test_app import PAGES, detail_urls

from altek import i18n


def spanish_admin(app):
    c = app.test_client()
    c.set_cookie("lang", "es")
    assert login(c).status_code == 302
    c.token = csrf(c, "/")
    return c


def test_language_switch(app):
    c = app.test_client()
    r = c.get("/lang/es?next=/login")
    assert r.status_code == 302 and r.headers["Location"].endswith("/login")
    assert "lang=es" in r.headers.get("Set-Cookie", "")
    c.set_cookie("lang", "es")
    html = c.get("/login").get_data(as_text=True)
    assert "Iniciar sesión" in html and 'lang="es"' in html


def test_spanish_number_and_date_format(app):
    from altek.ui import cop, fdate, num
    from datetime import date
    with app.test_request_context(headers={"Cookie": "lang=es"}):
        assert cop(12345678) == "$12.345.678"
        assert cop(1_234_000_000, True) == "$1,23 mil M"
        assert num(1250.5) == "1.250,50"
        assert fdate(date(2026, 12, 17)) == "17 dic 2026"
    with app.test_request_context():
        assert cop(12345678) == "$12,345,678"


def test_every_page_in_spanish(app):
    c = spanish_admin(app)
    i18n.MISSES.clear()
    urls = [u for u in PAGES if not u.endswith(".csv")] + [u for u in detail_urls(app) if not u.endswith(".csv")]
    for u in urls:
        r = c.get(u)
        assert r.status_code == 200, f"{u} -> {r.status_code}"
    # error paths and flashes too
    c.get("/sales/orders/999999")
    post(c, "/inventory/transfer", product_id="1", from_id="1", to_id="1", qty="1")
    missing = sorted(i18n.MISSES)
    assert not missing, f"{len(missing)} strings have no Spanish translation:\n" + "\n".join(missing)
