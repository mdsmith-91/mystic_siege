#!/usr/bin/env python3
"""Phase 0C controller-ownership regression harness for Mystic Siege.

Fail-first coverage for the controller-crossover defect documented in
ONLINE_MULTIPLAYER_TRACKER.md / ONLINE_MULTIPLAYER_HANDOFF.md:

  With two identical-GUID controller claims, disconnecting one device silently
  remaps the other player's claim onto the surviving device instead of leaving
  it unresolved, so ``GameScene._disconnect_pause_active()`` never engages
  (ownership crossover: one physical controller can drive two heroes).

Contract after the Phase 0C fix (``src/core/controller_claims.py``):

  * Controller claims are resolved as a roster, not per lookup: original live
    claims are reserved first (slot order), and only a *unique, unclaimed,
    strong-identity* (GUID or non-name profile key) live candidate is ever
    auto-remapped, and only for a single unresolved slot.
  * A slot whose device disconnected stays unresolved: the disconnect pause
    engages and the seat remains frozen until it is safely resolved.
  * Explicit reclaim (Confirm/Start press from an unclaimed plausible device)
    binds at most one unresolved slot and never steals a device already
    claimed by another slot.
  * Ambiguous (2+ identical-GUID candidates) or name-only candidates never
    auto-assign; they require explicit reclaim.
  * Solo keyboard movement and single-player behavior are unchanged.

All controller fixtures are deterministic ``FakeJoystick`` identity injections
(``tests/online_helpers.py``). These checks are NOT evidence about physical
controller hardware and do not replace the manual device-identity gates in
``docs/MULTIPLAYER_READINESS_GATE_REVIEW.md``.

Run standalone (CI pattern, no pytest):

    .venv/Scripts/python.exe tests/test_controller_claims.py

Exit codes:
    0  all checks passed
    1  one or more checks failed
"""

import os
import sys
import traceback

# online_helpers pins headless SDL drivers and the repo import root before
# pygame is imported anywhere in this process.
import online_helpers as oh

import pygame
from settings import (
    CONTROLLER_CONFIRM_BUTTON,
    HERO_CLASSES,
    KEYBOARD_WASD_BINDINGS,
    PLAYER_COLORS,
)
from src.core.player_slot import PlayerSlot
from src.game_scene import GameScene
from src.ui.class_select import ClassSelect
from src.ui.upgrade_menu import UpgradeMenu
from src.utils.input_manager import InputManager

DUP_NAME = "Dup Virtual Controller"
DUP_GUID = "GUID-DUP-123"


class AxisFakeJoystick(oh.FakeJoystick):
    """FakeJoystick with a settable stick position for movement checks."""

    def __init__(self, instance_id: int, name: str, guid: str, axes=(0.0, 0.0)):
        super().__init__(instance_id, name, guid)
        self._axes = tuple(axes)

    def get_axis(self, index: int) -> float:
        return self._axes[index] if 0 <= index < len(self._axes) else 0.0


def reset_controller_fixtures(session: oh.HarnessSession) -> None:
    """Clear all controller state so each check starts from an empty roster.

    ``InputManager`` is a process-wide singleton; without this, fixtures from
    earlier checks would leak into later checks in the same process.
    """
    manager = session.input_manager
    manager._joysticks.clear()
    manager._joystick_meta.clear()
    manager._axis_dir.clear()
    manager._axis_timer.clear()
    manager._hat_state.clear()
    manager._button_state.clear()


def register_controller(session, instance_id, name=DUP_NAME, guid=DUP_GUID, axes=(0.0, 0.0)):
    """Inject a fake controller the same way a real JOYDEVICEADDED would."""
    joy = AxisFakeJoystick(instance_id, name, guid, axes)
    session.input_manager._register_joystick(joy)
    return joy


def controller_slot(index: int, instance_id: int, hero_index: int) -> PlayerSlot:
    cfg = InputManager.instance().build_controller_input_config(instance_id)
    return PlayerSlot(
        index=index,
        input_config=cfg,
        hero_data=HERO_CLASSES[hero_index % len(HERO_CLASSES)],
        color=PLAYER_COLORS[index],
    )


def confirm_press(instance_id: int) -> pygame.event.Event:
    return pygame.event.Event(
        pygame.JOYBUTTONDOWN, instance_id=instance_id, button=CONTROLLER_CONFIRM_BUTTON
    )


