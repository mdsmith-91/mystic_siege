#!/usr/bin/env python3
"""Phase 0A local baseline regression harness for Mystic Siege multiplayer.

Exercises the real scene chain (MainMenu -> Lobby -> ClassSelect -> GameScene
-> GameOver), gameplay updates, rendering, per-player input ownership, XP
collection/upgrades, death/downed handling, and isolated save aggregation in
a headless, disposable-cwd process. See ``online_helpers.py`` for the
isolation contract (headless SDL drivers, temp save dir, cwd restoration).

Run standalone (CI pattern, no pytest):

    .venv/Scripts/python.exe tests/test_local_baseline.py

This suite encodes *healthy* behaviour only. The former ``hud-sparse-slot``
defect (a run started with non-contiguous PlayerSlot indices crashed the
first HUD draw with ``KeyError``) is FIXED by Phase 0B: HUD panel rects are
now keyed by the compact draw ordinal of the aligned players/XP pair. Its
permanent fail-first assertions live in ``tests/test_local_sparse_slots.py``
and the temporary probe was retired with the fix.

One known defect remains, reproduced on demand via ``--repro`` (documented
in ONLINE_MULTIPLAYER_TRACKER.md and ONLINE_MULTIPLAYER_HANDOFF.md) and
deliberately NOT encoded as a passing test here:

  * ``controller-crossover`` — with two identical-GUID controller claims,
     disconnecting one device silently remaps the other player's claim onto
     the surviving device instead of leaving it unresolved, so
     ``GameScene._disconnect_pause_active()`` never engages (ownership
     crossover). Reproduced with deterministic FakeJoystick identity fixtures;
     this is NOT evidence about physical controller hardware. Phase 0C owns
     the fix.

Exit codes:
    0  suite passed / known defect reproduced (repro mode)
    1  assertion failure / known defect NOT reproduced (repro mode)
"""

import argparse
import os
import sys
import traceback

# online_helpers pins headless SDL drivers and the repo import root before
# pygame is imported anywhere in this process.
import online_helpers as oh

import pygame
from settings import (
    BASE_XP_REQUIRED,
    HERO_CLASSES,
    PLAYER_COLORS,
    REVIVE_RADIUS,
    UPGRADE_MENU_CARD_COUNT,
)
from src.core.player_slot import PlayerSlot
from src.entities.xp_orb import XPOrb
from src.game_scene import GameScene
from src.systems.xp_system import XPSystem
from src.ui.class_select import ClassSelect
from src.ui.game_over import GameOver
from src.ui.lobby_scene import LobbyScene
from src.ui.main_menu import MainMenu

# stat id -> the Player attribute _apply_passive touches directly. Mirrors
# UpgradeSystem._apply_passive; values asserted are the PASSIVE_UPGRADES deltas.
_PASSIVE_PRIMARY_ATTR = {
    "max_hp": "base_max_hp",
    "speed_pct": "speed_bonus_pct",
    "pickup_radius_pct": "pickup_radius_bonus_pct",
    "armor": "base_armor",
    "regen_rate": "regen_rate",
    "xp_multiplier_pct": "xp_multiplier_bonus_pct",
    "cooldown_reduction": "base_cooldown_reduction",
    "crit_chance": "crit_chance",
    "spell_damage_multiplier_pct": "spell_damage_bonus_pct",
    "physical_damage_multiplier_pct": "physical_damage_bonus_pct",
    "dot_damage_bonus_pct": "dot_damage_bonus_pct",
    "area_size_bonus_pct": "area_size_bonus_pct",
    "base_damage_bonus_pct": "base_damage_bonus_pct",
}


