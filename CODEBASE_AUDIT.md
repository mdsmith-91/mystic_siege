# Mystic Siege — Comprehensive Codebase Audit

**Date:** 2026-07-17 (audit session) · **Scope:** review-only; no source/config/asset/test files were modified during the audit's production. This document is the only file written.
**Remediation status (post-audit, 2026-07-17):** the three P0 findings — MS-001, MS-002, MS-003 — were independently re-validated, reproduced with regression tests that fail pre-fix, and fixed. See §12 and `REMEDIATION_REPORT.md`. All other findings remain open.
**Method:** static reading of the full Python source surface, targeted line-level verification, and non-destructive executed proofs (PoCs) where safe. All commands are listed in §10 with real results. Measured vs. theoretical performance claims are separated in §5.

**Environment (observed, not assumed):**
- Repo: local Mystic Siege working tree (Windows dev machine), git branch `main` (clean working tree at audit start), tracking `origin/main`.
- Python **3.12.10** in `.venv` (docs claim 3.12.13 — see MS-014). pygame-ce **2.5.7** (SDL 2.32.10).
- `requirements.txt`: `pygame-ce>=2.5.0`, `pytmx>=3.32`, `numpy>=1.26`. `requirements-dev.txt`: `pyinstaller>=6.0`.
- All execution used `.venv/Scripts/python.exe` (system Python lacks pygame-ce) with `SDL_VIDEODRIVER=dummy` / `SDL_AUDIODRIVER=dummy` where a display/audio device was touched.

---

## 1. Executive Summary

Mystic Siege is a single-machine, top-down survivor roguelite (Python + pygame-ce). The architecture is clean and consistent for its size: a `Game` shell owns a `SceneManager` and a `SaveSystem`; scenes (`MainMenu`, `Lobby`, `ClassSelect`, `GameScene`, `GameOver`, `SettingsMenu`, `StatsMenu`) are rebuilt fresh on entry for gameplay scenes; entities are pygame sprites organized in `pygame.sprite.Group`s; systems (collision, XP, pickups, waves, upgrades) are stateless-ish helpers driven from `GameScene.update()`. Tunables live in a single 1,530-line `settings.py`, which matches the project's stated intent. The 1–4 player local co-op refactor is structurally complete (slot collections, `PlayerSlot` metadata vs. `Player` runtime state, synthetic controller events with device identity), and single-player remains the first-class path.

**Overall assessment:** the codebase is in good shape — no crash-level or data-corruption-level critical defects found. The most important findings are:

