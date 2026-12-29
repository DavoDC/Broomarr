"""The dashboard shows one card per media type with one Review action."""
import pytest

pytest.importorskip("nicegui")

from gui_server import demo_server, get  # noqa: E402


def test_one_review_action_per_media_type(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        _, body = get(port, "/")
    page = body.replace('\\"', '"')
    for key, text in (("tv", "Review TV shows"), ("movies", "Review movies")):
        assert page.count('"data-testid":"review-%s"' % key) == 1
        assert text in page
