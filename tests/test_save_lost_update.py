#!/usr/bin/env python3
"""Regression test for MS-003: stale SaveSystem snapshots must not clobber
settings written through other instances in the same session.

SaveSystem instances cache their snapshot at construction, and only Game's
long-lived instance polls for external writes (reload_if_changed). The
singleton InputManager, constructed at app start, held such a stale instance:
rebinding a controller button (save_bindings) overwrote settings changed
later in the same session — e.g. a music volume slider change made through
the SettingsMenu's own instance — reverting them on disk.

These tests replicate that lost-update pattern against an isolated temp save
directory; the real saves/progress.json is never read or written.
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from src.systems.save_system import SaveSystem


def _isolated_env():
    """chdir into a fresh temp dir; return the previous cwd for restoration."""
    old_cwd = os.getcwd()
    os.chdir(tempfile.mkdtemp())
    return old_cwd


def _read_disk_save() -> dict:
    with open(os.path.join("saves", "progress.json")) as f:
        return json.load(f)


def test_settings_change_survives_stale_instance_write() -> None:
    # Simulate the reported session: an app-start snapshot (InputManager-style),
    # a later settings write through a different instance (SettingsMenu-style),
    # then a binding-style write from the stale instance.
    old_cwd = _isolated_env()
    try:
        app_start = SaveSystem()
        assert app_start.get_setting("music_volume") == 0.5

        settings_writer = SaveSystem()
        settings_writer.set_setting("music_volume", 0.9)
        assert _read_disk_save()["settings"]["music_volume"] == 0.9

        # The stale app-start instance writes controller bindings, exactly as
        # InputManager.save_bindings did.
        app_start.set_setting(
            "controller_bindings",
            app_start.data["settings"]["controller_bindings"],
        )

        # A reader constructed after both writes (next launch / Game reload)
        # must see the volume change and the new bindings.
        reader = SaveSystem()
        assert reader.get_setting("music_volume") == 0.9, (
            "music volume change was clobbered by a stale SaveSystem snapshot"
        )
        assert "controller_bindings" in reader.data["settings"]
    finally:
        os.chdir(old_cwd)


def test_run_stats_aggregate_on_latest_disk_state() -> None:
    old_cwd = _isolated_env()
    try:
        writer = SaveSystem()
        other = SaveSystem()
        other.set_setting("music_volume", 0.7)

        writer.update_after_run({"kills": 3, "time_survived": 12.5, "level": 4})

        reader = SaveSystem()
        assert reader.get_setting("music_volume") == 0.7, (
            "run-stats write clobbered a setting changed through another instance"
        )
        assert reader.data["total_runs"] == 1
        assert reader.data["total_kills"] == 3
        assert reader.data["highest_level"] == 4
    finally:
        os.chdir(old_cwd)


def test_normal_set_get_reload_and_reset_semantics_preserved() -> None:
    """Compatibility guard: the ordinary persistence paths must keep working."""
    old_cwd = _isolated_env()
    try:
        saver = SaveSystem()
        saver.set_setting("show_fps", True)
        assert SaveSystem().get_setting("show_fps") is True

        # reload_if_changed still picks up external writes.
        reader = SaveSystem()
        assert reader.reload_if_changed() is False  # no external change yet
        saver.set_setting("show_fps", False)
        # Filesystem timestamp granularity can be coarser than the write
        # interval, so poll until the change is observable before asserting
        # that reload detection works.
        deadline = time.monotonic() + 2.0
        while os.path.getmtime(os.path.join("saves", "progress.json")) == reader._last_mtime:
            if time.monotonic() > deadline:
                break
            time.sleep(0.01)
        assert reader.reload_if_changed() is True
        assert reader.get_setting("show_fps") is False

        # reset() still wipes to defaults.
        saver.set_setting("music_volume", 0.3)
        saver.reset()
        fresh = SaveSystem()
        assert fresh.get_setting("music_volume") == 0.5
        assert fresh.data["total_runs"] == 0
    finally:
        os.chdir(old_cwd)


def main() -> None:
    test_settings_change_survives_stale_instance_write()
    test_run_stats_aggregate_on_latest_disk_state()
    test_normal_set_get_reload_and_reset_semantics_preserved()
    print("Save lost-update regression checks passed.")


if __name__ == "__main__":
    main()