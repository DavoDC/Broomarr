"""Clearing a removed title's record in Seerr: it must hit the right record, keep the key safe and never raise."""
import json
import urllib.error

import pytest

import seerr

CFG = {"seerr_url": "http://127.0.0.1:5055", "seerr_api_key": "test-key"}


def fake(info, calls):
    def fetch(url, headers=None):
        calls.append(("GET", url, headers))
        return {"mediaInfo": info} if info is not None else {}

    def request(url, method, headers=None, payload=None):
        calls.append((method, url, headers))

    return fetch, request


def no_csrf(url, headers=None):
    """Seerr with CSRF protection off: no cookies on the status page."""
    return []


def csrf(*cookies):
    """Seerr with CSRF protection on: the Set-Cookie lines its status page sends."""
    def status(url, headers=None):
        return list(cookies)
    return status


@pytest.mark.parametrize("kind,path", [("movie", "movie"), ("tv", "tv")])
def test_clears_the_media_record_found_by_tmdb_id(kind, path):
    calls = []
    fetch, request = fake({"id": 7, "status4k": 1}, calls)
    assert seerr.clear(CFG, kind, 550, fetch=fetch, request=request, status=no_csrf) == ("cleared", None)
    assert [(c[0], c[1]) for c in calls] == [
        ("GET", "http://127.0.0.1:5055/api/v1/%s/550" % path),
        ("DELETE", "http://127.0.0.1:5055/api/v1/media/7")]
    assert all(c[2] == {"X-Api-Key": "test-key"} for c in calls)


def test_not_configured_makes_no_call():
    calls = []
    fetch, request = fake({"id": 7}, calls)
    assert seerr.clear({}, "movie", 550, fetch=fetch, request=request, status=no_csrf) == (None, None)
    assert calls == []


def test_a_title_seerr_does_not_track_is_left_alone():
    calls = []
    fetch, request = fake(None, calls)
    assert seerr.clear(CFG, "movie", 550, fetch=fetch, request=request, status=no_csrf)[0] == "absent"
    assert len(calls) == 1


@pytest.mark.parametrize("kind,tmdb,info", [
    ("movie", None, {"id": 7}),                             # no tmdb id to match on
    ("movie", "550/../../user", {"id": 7}),                 # not a number
    ("movie", 550, {"id": "7/file"}),                       # odd id from Seerr
    ("movie", 550, {"id": 7, "status4k": 5}),               # a 4K copy shares the record
    ("tv", 550, {"id": 7, "tvdbId": 999}),                  # a different show
])
def test_anything_doubtful_deletes_nothing(kind, tmdb, info):
    calls = []
    fetch, request = fake(info, calls)
    outcome, why = seerr.clear(CFG, kind, tmdb, tvdb_id=111, fetch=fetch, request=request, status=no_csrf)
    assert outcome == "failed" and why
    assert not [c for c in calls if c[0] == "DELETE"]


def test_a_seerr_outage_is_reported_and_never_raised_and_never_shows_the_key():
    def fetch(url, headers=None):
        raise urllib.error.URLError("refused")

    outcome, why = seerr.clear(CFG, "movie", 550, fetch=fetch, status=no_csrf)
    assert outcome == "failed"
    assert "test-key" not in why


@pytest.mark.parametrize("url", ["http://seerr.example.com", "http://8.8.8.8:5055", "ftp://127.0.0.1", "127.0.0.1:5055"])
def test_the_key_is_never_sent_unencrypted_off_this_network(url):
    calls = []
    fetch, request = fake({"id": 7}, calls)
    outcome, _ = seerr.clear(dict(CFG, seerr_url=url), "movie", 550, fetch=fetch, request=request, status=no_csrf)
    assert outcome == "failed" and calls == []


def _at(*octets):
    """A private address built at run time: none may be written out in this public repo."""
    return "http://%s:5055" % ".".join(map(str, octets))


@pytest.mark.parametrize("url", ["http://localhost:5055", _at(192, 168, 1, 5), _at(100, 101, 102, 103),
                                 "https://seerr.example.com"])
def test_local_and_encrypted_addresses_are_allowed(url):
    assert seerr.address_problem(url) is None


CSRF_ON = csrf("_csrf=abc123; Path=/; HttpOnly", "XSRF-TOKEN=tok-9; Path=/")


def test_with_csrf_protection_on_the_delete_carries_the_token_and_cookies():
    calls, status_calls = [], []
    fetch, request = fake({"id": 7}, calls)

    def status(url, headers=None):
        status_calls.append((url, headers))
        return CSRF_ON(url, headers)

    assert seerr.clear(CFG, "movie", 550, fetch=fetch, request=request, status=status) == ("cleared", None)
    assert status_calls == [("http://127.0.0.1:5055/api/v1/status", {"X-Api-Key": "test-key"})]
    delete = [c for c in calls if c[0] == "DELETE"][0]
    assert delete[2] == {"X-Api-Key": "test-key", "X-XSRF-TOKEN": "tok-9",
                         "Cookie": "_csrf=abc123; XSRF-TOKEN=tok-9"}


def test_with_csrf_protection_off_the_delete_is_sent_as_before():
    calls = []
    fetch, request = fake({"id": 7}, calls)
    assert seerr.clear(CFG, "movie", 550, fetch=fetch, request=request, status=no_csrf) == ("cleared", None)
    assert [c[2] for c in calls if c[0] == "DELETE"] == [{"X-Api-Key": "test-key"}]


def test_a_failed_status_call_still_sends_the_delete_as_before():
    calls = []
    fetch, request = fake({"id": 7}, calls)

    def down(url, headers=None):
        raise OSError("refused")

    assert seerr.clear(CFG, "movie", 550, fetch=fetch, request=request, status=down) == ("cleared", None)
    assert [c[2] for c in calls if c[0] == "DELETE"] == [{"X-Api-Key": "test-key"}]


def test_a_token_that_is_not_a_plain_value_is_never_put_in_a_header():
    calls = []
    fetch, request = fake({"id": 7}, calls)
    odd = csrf("_csrf=abc", "XSRF-TOKEN=tok 9; Path=/")
    assert seerr.clear(CFG, "movie", 550, fetch=fetch, request=request, status=odd) == ("cleared", None)
    assert [c[2] for c in calls if c[0] == "DELETE"] == [{"X-Api-Key": "test-key"}]


def test_the_status_page_is_not_read_when_nothing_is_deleted():
    seen = []
    fetch, request = fake(None, [])
    assert seerr.clear(CFG, "movie", 550, fetch=fetch, request=request,
                       status=lambda url, headers=None: seen.append(url) or []) == ("absent", None)
    assert seen == []


def test_an_http_error_names_its_status_code():
    fetch, _ = fake({"id": 7}, [])

    def refused(url, method, headers=None, payload=None):
        raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)

    assert seerr.clear(CFG, "movie", 550, fetch=fetch, request=refused, status=no_csrf) == (
        "failed", "Seerr did not answer (HTTP 403)")


def test_redirects_are_refused_so_the_key_is_not_forwarded():
    assert seerr.NoRedirect().redirect_request(None, None, 302, "", {}, "http://elsewhere") is None
