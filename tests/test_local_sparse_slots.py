#!/usr/bin/env python3
"""Phase 0B sparse-slot HUD regression test for Mystic Siege multiplayer.

Encodes the *permanent fail-first* assertions for the known ``hud-sparse-slot``
defect (ONLINE_MULTIPLAYER_TRACKER.md / ONLINE_MULTIPLAYER_IMPLEMENTATION.md
§2 and packet 0B): a run started with non-contiguous ``PlayerSlot.index``
values (e.g. only slot 1 filled after a lobby leave, or a controller pruned
mid-lobby) used to crash the first HUD draw with ``KeyError`` at
``src/ui/hud.py`` (``rect = layout[slot.index]``) because the panel layout
only carried compact indices for ``len(players)``.

Phase 0B fix: ``HUD.draw`` indexes cached panel rects by the compact draw
ordinal of the aligned players/XP pair instead of the sparse slot id. Panel
identity — P-label, badge color, revive ring, stat/buff readouts, threat
arrows — still comes from each player's original slot, and spawn offsets /
XP arbitration / menu ownership are untouched (they live outside the HUD).

Coverage (plan §4 packet 0B):
  1. The §2 crash scenario (slot ``[1]`` only) draws without ``KeyError``.
  2. All 15 nonempty sorted slot subsets of the 4-slot roster: exact panel
     count, valid non-overlapping on-screen rects, unchanged contiguous
     placement (compact ordinals of the ``len(players)`` layout), and stable
     per-slot identity (slot index, hero, color, spawn offset).
  3. Lobby *leave* (same-device toggle vacates a slot) and controller *prune*
     (``JOYDEVICEREMOVED`` drops a controller slot at start) each yield a run
     whose HUD panels keep original-slot identity at compact ordinals.

Each check runs in its own ``isolated_game()`` session: process-wide
singletons (InputManager, ResourceLoader, AudioManager, SaveSystem) and scene
state persist across scenarios within one process, so every check gets a
fresh temp cwd, scene manager, and controller roster.

Run standalone (CI pattern, no pytest):

    .venv/Scripts/python.exe tests/test_local_sparse_slots.py

Exit codes:
    0  all checks passed
    1  assertion failure

This test encodes healthy behaviour only. It makes no claim about physical
controllers or interactive rendering; joystick fixtures inject identity data
only. The manual gate for 0B (operator tries ``W,Up,W,Enter,Enter`` as
distinct presses, then three claims/remove-middle/start, inspecting panels,
arrows and score labels) is recorded separately in the tracker.
"""

import os
import sys
import traceback
from itertools import combinations

# online_helpers pins headless SDL drivers and the repo import root before
# pygame is imported anywhere in this process.
import online_helpers as oh

import pygame
from settings import (
    HERO_CLASSES,
    PLAYER_COLORS,
    SPAWN_OFFSETS,
    MAX_PLAYERS,
    HUD_PANEL_TUPLES,
    SCREEN_WIDTH,
    SCREEN_HEIGHT,
    WORLD_WIDTH,
    WORLD_HEIGHT,
)
from src.core.player_slot import PlayerSlot
from src.game_scene import GameScene
from src.ui.class_select import ClassSelect
from src.ui.lobby_scene import LobbyScene
from src.ui.main_menu import MainMenu

_WASD_CONFIG = {"type": "keyboard", "scheme": "wasd",
                "keys": {"up": 119, "down": 115, "left": 97, "right": 100,
                         "confirm": 32, "back": 1073742049}}
_ARROW_CONFIG = {"type": "keyboard", "scheme": "arrows",
                 "keys": {"up": 1073741906, "down": 1073741905, "left": 1073741904,
                          "right": 1073741903, "confirm": 13, "back": 1073742053}}


def _hero_name(index: int) -> str:
    """Hero name a directly-constructed slot at ``index`` would carry."""
    return HERO_CLASSES[index % len(HERO_CLASSES)]["name"]


def _make_slot(index: int, config: dict) -> PlayerSlot:
    """Build a lobby-shaped slot with a unique hero (hero_data filled)."""
    return PlayerSlot(
        index=index,
        input_config=dict(config),
        hero_data=HERO_CLASSES[index % len(HERO_CLASSES)],
        color=PLAYER_COLORS[index],
    )