def _player_state_snapshot(player):
    """Capture every mutable stat an upgrade choice could touch."""
    return {
        "hp": player.hp,
        "max_hp": player.max_hp,
        "base_max_hp": player.base_max_hp,
        "base_armor": player.base_armor,
        "armor": player.armor,
        "speed": player.speed,
        "base_speed": player.base_speed,
        "regen_rate": player.regen_rate,
        "crit_chance": player.crit_chance,
        "base_cooldown_reduction": player.base_cooldown_reduction,
        "cooldown_reduction": player.cooldown_reduction,
        "xp_multiplier": player.xp_multiplier,
        "base_xp_multiplier": player.base_xp_multiplier,
        "pickup_radius": player.pickup_radius,
        "base_pickup_radius": player.base_pickup_radius,
        "speed_bonus_pct": player.speed_bonus_pct,
        "pickup_radius_bonus_pct": player.pickup_radius_bonus_pct,
        "xp_multiplier_bonus_pct": player.xp_multiplier_bonus_pct,
        "spell_damage_bonus_pct": player.spell_damage_bonus_pct,
        "physical_damage_bonus_pct": player.physical_damage_bonus_pct,
        "dot_damage_bonus_pct": player.dot_damage_bonus_pct,
        "area_size_bonus_pct": player.area_size_bonus_pct,
        "base_damage_bonus_pct": player.base_damage_bonus_pct,
        "damage_multiplier": player.damage_multiplier,
        "weapons": [(w.name, w.level) for w in player.weapons],
    }


def _assert_choice_applied(choice, player, before):
    """Assert an upgrade choice landed on the owning player exactly once."""
    if "weapon_class" in choice:
        class_name = choice["weapon_class"]
        if choice["type"] == "upgrade":
            weapon = next(
                w for w in player.weapons if w.__class__.__name__ == class_name
            )
            assert weapon.level == 2, f"{class_name} should upgrade to level 2"
        else:  # new_weapon
            assert len(player.weapons) == len(before["weapons"]) + 1
            assert any(
                w.__class__.__name__ == class_name for w in player.weapons
            ), f"{class_name} was not added"
        return

    stat = choice["stat"]
    value = choice["value"]
    attr = _PASSIVE_PRIMARY_ATTR[stat]
    after = getattr(player, attr)
    assert abs(after - (before[attr] + value)) < 1e-9, (
        f"passive {stat} did not apply: {attr} {before[attr]} -> {after}"
    )
    # Derived effective stats must move in the expected direction.
    if stat == "speed_pct":
        assert player.speed > before["speed"]
    elif stat == "pickup_radius_pct":
        assert player.pickup_radius > before["pickup_radius"]
    elif stat == "xp_multiplier_pct":
        assert player.xp_multiplier > before["xp_multiplier"]
    elif stat == "max_hp":
        assert player.max_hp > before["max_hp"]
        assert player.hp > before["hp"]
    elif stat == "armor":
        assert player.armor > before["armor"]
    elif stat == "cooldown_reduction":
        assert player.cooldown_reduction > before["cooldown_reduction"]


def check_solo_scene_chain(session: oh.HarnessSession) -> None:
    """MainMenu -> Lobby -> ClassSelect -> GameScene via real keyboard events."""
    manager = session.manager
    assert isinstance(manager.current_scene, MainMenu), "session must start at MainMenu"

    # NEW RUN is the default selection; Enter starts the lobby.
    oh.drive(session, pygame.K_RETURN)
    assert isinstance(session.current_scene, LobbyScene)

    # WASD joins slot 0; Enter starts the run with that one slot.
    oh.drive(session, pygame.K_w)
    oh.drive(session, pygame.K_RETURN)
    assert isinstance(session.current_scene, ClassSelect)
    assert len(session.current_scene.slots) == 1
    slot = session.current_scene.slots[0]
    assert slot.index == 0
    assert slot.input_config["type"] == "keyboard"
    assert slot.input_config["scheme"] == "wasd"

    # Solo confirm: Enter selects the highlighted hero (Knight) and starts.
    oh.drive(session, pygame.K_RETURN)
    assert isinstance(session.current_scene, GameScene)
    scene = session.current_scene
    assert len(scene.players) == 1
    player = scene.players[0]
    assert player.hero_class == "Knight"
    assert player.slot.index == 0
    assert player.supports_revive is False
    assert len(player.weapons) == 1
    assert player.weapons[0].name == "Sword"
    assert player.hp == player.max_hp > 0.0

    # Rendering the fresh GameScene (1-player HUD layout) must work.
    oh.step_scene(session, render=True)


