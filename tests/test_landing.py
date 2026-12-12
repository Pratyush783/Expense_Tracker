from tests.test_profile import client, signup  # noqa: F401  (fixture)


def test_landing_logged_out(client):
    html = client.get("/").get_data(as_text=True)
    assert "Start tracking free" in html and "Create free account" in html
    assert "Go to your dashboard" not in html


def test_landing_logged_in(client):
    signup(client)
    html = client.get("/").get_data(as_text=True)
    assert "Go to your dashboard" in html and "Add an expense" in html
    assert "Start tracking free" not in html and "Create free account" not in html


def test_logged_in_users_skip_login_and_register(client):
    signup(client)
    assert client.get("/login").headers["Location"].endswith("/profile")
    assert client.get("/register").headers["Location"].endswith("/profile")
