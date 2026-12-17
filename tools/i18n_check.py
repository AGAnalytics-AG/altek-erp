"""Find English left on screen in Spanish mode.

    .venv\\Scripts\\python.exe tools\\i18n_check.py                 # every page
    .venv\\Scripts\\python.exe tools\\i18n_check.py /sales /finance   # only URLs starting with these

Renders pages with the lang=es cookie and prints visible text (and placeholders, titles,
aria-labels, confirm prompts) that still contains common English words, plus any _() string
with no Spanish entry. Data such as activity-log details is English by design and is skipped.
"""
import html
import os
import re
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tmp, "check.db").replace("\\", "/")
os.environ["ADMIN_PASSWORD"] = "i18n-check-pass"
os.environ["SECRET_KEY"] = "x"

from altek import create_app, i18n  # noqa: E402

ENGLISH = set("""the and of to for with by this that your from will have has are is was new all
order orders customer customers status date product products qty price balance payment payments invoice due
paid created edit print back details notes name phone email address supplier suppliers employee employees stage
lot revenue margin cost stock item items type value search filter days hours open save cancel delete record
received receive planned production delivered deliver confirm quote quotes subtotal unit line lines
month months week today yes none nothing view table add remove start complete sent send approve reopen run
runs gross net deductions overtime commission transport location locations plant movement movements
transfer adjustment count reason reference user users role roles active inactive settings password sign
expected required needed on hand free committed value""".split())
SKIP_PATH = ("/activity",)  # activity details are stored data


def visible_strings(page):
    page = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", page)
    out = []
    for attr in ("placeholder", "title", "aria-label", "data-confirm", "alt"):
        out += re.findall(attr + r'="([^"]+)"', page)
    text = re.sub(r"(?s)<[^>]+>", "\n", page)
    out += [t.strip() for t in text.split("\n")]
    return [html.unescape(t) for t in out if t and re.search(r"[A-Za-z]{2}", t)]


def looks_english(s):
    words = re.findall(r"[A-Za-z]+", s.lower())
    return any(w in ENGLISH for w in words)


def main(prefixes):
    sys.stdout.reconfigure(encoding="utf-8")
    from test_app import PAGES, detail_urls
    app = create_app()
    c = app.test_client()
    c.set_cookie("lang", "es")
    page = c.get("/login").get_data(as_text=True)
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    r = c.post("/login", data={"username": "admin", "password": "i18n-check-pass", "csrf_token": token})
    assert r.status_code == 302, "login failed"
    urls = ["/login"] + [u for u in PAGES if not u.endswith(".csv")] + [u for u in detail_urls(app) if not u.endswith(".csv")]
    seen_pattern = set()
    if prefixes:
        urls = [u for u in urls if u.startswith(tuple(prefixes))]
    i18n.MISSES.clear()
    total = 0
    for u in urls:
        if u.startswith(SKIP_PATH):
            continue
        # one example per URL shape is enough (e.g. /sales/orders/12 and /sales/orders/13)
        shape = re.sub(r"\d+", "N", u.split("?")[0])
        if shape in seen_pattern and "?" not in u:
            continue
        seen_pattern.add(shape)
        r = c.get(u)
        if r.status_code != 200:
            print(f"\n== {u}  -> HTTP {r.status_code}")
            continue
        hits = sorted({s for s in visible_strings(r.get_data(as_text=True)) if looks_english(s)})
        if hits:
            total += len(hits)
            print(f"\n== {u}  ({r.status_code})")
            for h in hits:
                print("   ", h[:160])
    if i18n.MISSES:
        print("\n== _() strings with no Spanish entry:")
        for m in sorted(i18n.MISSES):
            print("   ", m)
    print(f"\n{total} suspicious strings, {len(i18n.MISSES)} missing translations")


def _prefix(arg):
    # Git Bash turns "/sales" into "C:/Program Files/Git/sales"; accept "sales" or "/sales" either way
    arg = arg.replace("\\", "/")
    if "/Git/" in arg:
        arg = arg.split("/Git/", 1)[1]
    return arg if arg.startswith("/") else "/" + arg


if __name__ == "__main__":
    main([_prefix(a) for a in sys.argv[1:]])