def check_world_update(session: oh.HarnessSession) -> None:
    """Real wave spawning, world updates, and rendering over ~2 s of frames."""
    scene = session.manager.current_scene
    assert isinstance(scene, GameScene)
    elapsed_before = scene.wave_manager.elapsed
    start_pos = scene.players[0].pos.copy()

    for _ in range(120):  # ~2 s at 60 Hz, updating and rendering every frame
        oh.step_scene(session, render=True)

    assert scene.wave_manager.elapsed > elapsed_before + 1.9
    # Skeleton waves spawn during the run (pack 2-4 for 1P, 5 s cadence);
    # the next wave is still >2 s away, so no second wave is expected here.
    assert len(scene.enemy_group) >= 2
    # No movement input: the player stays at spawn.
    assert scene.players[0].pos.distance_to(start_pos) < 1.0
    # No XP orbs yet: no level-ups, no upgrade menu.
    assert scene.xp_systems[0].current_xp == 0.0
    assert scene.xp_systems[0].current_level == 1
    assert scene.upgrade_menu is None
    assert scene.upgrade_queue == []


def check_solo_death_and_save(session: oh.HarnessSession) -> None:
    """Solo lethal damage: fade-out death, weapon freeze, save persistence."""
    scene = session.manager.current_scene
    assert isinstance(scene, GameScene)
    player = scene.players[0]
    weapon = player.weapons[0]
    frozen_timer = weapon.cooldown_timer

    # Lethal damage solo: fade-out death (no revive support in 1P).
    player.take_damage(player.hp + 9999.0)
    assert player.dying is True
    assert player.is_downed is False
    assert player.hp == 0.0
    assert player.death_timer > 0.0

    # Mid-fade: alpha tracks the death timer; weapon is not updated.
    oh.step_scene(session, render=True)
    assert player.dying is True
    assert 0 <= player._alpha < 255
    assert weapon.cooldown_timer == frozen_timer

    # Fade completes (~1 s), the player is removed, and game over takes over.
    for _ in range(70):
        oh.step_scene(session, render=True)
    assert player.alive() is False
    assert isinstance(session.manager.current_scene, GameOver)

    save = session.read_save()
    assert save is not None, "solo run must persist to the isolated temp save"
    assert save["total_runs"] == 1
    assert save["total_kills"] == 0
    assert save["highest_level"] == 1
    assert save["total_time_played"] > 0.0

    # Rendering the game-over screen must work.
    oh.step_scene(session, render=True)


def check_multiplayer_chain(session: oh.HarnessSession) -> None:
    """GameOver -> Lobby -> 2-slot ClassSelect -> GameScene with unique heroes."""
    assert isinstance(session.manager.current_scene, GameOver)

    # PLAY AGAIN (Enter) returns to the lobby.
    oh.drive(session, pygame.K_RETURN)
    assert isinstance(session.current_scene, LobbyScene)

    # WASD joins slot 0, arrows join slot 1, Enter starts both.
    oh.drive(session, pygame.K_w)
    oh.drive(session, pygame.K_UP)
    oh.drive(session, pygame.K_RETURN)
    assert isinstance(session.current_scene, ClassSelect)
    assert len(session.current_scene.slots) == 2

    # Slot 0 (WASD) confirms the highlighted hero (Knight) with Space.
    oh.drive(session, pygame.K_SPACE)
    assert isinstance(session.current_scene, ClassSelect)  # queue advances to slot 1

    # Slot 1 (arrows) confirms with Enter; Knight is locked, so Barbarian.
    oh.drive(session, pygame.K_RETURN)
    assert isinstance(session.current_scene, GameScene)
    scene = session.current_scene
    assert len(scene.players) == 2
    heroes = [p.hero_class for p in scene.players]
    assert heroes == ["Knight", "Barbarian"]
    assert len(set(heroes)) == 2, "heroes must be unique across slots"
    assert [p.slot.index for p in scene.players] == [0, 1]
    assert all(p.supports_revive for p in scene.players)
    assert scene.players[0].slot.input_config["scheme"] == "wasd"
    assert scene.players[1].slot.input_config["scheme"] == "arrows"

    # HUD renders both panels for the compact 2-player layout.
    oh.step_scene(session, render=True)
    assert set(scene.hud._get_panel_rects(2)) == {0, 1}


