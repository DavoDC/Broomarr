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


@pytest.mark.parametrize("kind,path", [("movie", "movie"), ("tv", "tv")])
def test_clears_the_media_record_found_by_tmdb_id(kind, path):
    calls = []
    fetch, request = fake({"id": 7, "status4k": 1}, calls)
    assert seerr.clear(CFG, kind, 550, fetch=fetch, request=request) == ("cleared", None)
    assert [(c[0], c[1]) for c in calls] == [
        ("GET", "http://127.0.0.1:5055/api/v1/%s/550" % path),
        ("DELETE", "http://127.0.0.1:5055/api/v1/media/7")]
    assert all(c[2] == {"X-Api-Key": "test-key"} for c in calls)


def test_not_configured_makes_no_call():
    calls = []
    fetch, request = fake({"id": 7}, calls)
    assert seerr.clear({}, "movie", 550, fetch=fetch, request=request) == (None, None)
    assert calls == []


def test_a_title_seerr_does_not_track_is_left_alone():
    calls = []
    fetch, request = fake(None, calls)
    assert seerr.clear(CFG, "movie", 550, fetch=fetch, request=request)[0] == "absent"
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
    outcome, why = seerr.clear(CFG, kind, tmdb, tvdb_id=111, fetch=fetch, request=request)
    assert outcome == "failed" and why
    assert not [c for c in calls if c[0] == "DELETE"]


def test_a_seerr_outage_is_reported_and_never_raised_and_never_shows_the_key():
    def fetch(url, headers=None):
        raise urllib.error.URLError("refused")

    outcome, why = seerr.clear(CFG, "movie", 550, fetch=fetch)
    assert outcome == "failed"
    assert "test-key" not in why


@pytest.mark.parametrize("url", ["http://seerr.example.com", "http://8.8.8.8:5055", "ftp://127.0.0.1", "127.0.0.1:5055"])
def test_the_key_is_never_sent_unencrypted_off_this_network(url):
    calls = []
    fetch, request = fake({"id": 7}, calls)
    outcome, _ = seerr.clear(dict(CFG, seerr_url=url), "movie", 550, fetch=fetch, request=request)
    assert outcome == "failed" and calls == []


def _at(*octets):
    """A private address built at run time: none may be written out in this public repo."""
    return "http://%s:5055" % ".".join(map(str, octets))


@pytest.mark.parametrize("url", ["http://localhost:5055", _at(192, 168, 1, 5), _at(100, 101, 102, 103),
                                 "https://seerr.example.com"])
def test_local_and_encrypted_addresses_are_allowed(url):
    assert seerr.address_problem(url) is None


def test_redirects_are_refused_so_the_key_is_not_forwarded():
    assert seerr.NoRedirect().redirect_request(None, None, 302, "", {}, "http://elsewhere") is None
