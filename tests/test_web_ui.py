"""Tests for the ReagentVault web UI: shell, login, and reagent browsing."""

import pytest

from app import create_app
from app.config import TestingConfig
from app.db import db
from app.services import ReagentService, SequenceStoreService

EMAIL = "web-tests@example.com"
PASSWORD = "test-password-123"


@pytest.fixture()
def app():
    """Create a fresh application instance backed by in-memory SQLite."""
    app = create_app(config_object=TestingConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    """Return a Flask test client with a seeded user, not logged in."""
    from app.services import UserService

    with app.app_context():
        UserService().create_user(email=EMAIL, password=PASSWORD)

    return app.test_client()


def _login(client, email: str = EMAIL, password: str = PASSWORD):
    """Submit the login form and return the response."""
    return client.post("/login", data={"email": email, "password": password})


def _seed_reagent(name: str = "pLac2", type_name: str = "Vector"):
    """Create a reagent type when needed and a reagent, returning the reagent."""
    service = ReagentService()
    reagent_type = service.get_reagent_type_by_name(type_name) or service.create_reagent_type(name=type_name)
    return service.create_reagent(name=name, reagent_type_id=reagent_type.id)


def test_pages_require_login(client):
    """Page routes redirect to the login page without a session."""
    for path in ("/", "/reagents", "/reagents/1"):
        response = client.get(path)
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/login")


def test_login_and_logout(client):
    """The login form opens the session and logout closes it."""
    response = _login(client)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/reagents")

    assert client.get("/reagents").status_code == 200

    logout = client.post("/logout")
    assert logout.status_code == 302
    assert client.get("/reagents").status_code == 302


def test_login_rejects_bad_credentials(client):
    """A failed login re-renders the form with an error."""
    response = _login(client, password="wrong-password")
    assert response.status_code == 200
    assert b"Invalid email or password." in response.data


def test_login_redirects_when_authenticated(client):
    """The login page sends an already signed-in user to the reagent list."""
    _login(client)
    response = client.get("/login")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/reagents")


def test_reagent_list_and_filters(client):
    """The reagent list shows every reagent and honours both filters."""
    vector = _seed_reagent(name="pLac2", type_name="Vector")
    _seed_reagent(name="pUC19", type_name="Vector")
    _seed_reagent(name="insert-1", type_name="Insert")
    _login(client)

    page = client.get("/reagents")
    assert page.status_code == 200
    assert b"pLac2" in page.data
    assert b"pUC19" in page.data
    assert b"insert-1" in page.data

    by_query = client.get("/reagents?q=lac")
    assert b"pLac2" in by_query.data
    assert b"pUC19" not in by_query.data

    by_type = client.get(f"/reagents?reagent_type_id={vector.reagent_type_id}")
    assert b"pLac2" in by_type.data
    assert b"pUC19" in by_type.data
    assert b"insert-1" not in by_type.data


def test_reagent_detail_shows_related_records(client):
    """The detail page shows the reagent, its chemical, and its sequence."""
    reagent = _seed_reagent()
    ReagentService().create_chemical(reagent.id, "DMSO")
    SequenceStoreService().create_sequence(reagent.id, "ATGCGC", "DNA", "sequence")
    _login(client)

    page = client.get(f"/reagents/{reagent.id}")
    assert page.status_code == 200
    assert b"pLac2" in page.data
    assert b"DMSO" in page.data
    assert b"DNA" in page.data
    assert b"No sequences stored." not in page.data


def test_html_output_is_escaped(client):
    """Reagent text is escaped in the rendered pages."""
    _seed_reagent(name="<script>alert(1)</script>")
    _login(client)

    page = client.get("/reagents")
    assert b"<script>alert(1)</script>" not in page.data
    assert b"&lt;script&gt;alert(1)&lt;/script&gt;" in page.data


def test_missing_pages(client):
    """Missing records and unknown pages render the HTML 404 page."""
    _login(client)

    missing_record = client.get("/reagents/999")
    assert missing_record.status_code == 404
    assert missing_record.content_type.startswith("text/html")
    assert b"Page not found" in missing_record.data

    unknown_page = client.get("/nope")
    assert unknown_page.status_code == 404
    assert unknown_page.content_type.startswith("text/html")


def test_api_404_stays_json(client):
    """The JSON API keeps its JSON error envelope."""
    _login(client)

    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.get_json() == {"error": "Resource not found."}
