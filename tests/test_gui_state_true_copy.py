"""WS-128: every label on the dashboard is true for the state it is shown
in. The copy is derived from the state, so for each demo scenario the claims
the headline and sidebar make are checked against the same state's counts."""
import pytest

pytest.importorskip("nicegui")

from gui import config, data, demo, main, status, view  # noqa: E402

SCENARIOS = (None, "never-scanned", "watcher-mismatch", "service-down")


@pytest.fixture(params=SCENARIOS, ids=lambda s: s or "default")
def scene(request, tmp_path):
    old = config.STATE_DIR
    store, _ = demo.build(str(tmp_path), scenario=request.param)
    state = status.tab_state(store, "dashboard", main.TAB_LABELS)
    yield request.param, store, state
    config.set_state_dir(old)


def test_headline_claims_match_the_counts(scene):
    scenario, store, state = scene
    text, tone = state["headline"]["text"], state["headline"]["tone"]
    counts = state["counts"]
    pending = state["hold_preview"]["total"]
    if "safe to remove, " in text:
        assert counts["safe"] > 0 and tone == "safe"
    if "waiting for your decision" in text:
        assert pending > 0 and tone == "hold"
    if "in hold" in text:
        assert pending > 0
    if text.startswith("Not scanned yet"):
        assert not state["scanned"] and tone == "idle"
    if not state["scanned"]:
        assert not text.startswith(("Nothing needs you", "1 item", "0 item"))
        assert "safe to remove, " not in text
    if text.startswith("Nothing needs you"):
        assert state["scanned"] and counts["safe"] == 0 and pending == 0
    if tone == "problem":
        assert "safe to remove" not in text and "nothing needs you" not in text.lower()


def test_trouble_states_never_read_as_all_good(scene):
    scenario, store, state = scene
    tone = state["headline"]["tone"]
    if scenario == "service-down":
        assert tone == "problem"
    if scenario == "watcher-mismatch":
        assert tone == "problem"
        assert state["counts"]["safe"] == 0
    if scenario == "never-scanned":
        assert tone == "idle" and state["stats"] == {"tv": [], "movies": []}


def test_sidebar_age_and_hold_badge_follow_the_state(scene):
    scenario, store, state = scene
    age = data.format_age(store.scan_age_days())
    if scenario == "never-scanned":
        assert age == "not scanned yet"
    else:
        assert age.startswith("scanned")
    pending = state["hold_preview"]["total"]
    label = view.hold_label(main.TAB_LABELS["hold"], pending)
    assert (("(%d)" % pending) in label) == (pending > 0)


def test_service_dots_never_claim_up_for_an_unchecked_service():
    for dot in view.service_dots(None):
        assert dot["tone"] == "idle" and dot["detail"] == "not checked"
    dots = view.service_dots([("Sonarr", False, "refused"),
                              ("Radarr", True, "3 movies")])
    tones = {d["name"]: d["tone"] for d in dots}
    assert tones == {"Sonarr": "problem", "Radarr": "safe", "Tautulli": "idle"}