def _resolved_ids(scene: GameScene, slots: list[PlayerSlot]) -> list[int | None]:
    return [scene._resolved_controller_id_for_slot(slot) for slot in slots]


def _assert_no_duplicate_bindings(ids: list[int | None]) -> None:
    live = [joystick_id for joystick_id in ids if joystick_id is not None]
    assert len(live) == len(set(live)), f"duplicate controller bindings: {ids}"


def check_same_guid_one_removed(session: oh.HarnessSession) -> None:
    """One of two identical-GUID devices disconnects: the seat stays frozen.

    Pre-Phase-0C the stale claim silently remapped onto the surviving device
    (assignments ``[11, 11]``), ``_disconnect_pause_active()`` stayed False,
    and the surviving pad could drive the disconnected seat's hero.
    """
    reset_controller_fixtures(session)
    register_controller(session, 10)
    joy11 = register_controller(session, 11)

    slot0 = controller_slot(0, 10, 0)
    slot1 = controller_slot(1, 11, 1)
    scene = GameScene(slots=[slot0, slot1])

    # Healthy pre-state: each slot owns its own device; no disconnect pause.
    assert scene._disconnect_pause_active() is False
    assert _resolved_ids(scene, [slot0, slot1]) == [10, 11]

    # One identical-GUID device disconnects.
    oh.disconnect_fake_joystick(session, 10)

    # The disconnected seat must stay unresolved (frozen), not remap onto the
    # surviving device, and the disconnect pause must engage.
    assert scene._resolved_controller_id_for_slot(slot0) is None
    assert scene._resolved_controller_id_for_slot(slot1) == 11
    assert scene._disconnect_pause_active() is True
    _assert_no_duplicate_bindings(_resolved_ids(scene, [slot0, slot1]))

    # The surviving pad must not move the disconnected seat's hero: the scene
    # stays frozen while any seat is unresolved.
    joy11._axes = (1.0, 0.0)
    before = [player.pos.copy() for player in scene.players]
    # The scene was constructed directly (not via SceneManager), so step it
    # directly; the disconnect pause must freeze sprite updates inside it.
    for _ in range(30):
        scene.update(oh.DEFAULT_DT)
    assert scene.players[0].pos == before[0]
    assert scene.players[1].pos == before[1]

    # An identical-identity replacement device reconnects. Exactly one
    # unclaimed strong-identity candidate exists for the one unresolved seat,
    # so the seat safely auto-rebinds and the freeze lifts.
    register_controller(session, 12)
    assert scene._resolved_controller_id_for_slot(slot0) == 12
    assert scene._resolved_controller_id_for_slot(slot1) == 11
    assert scene._disconnect_pause_active() is False
    assert slot0.input_config["joystick_id"] == 12
    _assert_no_duplicate_bindings(_resolved_ids(scene, [slot0, slot1]))


def check_both_removed_one_replugged(session: oh.HarnessSession) -> None:
    """Both devices disconnect; identical candidates require explicit reclaim.

    Two unresolved seats can never be auto-paired onto identical-GUID devices
    (identity cannot be proved), but each explicit Confirm press binds exactly
    one seat — the active reclaim owner — and never the other seat's device.
    """
    reset_controller_fixtures(session)
    register_controller(session, 10)
    register_controller(session, 11)

    slot0 = controller_slot(0, 10, 0)
    slot1 = controller_slot(1, 11, 1)
    scene = GameScene(slots=[slot0, slot1])
    assert scene._disconnect_pause_active() is False

    oh.disconnect_fake_joystick(session, 10)
    oh.disconnect_fake_joystick(session, 11)

    # Both seats unresolved; with no live device nothing can bind.
    assert _resolved_ids(scene, [slot0, slot1]) == [None, None]
    assert scene._disconnect_pause_active() is True

    # One identical-identity device reconnects. Two unresolved seats must not
    # be auto-paired onto identical-GUID candidates.
    register_controller(session, 12)
    assert _resolved_ids(scene, [slot0, slot1]) == [None, None]
    assert scene._disconnect_pause_active() is True

    # Explicit reclaim from the unclaimed device binds exactly one seat (the
    # active reclaim owner); the other seat stays frozen with its stale claim.
    scene.handle_events([confirm_press(12)])
    assert scene._resolved_controller_id_for_slot(slot0) == 12
    assert scene._resolved_controller_id_for_slot(slot1) is None
    assert scene._disconnect_pause_active() is True
    assert slot1.input_config["joystick_id"] == 11

    # The reclaimed device is now owned: a second Confirm from the same device
    # must not steal it for the other seat.
    scene.handle_events([confirm_press(12)])
    assert scene._resolved_controller_id_for_slot(slot1) is None

    # A second device reconnects: the one remaining seat has a unique
    # unclaimed strong candidate, so it safely auto-reconnects.
    register_controller(session, 13)
    assert scene._resolved_controller_id_for_slot(slot1) == 13
    assert scene._disconnect_pause_active() is False
    _assert_no_duplicate_bindings(_resolved_ids(scene, [slot0, slot1]))


