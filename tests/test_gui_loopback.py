"""The GUI must be unreachable from any other machine: the live socket is
loopback only, and a request that names a foreign Host is refused. The
tailnet-policy half of that check is done by hand against the real network."""
import http.client
import socket

import pytest

from gui_server import demo_server


def _non_loopback_ipv4():
    ips = {ai[4][0] for ai in socket.getaddrinfo(socket.gethostname(), None,
                                                 socket.AF_INET)}
    return sorted(ip for ip in ips if not ip.startswith("127."))


def test_live_socket_refuses_every_non_loopback_address(tmp_path):
    lan = _non_loopback_ipv4()
    if not lan:
        pytest.skip("no non-loopback IPv4 address on this machine")
    with demo_server(str(tmp_path / "log.txt")) as port:
        for ip in lan:
            with pytest.raises(OSError):
                socket.create_connection((ip, port), timeout=2).close()


@pytest.mark.parametrize("host", ["peer.tailnet.example", "100.64.0.9",
                                  "peer.tailnet.example:%d"])
def test_foreign_host_header_is_refused(tmp_path, host):
    with demo_server(str(tmp_path / "log.txt")) as port:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.putrequest("GET", "/state.json", skip_host=True)
        conn.putheader("Host", host % port if "%d" in host else host)
        conn.endheaders()
        resp = conn.getresponse()
        resp.read()
        conn.close()
    assert resp.status in (400, 403, 421)
