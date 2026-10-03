"""GUI-29: the login page matches the app and works with password managers.
Served from the demo server (the /login route is registered in every mode);
NiceGUI embeds each element's props in the page, so the attributes a
password manager reads can be asserted on the served HTML."""
import pytest

pytest.importorskip("nicegui")

from gui_server import demo_server, get  # noqa: E402


@pytest.fixture(scope="module")
def login_html(tmp_path_factory):
    log = str(tmp_path_factory.mktemp("login") / "s.log")
    with demo_server(log) as port:
        status, body = get(port, "/login")
    assert status == 200
    return body


def test_username_field_has_username_autocomplete(login_html):
    assert '"autocomplete":"username"' in login_html


def test_password_field_has_current_password_autocomplete(login_html):
    assert '"autocomplete":"current-password"' in login_html


def test_fields_are_named_for_password_managers(login_html):
    assert '"name":"username"' in login_html
    assert '"name":"password"' in login_html


def test_form_is_a_real_form_so_enter_submits_from_either_field(login_html):
    assert '"tag":"form"' in login_html.replace(" ", "")


def test_login_page_is_a_card_with_an_icon(login_html):
    assert "var(--bg-card)" in login_html
    assert '"data-testid":"login-card"' in login_html
    assert '"data-testid":"login-icon"' in login_html
