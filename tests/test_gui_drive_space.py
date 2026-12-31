"""Media drive space on the Dashboard: which physical drive holds each root
folder, how full it is, and the wording and tone the card paints. Pure data
first; the demo store checks at the end show the read path end to end."""
import pytest

from gui import drives

GIB = 1024 ** 3
TIB = 1024 ** 4


def mount(path, total, free, label=""):
    return {"path": path, "label": label, "totalSpace": total,
            "freeSpace": free}


# -- which drive holds a root folder ----------------------------------------

def test_windows_root_folder_maps_to_its_drive_case_blind():
    mounts = [mount("C:\\", 500 * GIB, 100 * GIB, "C:"),
              mount("D:\\", 8 * TIB, 2 * TIB, "Media")]
    assert drives.mount_for("d:\\TV\\Shows", mounts) is mounts[1]
    assert drives.mount_for("D:\\Movies\\", mounts) is mounts[1]


def test_linux_root_folder_maps_to_its_mount():
    mounts = [mount("/", 100 * GIB, 10 * GIB), mount("/mnt/pool", 4 * TIB, TIB)]
    assert drives.mount_for("/mnt/pool/tv/", mounts) is mounts[1]


def test_longest_mount_prefix_wins():
    mounts = [mount("/data", 4 * TIB, TIB), mount("/data/media", 8 * TIB, TIB)]
    assert drives.mount_for("/data/media/tv", mounts) is mounts[1]
    assert drives.mount_for("/data/other", mounts) is mounts[0]


def test_a_mount_only_matches_whole_path_segments():
    mounts = [mount("/data/me", 4 * TIB, TIB)]
    assert drives.mount_for("/data/media/tv", mounts) is None


def test_a_root_with_no_mount_has_no_drive():
    mounts = [mount("D:\\", 8 * TIB, TIB)]
    assert drives.mount_for("E:\\Old", mounts) is None


# -- numbers that cannot be trusted are never guessed -----------------------

@pytest.mark.parametrize("row", [
    {"path": "D:\\", "totalSpace": None, "freeSpace": TIB},
    {"path": "D:\\", "totalSpace": 0, "freeSpace": 0},
    {"path": "D:\\", "totalSpace": 8 * TIB, "freeSpace": 0},
    {"path": "D:\\", "totalSpace": -8, "freeSpace": 4},
    {"path": "D:\\", "totalSpace": "8000", "freeSpace": "1000"},
    {"path": "D:\\", "totalSpace": 8 * TIB},
    {"path": "D:\\", "totalSpace": 8 * TIB, "freeSpace": 9 * TIB},
    {"path": "D:\\", "totalSpace": float("nan"), "freeSpace": 4},
    {"path": "D:\\", "totalSpace": True, "freeSpace": 1},
])
def test_unusable_numbers_give_no_drive(row):
    assert drives.drive_from_mount(row) is None


def test_usable_numbers_give_a_drive_with_its_label():
    got = drives.drive_from_mount(mount("D:\\", 8 * TIB, TIB, " Media "))
    assert got == {"label": "Media", "total": 8 * TIB, "free": TIB}


def test_root_on_an_unreadable_drive_counts_as_unreadable_not_as_a_guess():
    rows = [mount("D:\\", 8 * TIB, None)]
    assert drives.build(["D:\\TV"], rows) == ([], 1)


def test_longest_match_is_not_replaced_by_a_shorter_readable_mount():
    rows = [mount("D:\\", 8 * TIB, TIB), mount("D:\\Media", 0, 0)]
    assert drives.build(["D:\\Media\\TV"], rows) == ([], 1)


def test_a_failed_service_adds_to_the_unreadable_count():
    rows = [mount("D:\\", 8 * TIB, TIB, "Media")]
    found, unreadable = drives.build(["D:\\TV"], rows, failed=1)
    assert len(found) == 1
    assert unreadable == 1


def test_no_root_folders_is_unreadable_not_empty_success():
    assert drives.build([], [mount("D:\\", 8 * TIB, TIB)]) == ([], 0)
    assert drives.card_model([], 0)["unreadable"] is True


# -- one card per physical drive --------------------------------------------

def test_sonarr_and_radarr_reporting_one_drive_give_one_drive():
    rows = [mount("D:\\", 8 * TIB, 2 * TIB, "Media"),
            mount("D:\\", 8 * TIB, 2 * TIB + 4096, "Media")]
    found, unreadable = drives.build(["D:\\TV", "D:\\Movies"], rows)
    assert unreadable == 0
    assert [d["label"] for d in found] == ["Media"]


