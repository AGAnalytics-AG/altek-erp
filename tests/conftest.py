"""Shared fixtures: one seeded app per test session, and a signed-in admin client."""
import os
import re

import pytest

ADMIN_PW = "test-admin-pass-123"


@pytest.fixture(scope="session")
def app(tmp_path_factory):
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


