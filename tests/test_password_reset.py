import re

import pytest

import app as app_module
from database.db import get_db
from tests.test_profile import client, signup  # noqa: F401  (fixture)

BASE = "https://spendly.example"


@pytest.fixture
def outbox(monkeypatch):
    monkeypatch.setenv("APP_BASE_URL", BASE)
    sent = []
    monkeypatch.setattr(app_module, "send_email",
                        lambda to, subject, body: sent.append((to, subject, body)) or True)
    return sent


def reset_link(outbox):
    return re.search(r"https://\S+", outbox[-1][2]).group(0)


def request_reset(client, email="asha@example.com", **kw):
    return client.post("/forgot-password", data={"email": email}, **kw)


@pytest.fixture
def user(client):
    signup(client)
    client.get("/logout")
    return client


def test_login_page_links_to_forgot_password(client):
    assert 'href="/forgot-password"' in client.get("/login").get_data(as_text=True)


def test_unknown_email_gets_same_message_and_no_email(user, outbox):
    html = request_reset(user, "nobody@example.com").get_data(as_text=True)
    assert "If an account exists" in html
    assert outbox == []


def test_known_email_gets_link_using_base_url(user, outbox):
    html = request_reset(user, " ASHA@example.com ").get_data(as_text=True)
    assert "If an account exists" in html
    to, subject, body = outbox[0]
    assert to == "asha@example.com" and "Reset your Spendly password" in subject
    assert reset_link(outbox).startswith(BASE + "/reset-password/")


def test_forged_host_header_does_not_change_link(user, outbox):
    request_reset(user, headers={"Host": "evil.example", "X-Forwarded-Host": "evil.example"})
    assert "evil.example" not in outbox[0][2]


def test_full_reset_flow(user, outbox):
    request_reset(user)
    path = reset_link(outbox).replace(BASE, "")

    assert "Choose a new password" in user.get(path).get_data(as_text=True)
    assert "at least 8" in user.post(path, data={"password": "short"}).get_data(as_text=True)

    resp = user.post(path, data={"password": "brand-new-pass"})
    assert resp.headers["Location"].endswith("/profile")
    with user.session_transaction() as sess:
        assert sess["user_name"] == "Asha Rao"

    user.get("/logout")
    bad = user.post("/login", data={"email": "asha@example.com", "password": "secret123"})
    assert "Invalid email or password." in bad.get_data(as_text=True)
    good = user.post("/login", data={"email": "asha@example.com", "password": "brand-new-pass"})
    assert good.headers["Location"].endswith("/profile")


def test_link_works_only_once(user, outbox):
    request_reset(user)
    path = reset_link(outbox).replace(BASE, "")
    user.post(path, data={"password": "brand-new-pass"})
    user.get("/logout")
    resp = user.get(path)
    assert resp.status_code == 400
    assert "doesn't work" in resp.get_data(as_text=True)
    assert user.post(path, data={"password": "another-pass1"}).status_code == 400


def test_expired_link(user, outbox, monkeypatch):
    request_reset(user)
    path = reset_link(outbox).replace(BASE, "")
    monkeypatch.setattr(app_module, "RESET_TOKEN_MAX_AGE", -1)
    assert user.get(path).status_code == 400


def test_tampered_link(user, outbox):
    request_reset(user)
    path = reset_link(outbox).replace(BASE, "")
    assert user.get(path[:-3] + "abc").status_code == 400
    assert user.get("/reset-password/garbage").status_code == 400


def test_missing_base_url_in_production_does_not_crash(user, monkeypatch):
    monkeypatch.delenv("APP_BASE_URL", raising=False)
    monkeypatch.setitem(app_module.app.config, "TESTING", False)
    sent = []
    monkeypatch.setattr(app_module, "send_email", lambda *a: sent.append(a))
    resp = request_reset(user)
    assert resp.status_code == 200 and "If an account exists" in resp.get_data(as_text=True)
    assert sent == []


# ---- send_email ---------------------------------------------------------- #

class FakeSMTP:
    instances = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.calls = host, port, []
        FakeSMTP.instances.append(self)

    def starttls(self): self.calls.append("starttls")
    def login(self, user, pw): self.calls.append(("login", user, pw))
    def send_message(self, msg): self.calls.append(("send", msg["To"], msg["From"], msg["Subject"]))
    def __enter__(self): return self
    def __exit__(self, *a): self.calls.append("quit")


def test_send_email_uses_smtp_settings(monkeypatch):
    FakeSMTP.instances.clear()
    monkeypatch.setattr(app_module.smtplib, "SMTP", FakeSMTP)
    for k, v in {"MAIL_SERVER": "smtp.example.com", "MAIL_PORT": "587",
                 "MAIL_USERNAME": "bot@example.com", "MAIL_PASSWORD": "pw",
                 "MAIL_FROM": "Spendly <bot@example.com>"}.items():
        monkeypatch.setenv(k, v)
    assert app_module.send_email("a@example.com", "Hi", "Body") is True
    smtp = FakeSMTP.instances[0]
    assert (smtp.host, smtp.port) == ("smtp.example.com", 587)
    assert smtp.calls == ["starttls", ("login", "bot@example.com", "pw"),
                          ("send", "a@example.com", "Spendly <bot@example.com>", "Hi"), "quit"]


def test_send_email_without_server_returns_false(monkeypatch):
    monkeypatch.delenv("MAIL_SERVER", raising=False)
    assert app_module.send_email("a@example.com", "Hi", "Body") is False