def check_movement_ownership(session: oh.HarnessSession) -> None:
    """Held WASD + arrows drive only their owning slot, with correct speeds."""
    scene = session.manager.current_scene
    assert isinstance(scene, GameScene)
    p0, p1 = scene.players
    before0, before1 = p0.pos.copy(), p1.pos.copy()

    with oh.held_keys(pygame.K_d, pygame.K_UP):
        for _ in range(30):  # 0.5 s at 60 Hz
            oh.step_scene(session, render=False)

    # Slot 0 (WASD, Knight 180 px/s) moves right only: dx ~= 90.
    assert abs((p0.pos.x - before0.x) - 90.0) < 0.5
    assert abs(p0.pos.y - before0.y) < 0.5
    # Slot 1 (arrows, Barbarian 205 px/s) moves up only: dy ~= -102.5.
    assert abs((before1.y - p1.pos.y) - 102.5) < 0.5
    assert abs(p1.pos.x - before1.x) < 0.5


def check_xp_shared_pool_and_upgrade_ownership(session: oh.HarnessSession) -> None:
    """Shared XP pool tie-break, owned upgrade menu, freeze, and consume-once."""
    scene = session.manager.current_scene
    assert isinstance(scene, GameScene)
    p0, p1 = scene.players
    xp0, xp1 = scene.xp_systems

    # Shared-pool tie-break: an orb equidistant from both players resolves to
    # the lowest slot index.
    p0.pos = pygame.math.Vector2(1400, 1400)
    p1.pos = pygame.math.Vector2(1500, 1400)
    tie_orb = XPOrb(pygame.math.Vector2(1450, 1400), 3, (scene.xp_orb_group,))
    XPSystem.update_all(scene.players, scene.xp_systems, scene.xp_orb_group)
    assert tie_orb.collected is True
    assert xp0.current_xp == 3.0 * p0.xp_multiplier
    assert xp1.current_xp == 0.0
    assert xp0.current_level == 1  # below the 50 XP first threshold

    # A 50-XP orb at slot 0's position triggers exactly one level-up and opens
    # the upgrade menu owned by slot 0's WASD device.
    level_orb = XPOrb(p0.pos.copy(), BASE_XP_REQUIRED, (scene.xp_orb_group,))
    oh.step_scene(session, render=True)
    assert xp0.current_level == 2
    assert xp0.levelup_count == 1  # menu open, not yet consumed
    menu = scene.upgrade_menu
    assert menu is not None
    assert menu.player is p0
    assert scene.active_upgrade_context == (p0, xp0)
    assert len(menu.choices) == UPGRADE_MENU_CARD_COUNT

    # World updates freeze while the owned upgrade menu is open.
    frozen_elapsed = scene.wave_manager.elapsed
    for _ in range(5):
        oh.step_scene(session, render=True)
    assert scene.wave_manager.elapsed == frozen_elapsed
    assert scene.upgrade_menu is menu and not menu.done

    # The other player's devices cannot touch slot 0's menu.
    hovered_before = menu.hovered
    oh.drive(session, pygame.K_UP)      # slot 1's arrow nav key
    oh.drive(session, pygame.K_RETURN)  # slot 1's confirm key
    assert menu.hovered == hovered_before
    assert not menu.done
    assert scene.upgrade_queue == []  # nothing re-queued while menu is open

    # Slot 0's own navigation keys move the highlight; its confirm applies.
    oh.drive(session, pygame.K_d)  # WASD right = owned nav
    assert menu.hovered == hovered_before + 1
    chosen = menu.choices[menu.hovered]
    before = _player_state_snapshot(p0)
    oh.drive(session, pygame.K_SPACE)  # WASD confirm = owned apply
    assert menu.done is True
    _assert_choice_applied(chosen, p0, before)

    # The completed menu is consumed exactly once; world updates resume.
    oh.step_scene(session, render=True)
    assert scene.upgrade_menu is None
    assert scene.active_upgrade_context is None
    assert xp0.levelup_count == 0
    assert xp0.current_level == 2
    assert scene.upgrade_queue == []
    oh.step_scene(session, render=True)
    assert scene.upgrade_menu is None  # stays consumed
    resumed = scene.wave_manager.elapsed
    oh.step_scene(session, render=True)
    assert scene.wave_manager.elapsed > resumed


