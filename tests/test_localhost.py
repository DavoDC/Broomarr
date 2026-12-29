"""localhost goes straight to IPv4: the IPv6 try costs 2 s per request."""
import broomarr


def test_localhost_is_dialled_as_ipv4():
    assert broomarr.direct_url("http://localhost:1/api?a=localhost") == \
        "http://127.0.0.1:1/api?a=localhost"


def test_other_hosts_are_untouched():
    for url in ("http://localhost.example:1/x", "https://media/x",
                "http://127.0.0.1/x"):
        assert broomarr.direct_url(url) == url