def check_name_only_requires_explicit_reclaim(session: oh.HarnessSession) -> None:
    """Name-only identity never auto-remaps; explicit reclaim still works."""
    reset_controller_fixtures(session)
    register_controller(session, 10, name="PadName", guid=None)
    register_controller(session, 11, name="PadName", guid=None)

    slot0 = controller_slot(0, 10, 0)
    slot1 = controller_slot(1, 11, 1)
    scene = GameScene(slots=[slot0, slot1])
    assert scene._disconnect_pause_active() is False

    oh.disconnect_fake_joystick(session, 10)
    oh.disconnect_fake_joystick(session, 11)
    register_controller(session, 12, name="PadName", guid=None)

    # Even with a unique live candidate, name-only identity is not strong
    # enough to auto-rebind either seat.
    assert _resolved_ids(scene, [slot0, slot1]) == [None, None]
    assert scene._disconnect_pause_active() is True

    # Explicit Confirm from the unclaimed name-only device reclaims exactly
    # one seat; the other seat stays frozen.
    scene.handle_events([confirm_press(12)])
    assert scene._resolved_controller_id_for_slot(slot0) == 12
    assert scene._resolved_controller_id_for_slot(slot1) is None
    assert scene._disconnect_pause_active() is True


def check_distinct_guid_reconnect(session: oh.HarnessSession) -> None:
    """Distinct-identity replacement: unique strong reconnect is preserved.

    A different-GUID device may only ever match its own slot's claim, and the
    rebound seat's player moves from its own (new) device while the other
    player's device does not drive them.
    """
    reset_controller_fixtures(session)
    register_controller(session, 10, name="Pad A", guid="GUID-A")
    register_controller(session, 11, name="Pad B", guid="GUID-B")

    slot0 = controller_slot(0, 10, 0)
    slot1 = controller_slot(1, 11, 1)
    scene = GameScene(slots=[slot0, slot1])
    assert scene._disconnect_pause_active() is False

    oh.disconnect_fake_joystick(session, 10)
    # Different-model replacement: a unique strong-identity candidate for one
    # unresolved seat, so the safe automatic reconnect is preserved.
    register_controller(session, 12, name="Pad A", guid="GUID-A", axes=(1.0, 0.0))
    assert scene._resolved_controller_id_for_slot(slot0) == 12
    assert scene._resolved_controller_id_for_slot(slot1) == 11
    assert scene._disconnect_pause_active() is False

    # The rebound seat's player moves from its own device; the other player
    # stays put on theirs.
    before = [player.pos.copy() for player in scene.players]
    for _ in range(30):
        scene.update(oh.DEFAULT_DT)
    assert (scene.players[0].pos - before[0]).length() > 10.0
    assert (scene.players[1].pos - before[1]).length() < 1.0


def check_class_select_roster_aware(session: oh.HarnessSession) -> None:
    """Class select resolves against confirmed AND pending seats.

    The pending seat's device disconnected; the surviving device belongs to
    the CONFIRMED seat, so the pending seat must stay unresolved instead of
    crossing over onto the confirmed seat's device.
    """
    reset_controller_fixtures(session)
    register_controller(session, 10)
    register_controller(session, 11)

    confirmed_slot = controller_slot(0, 11, 0)  # locked-in seat owns 11
    pending_slot = controller_slot(1, 10, 1)    # queued seat claims 10
    screen = ClassSelect(slots=[pending_slot], confirmed_slots=[confirmed_slot])
    assert screen._resolved_controller_id() == 10

    oh.disconnect_fake_joystick(session, 10)

    # The pending seat stays unresolved; the confirmed seat's device is never
    # remapped into the pending seat's claim.
    assert screen._resolved_controller_id() is None
    assert pending_slot.input_config["joystick_id"] == 10
    assert "controller disconnected" in screen._controller_hint_text()
    assert InputManager.instance().is_joystick_connected(11)


