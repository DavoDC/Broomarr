"""UI-SONARR: nav labels are lowercase like Sonarr's, and the palette is
Sonarr's (dark sidebar, blue accent, success/warning/danger status colours)."""
import pytest

pytest.importorskip("nicegui")

from gui import main, tokens, view  # noqa: E402


def test_every_tab_label_is_sentence_case():
    for label in main.TAB_LABELS.values():
        assert label[0].isupper()


def test_header_breadcrumb_is_sentence_case():
    assert view.header_text("RECLAIM", "Hold queue") == "Reclaim / Hold queue"


def test_palette_is_sonarr_like():
    assert tokens.PALETTE["accent"] == "#35c5f4"
    assert tokens.PALETTE["safe"] == "#27c24c"
    assert tokens.PALETTE["amber"] == "#ff902b"
    # Sonarr danger red, lightened a little to reach AA on the sidebar.
    assert tokens.PALETTE["red"] == "#f76e6e"


def test_active_nav_item_uses_the_accent_with_no_uppercase():
    style = view.nav_button_style(True)
    assert "var(--accent)" in style and "text-transform:none" in style


def test_text_meets_contrast_on_page_and_sidebar():
    assert tokens.contrast_ratio("accent", "bg-sidebar") >= 4.5
    assert tokens.contrast_ratio("text-soft", "bg-page") >= 7
    assert tokens.contrast_ratio("safe", "bg-card") >= 4.5
    assert tokens.contrast_ratio("on-accent", "safe") >= 4.5