def test_free_space_moving_a_little_between_reads_is_still_one_drive():
    a = {"label": "A", "total": 8 * TIB, "free": 2 * TIB}
    b = {"label": "B", "total": 8 * TIB, "free": 2 * TIB + GIB // 2}
    assert drives.same_drive(a, b)


def test_two_drives_with_different_totals_are_two_drives():
    a = {"label": "A", "total": 8 * TIB, "free": 2 * TIB}
    b = {"label": "B", "total": 4 * TIB, "free": 2 * TIB}
    assert not drives.same_drive(a, b)


def test_two_drives_of_equal_size_but_far_apart_in_free_space_are_two():
    a = {"label": "A", "total": 8 * TIB, "free": 2 * TIB}
    b = {"label": "B", "total": 8 * TIB, "free": 6 * TIB}
    assert not drives.same_drive(a, b)


def test_two_real_drives_under_separate_roots_both_show():
    rows = [mount("D:\\", 8 * TIB, 2 * TIB, "Media"),
            mount("E:\\", 4 * TIB, TIB, "Old")]
    found, unreadable = drives.build(["D:\\TV", "E:\\Movies"], rows)
    assert unreadable == 0
    assert [d["label"] for d in found] == ["Media", "Old"]


# -- formatting --------------------------------------------------------------

@pytest.mark.parametrize("count,text", [
    (0, "0 B"),
    (512, "512 B"),
    (1536, "1.5 KB"),
    (int(1.2 * TIB), "1.2 TB"),
    (8 * TIB, "8.0 TB"),
    (150 * TIB, "150 TB"),
])
def test_bytes_read_in_the_largest_fitting_unit(count, text):
    assert drives.format_bytes(count) == text


def test_card_wording_matches_the_spec_example():
    model = drives.card_model(
        [{"label": "Media", "total": 8 * TIB, "free": int(1.2 * TIB)}], 0)
    card = model["cards"][0]
    assert card["free"] == "1.2 TB free"
    assert card["used"] == "6.8 TB of 8.0 TB used (85%)"
    assert card["pct"] == 85
    assert card["label"] == ""
    assert model["unreadable"] is False


def test_label_shows_only_when_there_is_more_than_one_drive():
    two = [{"label": "Media", "total": 8 * TIB, "free": TIB},
           {"label": "Old", "total": 4 * TIB, "free": TIB}]
    cards = drives.card_model(two, 0)["cards"]
    assert [c["label"] for c in cards] == ["Media", "Old"]


def test_unreadable_line_shows_beside_any_drive_that_did_read():
    model = drives.card_model([{"label": "", "total": 8 * TIB, "free": TIB}], 1)
    assert model["unreadable"] is True
    assert len(model["cards"]) == 1


# -- thresholds --------------------------------------------------------------

@pytest.mark.parametrize("total,free,pct,tone", [
    (1000, 160, 84, "size"),     # 84% used: normal
    (1000, 151, 85, "hold"),     # 84.9% shows as 85%, so it is warning
    (1000, 150, 85, "hold"),     # exactly 85%
    (1000, 56, 94, "hold"),      # 94.4%
    (1000, 55, 95, "problem"),   # 94.5% rounds half up to 95%: danger
    (1000, 50, 95, "problem"),   # exactly 95%
])
def test_usage_tone_follows_the_percentage_the_card_shows(total, free, pct, tone):
    assert drives.usage(total, free) == (pct, tone)


def test_a_full_drive_is_shown_as_full():
    assert drives.drive_from_mount(
        {"path": "D:\\", "totalSpace": 1000, "freeSpace": 0}) == {
            "label": "", "total": 1000, "free": 0}


# -- the demo store reads the same path as a live install --------------------

pytest.importorskip("nicegui")

from gui import demo  # noqa: E402


def test_demo_store_reports_one_sample_drive(tmp_path):
    store = demo.build(str(tmp_path))[0]
    found, unreadable = store.drive_space()
    assert unreadable == 0
    assert len(found) == 1
    model = drives.card_model(found, unreadable)
    assert model["cards"][0]["used"] == "6.8 TB of 8.0 TB used (85%)"


def test_demo_store_with_sonarr_down_still_shows_radarr_drive(tmp_path):
    store = demo.build(str(tmp_path), scenario="service-down")[0]
    found, unreadable = store.drive_space()
    assert len(found) == 1
    assert unreadable >= 1


def test_drive_card_is_painted_after_the_page_and_read_off_the_loop():
    import os
    main_py = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "gui", "main.py")
    with open(main_py, encoding="utf-8") as fh:
        source = fh.read()
    assert "STORE.drive_space" in source
    assert "ui.timer(0.2, do_drive" in source