def check_downed_and_aggregated_save(session: oh.HarnessSession) -> None:
    """2P downed state (no fade, frozen weapons) and aggregated save writes."""
    scene = session.manager.current_scene
    assert isinstance(scene, GameScene)
    save_before = session.read_save()
    assert save_before is not None

    p0, p1 = scene.players
    # Separate the players well beyond the revive radius so no auto-revive.
    p0.pos = pygame.math.Vector2(1400, 1400)
    p1.pos = pygame.math.Vector2(1700, 1600)
    assert (p0.pos - p1.pos).length() > REVIVE_RADIUS

    weapon0_timer = p0.weapons[0].cooldown_timer
    weapon1_timer = p1.weapons[0].cooldown_timer

    # Slot 0 goes down (multiplayer): no fade, revive support retained.
    p0.take_damage(p0.hp + 9999.0)
    assert p0.is_downed is True
    assert p0.is_alive is False
    assert p0.can_collect_xp is False
    assert p0.dying is False
    assert p0.hp == 0.0
    assert p0.revive_timer == 0.0

    # Downed player's weapons stop updating; the alive player's keep cycling.
    for _ in range(30):
        oh.step_scene(session, render=True)
    assert p0.weapons[0].cooldown_timer == weapon0_timer
    assert p1.weapons[0].cooldown_timer != weapon1_timer
    # No rescuer in range: no revive progress.
    assert p0.revive_timer == 0.0
    assert p0.is_downed is True
    assert p1.is_downed is False
    assert p1.is_alive is True

    # Down the last alive player: the run ends and stats aggregate.
    p1.take_damage(p1.hp + 9999.0)
    assert p1.is_downed is True
    oh.step_scene(session, render=True)  # revive sweep sees no survivors
    assert isinstance(session.manager.current_scene, GameOver)

    save = session.read_save()
    assert save["total_runs"] == save_before["total_runs"] + 1
    assert save["total_kills"] == save_before["total_kills"]  # no kills in either run
    assert save["highest_level"] == 2  # slot 0 reached level 2 during this run
    assert save["total_time_played"] > save_before["total_time_played"]

    # GameOver screen renders with party results.
    oh.step_scene(session, render=True)