1. **A deterministic save-data-loss path** (MS-003, proven by execution) — **REMEDIATED post-audit (§12):** `InputManager` holds `SaveSystem` instances that are never reloaded, so saving controller bindings mid-session overwrites settings changed earlier in the same session.
2. **An intermittent damage-skip bug** (MS-002, proven by PoC) — **REMEDIATED post-audit (§12):** enemy hit-tracking uses `id(self)`, and CPython recycles object addresses (8/20 trials in the audit's throwaway PoC; 17/20 measured in remediation re-validation without intervening `gc.collect()`), so piercing projectiles / area patches can silently skip damage on a newly spawned enemy that reused a dead enemy's id.
3. **The project's own health check fails on the primary dev platform** (MS-001) — **REMEDIATED post-audit (§12):** `run_check.py` prints a `✓` character that crashes under Windows' cp1252 console, exiting 1 before completing. CI (ubuntu) is unaffected, so the failure is invisible to the pipeline that guards it.
4. **Several confirmed consistency/robustness gaps** (armor/crit caps, silent wave-data fallback, camera zoom snap, scene-constructor save side effect) that are low-severity individually but accumulate as maintainability debt.
5. **No real test suite**: CI runs only an import smoke check; two standalone scripts exist; there is no pytest, no linter, and no runtime smoke test of the game loop. The multiplayer readiness gate (`docs/MULTIPLAYER_READINESS_GATE_REVIEW.md`) is still open pending runtime 1P/2P/3P verification — this audit is static and does **not** close that gate.

Performance: one **measured** hot spot (per-hit `pygame.font.SysFont` construction in damage numbers, ~0.16 ms/call vs ~0.002 ms for a cached font render — ~80×), plus **theoretical** (unmeasured) O(n²) collision and per-frame allocation costs that are fine at current scale but will not scale to large late-game enemy counts without a spatial grid.

Baseline status (real results, §10): `run_check.py` imports all 62 modules successfully but then exits 1 on a Windows console encoding error; both existing test scripts pass; the audit introduces no regressions. Post-audit remediation baseline (§12): `run_check.py` exits 0 on Windows consoles; five test scripts pass (two pre-existing, three new regression tests); real save data untouched.

---

## 2. Architecture Overview

### 2.1 Entry and lifecycle

```
main.py
  ├─ mixer pre-init → pygame.init() → fullscreen SCALED vsync display (cursor's display index)
  ├─ detect_refresh_rate() → InputManager.instance().scan()
  └─ Game(screen, clock, refresh_rate) → game.run()   [try/finally pygame.quit()]
```

- `src/game.py` — top loop. Owns the **long-lived** `SaveSystem` (`game.py:20`). `run()` calls `save_system.reload_if_changed()` **every frame** (`game.py:92`) and re-reads `fps_cap` from save each frame, clamped to the detected refresh rate. Screenshot capture (`game.py:45-51`) writes PNGs under a settings-driven dir and starts a fade notice timer; the notice font is loaded via `ResourceLoader` (bundled font, good).
- `src/scene_manager.py` — scene registry. `Playing`, `GameOver`, `Lobby`, `ClassSelect` are in `_ALWAYS_FRESH` and are **reconstructed on every entry** (no state reuse). Scene transitions pass lightweight kwargs only (no live sprites/handles) — matches the AGENTS.md rule.
- `src/game_scene.py` (1,107 lines) — the gameplay scene. `update()` order: settings overlay → disconnect-pause handling (`:839`) → paused branch (`:845`) → upgrade-menu branch (`:848`) → FPS smoothing → `all_sprites.update(dt)` → `projectile_group.update(dt)` (kept separate) → wave/collision/XP/pickup/revive → draw. `handle_events()` delegates to the settings overlay when open; the upgrade menu blocks all input except `pygame.QUIT`. Pause menu geometry uses a hardcoded 100 px step (`SCREEN_HEIGHT//2 - 100`) — see §6.

### 2.2 Entities and systems

- **Entities** (`src/entities/`): `BaseEntity` (pos/vel/rect/image, `sprite_id = id(self)` at `base_entity.py:21`, armor-aware `take_damage` at `:32-39`), `Player` (HP/armor/downed/revive/`heal_per_xp`, own `take_damage` override at `player.py:430` that does **not** call super and re-implements armor), `Enemy` + 7 subclasses (`enemies/`), `Projectile` + `ArcaneBoltProjectile`, `XPOrb`, `Pickup`, effects (`DamageNumber`, `DeathExplosion`, etc.).
- **Weapons** (`src/weapons/`, 17 files): `BaseWeapon` (cooldown timer, shared `_scaled_damage`/`_scaled_dot_damage`, pierce flags, L5 int-flag upgrades), `factory.py` with `WEAPON_CLASS_REGISTRY`/`create_weapon()` (matches the AGENTS.md single-construction-point rule). 14 weapons total, all 5 upgrade levels.
- **Systems** (`src/systems/`): `CollisionSystem` (player↔enemy contact, projectile↔enemy, enemy-projectile↔player, weapon hits, enemy separation), `XPSystem` (shared-pool orbs, closest-player with lowest-slot-index tiebreak, `heal_per_xp` hook), `PickupSystem` (same tiebreak pattern), `WaveManager` (timeline: elite mode at 600 s, final assault, victory flag at 1800 s; Golem added to boss pool at 300 s and `boss_spawn_wave()` is called — the boss path **is** wired, contrary to an empty-pool reading), `UpgradeSystem` (weapon + passive card generation, `WEAPON_META`/`WEAPON_CLASSES` as player-facing metadata), `SaveSystem` (JSON at `saves/progress.json`, merge/normalize on load, mtime-based `reload_if_changed`), `Camera` (+ multi-player variant).
- **UI** (`src/ui/`): `HUD` (settings-driven chrome, 4-segment border tracker, buff column, cached geometry), `UpgradeMenu`, `MainMenu`, `LobbyScene`, `ClassSelect`, `GameOver`, `SettingsMenu`, `StatsMenu` (read-only display).
- **Utils** (`src/utils/`): `InputManager` (singleton, synthetic controller events with source/device metadata, bindings persisted via `SaveSystem`), `AudioManager` (singleton, volumes loaded once at first init), `ResourceLoader` (cached images/fonts/sounds), `Spritesheet` (per-call frame allocation), `FPS` cap helper, `Timer` (pause/resume are documented no-ops with zero callers).

### 2.3 Multiplayer shape

`PlayerSlot` (`src/core/player_slot.py`) owns slot/session metadata (index, input config, hero, color); `Player` owns runtime combat state. Collections are used throughout (no named P1/P2). XP/pickup collection uses "closest player, ties → lowest slot index" (`xp_system.py:37-56`, `pickup_system.py`). Synthetic controller events carry device identity; owned menus route/reject by device (`upgrade_menu.py` early-returns for synthetic events, matching `class_select.py:213`). Single-player (1P) emits a concrete `input_config` and remains the first verification path. **Runtime 1P/2P/3P verification is still outstanding** (open readiness gate) — this audit is static-only and does not change that status.

### 2.4 Persistence

`saves/progress.json` holds machine-local aggregated stats (`total_runs`, `total_kills`, `total_time_played`, `highest_level`, `best_time_survived`), `unlocked_heroes` (all 8 by default via `_current_unlocked_heroes()`), and `settings` (volumes, `show_fps`, `show_stat_bonuses`, `show_damage_numbers`, `fps_cap`, nested `controller_bindings.global_bindings`). `SaveSystem.save()` writes the instance's whole snapshot verbatim; `load()` merges defaults + normalizes (and may write once if normalization changed); `reload_if_changed()` re-reads on mtime change but is **only called by `Game`** (`game.py:92`). Eight+ `SaveSystem()` construction sites exist (§3, MS-003).

### 2.5 Content baseline

8 hero classes (unique passives + starting weapons), 14 weapons × 5 levels, 7 enemy types + MiniBat (spawned as a `PlagueBat` child), world pickups (Health Potion, Magnet, timed Battle Rage / Iron Skin / Haste buffs), 30-minute wave progression with victory at 30:00. Enemy sprite assets exist for all 7 types; the **base** `Enemy` class still builds a red placeholder surface that every subclass overwrites (MS-010).
---

## 3. Confirmed Bugs

Confidence = Confirmed where evidence is line-level code reading and/or an executed, non-destructive proof. Severity reflects gameplay/data impact, not just code smell.

### MS-001 — `run_check.py` crashes on Windows consoles (exit 1)

- **Severity:** Medium · **Confidence:** Confirmed (executed) · **Complexity:** S
- **Location:** `run_check.py:62` (`print("✓ Python version is 3.12.x")`)
- **Description:** The project's only automated health check prints a non-ASCII `✓`. Under Windows' default cp1252 console codec this raises `UnicodeEncodeError` and the script exits 1 **after** all imports succeeded, masking its own success signal.
- **Evidence / root cause:** Executed: `.venv/Scripts/python.exe run_check.py` → all 62 modules import OK, then `UnicodeEncodeError: 'charmap' codec can't encode character '\u2713'` at line 62, exit code 1. Re-run with `PYTHONIOENCODING=utf-8` → same import list, exit 0. `.github/workflows/ci.yml` runs on `ubuntu-latest` (UTF-8 default), so CI never sees the failure — the check is green in CI but red on the dev machine, inverting its usefulness.
- **Repro:** `cd mystic_siege && .venv/Scripts/python.exe run_check.py` on any Windows cp1252 console.
- **Expected vs actual:** Expected: exit 0 with a readable report. Actual: exit 1 with a traceback unrelated to project health.
- **Recommended fix:** Either drop non-ASCII glyphs from `run_check.py` output, or reconfigure stdout at module top (`sys.stdout.reconfigure(encoding="utf-8", errors="replace")`), or set `PYTHONIOENCODING` in the script's shebang wrapper. One-line fix; zero gameplay risk.
- **Regression risk:** None (console output only).
- **Suggested regression test:** A CI matrix entry (or a pre-commit script) that runs `run_check.py` under `PYTHONIOENCODING=cp1252` and asserts exit 0.
- **Note:** Also degrades local developer trust in the check; fix before adding more CI steps that depend on it.
- **Status (post-audit):** **REMEDIATED.** `run_check.py` now reconfigures stdout to UTF-8 (`errors="replace"`) before any imports — necessary because pygame prints an import-time banner and the report itself contains `✓`. Verified: exit 0 under both `PYTHONIOENCODING=cp1252` and `utf-8`, with the full report and `All checks passed!` banner intact. Regression test: `tests/test_run_check_encoding.py` (fails pre-fix, passes post-fix). Details: §12 / `REMEDIATION_REPORT.md`.

### MS-002 — `id()`-based enemy hit tracking can skip damage after address reuse

- **Severity:** High · **Confidence:** Confirmed (executed PoC) · **Complexity:** S–M
- **Location:** `src/entities/base_entity.py:21` (`self.sprite_id = id(self)`); consumers: `src/entities/projectile.py:204,207` (pierce tracking), `src/weapons/bramble_seeds.py:109,111,227,239`, `src/weapons/caltrops.py:128`.
- **Description:** Enemies are tracked as "already hit" by their `sprite_id`, which is the object's memory address. CPython recycles addresses after an object is freed, so a **new** enemy can inherit the id of a **dead** one and be incorrectly treated as already hit by an in-flight piercing projectile or area patch — silently skipping damage.
- **Evidence / root cause:** Executed throwaway PoC (no repo files modified): created and `gc.collect()`ed `Enemy` instances in a loop 20 times → **8/20 trials reused a previously seen id** (e.g. `1527073508912` vs `1527073508432`). The tracking dicts are keyed on these ids in the four files above. This is intermittent and timing-dependent (depends on allocator state and projectile lifetime), which is exactly why it would be missed in manual testing.
- **Repro (deterministic component):** Spawn enemy A, fire a piercing projectile that records A's `sprite_id`; kill A and spawn enemy B before the projectile expires; if B's address equals A's, B takes no damage from that projectile/patch.
- **Expected vs actual:** Expected: every live enemy is damageable by each projectile/patch instance at most once per its own lifetime. Actual: a recycled id can cause a live enemy to be skipped.
- **Recommended fix:** Replace `sprite_id = id(self)` with a monotonic per-process counter (`itertools.count()` or a class-level `next_id`), or key tracking sets on the enemy object itself with `weakref`. The counter is the smallest change and preserves all dict/set APIs.
- **Regression risk:** Low — `sprite_id` is used only as a tracking key; a counter is strictly safer. Verify no code compares `sprite_id` to `id()` values or persists them.
- **Suggested regression test:** Unit test: create/destroy entities in a loop, assert `sprite_id` uniqueness across 1,000 allocations; integration test firing a pierce projectile at two sequential enemies at the same position and asserting both take damage.
- **Status (post-audit):** **REMEDIATED.** `BaseEntity.sprite_id` now comes from a module-level monotonic counter (`itertools.count(1)`) instead of `id(self)`; the attribute name and every read-only consumer API are unchanged. Re-validation measured **17/20** id reuses across alloc/free cycles when objects are released by refcount alone (no `gc.collect()` between cycles) — the audit's 8/20 figure understated the hazard under the game's wave-spawn allocation pattern. Post-fix the counter never repeats, eliminating the damage-skip class. Regression test: `tests/test_entity_id_stability.py` (uniqueness across alloc/free cycles + pierce projectile damages sequentially spawned replacement enemies; fails pre-fix, passes post-fix). Details: §12 / `REMEDIATION_REPORT.md`.

### MS-003 — Save data loss: `InputManager`'s stale `SaveSystem` overwrites session settings (executed proof)

- **Severity:** Medium · **Confidence:** Confirmed (mechanism traced + PoC executed) · **Complexity:** S–M
- **Location:** `src/utils/input_manager.py:25,46` (two `SaveSystem()` instances, never reloaded), `:99,118,349` (`set_setting("controller_bindings", ...)` writes from that stale snapshot); `src/systems/save_system.py:101-106` (`save()` writes the instance snapshot verbatim), `:108-114` (`reload_if_changed`); `src/game.py:92` (the **only** `reload_if_changed()` caller, on `Game`'s instance).
- **Description:** `SaveSystem` instances cache their snapshot at construction. Only `Game`'s long-lived instance reloads (every frame, via mtime). `InputManager` is a singleton constructed at app start and holds **two** `SaveSystem` instances that are never reloaded. When the player rebinds a controller button, `save_bindings()` writes `InputManager`'s snapshot — which still contains settings from app start — over any settings changed later in the same session (e.g. a volume slider change made in `SettingsMenu` via a *different*, freshly-constructed instance).
- **Evidence / root cause:** Executed non-destructive PoC (backup/restore of `saves/progress.json`): (1) `app_start = SaveSystem()` (simulates InputManager at launch, volume 0.5); (2) `settings_menu = SaveSystem(); settings_menu.set_setting("music_volume", 0.9)` → disk shows 0.9; (3) `app_start.save(app_start.data)` (simulates `save_bindings`) → disk reverts to **0.5**. Deterministic, not timing-dependent. Note the reset path (`settings_menu.py:386-387`) does call `InputManager.instance().reload_bindings()` after `reset()`, so it is internally consistent — but the ordinary rebind path has no reload.
- **Repro:** Launch game → Settings → change music volume → return to main menu → Controller settings → rebind any button → volume change is silently reverted.
- **Expected vs actual:** Expected: each writer merges or reloads before writing, so settings changes never vanish. Actual: binding saves clobber earlier settings writes.
- **Recommended fix:** Make `SaveSystem` a process-wide singleton (all 8 construction sites share one instance), **or** have every `save()`/`set_setting()` call `reload_if_changed()` first and merge, **or** at minimum call `InputManager._save_system.reload_if_changed()` inside `save_bindings()`. The singleton is the cleanest and also removes the duplicate instance at `input_manager.py:46`.
- **Regression risk:** Medium — touching the save path touches persistence for stats, unlocks, and bindings. Must verify 1P save/load, stats aggregation, and binding persistence after the change. Keep `reload_if_changed` semantics intact.
- **Suggested regression test:** Unit test replicating the PoC (two instances, change setting via one, write via the other, assert the change survives); integration test: change volume → rebind → assert volume persists after reload.
- **Related observation (not a separate bug):** `stats_menu.py` is read-only (no reset button); `reset()` lives in `SettingsMenu` and intentionally wipes stats **and** settings **and** bindings, then reloads them all — internally consistent, but its blast radius should be documented in the UI copy.
- **Status (post-audit):** **REMEDIATED (reload-before-write, not singleton).** `SaveSystem._refresh_from_disk()` re-reads the persisted file immediately before each mutating write; it is called at the top of `set_setting()` and `update_after_run()`. This closes the entire lost-update class for *any* number of instances without introducing a singleton or hidden global state, and preserves every public API, the `reload_if_changed()` semantics, and save-format behavior. An unconditional `load()` is used rather than `reload_if_changed()` because filesystem mtime granularity can mask back-to-back writes. Regression test: `tests/test_save_lost_update.py` (stale-snapshot clobber via both write paths + compatibility guard for normal set/get, reload detection, and `reset()`; fails pre-fix, passes post-fix). The §6.1 singleton remains valid optional cleanup, no longer required for correctness. Details: §12 / `REMEDIATION_REPORT.md`.

### MS-004 — Armor ≥ 100 makes damage negative; player HP can exceed `max_hp`

- **Severity:** Medium · **Confidence:** Confirmed (code path fully traced; reachability reasoned, not run) · **Complexity:** S
- **Location:** `src/entities/player.py:430-440` (`take_damage`: `damage = amount * (1.0 - armor / 100.0)`, then `self.hp = max(0.0, self.hp - damage)` — no upper clamp); armor input is uncapped: `src/systems/upgrade_system.py` `PASSIVE_UPGRADES` "+5 Armor" (always offered) applied via `player.add_flat_armor(value)` (`upgrade_system.py:360-361`); `Player._recalculate_armor` (`player.py:252`). Base armor for Knight is 15 (`settings.py` hero data).
- **Description:** Armor is a percentage reduction with no cap. At armor ≥ 100, `damage ≤ 0`, so `hp - damage` **increases** HP, and `max(0.0, ...)` does not clamp the upper bound — HP can grow past `max_hp`. Armor is also uncapped downward: a negative percent bonus (if ever introduced) would inflate damage. The "+5 Armor" passive is always in the upgrade pool, so a long run can reach 100 (Knight base 15 + 17 armor cards); this is rare but reachable, and the failure mode (HP > max, HUD bar overflow) is clearly wrong.
- **Evidence / root cause:** `player.py:437-438`: `damage = amount * (1.0 - armor / 100.0) if armor else amount`; `self.hp = max(0.0, self.hp - damage)`. With `armor=120`, `damage=-0.2*amount` → `hp` rises by `0.2*amount` each hit, unbounded. `BaseEntity.take_damage` (`base_entity.py:33-37`) has the same armor formula but only decreases HP, so the bug is specific to the Player override (which also duplicates the armor logic rather than calling super — see §6).
- **Repro:** Knight hero; collect "+5 Armor" 17+ times; take any enemy hit → HP increases and can exceed max_hp.
- **Expected vs actual:** Expected: damage mitigation saturates at 0 (or armor is capped), HP never exceeds `max_hp`. Actual: negative damage heals beyond max.
- **Recommended fix:** (a) Clamp in `take_damage`: `damage = max(0.0, amount * (1.0 - armor/100.0))` and/or `self.hp = min(self.max_hp, max(0.0, self.hp - damage))`; (b) add `ARMOR_MAX_PERCENT` to `settings.py` and clamp in `add_flat_armor`/`_recalculate_armor`. Both are tiny; (a) alone removes the corruption.
- **Regression risk:** Low — clamping at 0 preserves all normal armor behavior (armor < 100 is unchanged). Verify HUD HP bar rendering with full HP.
- **Suggested regression test:** Unit test: `player.take_damage(50)` with `armor=120` → HP unchanged (not increased), never > `max_hp`; armor=50 → 25 damage (unchanged behavior).

### MS-005 — Crit chance is capped on some weapons and uncapped on most; ShadowKnives venom ignores crit bonus

- **Severity:** Medium · **Confidence:** Confirmed (line-level) · **Complexity:** S
- **Location:** Capped: `src/weapons/longbow.py:50`, `src/weapons/spear.py:176`, `src/weapons/throwing_axes.py:50`, `src/weapons/shadow_knives.py:259` (all `min(1.0, owner.crit_chance + crit_bonus)`). Uncapped raw `self.owner.crit_chance`: `src/weapons/arcane_bolt.py:59`, `src/weapons/bramble_seeds.py:229`, `src/weapons/caltrops.py:234`, `src/weapons/chain_flail.py:191`, `src/weapons/flame_blast.py:112,178`, `src/weapons/frost_ring.py:138`, `src/weapons/holy_nova.py:110,149`, `src/weapons/lightning_chain.py:136`, `src/weapons/hex_orb.py:242`. Additionally `src/weapons/shadow_knives.py:220,242` roll venom crits on raw `owner.crit_chance` **without adding the weapon's own `crit_bonus`**.
- **Description:** Most weapons pass the owner's raw crit chance to projectile/patch logic with no `min(1.0, ...)` and no crit bonus. Two consequences: (1) at ≥ 100% crit (reachable: base 5% + Rogue passive 15% + 16×5% crit cards), uncapped weapons guarantee crits while capped ones clamp to 100% — inconsistent semantics across the weapon roster; (2) ShadowKnives' venom DoT crits ignore its own `crit_bonus`, so venom under-crits relative to its knives. The HUD can also display > 100% crit.
- **Evidence / root cause:** grep of all 14 weapons for `crit`: the capped/uncapped split above is exact. `shadow_knives.py:220/242` use `self.owner.crit_chance` directly while `:259` uses the capped `owner.crit_chance + self.crit_bonus` — an internal inconsistency within one weapon.
- **Repro:** Stack crit chance to ≥ 100% (Rogue + 16 crit cards); compare FlameBlast (always crits) vs Longbow (clamped at 100%, same behavior at ≥100% but HUD differs); inspect ShadowKnives venom crit rate vs knife crit rate.
- **Expected vs actual:** Expected: one consistent effective-crit rule (cap + bonus) across all weapons. Actual: three behaviors (capped+bonus, raw uncapped, raw uncapped without bonus).
- **Recommended fix:** Add a shared helper on `BaseWeapon` (e.g. `effective_crit(owner, bonus=None) -> float` applying `CRIT_CHANCE_CAP` from `settings.py` plus the bonus) and route all 14 weapons through it; fix ShadowKnives venom rolls to include `crit_bonus`.
- **Regression risk:** Low — below 100% the cap is a no-op and bonus inclusion for venom slightly raises venom crit rate (intended). Verify HUD crit display clamps.
- **Suggested regression test:** Unit test per weapon class: with `owner.crit_chance = 1.5`, assert crit roll is possible but damage is not multiplied beyond the cap semantics; assert ShadowKnives venom crit uses bonus.

### MS-006 — `GameOver.__init__` persists run stats (construction side effect)

- **Severity:** Low · **Confidence:** Confirmed · **Complexity:** S
- **Location:** `src/ui/game_over.py:20` — `SaveSystem().update_after_run({...})` inside `__init__`; `src/scene_manager.py` (`GameOver` is in `_ALWAYS_FRESH`, rebuilt on every entry).
- **Description:** A UI scene constructor writes persistent stats. Today this happens exactly once per run (scene entered once), so behavior is correct — but it couples persistence to scene construction. Any future re-entry, debug re-instantiation, or refactor that constructs `GameOver` twice would double-count `total_runs`/`total_kills`/time. It also instantiates a throwaway `SaveSystem` (see MS-003 for the broader instance problem).
- **Evidence / root cause:** `game_over.py:20` executes `update_after_run` (which does `self.data[...] += ...; self.save(self.data)`) during `__init__`, not during an explicit event/transition.
- **Repro:** Not observable today (single construction). Latent: construct `GameOver` twice in a test → stats incremented twice.
- **Expected vs actual:** Expected: persistence is an explicit, idempotent, owned action. Actual: a side effect hidden in a constructor.
- **Recommended fix:** Move the `update_after_run` call to the scene's exit/transition (or to `Game`/`SceneManager` when the run ends), keyed off a one-shot flag; keep the scene purely presentational.
- **Regression risk:** Low, but must verify stats still aggregate exactly once per run (1P and MP) after moving the call.
- **Suggested regression test:** Integration test: complete a run, assert `total_runs` increments by exactly 1; construct the scene object twice and assert no double increment.

### MS-007 — Camera zoom snaps on solo path; lerp speed hardcoded

- **Severity:** Low · **Confidence:** Confirmed · **Complexity:** S
- **Location:** `src/systems/camera.py:18` (`self.lerp_speed = 5.0` hardcoded), `:47` (`self.zoom = 1.0` reset inside `update()`), `:57` (`update_multi` delegates to `update()` when a single target remains). Settings constants `CAMERA_ZOOM_MIN`/`CAMERA_ZOOM_LERP`/`CAMERA_PLAYER_MARGIN` are imported but the solo path does not use them for zoom/lerp.
- **Description:** When a multiplayer run drops to one surviving player, `update_multi` delegates to the solo `update()`, which hard-resets `zoom = 1.0` — a visible snap if the multi-camera was zoomed out. The solo lerp speed is a hardcoded `5.0` rather than the settings-driven `CAMERA_ZOOM_LERP`, violating the "tunables in settings.py" rule.
- **Evidence / root cause:** `camera.py:47` unconditionally assigns `self.zoom = 1.0` each solo update; `:18` hardcodes 5.0.
- **Repro:** 2P run, zoom out (multi camera), down to 1 player → camera snaps to zoom 1.0 instead of lerping.
- **Expected vs actual:** Expected: smooth zoom transition and settings-driven lerp. Actual: snap + hardcoded speed.
- **Recommended fix:** Lerp zoom toward a target (use `CAMERA_ZOOM_LERP`), and only reset zoom when the zoom mode actually changes (multi→solo transition), not every solo frame.
- **Regression risk:** Low for solo (zoom is already 1.0 there); verify MP camera framing and the revive/camera intent in `MULTIPLAYER_IMPLEMENTATION_V2.md` is preserved.
- **Suggested regression test:** Unit test: feed a zoomed multi camera then a single target; assert zoom decreases gradually (no instant 1.0) and reaches target.

### MS-008 — Silent fallback to Skeleton on unknown enemy id; base-class fallback for unknown enemy type

- **Severity:** Low · **Confidence:** Confirmed · **Complexity:** S
- **Location:** `src/systems/wave_manager.py:259-261` (`return ENEMY_DATA_BY_ID.get(enemy_name, ENEMY_DATA_BY_ID["Skeleton"])`); `src/entities/enemies/__init__.py:29-31` (unknown type → base `Enemy`).
- **Description:** A typo or stale id in wave config silently produces a Skeleton (or a plain base enemy) instead of failing loudly. This masks data/registry errors and makes balance bugs hard to trace (the game "works" but spawns the wrong enemy). Note `ENEMY_CLASS_REGISTRY` has 7 classes while `ENEMY_DATA_BY_ID` maps 8 ids (MiniBat is a `PlagueBat` subclass spawned as a child, not registry-resolved) — correct today, but the fallback hides future mismatches.
- **Evidence / root cause:** `.get(..., Skeleton)` and the registry `.get(...)` fallback both swallow unknown keys with no log/raise.
- **Repro:** Add a bogus id to a wave pack in `settings.py`; observe Skeletons spawn with no error.
- **Expected vs actual:** Expected: unknown id raises or logs in dev. Actual: silent degradation.
- **Recommended fix:** In dev/debug, raise or `logging.warning` on unknown ids; keep a production-safe default only if deliberate. Add a startup self-check that every `ENEMY_DATA_BY_ID` key resolves in the registry (or is a documented child-spawn type like MiniBat).
- **Regression risk:** None if limited to logging/raising on misconfiguration.
- **Suggested regression test:** Unit test: `WaveManager._get_enemy_data("NOPE")` raises/logs; a registry-coverage test asserting every data id is spawnable.

### MS-009 — Hit SFX and a "0" damage number fire when damage is fully mitigated

- **Severity:** Low · **Confidence:** Confirmed · **Complexity:** S
- **Location:** `src/entities/player.py:435` (`AudioManager.instance().play_sfx(PLAYER_HIT)` runs **before** armor mitigation); `src/systems/collision.py` player-contact and enemy-projectile paths spawn `DamageNumber` from the returned `actual_damage`; `src/entities/effects.py` formats `int(amount + 0.5)` → `"0"`.
- **Description:** When armor (or a damage-taken multiplier of 0) reduces damage to zero, the player still plays the hit sound and a damage number reading "0" appears. Misleading feedback and audio noise at high armor.
- **Evidence / root cause:** SFX is unconditional in `take_damage`; `actual_damage` can be `0.0` and is still rendered.
- **Repro:** High-armor hero takes a fully-mitigated hit → hear hit SFX, see "0".
- **Expected vs actual:** Expected: no SFX / no number when nothing was removed. Actual: both fire.
- **Recommended fix:** Gate SFX and the damage number on `actual_damage > 0` (move SFX after mitigation, or check the return value at the call site).
- **Regression risk:** None (feedback only). Verify normal hits still show numbers/SFX.
- **Suggested regression test:** Unit test: `take_damage(10)` with armor 100 → returns 0.0 and no SFX/number emitted (spy on AudioManager / effect group).

### MS-010 — Base `Enemy` allocates a placeholder surface + font render on every spawn, then discards it

- **Severity:** Low · **Confidence:** Confirmed · **Complexity:** S
- **Location:** `src/entities/enemy.py:57-61` (creates a 32×32 SRCALPHA surface, fills red, renders the first letter with `pygame.font.SysFont(None, 24)`); all 7 subclasses overwrite `self.image` from their spritesheets (e.g. `src/entities/enemies/skeleton.py:32-40`).
- **Description:** Every enemy spawn — including every subclass spawn — first builds a red placeholder surface and runs a font render that is immediately thrown away. This is wasted per-spawn allocation on a hot path (waves spawn dozens of enemies), and it means the *only* visible use of the placeholder is the base-class fallback (which itself is masked by MS-008).
- **Evidence / root cause:** `enemy.py:57-61` runs unconditionally in `Enemy.__init__`; subclasses replace `self.image` afterward. The font render is the same `SysFont` cost class measured in MS-P1 (~0.16 ms).
- **Repro:** Profile/observe a wave spawn burst: each spawn does a surface fill + font render that is discarded.
- **Expected vs actual:** Expected: placeholder only when no subclass image is available. Actual: always built, always discarded for subclasses.
- **Recommended fix:** Make the placeholder lazy (build only if `self.image` is still unset at first draw) or move it into a `_build_placeholder()` called by the base class only when no sprite is provided.
- **Regression risk:** None (visual fallback path unchanged).
- **Suggested regression test:** Spawn each enemy subclass and assert the placeholder surface was never constructed (or assert `image` is the sheet frame from construction).

### MS-011 — `ClassSelect` weapon display-name map is incomplete and duplicates `UpgradeSystem.WEAPON_META`

- **Severity:** Low · **Confidence:** Confirmed · **Complexity:** S
- **Location:** `src/ui/class_select.py:32-44` (`_WEAPON_DISPLAY_NAMES`, 11 entries), `:451` (`_WEAPON_DISPLAY_NAMES.get(weapon_id, weapon_id)`); canonical metadata is `src/systems/upgrade_system.py` `WEAPON_META` (covers all 14 weapons).
- **Description:** The class-select screen keeps its own weapon display-name map that is missing **Caltrops, ChainFlail, Spear**. Today it is unreachable (only the 8 heroes' *starting* weapons are shown, none of which are the missing three), so it causes no visible bug — but it duplicates player-facing weapon metadata that AGENTS.md says should live in `upgrade_system.py`, and it will silently show raw ids if any hero ever starts with, or is shown, one of the missing weapons.
- **Evidence / root cause:** 11 vs 14 entries; `WEAPON_META` already has the display names.
- **Repro:** Latent. (If a hero's `starting_weapon` were "Caltrops", the card would show the raw id.)
- **Expected vs actual:** Expected: one source of truth for weapon display names. Actual: two, one incomplete.
- **Recommended fix:** Derive `_WEAPON_DISPLAY_NAMES` from `WEAPON_META` (or import the names directly); delete the duplicate literal.
- **Regression risk:** None if names match. Verify all 8 hero cards still render correct names.
- **Suggested regression test:** Unit test asserting every id in `WEAPON_META` has a display name reachable from `class_select`.

### MS-012 — Dead code: `Timer.pause/resume`, `STATE_PAUSED`/`STATE_VICTORY`, unreachable `UpgradeSystem` branches

- **Severity:** Informational · **Confidence:** Confirmed · **Complexity:** S
- **Location:** `src/utils/timer.py:27-33` (`pause()`/`resume()` are documented no-ops; grep found **zero callers** in `src/`); `settings.py:1394` (`STATE_PAUSED`), `:1396` (`STATE_VICTORY`) — grep found no usage in `src/`; `src/systems/upgrade_system.py:289` ("Ensure at least 1 passive is included"), `:302` (`all(weapon.level >= 5 ...)`), `:325` ("If not enough candidates") — unreachable because the 14-entry passive pool is always ≥ the required count and weapons reach max level only in extreme runs.
- **Description:** Several API surfaces and branches exist that can never execute. They add reading/maintenance surface without behavior. (Note: the boss-spawn path is **not** dead — `wave_manager.py:132` calls `boss_spawn_wave()` and `:169` adds "Golem" to the pool at 300 s; an earlier suspicion that the empty initial pool made it inert was wrong and is corrected here.)
- **Evidence / root cause:** grep for callers/usages returned nothing for the timer methods and state constants; the upgrade branches are guarded by conditions the surrounding code guarantees cannot hold.
- **Repro:** N/A (static).
- **Expected vs actual:** Expected: codebase contains only reachable behavior. Actual: a small amount of dead surface.
- **Recommended fix:** Remove `Timer.pause/resume` (or implement and wire them if pause-resume of timers is intended), remove or document the two state constants, and either delete or clearly comment the defensive upgrade branches.
- **Regression risk:** None for removal of truly dead code; verify nothing references the constants by string.
- **Suggested regression test:** N/A; rely on linter (dead-code / unused-import rules) once added (§7).

### MS-013 — Dependency drift: `pytmx` unused; `numpy` is dev-only but declared runtime

- **Severity:** Informational · **Confidence:** Confirmed · **Complexity:** S
- **Location:** `requirements.txt` (`pytmx>=3.32`, `numpy>=1.26`); zero `import pytmx` anywhere in `src/`/`main.py`; `numpy` is imported only lazily by `src/utils/placeholder_assets.py` (`_require_numpy()`), an asset-generation utility, not game runtime.
- **Description:** `pytmx` (Tiled map loader) is never imported — the game uses a hand-rolled background, not Tiled maps. `numpy` is only needed for the placeholder-asset generator, yet it is a runtime requirement, forcing every deploy/CI install to pull it.
- **Evidence / root cause:** grep for `pytmx`/`numpy` imports across the runtime tree.
- **Repro:** `grep -rn "import pytmx" src/ main.py` → no matches.
- **Expected vs actual:** Expected: runtime requirements reflect runtime imports. Actual: one unused, one misplaced.
- **Recommended fix:** Remove `pytmx` from `requirements.txt`; move `numpy` to `requirements-dev.txt` (or keep runtime only if a future runtime path needs it — none does today). Verify `placeholder_assets.py` still works via the dev requirement.
- **Regression risk:** Low; confirm CI install and the release build (`requirements-dev.txt` has pyinstaller) still resolve.
- **Suggested regression test:** A CI step that imports every runtime module (already effectively done by `run_check.py`) after trimming requirements.

### MS-014 — Documentation drift: Python version and platform paths

- **Severity:** Informational · **Confidence:** Confirmed · **Complexity:** S
- **Location:** `README.md` / `CLAUDE.md` / `PROJECT_TRACKER.md` claim Python **3.12.13**; the venv is **3.12.10** and CI pins generic 3.12. Several `docs/*.md` reference macOS absolute user-home paths (`/Users/<user>/.../mystic_siege/...`) while the working tree is Windows.
- **Description:** Stated environment versions/paths do not match the observed environment. Per the review guidelines, misleading project documentation is a real issue (it misleads setup and troubleshooting).
- **Evidence / root cause:** Observed `.venv` Python 3.12.10 vs docs' 3.12.13; docs contain macOS absolute paths.
- **Repro:** `.venv/Scripts/python.exe --version` → 3.12.10.
- **Expected vs actual:** Expected: docs match reality or are marked historical. Actual: version/path claims diverge.
- **Recommended fix:** Soften to "Python 3.12.x" (or bump the venv to match), and make doc paths relative or OS-neutral; mark historical docs explicitly.
- **Regression risk:** None (docs only).
- **Suggested regression test:** N/A.

### MS-015 — Enemy death handling is gated on `xp_orb_group` being non-None

- **Severity:** Informational · **Confidence:** Confirmed · **Complexity:** S
- **Location:** `src/entities/enemy.py:232-244` (`take_damage`): `if self.hp <= 0 and self.xp_orb_group is not None: self._death_handled = True; self.on_death(...)`.
- **Description:** If an enemy is ever constructed or used without an `xp_orb_group`, it can reach 0 HP without `_death_handled` being set and without `on_death` running — i.e. it dies silently with no XP orb, no pickup roll, and no kill credit, and subsequent damage calls re-run the base `take_damage` on an already-dead sprite. Today every call site passes a group, so this is unreachable — but it is a latent trap for future callers.
- **Evidence / root cause:** The death flag and death effects are coupled to the orb group's presence.
- **Repro:** Latent (construct an enemy with `xp_orb_group=None`, reduce HP to 0).
- **Expected vs actual:** Expected: death handling is independent of the orb group. Actual: coupled.
- **Recommended fix:** Set `_death_handled`/run death effects regardless of the orb group (guard only the orb spawn itself), or assert the group is required at construction.
- **Regression risk:** Low; verify normal deaths still spawn orbs/credit.
- **Suggested regression test:** Unit test: enemy with `xp_orb_group=None` still sets `_death_handled` and does not double-process damage.

### MS-016 — Hardcoded ranged-enemy stop distance; no retreat when closer than the stop band

- **Severity:** Low · **Confidence:** Confirmed · **Complexity:** S
- **Location:** `src/entities/enemy.py:203` (ranged enemies stop chasing at a hardcoded distance of **200**).
- **Description:** The ranged "keep distance" threshold is a magic number outside `settings.py`, violating the settings-driven rule. Behaviorally, a ranged enemy that is *closer* than 200 does not back away — it just holds position, which can body-block the player and stack ranged enemies at point-blank range.
- **Evidence / root cause:** Constant `200` inline; movement logic stops forward motion inside the band but has no "move away if too close" branch.
- **Repro:** Observe ranged enemies (e.g. Witch/Lich family) at melee range — they sit at <200 px rather than kiting outward.
- **Expected vs actual:** Expected: settings-driven distance and (ideally) outward movement when inside it. Actual: hardcoded, no retreat.
- **Recommended fix:** Move the threshold to a `settings.py` enemy tunable; optionally add a retreat vector when `dist < stop_distance * inner_factor`.
- **Regression risk:** Low (AI tuning); verify ranged enemies still hold a firing band and don't oscillate.
- **Suggested regression test:** Unit test: place a ranged enemy at 50 px → it moves outward (after fix) or at least does not advance; at 300 px → it advances toward the band.

---

## 4. Suspected Bugs (not runtime-verified)

These are code-level concerns I could not confirm by execution within the review-only, headless constraint. They are listed with the evidence that makes them plausible and the verification that would confirm/refute them. **None should be treated as confirmed defects.**

### MS-017 — Controller disconnect can freeze the upgrade menu's update path

- **Severity:** Medium · **Confidence:** Suspected · **Complexity:** S (verify) / S–M (fix)
- **Location:** `src/game_scene.py:839-848` — `update()` returns early when `_disconnect_pause_active()` is true, **before** the `upgrade_menu.update(dt)` branch at `:848`.
- **Description:** If a controller disconnects while the upgrade menu is open, the disconnect handler takes precedence and the upgrade menu's per-frame update (animation/timers/`done` state) stops advancing. For a controller-only player this can mean the menu cannot be advanced until reconnect; mouse/keyboard input still works because `upgrade_menu.py:93` enables mouse when `supports_revive`.
- **Evidence:** Update-ordering is clear in code; the exact user-visible impact (frozen animation vs. stuck `done`) depends on what `UpgradeMenu.update` does, which I did not runtime-verify.
- **Verification needed:** Runtime 1P/2P session: open upgrade menu, disconnect the owning controller, observe menu state and whether confirm works after reconnect.
- **Recommended fix (if confirmed):** Let the upgrade menu update (or at least resolve its `done` state) during disconnect, or block input consistently rather than half-updating.
- **Regression risk:** Medium (pause/menu flow); must not break the existing disconnect→pause prompt.

### MS-018 — Multiple revives in one frame compound the rescuer's HP cost

- **Severity:** Low · **Confidence:** Suspected · **Complexity:** S (verify)
- **Location:** `src/game_scene.py:353+` (`_update_revive`) iterates downed players and revives them; each revive halves the rescuer's HP (`_revive_player`).
- **Description:** If two players are downed and one rescuer is alive in the same frame, the loop re-reads the rescuer's HP per revive, so the second revive is applied to already-halved HP — potentially dropping the rescuer below the revive threshold or killing them. This may be intended difficulty scaling, but it is worth a design confirmation because the compounding is order-dependent.
- **Evidence:** Loop structure re-checks rescuer state per downed player; HP cost is applied per revive.
- **Verification needed:** Runtime 2P/3P: down two players, revive both in one frame, check rescuer HP after each.
- **Recommended fix (if unintended):** Compute revive HP cost against the rescuer's HP at frame start, or cap total cost per frame.

### MS-019 — Weapon DoT dicts retain references to dead enemies until expiry (bounded)

- **Severity:** Informational · **Confidence:** Suspected · **Complexity:** S
- **Location:** `src/weapons/flame_blast.py:204-211`, `src/weapons/frost_ring.py:95-115` (tracking dicts keyed on enemy objects).
- **Description:** These dicts keep enemy references alive until the DoT/display timer expires. This is **bounded** (≤ DoT duration + display) and I verified the cleanup paths exist (expired-key deletion and `.clear()` on reset), which **refutes** an earlier suspicion of unbounded growth. The residual concern is only minor GC retention of a few dead objects for a few seconds.
- **Evidence:** Cleanup code read; retention window is bounded by design.
- **Verification needed:** None beyond the read (low value).
- **Recommended fix:** None required; optionally key on a stable id (see MS-002) so entries are cheap to expire.

### MS-020 — Enemy separation uses `int()` rect centers (sub-pixel jitter)

- **Severity:** Informational · **Confidence:** Suspected · **Complexity:** S
- **Location:** `src/systems/collision.py:96-97` (separation builds rects from `int()`-truncated centers).
- **Description:** Truncating positions to int for the separation rect can introduce sub-pixel jitter at very close enemy ranges. Cosmetic only; not confirmed visually.
- **Verification needed:** Visual inspection at high enemy density.
- **Recommended fix:** Use float centers for the separation rect if jitter is observed.

### MS-021 — `SaveSystem.load()` may write once per construction until normalized

- **Severity:** Informational · **Confidence:** Suspected (behavior understood; impact negligible) · **Complexity:** S
- **Location:** `src/systems/save_system.py:96-97` (`if loaded_from_disk and normalized_data != merged_data: self.save(...)`).
- **Description:** The first `SaveSystem` constructed against an older save format writes a normalized file; subsequent constructions read the normalized file and don't write. This is a one-time self-heal, not a bug, but it means construction can have a write side effect — worth knowing when auditing I/O (and it interacts with MS-003's instance sprawl).
- **Verification needed:** Confirm the write happens at most once per format change.
- **Recommended fix:** None required; covered by the MS-003 singleton recommendation.

---

## 5. Performance Analysis

**Rule applied:** measured numbers come from executed microbenchmarks/PoCs run in this audit (§10). Everything else is explicitly labeled **theoretical (unmeasured)** — no fabricated benchmarks, no assumed frame times. Current scale (≤ 4 players, dozens of enemies, 14 weapons) is well within headroom; the items below are about the *ceiling*, not today's framerate.

### 5.1 Measured

#### MS-P1 — Per-hit `pygame.font.SysFont` construction in damage numbers (the one real hot spot)

- **Severity:** Medium · **Confidence:** Measured · **Complexity:** S (fix)
- **Location:** `src/entities/effects.py:35` (`pygame.font.SysFont(None, font_size, bold=is_crit)` inside `DamageNumber.__init__`, created **per hit**), and a second `SysFont(None, 20, bold=True)` at `:236`.
- **Measured evidence (executed, headless):**
  - `pygame.font.SysFont(None, 20)` × 2000 → **322.7 ms total, 0.161 ms/call**.
  - Varied-size `SysFont` × 500 → **92.5 ms, 0.185 ms/call**.
  - Cached `pygame.font.Font(...).render(...)` × 2000 → **4.0 ms, 0.002 ms/call** → **~80× cheaper** when the `Font` object is held.
- **Impact (arithmetic from the measurement, not a game-loop profile):** every enemy hit and player hit constructs a `DamageNumber`, i.e. one `SysFont` call. At a sustained 10 hits/sec across 3 players that is ~30 font constructions/sec ≈ **~5 ms/sec of pure font-resolution work plus the GC churn** from 30 short-lived font objects — on top of the render itself. This is the clearest measurable win available.
- **Recommended fix:** Cache `Font` objects by `(size, bold)` in `ResourceLoader` (it already caches fonts) and call `.render()` on the cached font, or precompute a small font ladder. Keep the settings-driven sizes.
- **Regression risk:** Low — font appearance is identical if the same font file/size is used; verify `bold` rendering and the crit gold color still apply.
- **Suggested regression test:** Benchmark assertion (font construction count per N damage numbers) or a visual snapshot of a crit number.

#### MS-P2 — Scene/pause fonts built with `SysFont("serif")` per construction / per paused frame

- **Severity:** Low · **Confidence:** Measured component (the ~0.16 ms/call figure above) · **Complexity:** S
- **Location:** `src/ui/upgrade_menu.py:38-42` (5 fonts), `src/ui/settings_menu.py:135-138` (4), `src/ui/game_over.py:15-17` (3), `src/ui/stats_menu.py:11-12` (2), `src/ui/class_select.py` (~3), `src/ui/main_menu.py` (~2); plus the pause overlay rebuilding fonts **every frame while paused** (`src/game_scene.py:1047-1049`).
- **Evidence:** Gameplay scenes are `_ALWAYS_FRESH`, so each entry re-parses these fonts; the pause overlay re-creates 3 fonts per frame during the pause (the per-call cost is the measured ~0.16–0.18 ms, so a paused screen does ~0.5 ms/frame of font work — small, but pointless). Also, `SysFont("serif")` **may not exist on every platform**, in which case pygame silently falls back to a default font — a visual-consistency risk, not just a perf one.
- **Recommended fix:** Route all UI fonts through `ResourceLoader` with the bundled `assets/fonts/*.ttf` (Atkinson Hyperlegible / Cinzel already ship with OFL licenses), cache by `(path, size, bold)`; build pause-overlay fonts once.
- **Regression risk:** Low (visual); verify menu typography still matches design and the OFL licenses are honored (they are, per `assets/fonts/`).
- **Suggested regression test:** Visual snapshot per menu; assert no `SysFont` calls during a 60-frame pause.

#### MS-P3 — Per-spawn enemy image work (placeholder + per-instance frame surfaces)

- **Severity:** Low · **Confidence:** Partially measured (component costs above; aggregate unmeasured) · **Complexity:** S
- **Location:** `src/entities/enemy.py:57-61` (placeholder surface + font render, discarded by subclasses — MS-010); enemy subclasses precompute **4 directional frame surfaces per instance** (e.g. `src/entities/enemies/skeleton.py:33-38` via `Spritesheet.get_frame`). The sheet *image* is cached by `ResourceLoader`, but each enemy builds its own 4 small surfaces.
- **Evidence:** Code reading + the measured font/surface construction costs. A late-game burst of ~100 enemy spawns does ~400 small surface allocations plus ~100 discarded placeholder renders.
- **Recommended fix:** Cache directional frames **per enemy class** (class-level dict) instead of per instance, and make the base placeholder lazy (MS-010). `Spritesheet.get_frame` could also memoize `(col,row)` frames.
- **Regression risk:** Low (frames are read-only after creation); verify animation/direction switching still works.
- **Suggested regression test:** Spawn 100 enemies, assert frame surfaces are shared (same object identity per class+direction).

### 5.2 Theoretical (unmeasured — do not treat as measured)

#### MS-P4 — Collision and separation are brute-force O(n²)-ish per frame

- **Severity:** Medium (at scale) · **Confidence:** Theoretical · **Complexity:** M
- **Location:** `src/systems/collision.py:17-33` (`check_player_enemy_contact`: for each active player, scan all enemies), `:76-100` (`check_enemy_separation`: pairwise enemy checks), plus `groupcollide` calls that allocate result dicts each frame.
- **Description:** Player↔enemy is O(P×E); enemy separation is O(E²) per frame. With ≤ 4 players and dozens of enemies this is trivial, but late-game waves (100+ enemies) make separation the dominant cost: ~5,000+ pair distance/rect checks per frame, each allocating pygame rects. There is no spatial partitioning (grid/quadt).
- **Why unmeasured:** I did not profile a real 100+ enemy run; the complexity is evident from the loops, the magnitude is an estimate.
- **Recommended fix (only if profiling shows it matters):** A uniform grid keyed on enemy cell (rebuild or update per frame) reduces separation to O(E·k). Keep the same collision semantics (iframes, knockback, damage numbers) — this is a refactor with real regression surface, so gate it behind a measurement first.
- **Regression risk:** Medium (collision semantics are gameplay-critical); must preserve iframes filtering, knockback immunity, and damage-number spawning exactly.

#### MS-P5 — Per-frame allocations in draw/update hot paths

- **Severity:** Low · **Confidence:** Theoretical · **Complexity:** S–M
- **Location:** `src/game_scene.py` draw path (`sorted_sprites` chain → filter → sort each frame), `list(...)` copies in XP/pickup/separation loops, `Vector2` arithmetic and `random.uniform` in per-entity updates, per-frame `groupcollide` result dicts.
- **Description:** Steady small allocations drive GC pauses at high entity counts. None of these are individually expensive; together they are the usual pygame GC-churn pattern. Unmeasured.
- **Recommended fix:** Reuse buffers where trivial (e.g. cache the sorted sprite list when group membership is unchanged), avoid re-`list()`ing groups that aren't mutated mid-iteration. Low priority; measure before investing.

#### MS-P6 — Targeting scans

- **Severity:** Low · **Confidence:** Theoretical · **Complexity:** S
- **Location:** Enemy retargeting scans `player_list` every `ENEMY_RETARGET_INTERVAL` (0.25 s); weapon casts do a linear enemy scan per volley.
- **Description:** O(E·P) retargets (P ≤ 4, so cheap) and O(W·E) weapon scans per volley. Fine at current scale; a spatial grid (MS-P4) would also serve weapon targeting if needed later.

#### MS-P7 — Caching that is already correct (positives)

- `ResourceLoader` caches images/fonts/sounds (verified by reading) — good.
- `Player` precomputes its 4 directional frames once (`player.py`) — good.
- Weapon tracking-dict cleanup paths exist and bound growth (MS-019) — good.
- HUD caches panel/weapon-slot geometry and reuses icon/text surfaces, and culls offscreen revive indicators (per `hud.py` and AGENTS.md) — good.

**Summary:** the only *measured* actionable hot spot is font construction (MS-P1/MS-P2). Everything else is theoretical and should be profiled before any refactor.

---

## 6. Architecture & Maintainability

These are not bugs; they are structural observations that reduce future risk. Ordered by leverage.

1. **Persistence should be a singleton (MS-003 root cause).** Eight+ `SaveSystem()` construction sites (`game.py:20`, `game_scene.py:147`, `game_over.py:20`, `settings_menu.py:102`, `stats_menu.py:15`, `audio_manager.py:52`, `input_manager.py:25` and `:46`) each cache their own snapshot, and only `Game` reloads. A process-wide singleton (or read-through-with-reload on every write) removes the entire lost-update class and the duplicate InputManager instance. This is the highest-leverage structural fix. **Update (post-audit):** the lost-update class is already closed by reload-before-write inside `SaveSystem` (MS-003 remediation, §12); the singleton is now optional cleanup — it would additionally remove the duplicate `input_manager.py:46` instance — rather than a correctness requirement.

2. **Stable entity identity (MS-002 root cause).** `sprite_id = id(self)` is used as a cross-system tracking key. A monotonic counter or `weakref`-keyed sets make hit-tracking correct by construction and remove the address-reuse hazard everywhere at once. **Update (post-audit):** done — `sprite_id` now comes from a monotonic per-process counter (MS-002 remediation, §12), so the address-reuse hazard is gone process-wide.

3. **Cap gameplay scalars in `settings.py`.** Armor (MS-004) and crit chance (MS-005) are currently uncapped at the point of use. Add `ARMOR_MAX_PERCENT` and `CRIT_CHANCE_CAP` to `settings.py` and apply them centrally (armor in `_recalculate_armor`, crit via a `BaseWeapon.effective_crit()` helper). This also satisfies the project rule "never hardcode values / keep tunables in settings.py."

4. **One source of truth for weapon metadata.** `class_select.py` duplicates weapon display names (MS-011). AGENTS.md already designates `upgrade_system.py` (`WEAPON_META`/`WEAPON_CLASSES`) as the player-facing metadata home; import from there instead of re-listing.

5. **Font strategy.** Replace all `SysFont("serif")`/`SysFont(None, ...)` with cached `ResourceLoader` fonts backed by the bundled TTFs (MS-P1/MS-P2/MS-010). This fixes perf, platform-consistency ("serif" may not exist), and the per-spawn placeholder render in one move.

6. **Separate persistence from scene construction (MS-006).** `GameOver.__init__` writing stats is a lifecycle smell. Give runs an explicit "commit results" step owned by `Game`/`SceneManager`.

7. **Armor logic duplication.** `Player.take_damage` re-implements the armor formula instead of calling `BaseEntity.take_damage` (and adds the damage-taken multiplier + downed handling). Consolidate: base applies armor, player adds multipliers/downed logic on top — so the two can't drift (they already differ in clamping, which is how MS-004 slipped in).

8. **Dead surface (MS-012).** Remove `Timer.pause/resume`, unused `STATE_PAUSED`/`STATE_VICTORY`, and the unreachable `UpgradeSystem` branches (or convert to deliberate, tested behavior). Keep the boss path — it is wired (correcting the earlier empty-pool suspicion).

9. **`game_scene.py` size (1,107 lines).** It currently owns pause UI geometry, controller-reclaim timing, upgrade-menu gating, settings-overlay delegation, and the core update/draw pipeline. Extracting the pause-menu and controller-ownership helpers into their own modules would shrink the highest-churn file without rewriting working behavior (phased, per project rules).

10. **Hardcoded-value inventory (settings.py rule violations).** Beyond camera (MS-007) and ranged stop distance (MS-016): pause-menu 100 px step (`game_scene.py`, `SCREEN_HEIGHT//2 - 100`), several UI font sizes inline in menus, and effect font/color constants in `effects.py`. Each is small; folding them into `settings.py` sections improves tunability and matches the documented intent ("Keep gameplay, UI, audio, visual, and multiplayer tunables here").

11. **Document `reset()` blast radius.** `SettingsMenu` reset wipes stats **and** settings **and** controller bindings, then reloads all of them (internally consistent). The UI copy should say so explicitly so players aren't surprised that rebinding is wiped.

12. **Error handling posture.** `AudioManager` swallows all audio failures with `pass` (reasonable for a game), and `SaveSystem` falls back to defaults on corrupt JSON (reasonable). The one place silent fallback hurts is enemy-id resolution (MS-008) — make that loud in dev.

---

## 7. Missing Test Coverage

**Current state (verified):**
- No `pytest` in `requirements-dev.txt`; no test runner configured.
- Two standalone scripts exist and **pass** (executed): `tests/test_elite_scaling.py` ("Elite scaling checks passed.") and `tests/test_enemy_death_drops.py` ("Enemy death drop checks passed."). They are `python`-run scripts, not collected by any framework. **Update (post-audit):** three regression scripts were added for MS-001/002/003 (`tests/test_run_check_encoding.py`, `tests/test_entity_id_stability.py`, `tests/test_save_lost_update.py`); all five pass. They remain standalone scripts — the pytest conversion (recommendation 1) is still open.
- CI (`.github/workflows/ci.yml`) ran **only** `python run_check.py` at audit time; it never ran `tests/`, and (per MS-001) `run_check.py` itself failed on Windows consoles, though CI is on ubuntu so it passed there. **Update (post-audit):** CI now also runs every `tests/test_*.py` script after the import check (recommendation 4, applied at minimal scope; no pytest added yet), and MS-001 is fixed so the check is trustworthy on all platforms.
- No linter/formatter/type-checker (no ruff, black, mypy config).

**Gaps that matter most (mapped to this audit's findings):**
- **Collision semantics:** iframes filtering, armor application, knockback immunity, damage-number spawning — none covered. (MS-004, MS-009 live here.)
- **Entity identity / hit tracking:** the MS-002 class is now covered by `tests/test_entity_id_stability.py` (post-audit); broader collision semantics remain uncovered.
- **Save integrity:** lost-update between instances is now covered by `tests/test_save_lost_update.py` (post-audit); merge/normalize and reset blast-radius tests remain open (MS-006, MS-021).
- **Wave timeline & data resolution:** unlock times, elite/assault/victory transitions, and unknown-id behavior are untested. (MS-008.)
- **Upgrade composition:** card selection, passive/weapon balance, level-5 flag math, crit/armor stacking. (MS-004, MS-005.)
- **Revive/downed flow:** downed state, revive HP cost, multi-revive ordering. (MS-018.)
- **Camera:** zoom transitions solo↔multi. (MS-007.)
- **Controller ownership:** synthetic-event routing/rejection by device identity for owned multiplayer menus — the area the readiness gate is open on. (No runtime coverage exists.)
- **Weapon upgrade deltas:** the 14×5 upgrade tables have no regression net.

**Recommended additions (phased, per project rules):**
1. Add `pytest` to `requirements-dev.txt` and convert the two existing scripts into pytest modules (keep them runnable standalone too).
2. Add pure-logic unit tests first (no pygame surface needed): armor/crit math, save merge/normalize, wave data resolution, upgrade selection. These are cheap and catch MS-003/004/005/008 class bugs.
3. Add a headless smoke test that constructs `GameScene` with dummy video/audio drivers and steps a few frames — this would have caught the `run_check.py` encoding issue's cousin (import-time side effects) and gives a real runtime baseline.
4. Wire `tests/` into CI (`pytest -q`) alongside `run_check.py`, and fix MS-001 so the check is trustworthy on all platforms.
5. Add a linter (ruff) + mypy at "warn" level to catch dead code (MS-012) and type drift as the codebase grows.

**Explicitly not claimed:** I did not run or add any of these; they are recommendations. The two existing scripts were run and pass (§10).

---

## 8. Gameplay / UX Improvements

Non-defect polish, ordered by user visibility. (Spawn fairness for multiplayer is a known open item in `AGENTS.md`/`PROJECT_TRACKER.md` and is **not** re-derived here.)

1. **Cap + surface armor/crit cleanly (MS-004/MS-005).** Clamp at 0 damage / `max_hp`, cap crit at 100% (or a settings cap), and clamp the HUD crit readout so it can't show ">100%". Players currently can hit armor≥100 (HP gain) and see odd crit values.
2. **Suppress zero-damage feedback (MS-009).** No hit SFX or "0" number when mitigation removes everything — cleaner audio and less clutter at high armor.
3. **Smooth camera zoom on solo/multi transitions (MS-007).** Lerp instead of snap; use the settings lerp constant.
4. **Ranged-enemy kiting (MS-016).** Settings-driven stop distance and outward movement when inside it, so ranged enemies don't body-block at point-blank.
5. **Bundle consistent fonts (MS-P2).** Use the shipped TTFs instead of `SysFont("serif")` so menus look identical across platforms (and load faster).
6. **Complete weapon display names (MS-011).** Derive from `WEAPON_META` so no weapon can ever show a raw id.
7. **Pause-menu spacing from settings (§6.10).** Replace the hardcoded 100 px step with a settings tunable.
8. **Reset confirmation copy (§6.11).** Make the settings-reset dialog state that it also resets audio settings and controller bindings.
9. **Damage-number readability (MS-P1 adjacent).** With cached fonts, consider a subtle pop/scale animation (already settings-gated via `show_damage_numbers`) — pure polish, no risk.

None of these change core systems; each is a small, isolated change with a clear regression surface (HUD/camera/input per the project's caution list).

---

## 9. Prioritized Remediation Roadmap

Ordered by (impact × confidence) / effort. "S/M/L" = implementation complexity.

**P0 — do first (small, high value, low risk):**

> **Status (post-audit): all three P0 items are complete — see §12 and `REMEDIATION_REPORT.md`.** Each was re-validated, reproduced by a regression test that fails pre-fix, fixed minimally, and verified post-fix alongside the full existing suite.

1. **MS-001** fix `run_check.py` encoding (S). Unblocks the project's own health check on Windows and makes CI trustworthy. **DONE.**
2. **MS-002** stable entity ids (S–M). Removes an intermittent damage-skip bug class across projectiles/patches. **DONE.**
3. **MS-003** save singleton / reload-before-write (S–M). Eliminates deterministic settings loss. *Regression-check 1P save/load + bindings.* **DONE** (reload-before-write chosen over singleton).

**P1 — correctness & measurable wins (next):**
4. **MS-004** armor clamp + `ARMOR_MAX_PERCENT` (S). Prevents HP>max corruption.
5. **MS-P1/MS-P2** cached fonts (S). The one measured perf win; also fixes platform font consistency.
6. **MS-006** move `GameOver` stat persistence out of the constructor (S).
7. **MS-005** unified crit helper + cap (S). Consistent crit semantics.
8. **MS-008** loud unknown-enemy-id handling (S). Turns silent wave bugs into visible ones.
9. **MS-009** suppress zero-damage feedback (S).

**P2 — verification & scale (after P0/P1 land):**
10. **MS-017 / MS-018** runtime-verify disconnect-during-upgrade and multi-revive compounding (this also advances the open multiplayer readiness gate — 1P/2P/3P runtime passes).
11. **Test infrastructure (§7):** pytest, unit tests for the above bug classes, CI wiring, linter.
12. **MS-P4** spatial grid for collision/separation — **only after profiling** a late-game run shows it's needed.

**P3 — hygiene (opportunistic):**
13. **MS-010/MS-P3** lazy placeholder + class-level frame cache (S).
14. **MS-011** weapon-name single source (S).
15. **MS-012** dead-code removal (S).
16. **MS-013/MS-014** dependency + docs cleanup (S).
17. **§6.9/§6.10** phased `game_scene.py` extraction and settings consolidation.

**Sequencing note:** P0 items are independent of each other and of the multiplayer gate; they can land without touching co-op. P2 item 10 is the first that requires runtime multiplayer sessions and should be coordinated with the readiness-gate owner.

---

## 10. Commands Actually Executed

All commands were run from the repo root. `.venv/Scripts/python.exe` is the project virtualenv (system Python has no pygame-ce). Results below are real outputs, not estimates.

**Environment / baseline**
1. `.venv/Scripts/python.exe --version` → `Python 3.12.10` (docs claim 3.12.13 — MS-014).
2. `.venv/Scripts/python.exe -c "import pygame; print(pygame.version.info)"` → `pygame-ce 2.5.7 (SDL 2.32.10, Python 3.12.10)`.
3. `git status --short --branch` → branch `main`, tracking `origin/main`, working tree clean at audit start.
4. `.venv/Scripts/python.exe run_check.py` → imported all 62 modules OK, then `UnicodeEncodeError: 'charmap' codec can't encode character '\u2713'` at `run_check.py:62`, **exit code 1** (MS-001).
5. `PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe run_check.py` → same 62-module import list, **exit code 0** (confirms the failure is purely the console codec).
6. `.venv/Scripts/python.exe tests/test_elite_scaling.py` → `Elite scaling checks passed.` (exit 0).
7. `.venv/Scripts/python.exe tests/test_enemy_death_drops.py` → `Enemy death drop checks passed.` (exit 0).

**Executed proofs (non-destructive; no repo files modified)**
8. Font-cost microbenchmark (headless): `SysFont(None,20)` ×2000 → 322.7 ms (0.161 ms/call); varied-size `SysFont` ×500 → 92.5 ms (0.185 ms/call); cached `Font.render` ×2000 → 4.0 ms (0.002 ms/call). Basis for MS-P1/MS-P2.
9. `id()`-reuse PoC (headless): create/`gc.collect()` 20 `Enemy` instances → **8/20 trials reused a prior id**. Basis for MS-002.
10. Save lost-update PoC (headless, with `saves/progress.json` backed up and restored): app-start snapshot (volume 0.5) → settings instance writes 0.9 → app-start instance re-saves → disk shows **0.5** (change lost). Basis for MS-003. Backup verified restored afterward.

**Static inspection (representative; all read-only)**
11. `grep -rn` for: `pytmx`/`numpy` imports (none runtime — MS-013), `reload_if_changed` (only `game.py:92`), `.reset()` callers (`settings_menu.py:386`), `SaveSystem()` sites (8+), `boss_spawn_wave`/`boss_active_pool` (wired — refutes inert-boss suspicion), `SysFont` across UI/effects (MS-P1/MS-P2), `crit` across all 14 weapons (MS-005), `sprite_id` consumers (MS-002), `Timer.pause/resume` callers (none — MS-012), `STATE_PAUSED`/`STATE_VICTORY` usage (none — MS-012).
12. Line-level reads (`sed -n`/`read`) of every cited location: `player.py:430-466`, `enemy.py:232-275`, `base_entity.py:32-45`, `save_system.py:73-160`, `camera.py:18/47/57`, `wave_manager.py:132/169/248/259-261`, `game_scene.py:839-848/1047-1049`, `settings_menu.py:370-400`, `game.py:85-100`, `game_scene.py:140-150`, `stats_menu.py:1-60`, plus the full files listed in §11.
13. `wc -l` / `find` / `ls` for structure and size inventory (e.g. `game_scene.py` = 1,107 lines; `settings.py` = 1,530 lines; assets tree).

**Not executed (explicitly):** no full interactive gameplay session (headless constraint), no profiler run on a real 100+ enemy wave (MS-P4 remains theoretical), no multiplayer runtime session (readiness gate remains open), no build/release (`release.yml`/PyInstaller) run.

---

## 11. Review Coverage & Areas Not Inspected

**Files read in full (or to completion) this audit:**
`README.md`, `CLAUDE.md`, `AGENTS.md`, `main.py`, `run_check.py`, `settings.py` (all 1,530 lines), `src/game.py`, `src/scene_manager.py`, `src/game_scene.py` (all 1,107 lines), `src/core/player_slot.py`, all `src/entities/*` (`base_entity.py`, `player.py`, `enemy.py`, `projectile.py`, `xp_orb.py`, `pickup.py`, `effects.py`, `arcane_bolt_projectile.py`) and all `src/entities/enemies/*` (7 subclasses + `__init__.py`), all `src/systems/*` (`collision.py`, `xp_system.py`, `pickup_system.py`, `save_system.py`, `wave_manager.py`, `upgrade_system.py`, `camera.py`), all `src/ui/*` (8 screens), all `src/utils/*` (`input_manager.py`, `audio_manager.py`, `fps_cap.py`, `timer.py`, `resource_loader.py`, `spritesheet.py`), all 17 `src/weapons/*`, both `tests/*`, `requirements.txt`, `requirements-dev.txt`, `.github/workflows/ci.yml`, `saves/progress.json`, `SECURITY.md`, `PROJECT_TRACKER.md`, and heads/skims of the 9 `docs/*.md` and both `scripts/*.py`.

**Areas not inspected / not verified (honest gaps):**
- **Runtime behavior:** no interactive session was run; all gameplay claims are from code paths, and the two executed PoCs target isolated mechanisms only. Single-player and multiplayer *runtime* behavior is unverified here — the multiplayer readiness gate (`docs/MULTIPLAYER_READINESS_GATE_REVIEW.md`) remains **open** and this audit does not close it.
- **Performance at scale:** MS-P4/MS-P5/MS-P6 are complexity observations, not profiles. No frame-time or GC measurements on a real late-game wave.
- **`src/utils/placeholder_assets.py`:** read only partially (asset-generator utility; not game runtime).
- **`docs/*.md` full text:** skimmed (heads + targeted sections), not read end-to-end; their claims were cross-checked against code only where relevant.
- **`scripts/generate_sprite.py` / `generate_background.py`:** headers/purpose only (external-API asset generators; not runtime).
- **Binary assets:** `assets/` images/audio were listed and mapped, not opened/rendered; sprite/animation correctness was not visually verified.
- **`release.yml` / PyInstaller build:** not inspected in full or executed; packaging correctness is out of scope here.
- **Enemy subclass movement hooks:** reviewed for structure and settings usage, but per-subclass movement edge cases (e.g. exact kiting/oscillation) were not exhaustively traced beyond MS-016.
- **`.github/ISSUE_TEMPLATE/*` and `docs/ANDROID_BUILD_PLAN.md` pipeline:** not audited (process/spec docs).

**Confidence calibration used throughout:** "Confirmed" = line-level evidence and/or an executed proof; "Suspected" = plausible from code but not runtime-verified; performance items are split into "Measured" (executed microbenchmarks) and "Theoretical (unmeasured)". No finding asserts a benchmark or test result that was not actually run.

---

## 12. Post-Audit Remediation Log (MS-001 / MS-002 / MS-003)

**Date:** 2026-07-17 (remediation session, after the audit above). Unlike the audit, this session *did* modify source files — within the minimal scope needed to fix the three P0 findings, each with a regression test verified to fail before the fix and pass after. Full details, verification matrices, and architectural rationale: `REMEDIATION_REPORT.md`.

**What was done:**
1. **MS-001 (`run_check.py` encoding):** independently re-confirmed the original failure (exit 1, `UnicodeEncodeError` on `✓` under a cp1252 stdout, after all 62 imports succeed), then reconfigured stdout to UTF-8 with `errors="replace"` before any imports in `run_check.py`. Post-fix: exit 0 under both cp1252 and utf-8 stdout with the full report intact. Regression test: `tests/test_run_check_encoding.py`.
2. **MS-002 (`sprite_id = id(self)`):** replaced with a module-level monotonic counter (`itertools.count(1)`) in `src/entities/base_entity.py`; attribute name and all consumers unchanged (all are read-only tracking keys). Independent PoC measured **17/20** id reuses across alloc/free cycles under refcount-only release without intervening `gc.collect()` — matching the game's wave-spawn allocator pattern and *worse* than the audit's 8/20 figure (which collected between cycles); the functional damage-skip reproduces specifically under that pattern. Post-fix, ids never repeat. Regression test: `tests/test_entity_id_stability.py`.
3. **MS-003 (save lost update):** added `SaveSystem._refresh_from_disk()`, called at the top of `set_setting()` and `update_after_run()`, so every mutating write reloads the persisted state first. Reload-before-write was chosen over the audit's singleton recommendation: smaller, contained entirely in the persistence module, fixes the whole class of lost updates regardless of instance count, adds no hidden global state, and preserves all public APIs and save-format behavior. Regression test: `tests/test_save_lost_update.py`.

**Verification (all executed; `.venv` Python 3.12.10, pygame-ce 2.5.7):**
- All three new regression tests fail pre-fix with the expected error signatures and pass post-fix (re-verified by `git stash`-ing the three source fixes and re-running).
- `run_check.py`: exit 0, all 62 modules import, `✓` renders, `All checks passed!` — under both cp1252 and utf-8 stdout.
- All five test scripts pass (2 pre-existing + 3 new); the save test was run 3× consecutively to check for mtime-granularity flakiness (none).
- `.github/workflows/ci.yml` now runs every `tests/test_*.py` after the import check (minimal application of §7 recommendation 4; no pytest added).
- Real save data untouched: `saves/progress.json` byte-identical (md5 `889b46a9dd7bd079c3086f9d15c6b077`) across all runs; every save-related test ran inside an isolated temp directory.
- No gameplay-balance, multiplayer-architecture, or unrelated refactoring changes.

**Not done / still open:** MS-004 through MS-021, all performance items, the pytest/linter infrastructure (§7 recommendations 1–3, 5), and the multiplayer readiness gate. No interactive gameplay session was run in this session either: the MS-003 fix's end-to-end path (SettingsMenu volume change → rebind → persistence) is covered by unit-level regression tests but not by a runtime session.

---

*End of audit. The audit itself (sections 1–11) was review-only output; the post-audit remediation session described in section 12 modified source, CI configuration, and test files as listed in `REMEDIATION_REPORT.md`.*