def check_upgrade_menu_roster_aware(session: oh.HarnessSession) -> None:
    """Upgrade menu resolves against the whole roster, not just its owner.

    The owner's device disconnected; the surviving device belongs to the OTHER
    slot, so the menu stays in its disconnected state and a Confirm from the
    other slot's device must not steal it.
    """
    reset_controller_fixtures(session)
    register_controller(session, 10)
    register_controller(session, 11)

    slot0 = controller_slot(0, 10, 0)
    slot1 = controller_slot(1, 11, 1)
    scene = GameScene(slots=[slot0, slot1])
    oh.disconnect_fake_joystick(session, 10)

    # The menu must see the full roster: the surviving device is claimed by
    # the other slot, so this menu's seat stays unresolved.
    menu = UpgradeMenu([], scene.upgrade_system, scene.players[0], slots=scene.slots)
    assert menu._resolved_controller_id() is None
    assert "Controller disconnected" in menu._controller_hint_text()

    # A Confirm from the other slot's device must not steal it for this menu.
    menu.handle_events([confirm_press(11)])
    assert menu.done is False
    assert menu.hovered == 0
    assert slot0.input_config["joystick_id"] == 10
    assert scene._disconnect_pause_active() is True


def check_solo_keyboard_movement_unchanged(session: oh.HarnessSession) -> None:
    """Solo keyboard movement is untouched by the controller-claims work."""
    reset_controller_fixtures(session)
    slot = PlayerSlot(
        index=0,
        input_config={
            "type": "keyboard",
            "scheme": "wasd",
            "keys": dict(KEYBOARD_WASD_BINDINGS),
        },
        hero_data=HERO_CLASSES[0],
        color=PLAYER_COLORS[0],
    )
    scene = GameScene(slots=[slot])
    assert scene._disconnect_pause_active() is False

    player = scene.players[0]
    before = player.pos.copy()
    with oh.held_keys(pygame.K_d):
        for _ in range(30):  # 0.5 s at 60 Hz; Knight 180 px/s -> dx ~= 90
            scene.update(oh.DEFAULT_DT)
    assert abs((player.pos.x - before.x) - 90.0) < 0.5
    assert abs(player.pos.y - before.y) < 0.5


_CHECKS = [
    ("same-GUID one device removed: frozen seat, no crossover", check_same_guid_one_removed),
    ("both devices removed: explicit reclaim binds one seat at a time", check_both_removed_one_replugged),
    ("name-only identity: never auto-remaps, explicit reclaim only", check_name_only_requires_explicit_reclaim),
    ("distinct-GUID replacement: unique strong reconnect preserved", check_distinct_guid_reconnect),
    ("class select: roster-aware across confirmed and pending seats", check_class_select_roster_aware),
    ("upgrade menu: full-roster resolution, no steal from other slot", check_upgrade_menu_roster_aware),
    ("solo keyboard movement unchanged", check_solo_keyboard_movement_unchanged),
]


def run_controller_claims_suite() -> int:
    print("Mystic Siege controller-claims regression (Phase 0C)")
    repo_save_before = oh.repo_save_fingerprint()
    cwd_before = os.getcwd()
    failures = []

    with oh.isolated_game() as session:
        for name, check in _CHECKS:
            try:
                check(session)
                print(f"  PASS  {name}")
            except Exception:
                failures.append(name)
                print(f"  FAIL  {name}")
                traceback.print_exc()

    # Isolation proof: the real save and the working directory must be untouched.
    repo_save_after = oh.repo_save_fingerprint()
    assert repo_save_before == repo_save_after, "harness touched the real saves/progress.json"
    assert os.getcwd() == cwd_before, "working directory was not restored"

    if failures:
        print(f"FAILED: {len(failures)} check(s): " + "; ".join(failures))
        return 1
    print("Controller-claims checks passed.")
    return 0


def main(argv=None) -> int:
    return run_controller_claims_suite()


if __name__ == "__main__":
    sys.exit(main())
