"""Tests for the ReagentVault web UI: shell, login, and reagent browsing."""

from urllib.parse import parse_qs, urlparse

import pytest

from app import create_app
from app.config import TestingConfig
from app.db import db
from app.services import AccessService, LocationService, ReagentService, SequenceStoreService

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
        user = UserService().create_user(email=EMAIL, password=PASSWORD)
        # The reagent type pages are global-ADMIN only, so the UI test user
        # holds both the global role and the lab membership.
        UserService().set_user_role(user.id, "ADMIN")
        access = AccessService()
        lab = access.create_lab("Test Lab")
        project = access.create_project(lab.id, "Test Project")
        access.add_member(lab.id, user.id, "ADMIN")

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
        assert urlparse(response.headers["Location"]).path == "/login"


def test_login_and_logout(client):
    """The login form opens the session and logout closes it."""
    response = _login(client)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/reagents")

    assert client.get("/reagents").status_code == 200

    logout = client.post("/logout")
    assert logout.status_code == 302
    assert client.get("/reagents").status_code == 302


def test_login_returns_to_a_safe_next(client):
    """The guard carries the target and login follows it."""
    guarded = client.get("/containers")
    assert guarded.status_code == 302
    query = parse_qs(urlparse(guarded.headers["Location"]).query)
    assert query["next"] == ["/containers"]

    form = client.get("/login?next=/containers")
    assert b'name="next" value="/containers"' in form.data

    response = client.post("/login", data={"email": EMAIL, "password": PASSWORD, "next": "/containers"})
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/containers")


def test_login_rejects_an_unsafe_next(client):
    """Off-site targets fall back to the reagent list."""
    for target in ("//evil.example", "https://evil.example", "/\\evil.example"):
        response = client.post("/login", data={"email": EMAIL, "password": PASSWORD, "next": target})
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/reagents")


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
    """The detail page shows the reagent, its chemical, sequence, and prep location."""
    reagent = _seed_reagent()
    ReagentService().create_chemical(reagent.id, "DMSO")
    SequenceStoreService().create_sequence(reagent.id, "ATGCGC", "DNA", "sequence")
    container = LocationService().create_container("Plate", name="Box", project_id=reagent.project_id)
    well = LocationService().create_well(container.id, 1, 1)
    LocationService().create_prep(
        "stock",
        reagent_id=reagent.id,
        well_id=well.id,
        project_id=reagent.project_id,
    )
    _login(client)

    page = client.get(f"/reagents/{reagent.id}")
    assert page.status_code == 200
    assert b"pLac2" in page.data
    assert b"DMSO" in page.data
    assert b"DNA" in page.data
    assert b"No sequences stored." not in page.data
    assert b"Box / A1" in page.data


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

    assert client.get("/reagents/999/edit").status_code == 404
    assert client.get("/reagent-types/999/edit").status_code == 404


def test_api_404_stays_json(client):
    """The JSON API keeps its JSON error envelope."""
    _login(client)

    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.get_json() == {"error": "Resource not found."}


# ---------------------------------------------------------------------
# Write forms
# ---------------------------------------------------------------------


def test_form_pages_require_login(client):
    """The write form pages are behind the login guard."""
    for path in ("/reagents/new", "/reagent-types", "/reagent-types/new"):
        assert client.get(path).status_code == 302


def test_reagent_type_pages(client):
    """A reagent type is created, edited, and deleted through the web forms."""
    _login(client)

    created = client.post("/reagent-types", data={"name": "Vector", "status": "ACTIVE", "description": "Backbones"})
    assert created.status_code == 302
    assert b"Vector" in client.get("/reagent-types").data

    reagent_type = ReagentService().get_reagent_type_by_name("Vector")
    edit = client.get(f"/reagent-types/{reagent_type.id}/edit")
    assert edit.status_code == 200
    assert b"Backbones" in edit.data

    updated = client.post(
        f"/reagent-types/{reagent_type.id}",
        data={"name": "Vector", "status": "DEPRECATED", "description": "Updated"},
    )
    assert updated.status_code == 302
    assert ReagentService().get_reagent_type(reagent_type.id).status == "DEPRECATED"

    deleted = client.post(f"/reagent-types/{reagent_type.id}/delete")
    assert deleted.status_code == 302
    assert ReagentService().get_reagent_type(reagent_type.id) is None


