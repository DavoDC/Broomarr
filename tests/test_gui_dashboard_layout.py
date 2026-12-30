"""Dashboard order: combined total, then TV Shows and Movies, then Services."""
import pytest

pytest.importorskip("nicegui")

from gui import status  # noqa: E402
from gui_server import demo_server, get  # noqa: E402


def test_total_adds_tv_and_movies():
    scan = {"tv": {"safe": [{"size_gb": 43.6}]},
            "movies": {"safe": [{"size_gb": 100.0}, {"size_gb": 72.6}]}}
    assert status.total_reclaimable(scan) == "216.2 GB"
    assert status.total_reclaimable({"tv": {"safe": []}}) is None
    assert status.total_reclaimable(None) is None


def test_page_order_is_total_then_sections_then_services(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        page = get(port, "/?tab=dashboard")[1].replace('\\"', '"')
    # Containers only: the page lists elements in creation order, so the
    # cards inside "sections" are listed after the Services panel.
    order = [page.index('"data-testid":"%s"' % i) for i in (
        "stat-total", "status-line", "sections", "services")]
    assert order == sorted(order)