def _draw_and_capture_panels(scene: GameScene, screen: pygame.Surface):
    """Draw the real GameScene, recording every panel the HUD places.

    Wraps ``HUD._draw_player_panel`` for the duration of one draw so the test
    can assert exact panel placement and identity without changing gameplay
    code. The real renderer still runs for every captured panel.
    """
    hud = scene.hud
    captured: list[dict] = []
    original = hud._draw_player_panel

    def spy(screen_arg, player, xp_system, rect, slot, camera, show_stat_bonuses):
        captured.append({
            "rect": rect.copy(),
            "slot_index": slot.index,
            "hero": player.hero_class,
            "color": slot.color,
        })
        return original(screen_arg, player, xp_system, rect, slot, camera, show_stat_bonuses)

    hud._draw_player_panel = spy
    try:
        scene.draw(screen)
    finally:
        hud._draw_player_panel = original
    return captured


def _assert_panel_contract(captured, subset, players, heroes):
    """Assert the 0B panel contract for one slot subset.

    * exact panel count (one per non-None slot)
    * rects equal the compact ordinals of the ``len(players)`` layout
      (unchanged for contiguous subsets; compact for sparse ones)
    * rects are on-screen, positive-sized and pairwise non-overlapping
    * identity per panel comes from the original slot: index, hero, color
    * spawn offsets stay on the original slot index (game_scene behaviour)
    """
    n = len(subset)
    assert len(captured) == n, f"expected {n} panels, drew {len(captured)}"

    expected_rects = [pygame.Rect(HUD_PANEL_TUPLES[n][ordinal]) for ordinal in range(n)]
    for i, rec in enumerate(captured):
        assert rec["rect"] == expected_rects[i], (
            f"panel {i} (slot {subset[i]}) rect {rec['rect']} != compact "
            f"layout rect {expected_rects[i]}"
        )
        assert rec["slot_index"] == subset[i], (
            f"panel {i} carries slot {rec['slot_index']}, expected {subset[i]}"
        )
        assert rec["hero"] == heroes[i], (
            f"panel {i} (slot {subset[i]}) hero label {rec['hero']!r} != {heroes[i]!r}"
        )
        assert rec["color"] == PLAYER_COLORS[subset[i]]
        assert players[i].hero_class == heroes[i], (
            f"player for slot {subset[i]} has hero {players[i].hero_class!r}, "
            f"expected {heroes[i]!r}"
        )

        rect = rec["rect"]
        assert rect.x >= 0 and rect.y >= 0, f"panel {i} off-screen origin {rect}"
        assert rect.right <= SCREEN_WIDTH and rect.bottom <= SCREEN_HEIGHT, (
            f"panel {i} exceeds screen bounds: {rect}"
        )
        assert rect.width > 0 and rect.height > 0, f"panel {i} has empty size"

    for a in range(n):
        for b in range(a + 1, n):
            assert not captured[a]["rect"].colliderect(captured[b]["rect"]), (
                f"panels {a} and {b} overlap: "
                f"{captured[a]['rect']} / {captured[b]['rect']}"
            )

    # Spawn offsets remain keyed by the original slot index, not the ordinal.
    center = pygame.math.Vector2(WORLD_WIDTH // 2, WORLD_HEIGHT // 2)
    for i, player in enumerate(players):
        expected = center + pygame.math.Vector2(SPAWN_OFFSETS[subset[i]])
        assert player.pos.distance_to(expected) < 1e-6, (
            f"player for slot {subset[i]} spawned at {player.pos}, "
            f"expected offset SPAWN_OFFSETS[{subset[i]}]"
        )


def check_sparse_slot_crash_scenario() -> None:
    """The §2 crash scenario: a run with only slot index 1 must draw.

    Pre-fix this raised ``KeyError: 1`` at the first GameScene HUD draw
    (``rect = layout[slot.index]`` against a 1-player layout keyed 0 only).
    Post-fix the single panel lands at compact ordinal 0 while keeping the
    original slot's identity.
    """
    with oh.isolated_game() as session:
        slot = _make_slot(1, _ARROW_CONFIG)
        scene = GameScene(slots=[slot])
        captured = _draw_and_capture_panels(scene, session.screen)
        _assert_panel_contract(captured, (1,), scene.players, (_hero_name(1),))
        # The lone panel uses the 1-player layout rect (top-left reference panel).
        assert captured[0]["rect"] == pygame.Rect(HUD_PANEL_TUPLES[1][0])


def check_all_slot_subsets() -> None:
    """All 15 nonempty sorted subsets of the 4-slot roster draw cleanly.

    For every subset: exact panel count, valid non-overlapping rects at the
    compact ordinals of the ``len(players)`` layout (contiguous subsets keep
    their historical placement exactly), and stable per-slot identity.
    """
    subsets = [
        combo
        for size in range(1, MAX_PLAYERS + 1)
        for combo in combinations(range(MAX_PLAYERS), size)
    ]
    assert len(subsets) == 15, "4-slot roster must yield 15 nonempty subsets"

    with oh.isolated_game() as session:
        for subset in subsets:
            slots = [_make_slot(index, _WASD_CONFIG) for index in subset]
            scene = GameScene(slots=slots)
            captured = _draw_and_capture_panels(scene, session.screen)
            heroes = tuple(_hero_name(index) for index in subset)
            _assert_panel_contract(captured, subset, scene.players, heroes)


def _lobby_to_class_select(session: oh.HarnessSession) -> LobbyScene:
    """MainMenu -> Lobby via the real scene chain; return the lobby scene."""
    assert isinstance(session.manager.current_scene, MainMenu)
    oh.drive(session, pygame.K_RETURN)  # NEW RUN default
    assert isinstance(session.current_scene, LobbyScene)
    return session.current_scene


def check_lobby_leave_keeps_identity() -> None:
    """Lobby leave: WASD joins, arrows join, WASD leaves again -> slot [1].

    Mirrors the §2 key sequence (``W, Up, W, Enter`` as distinct presses)
    through the real lobby pipeline; the vacated slot 0 leaves the roster,
    the run starts with ``PlayerSlot.index == 1``, and the HUD panel keeps
    original-slot identity at compact ordinal 0.
    """
    with oh.isolated_game() as session:
        lobby = _lobby_to_class_select(session)
        oh.drive(session, pygame.K_w)        # slot 0 joins (WASD)
        oh.drive(session, pygame.K_UP)       # slot 1 joins (arrows)
        oh.drive(session, pygame.K_w)        # WASD device presses again -> leaves
        assert lobby.slots[0] is None
        assert lobby.slots[1] is not None and lobby.slots[1].index == 1
        assert lobby.slots[2] is None and lobby.slots[3] is None

        oh.drive(session, pygame.K_RETURN)   # start with the one remaining slot
        assert isinstance(session.current_scene, ClassSelect)
        assert len(session.current_scene.slots) == 1
        assert session.current_scene.slots[0].index == 1

        # Solo confirm (arrows config confirm = Return) -> GameScene.
        oh.drive(session, pygame.K_RETURN)
        assert isinstance(session.current_scene, GameScene)
        scene = session.current_scene
        assert len(scene.players) == 1
        assert scene.players[0].slot.index == 1
        # ClassSelect highlights Knight by default; that hero locks in.
        assert scene.players[0].hero_class == "Knight"
        captured = _draw_and_capture_panels(scene, session.screen)
        _assert_panel_contract(captured, (1,), scene.players, ("Knight",))


def check_controller_prune_keeps_identity() -> None:
    """Controller prune: keyboard + controller join, controller unplugged.

    A fake joystick (identity fixture only) claims a controller slot; after
    ``JOYDEVICEREMOVED`` the lobby's ``_prune_disconnected_controllers``
    drops that slot at start, so the run keeps the keyboard slot and its HUD
    panel keeps original-slot identity.
    """
    with oh.isolated_game() as session:
        oh.register_fake_joystick(session, 20, "Prune Test Pad", "GUID-PRUNE-001")
        lobby = _lobby_to_class_select(session)
        oh.drive(session, pygame.K_w)        # slot 0 joins (WASD)

        # Controller confirm button (A / Cross = 0) joins the next open slot.
        joy_event = pygame.event.Event(pygame.JOYBUTTONDOWN, instance_id=20, button=0)
        oh.step_scene(session, events=[joy_event])
        assert lobby.slots[1] is not None
        assert lobby.slots[1].input_config["type"] == "controller"
        assert lobby.slots[1].input_config["joystick_id"] == 20

        # Unplug the controller; InputManager marks it disconnected.
        oh.disconnect_fake_joystick(session, 20)
        assert session.input_manager.is_joystick_connected(20) is False

        oh.drive(session, pygame.K_RETURN)   # start -> prune drops the controller slot
        assert isinstance(session.current_scene, ClassSelect)
        assert len(session.current_scene.slots) == 1
        assert session.current_scene.slots[0].index == 0
        assert session.current_scene.slots[0].input_config["scheme"] == "wasd"

        oh.drive(session, pygame.K_RETURN)   # solo confirm -> GameScene
        assert isinstance(session.current_scene, GameScene)
        scene = session.current_scene
        assert len(scene.players) == 1
        assert scene.players[0].slot.index == 0
        assert scene.players[0].hero_class == "Knight"
        captured = _draw_and_capture_panels(scene, session.screen)
        _assert_panel_contract(captured, (0,), scene.players, ("Knight",))


def check_leave_and_prune_combined() -> None:
    """Leave and prune in one session: final membership is slot [1] alone.

    WASD joins slot 0, arrows join slot 1, a controller joins slot 2, the
    controller is unplugged (pruned at start) and WASD leaves again, so the
    run starts with ``PlayerSlot.index == 1`` only.
    """
    with oh.isolated_game() as session:
        oh.register_fake_joystick(session, 21, "Combined Test Pad", "GUID-COMBINED-001")
        lobby = _lobby_to_class_select(session)
        oh.drive(session, pygame.K_w)        # slot 0 (WASD)
        oh.drive(session, pygame.K_UP)       # slot 1 (arrows)

        joy_event = pygame.event.Event(pygame.JOYBUTTONDOWN, instance_id=21, button=0)
        oh.step_scene(session, events=[joy_event])
        assert lobby.slots[2] is not None
        assert lobby.slots[2].input_config["joystick_id"] == 21

        oh.disconnect_fake_joystick(session, 21)
        oh.drive(session, pygame.K_w)        # WASD device leaves -> slot 0 vacated
        assert lobby.slots[0] is None

        oh.drive(session, pygame.K_RETURN)   # start -> prune drops slot 2, slot 1 remains
        assert isinstance(session.current_scene, ClassSelect)
        assert len(session.current_scene.slots) == 1
        assert session.current_scene.slots[0].index == 1
        assert session.current_scene.slots[0].input_config["scheme"] == "arrows"

        oh.drive(session, pygame.K_RETURN)   # solo confirm -> GameScene
        assert isinstance(session.current_scene, GameScene)
        scene = session.current_scene
        assert len(scene.players) == 1
        assert scene.players[0].slot.index == 1
        assert scene.players[0].hero_class == "Knight"
        captured = _draw_and_capture_panels(scene, session.screen)
        _assert_panel_contract(captured, (1,), scene.players, ("Knight",))


_CHECKS = [
    ("sparse slot [1] draws without KeyError (the §2 crash scenario)",
     check_sparse_slot_crash_scenario),
    ("all 15 nonempty slot subsets: panel count, rects, identity, spawn offsets",
     check_all_slot_subsets),
    ("lobby leave vacates slot; HUD keeps original identity",
     check_lobby_leave_keeps_identity),
    ("controller prune drops slot; HUD keeps original identity",
     check_controller_prune_keeps_identity),
    ("leave + controller prune combined membership",
     check_leave_and_prune_combined),
]


def run_sparse_slot_suite() -> int:
    print("Mystic Siege sparse-slot HUD regression (Phase 0B)")
    print(f"  pygame {getattr(pygame.version, 'ver', '?')}  "
          f"(SDL {getattr(pygame.version, 'SDL_VERSION', '?')})")

    repo_save_before = oh.repo_save_fingerprint()
    cwd_before = os.getcwd()
    failures = []

    for name, check in _CHECKS:
        try:
            check()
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
    print("Sparse-slot HUD checks passed.")
    return 0


def main(argv=None) -> int:
    return run_sparse_slot_suite()


if __name__ == "__main__":
    sys.exit(main())