def test_reagent_type_delete_in_use_is_refused(client):
    """Deleting a type that a reagent uses shows the service error and keeps it."""
    reagent = _seed_reagent(type_name="Vector")
    _login(client)

    response = client.post(f"/reagent-types/{reagent.reagent_type_id}/delete", follow_redirects=True)
    assert response.status_code == 200
    assert b"referenced by reagent" in response.data
    assert ReagentService().get_reagent_type(reagent.reagent_type_id) is not None


def test_reagent_create_and_edit_forms(client):
    """A reagent is created and edited through the web forms."""
    _login(client)

    created = client.post(
        "/reagents",
        data={
            "name": "pLac2",
            "reagent_type_id": "",
            "status": "ACTIVE",
            "description": "LacZ reporter",
            "source": "Lab",
            "restrictions": "",
            "properties": '{"colour": "blue"}',
        },
    )
    assert created.status_code == 302

    reagent = ReagentService().list_reagents(query="pLac2")[0]
    assert reagent.properties_json == {"colour": "blue"}
    assert b"LacZ reporter" in client.get(f"/reagents/{reagent.id}").data
    assert client.get(f"/reagents/{reagent.id}/edit").status_code == 200

    updated = client.post(
        f"/reagents/{reagent.id}",
        data={
            "name": "pLac2b",
            "reagent_type_id": "",
            "status": "DEPRECATED",
            "description": "",
            "source": "",
            "restrictions": "",
            "properties": "",
        },
    )
    assert updated.status_code == 302
    refreshed = ReagentService().get_reagent(reagent.id)
    assert refreshed.name == "pLac2b"
    assert refreshed.status == "DEPRECATED"
    assert refreshed.properties_json is None


def test_reagent_form_validation(client):
    """Invalid form input re-renders the form and stores nothing."""
    _login(client)

    blank = client.post("/reagents", data={"name": "  "})
    assert blank.status_code == 200
    assert b"must not be blank" in blank.data

    bad_json = client.post("/reagents", data={"name": "x", "properties": "{not json"})
    assert bad_json.status_code == 200
    assert b"valid JSON" in bad_json.data

    not_object = client.post("/reagents", data={"name": "x", "properties": "[1, 2]"})
    assert b"JSON object" in not_object.data

    bad_type = client.post("/reagents", data={"name": "x", "reagent_type_id": "abc"})
    assert b"chosen from the list" in bad_type.data

    assert ReagentService().list_reagents() == []


def test_reagent_delete_from_ui(client):
    """The detail page delete form removes the reagent."""
    reagent = _seed_reagent()
    _login(client)

    response = client.post(f"/reagents/{reagent.id}/delete")
    assert response.status_code == 302
    assert ReagentService().get_reagent(reagent.id) is None


# ---------------------------------------------------------------------
# Locations: containers, wells, preps
# ---------------------------------------------------------------------


def test_container_pages(client):
    """A container is created, edited, and deleted through the web forms."""
    _login(client)

    created = client.post(
        "/containers",
        data={"type": "Plate", "name": "Box 1", "rows": "2", "cols": "3", "status": "ACTIVE"},
    )
    assert created.status_code == 302

    container = LocationService().list_containers()[0]
    assert container.num_wells == 6
    assert b"Box 1" in client.get("/containers").data
    assert client.get(f"/containers/{container.id}").status_code == 200
    assert client.get(f"/containers/{container.id}/edit").status_code == 200

    updated = client.post(
        f"/containers/{container.id}",
        data={"type": "Plate", "name": "Box 2", "rows": "2", "cols": "2", "status": "ACTIVE"},
    )
    assert updated.status_code == 302
    refreshed = LocationService().get_container(container.id)
    assert refreshed.name == "Box 2"
    assert refreshed.num_wells == 4

    deleted = client.post(f"/containers/{container.id}/delete")
    assert deleted.status_code == 302
    assert LocationService().get_container(container.id) is None


def test_container_form_rejects_bad_numbers(client):
    """A non-numeric row count is a form error, not a server error."""
    _login(client)

    response = client.post("/containers", data={"type": "Plate", "rows": "abc"})
    assert response.status_code == 200
    assert b"Rows must be a whole number." in response.data
    assert LocationService().list_containers() == []