def reproduce_controller_crossover() -> bool:
    """Reproduce the identical-controller ownership crossover (known defect).

    Two controllers sharing one GUID/name (a duplicated-device fixture, e.g.
    two instances of the same virtual controller) claim slots 0 and 1 by
    instance id. When one device disconnects, ``resolve_joystick_id``'s
    identity remap silently reassigns the *disconnected* slot's claim onto
    the surviving device (both slots resolve to instance 11), so
    ``GameScene._disconnect_pause_active()`` stays False and the crossover is
    never flagged. Healthy behaviour would leave slot 0 unresolved (pause /
    reclaim prompt) rather than silently sharing one device.

    Uses deterministic FakeJoystick identity fixtures only; this is NOT
    evidence about physical controller hardware and makes no claim about
    interactive or device-identity verification.

    Returns True when the crossover reproduces. Defect reproduction, NOT a
    passing regression test.
    """
    print("Reproducing known defect: identical-controller ownership crossover")
    with oh.isolated_game() as session:
        input_manager = session.input_manager
        oh.register_fake_joystick(session, 10, "Dup Virtual Controller", "GUID-DUP-123")
        oh.register_fake_joystick(session, 11, "Dup Virtual Controller", "GUID-DUP-123")

        cfg0 = input_manager.build_controller_input_config(10)
        cfg1 = input_manager.build_controller_input_config(11)
        assert cfg0["guid"] == cfg1["guid"], "fixture must share one GUID"

        slot0 = PlayerSlot(index=0, input_config=cfg0, hero_data=HERO_CLASSES[0], color=PLAYER_COLORS[0])
        slot1 = PlayerSlot(index=1, input_config=cfg1, hero_data=HERO_CLASSES[1], color=PLAYER_COLORS[1])
        scene = GameScene(slots=[slot0, slot1])

        # Healthy pre-state: each slot resolves to its own device; no pause.
        assert scene._resolved_controller_id_for_slot(slot0) == 10
        assert scene._resolved_controller_id_for_slot(slot1) == 11
        assert scene._disconnect_pause_active() is False

        # One identical-GUID device disconnects (instance 10).
        oh.disconnect_fake_joystick(session, 10)

        # Defect: slot 0's stale claim remaps onto slot 1's live device
        # through the shared GUID instead of staying unresolved.
        resolved0 = scene._resolved_controller_id_for_slot(slot0)
        resolved1 = scene._resolved_controller_id_for_slot(slot1)
        paused = scene._disconnect_pause_active()
        crossover = resolved0 == resolved1 == 11

        print(f"  after disconnecting instance 10: slot0 -> {resolved0}, slot1 -> {resolved1}")
        print(f"  _disconnect_pause_active() -> {paused} (healthy: True, slot0 unresolved)")
        if crossover and not paused:
            print("  REPRODUCED: both slots silently share controller 11; no pause/reclaim")
            print("  site: InputManager.resolve_joystick_id GUID remap (src/utils/input_manager.py)")
            print("        consumed by GameScene._resolved_controller_id_for_slot (src/game_scene.py)")
            return True
        print("  NOT REPRODUCED: ownership stayed resolved correctly (defect masked or fixed?)")
        return False


_REPRODUCTIONS = {
    # "hud-sparse-slot" retired with the Phase 0B fix; permanent assertions
    # now live in tests/test_local_sparse_slots.py.
    "controller-crossover": reproduce_controller_crossover,
}

_CHECKS = [
    ("solo scene chain (MainMenu -> Lobby -> ClassSelect -> GameScene)", check_solo_scene_chain),
    ("solo world update, wave spawning, and rendering", check_world_update),
    ("solo death fade-out and isolated save persistence", check_solo_death_and_save),
    ("two-player chain with unique heroes and slot ownership", check_multiplayer_chain),
    ("per-slot movement ownership (WASD vs arrows)", check_movement_ownership),
    ("shared XP pool tie-break and upgrade menu ownership", check_xp_shared_pool_and_upgrade_ownership),
    ("two-player downed state and aggregated save writes", check_downed_and_aggregated_save),
]


def run_baseline_suite() -> int:
    print("Mystic Siege local multiplayer baseline (Phase 0A)")
    print(f"  pygame {getattr(pygame.version, 'ver', '?')}  "
          f"(SDL {getattr(pygame.version, 'SDL_VERSION', '?')})")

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
    print("Local multiplayer baseline checks passed.")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--repro",
        choices=tuple(sorted(_REPRODUCTIONS)),
        help="Reproduce a known defect (documented, not fixed) and exit",
    )
    args = parser.parse_args(argv)

    if args.repro:
        reproduced = _REPRODUCTIONS[args.repro]()
        return 0 if reproduced else 1
    return run_baseline_suite()


if __name__ == "__main__":
    sys.exit(main())