def test_well_create_and_delete(client):
    """A well is added to a container and deleted from its page."""
    container = LocationService().create_container("Plate", rows=2, cols=2, name="Box")
    _login(client)

    created = client.post(f"/containers/{container.id}/wells", data={"row_num": "1", "col": "1"})
    assert created.status_code == 302
    wells = LocationService().list_wells(container_id=container.id)
    assert len(wells) == 1
    assert wells[0].row_char == "A"

    duplicate = client.post(
        f"/containers/{container.id}/wells",
        data={"row_num": "1", "col": "1"},
        follow_redirects=True,
    )
    assert b"already exists" in duplicate.data
    assert len(LocationService().list_wells(container_id=container.id)) == 1

    deleted = client.post(f"/containers/{container.id}/wells/{wells[0].id}/delete")
    assert deleted.status_code == 302
    assert LocationService().list_wells(container_id=container.id) == []


def test_well_delete_requires_the_owning_container(client):
    """A well cannot be deleted through another container's path (A2)."""
    first = LocationService().create_container("Plate")
    second = LocationService().create_container("Box")
    well = LocationService().create_well(first.id, 1, 1)
    _login(client)

    response = client.post(f"/containers/{second.id}/wells/{well.id}/delete")
    assert response.status_code == 404
    assert LocationService().get_well(well.id) is not None


def test_well_add_with_htmx_returns_a_fragment(client):
    """An HTMX well add returns the refreshed table, not the page."""
    container = LocationService().create_container("Plate", rows=2, cols=2, name="Box")
    _login(client)

    response = client.post(
        f"/containers/{container.id}/wells",
        data={"row_num": "1", "col": "1"},
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    assert b"<!doctype html>" not in response.data
    assert b'<section id="wells">' in response.data
    assert b"A1" in response.data
    assert len(LocationService().list_wells(container_id=container.id)) == 1

    duplicate = client.post(
        f"/containers/{container.id}/wells",
        data={"row_num": "1", "col": "1"},
        headers={"HX-Request": "true"},
    )
    assert b"already exists" in duplicate.data


def test_feature_delete_with_htmx_returns_a_fragment(client):
    """An HTMX feature delete returns the refreshed feature table."""
    reagent = _seed_reagent()
    sequence = SequenceStoreService().create_sequence(reagent.id, "ATGCGCATGC", "DNA", "sequence")
    feature = SequenceStoreService().create_feature(sequence.id, "Promoter", "CMV", 1, 6)
    _login(client)

    response = client.post(f"/features/{feature.id}/delete", headers={"HX-Request": "true"})
    assert response.status_code == 200
    assert b"<!doctype html>" not in response.data
    assert b'<section id="features">' in response.data
    assert b"CMV" not in response.data
    assert SequenceStoreService().get_feature(feature.id) is None


def test_container_delete_refused_with_wells(client):
    """A container holding wells is kept and the reason is flashed."""
    container = LocationService().create_container("Plate", name="Box")
    LocationService().create_well(container.id, 1, 1)
    _login(client)

    response = client.post(f"/containers/{container.id}/delete", follow_redirects=True)
    assert response.status_code == 200
    assert b"still holds wells" in response.data
    assert LocationService().get_container(container.id) is not None


def test_prep_pages(client):
    """A prep is created, edited, and deleted through the web forms."""
    reagent = _seed_reagent()
    container = LocationService().create_container("Plate", name="Box")
    well = LocationService().create_well(container.id, 1, 1)
    _login(client)

    created = client.post(
        "/preps",
        data={
            "name": "prep-1",
            "reagent_id": str(reagent.id),
            "well_id": str(well.id),
            "status": "ACTIVE",
            "properties": '{"volume": 100}',
        },
    )
    assert created.status_code == 302

    prep = LocationService().list_preps()[0]
    assert prep.properties_json == {"volume": 100}
    assert b"prep-1" in client.get("/preps").data
    assert client.get(f"/preps/{prep.id}/edit").status_code == 200

    updated = client.post(
        f"/preps/{prep.id}",
        data={"name": "prep-2", "reagent_id": "", "well_id": "", "status": "DEPRECATED", "properties": ""},
    )
    assert updated.status_code == 302
    refreshed = LocationService().get_prep(prep.id)
    assert refreshed.name == "prep-2"
    assert refreshed.status == "DEPRECATED"

    deleted = client.post(f"/preps/{prep.id}/delete")
    assert deleted.status_code == 302
    assert LocationService().get_prep(prep.id) is None


def test_prep_form_validation(client):
    """Invalid prep input re-renders the form and stores nothing."""
    _login(client)

    blank = client.post("/preps", data={"name": ""})
    assert blank.status_code == 200
    assert b"must not be blank" in blank.data

    unknown_reagent = client.post("/preps", data={"name": "x", "reagent_id": "999"})
    assert unknown_reagent.status_code == 200
    assert b"Reagent 999 does not exist." in unknown_reagent.data
    assert LocationService().list_preps() == []


def test_location_form_pages_require_login(client):
    """The location pages are behind the login guard."""
    for path in ("/containers", "/containers/new", "/preps", "/preps/new"):
        assert client.get(path).status_code == 302


# ---------------------------------------------------------------------
# Chemical records
# ---------------------------------------------------------------------


def test_chemical_pages(client):
    """A chemical record is added from the detail page, edited, and deleted."""
    reagent = _seed_reagent()
    _login(client)

    added = client.post(
        f"/reagents/{reagent.id}/chemicals",
        data={"name": "DMSO", "cas_number": "67-68-5", "hazard_class": "Irritant"},
    )
    assert added.status_code == 302

    chemical = ReagentService().list_chemicals(reagent_id=reagent.id)[0]
    detail = client.get(f"/reagents/{reagent.id}")
    assert b"DMSO" in detail.data

    edit = client.get(f"/chemicals/{chemical.id}/edit")
    assert edit.status_code == 200
    assert b"67-68-5" in edit.data

    updated = client.post(
        f"/chemicals/{chemical.id}",
        data={"name": "Dimethyl sulfoxide", "cas_number": "67-68-5", "hazard_class": "Irritant"},
    )
    assert updated.status_code == 302
    assert ReagentService().get_chemical(chemical.id).name == "Dimethyl sulfoxide"

    deleted = client.post(f"/chemicals/{chemical.id}/delete")
    assert deleted.status_code == 302
    assert ReagentService().get_chemical(chemical.id) is None


def test_msds_url_is_validated_and_never_linked_unsafely(client):
    """The form refuses a bad scheme, and a stored bad value is not a link."""
    reagent = _seed_reagent()
    chemical = ReagentService().create_chemical(reagent.id, "DMSO")
    _login(client)

    refused = client.post(
        f"/chemicals/{chemical.id}",
        data={"name": "DMSO", "msds_url": "javascript:alert(1)"},
    )
    assert refused.status_code == 200
    assert b"absolute http or https" in refused.data

    # Bypass the service to prove the template also guards the link.
    chemical.msds_url = "javascript:alert(1)"
    db.session.commit()

    page = client.get(f"/reagents/{reagent.id}")
    assert b'href="javascript:' not in page.data
    assert b"javascript:alert(1)" in page.data


def test_chemical_form_validation(client):
    """A blank chemical name is refused on add and on edit."""
    reagent = _seed_reagent()
    chemical = ReagentService().create_chemical(reagent.id, "DMSO")
    _login(client)

    blank_add = client.post(
        f"/reagents/{reagent.id}/chemicals",
        data={"name": "  "},
        follow_redirects=True,
    )
    assert b"must not be blank" in blank_add.data

    blank_edit = client.post(f"/chemicals/{chemical.id}", data={"name": "  "})
    assert blank_edit.status_code == 200
    assert b"must not be blank" in blank_edit.data


# ---------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------


def test_reagent_list_paginates(client):
    """The list pages 25 rows at a time, clamps the page, and keeps filters."""
    for index in range(30):
        _seed_reagent(name=f"reagent-{index:02d}")
    _login(client)

    first = client.get("/reagents")
    assert first.status_code == 200
    assert b"30 records, page 1 of 2" in first.data
    assert b"reagent-24" in first.data
    assert b"reagent-25" not in first.data

    second = client.get("/reagents?page=2")
    assert b"page 2 of 2" in second.data
    assert b"reagent-25" in second.data
    assert b"reagent-29" in second.data
    assert b"reagent-00" not in second.data

    clamped = client.get("/reagents?page=99")
    assert b"page 2 of 2" in clamped.data

    filtered = client.get("/reagents?q=reagent-1")
    assert b"reagent-19" in filtered.data
    assert b"reagent-20" not in filtered.data
    assert b'class="pager"' not in filtered.data
