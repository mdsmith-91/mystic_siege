# Mystic Siege — Remediation Report (MS-001 / MS-002 / MS-003)

**Date:** 2026-07-17 · **Scope:** the three P0 findings from `CODEBASE_AUDIT.md`, independently validated and remediated. No other findings were touched.
**Method per finding:** re-read the relevant source and project instructions → baseline all existing checks → build an isolated reproduction (regression test) that **fails before the fix** → apply the smallest correct fix → verify the test **passes after** → re-run the full suite and health check.
**Environment (observed):** Python 3.12.10 in `.venv`, pygame-ce 2.5.7 (SDL 2.32.10), Windows (cp1252 console codec), git branch `main`. All test runs used `SDL_VIDEODRIVER=dummy` / `SDL_AUDIODRIVER=dummy`. Real player save data was never used for destructive testing — every save-related test ran inside an isolated temp directory (`saves/progress.json` verified byte-identical throughout; see §6).

---

## 1. Validated Findings and Reproduction Results

All three findings were independently confirmed. The audit's conclusions held; two of its quantitative claims were refined (§2).

### MS-001 — `run_check.py` crashes on Windows consoles (exit 1) — CONFIRMED

- **Re-validation:** ran `run_check.py` with stdout redirected/piped under a cp1252 codec. All 62 modules imported successfully, then the script raised `UnicodeEncodeError: 'charmap' codec can't encode character '\u2713'` while printing the version-check line, and exited **1** — masking its own success signal. Under `PYTHONIOENCODING=utf-8` the same run exits 0.
- **Agreement with audit:** exact match, including the mechanism (non-ASCII `✓` glyph + pipe/redirect stdout under cp1252) and the CI blind spot (ubuntu-latest defaults to UTF-8, so CI stayed green).
- **One nuance the audit's executive summary overstated** (§2): the script does not exit "before completing" — every check completes; only the *output* fails, at the end. The finding body (MS-001 section) states this correctly.

### MS-002 — `id()`-based enemy hit tracking can skip damage after address reuse — CONFIRMED (hazard larger than reported)

- **Re-validation:** a throwaway PoC (since removed) measured id reuse across allocate/free cycles of real `Enemy` objects:
  - **With `gc.collect()` between cycles** (the audit's PoC methodology): **8/20** trials reused a previously seen id — matches the audit.
  - **With refcount-only release** (`kill(); del obj`, no `gc.collect()`) — the pattern that matches the game's wave-spawn allocator: **17/20** trials reused an id. Weakref probes confirmed the victim objects were genuinely freed, so the reuse is real address recycling, not a measurement artifact.
- **Functional damage-skip:** reproduced in an isolated headless integration test — a pierce projectile records victim A's tracking id, A is killed and replaced by enemy B at the same position before the projectile expires; when B reuses A's id, `projectile.on_hit()` treats B as already hit and **skips damage**. This is the exact failure mode the audit described, and it is conditional on the allocator pattern (intermittent, as the audit said).
- **Consumer audit (the fix's regression-risk check, which the audit asked for):** all `sprite_id` consumers were located — `src/entities/projectile.py` (pierce tracking) and nine weapon files (`bramble_seeds`, `caltrops`, `chain_flail`, `frost_ring`, `hex_orb`, `holy_nova`, `lightning_chain`, `spear`, `sword`). Every consumer treats `sprite_id` as an **opaque, read-only tracking key**; no code compares it against `id()` values, persists it, or relies on its magnitude. Swapping the id source is therefore safe with zero consumer changes.

### MS-003 — Save data loss via stale `SaveSystem` snapshots — CONFIRMED (both write paths)

- **Re-validation:** an isolated PoC/regression test replicated the session pattern the audit described: an app-start snapshot (the `InputManager` case), a later settings write through a *different* instance (the `SettingsMenu` case), then a bindings-style write from the stale instance. Result pre-fix: the disk value **reverted to the stale snapshot** — the settings change was silently lost. Deterministic, not timing-dependent.
- **Scope confirmed broader than the audit's single repro:** the lost update affects **both** mutating write entry points — `set_setting()` (bindings/volume path) and `update_after_run()` (run-stats path, used by `GameOver`). A run-stats write from a stale instance clobbers settings changed through another instance in the same session.
- **Instance census confirmed:** eight `SaveSystem()` construction sites (`game.py:20`, `game_scene.py:147`, `game_over.py:20`, `settings_menu.py:102`, `stats_menu.py:15`, `audio_manager.py:52`, `input_manager.py:25`, `input_manager.py:46`); only `Game` (`game.py:92`) calls `reload_if_changed()`. `InputManager` is an `instance()`-based singleton holding **two** instances, and `reload_bindings()` constructs yet another fresh one.
- **New observation during remediation (§2):** on this Windows filesystem, back-to-back writes within ~15–16 ms share the same `mtime`, so the audit's suggested alternative fix ("call `reload_if_changed()` first and merge") would be **incomplete** on platforms with coarse timestamp granularity. This directly shaped the chosen fix (§4).

---

## 2. Findings That Were Incorrect or Overstated

Nothing in the three findings was outright wrong; the following are refinements and corrections of degree:

1. **MS-002's 8/20 figure understated the hazard.** The audit's PoC called `gc.collect()` between allocation cycles, which suppresses most address recycling. Under the release pattern the game actually uses (refcount-only drops during wave spawning), reuse measured **17/20** — roughly twice the audit's rate. The audit's conclusion (intermittent damage-skip) was right; its frequency estimate was low.
2. **MS-002's damage-skip is conditional, not universal.** It reproduces specifically when a replacement enemy's address matches the victim's *and* an in-flight tracker still holds the old id. The audit correctly called it "intermittent and timing-dependent"; this report pins the exact allocator condition under which it appears.
3. **MS-001's executive-summary wording ("exiting 1 before completing") is inaccurate** — the audit's own finding body is correct: all imports and checks complete; only the final glyph print fails. Cosmetic internal inconsistency in the audit, not a functional issue.
4. **MS-003's suggested fix options were partially inadequate.** The "reload_if_changed() before every write" variant is unreliable where filesystem mtime granularity coarser than the write interval can mask changes (measured here: consecutive writes <~15 ms share an mtime). The singleton variant is correct but architecturally larger than needed (8 call sites, hidden global state). Neither was adopted as-is; see §4.
5. **Audit §7's "CI never runs tests/" was true at audit time** and is now partially addressed (test scripts wired into CI; pytest conversion still open — §7).

---

## 3. Files Modified

**Source fixes (minimal, one concern each):**

| File | Change | Finding |
|---|---|---|
| `run_check.py` | Guarded `sys.stdout.reconfigure(encoding="utf-8", errors="replace")` placed **before all imports** (pygame prints an import-time banner, so the reconfiguration must precede `import pygame`). | MS-001 |
| `src/entities/base_entity.py` | Added module-level `_ENTITY_ID_COUNTER = itertools.count(1)`; `self.sprite_id = id(self)` → `self.sprite_id = next(_ENTITY_ID_COUNTER)`. Attribute name preserved → zero consumer changes. | MS-002 |
| `src/systems/save_system.py` | Added `_refresh_from_disk()` (`self.data = self.load()`), called at the top of `update_after_run()` and `set_setting()`. No other method changed (`reset()`, `save()`, `load()`, `reload_if_changed()` untouched). | MS-003 |

**CI (judgment call — flagged for easy revert):**

| File | Change |
|---|---|
| `.github/workflows/ci.yml` | Added a "Run test scripts" step that runs every `tests/test_*.py` after the import check. Without this, the new regression tests would only run when someone remembers to run them manually, defeating their purpose. Minimal scope: a bash loop, no pytest added (that remains audit §7 recommendation 1, still open). |

**Documentation:**

| File | Change |
|---|---|
| `CODEBASE_AUDIT.md` | Remediation-status banner in the header; `REMEDIATED` markers on the three executive-summary items and the three finding blocks; status updates on §6.1/§6.2, §7, §9 (P0 marked done); new **§12 Post-Audit Remediation Log**. Historical audit content otherwise preserved verbatim. |
| `REMEDIATION_REPORT.md` | This file (new). |

**New regression tests:** `tests/test_run_check_encoding.py`, `tests/test_entity_id_stability.py`, `tests/test_save_lost_update.py` (see §5).

**Removed after use:** throwaway PoC scripts under `scratch_repro/` (explicitly designated throwaway) and a stray `run_check_output.txt` redirect target.

---

## 4. Architectural Decisions

Per the task instructions, persistence was evaluated for **centralized ownership**, **dependency injection**, and **reload-before-write** before defaulting to a singleton.

### MS-003: reload-before-write, not a singleton

Three options were considered:

1. **Process-wide singleton (audit's first choice):** correct, but the largest change — 8 construction sites plus `InputManager`'s duplicate instance would all need rewiring, it introduces hidden global state, and it changes object-identity semantics for anything constructing a fresh instance. **Rejected** as more than the minimum needed for correctness.
2. **Dependency injection (pass one `SaveSystem` through callers):** same scale as the singleton — every caller and scene constructor touched. **Rejected** for the same reason.
3. **Reload-before-write (chosen):** `_refresh_from_disk()` at the top of each mutating write. ~10 lines, contained entirely in the persistence module, fixes the **entire class** of lost updates regardless of instance count, adds no hidden state, and preserves every public API, the `reload_if_changed()` semantics, and save-format behavior.

Within option 3, two sub-decisions:

- **Unconditional `load()` rather than `reload_if_changed()`:** mtime granularity can mask back-to-back writes (measured on this filesystem: consecutive writes within ~15–16 ms share an mtime), so an mtime check can return "unchanged" for a write that actually happened. The mutating entry points are rare (a settings change, a run end), so the extra read is negligible.
- **`update_after_run()` got the refresh too:** the lost update affects both write paths, and this also hardens the `GameOver` construction-side-effect path (MS-006 adjacency) — run stats now aggregate against the latest disk state instead of a snapshot.

`reset()` was deliberately **not** changed: it is an intentional full wipe-and-reload, already internally consistent.

### MS-002: monotonic counter, not weakref-keyed sets

The audit offered both. The counter wins because:

- It preserves every existing `dict`/`set` API keyed on `sprite_id` — **zero consumer changes** (verified by audit of all consumers, §1).
- Weakref-keyed sets would require rewriting every tracking site and introduce GC-timing subtleties.
- `itertools.count` is C-implemented, allocation-free per call, and never repeats within the process lifetime — which is exactly the contract the tracking sets need (per-projectile/per-patch trackers die with the projectile, so process-lifetime uniqueness is sufficient and strictly safer).
- Starting at 1 keeps ids truthy (defensive; no consumer relies on falsy ids today).

### MS-001: reconfigure stdout, don't strip the glyph

Options were: remove `✓`, require a `PYTHONIOENCODING` wrapper, or reconfigure stdout. Reconfiguration was chosen: it keeps the report's intended output on every platform, needs no wrapper or CI-env change, and `errors="replace"` guarantees no codec can ever crash the script again. Placement **before all imports** is required because pygame prints its version banner at import time.

### CI wiring (flagged)

Adding the test-loop step to `ci.yml` is a deliberate, scope-expanding judgment call: regression tests that never run in CI don't prevent regressions. It is 8 lines of YAML with zero gameplay impact and can be reverted independently if the project prefers to defer CI changes.

---

## 5. Regression Tests Added

All three are standalone `python`-run scripts (matching the existing test style; no pytest yet), each verified to **fail before the fix** and **pass after** (re-verified via `git stash` of the three source fixes — exact pre-fix failure signatures captured in §6). Each save-touching test `chdir`s into a fresh temp directory first, so the real `saves/progress.json` is never read or written.

### `tests/test_run_check_encoding.py` (MS-001)

Runs `run_check.py` in a subprocess twice — under `PYTHONIOENCODING=cp1252` (the failure mode) and `utf-8` (the control) — and asserts: exit code 0, no `UnicodeEncodeError` in stderr, and the `All checks passed!` banner present in stdout.
*Pre-fix:* cp1252 run exits 1 with `UnicodeEncodeError: 'charmap' codec can't encode character '\u2713'`. *Post-fix:* both runs exit 0.

### `tests/test_entity_id_stability.py` (MS-002)

Two tests against real `Enemy`/`Player`/`Projectile` objects (dummy SDL drivers):
1. **Uniqueness across alloc/free cycles:** allocate an enemy, free it via refcount drop (`kill(); del`), allocate another — 3 rounds; asserts the new `sprite_id` never equals the freed one's. Mirrors the wave-spawn allocator pattern where reuse is near-certain pre-fix.
2. **Pierce damage-skip integration:** fire a pierce projectile at victim A (records A's tracking id and damages it), kill A, then spawn replacements and assert **none** is skipped by the in-flight projectile. Pre-fix, a replacement reusing A's id takes zero damage; post-fix the first replacement is always damageable.
*Pre-fix:* uniqueness test fails at round 0 (`sprite_id 1389184631536 was reused...`). *Post-fix:* both pass.

### `tests/test_save_lost_update.py` (MS-003)

Three tests:
1. **Settings lost-update:** app-start snapshot → another instance writes `music_volume=0.9` → stale instance performs a bindings-style `set_setting` → a reader constructed afterwards must see 0.9 **and** the new bindings. (This is the audit's exact repro, driven through the real API path.)
2. **Run-stats lost-update:** same pattern through `update_after_run()` — run stats must aggregate on the latest disk state without clobbering the settings change.
3. **Compatibility guard:** ordinary `set_setting`/`get_setting` round-trip, `reload_if_changed()` detection of an external write (with an mtime-observation poll, because timestamp granularity can delay visibility — see §2.4), and `reset()` wiping to defaults. This pins that the fix did not change normal persistence behavior.
*Pre-fix:* test 1 fails (`music volume change was clobbered by a stale SaveSystem snapshot`). *Post-fix:* all three pass; the suite was run 3× consecutively to rule out mtime-granularity flakiness (none).

---

## 6. Before / After Verification Results

All results below are real outputs from this session (`.venv` Python 3.12.10, pygame-ce 2.5.7).

**Baseline (before any change):**
- `run_check.py` under cp1252 stdout: all 62 modules import, then `UnicodeEncodeError` on `✓`, **exit 1**. Under utf-8: exit 0.
- `tests/test_elite_scaling.py`: pass. `tests/test_enemy_death_drops.py`: pass.
- `saves/progress.json`: md5 `889b46a9dd7bd079c3086f9d15c6b077` (`total_runs: 3`, `total_kills: 1648`, `highest_level: 20`).

**Pre-fix check of the new tests** (source fixes `git stash`ed; tests still present):
- `test_run_check_encoding.py`: **FAIL** — `UnicodeEncodeError: 'charmap' codec can't encode character '\u2713' in position 0`.
- `test_entity_id_stability.py`: **FAIL** — `AssertionError: round 0: sprite_id 1389184631536 was reused after the owning enemy was freed; hit-tracking sets would skip this enemy`.
- `test_save_lost_update.py`: **FAIL** — `AssertionError: music volume change was clobbered by a stale SaveSystem snapshot`.

**Post-fix:**
- Fixes restored (`git stash pop`); all three tests **PASS** with their success banners.
- `run_check.py` direct and under both `PYTHONIOENCODING=cp1252` and `utf-8`: **exit 0**, `✓` renders, `All checks passed!` printed.
- Full suite (all five scripts, in CI-loop order): all **PASS** — `Elite scaling checks passed.`, `Enemy death drop checks passed.`, `Entity id stability regression checks passed.`, `run_check encoding regression checks passed.`, `Save lost-update regression checks passed.`
- Save-loss test run 3× consecutively: pass each time (no flakiness).
- `saves/progress.json` after all runs: md5 **unchanged** (`889b46a9dd7bd079c3086f9d15c6b077`); `git status` shows only the intended modified/new files; `saves/` is gitignored.
- Throwaway PoCs re-run post-fix for the record: MS-002 id reuse **0/20** (counter never repeats); MS-003 disk shows `music_volume: 0.9` after the stale-write pattern ("No data loss observed").

**Not verified:** a real GitHub Actions run of the updated `ci.yml` (only simulated locally); an interactive gameplay session (see §7).

---

## 7. Remaining Limitations and Manual Verification Needed

1. **No interactive gameplay session was run** (headless constraint, same as the audit). Recommended manual 1P pass for MS-003's end-to-end path: launch → Settings → change music volume → return to menu → Controller settings → rebind a button → restart the game → confirm **both** the volume and the new binding persist. The regression test covers this at unit level only.
2. **MS-002's in-game scenario was not observed live.** The fix is structural (ids can no longer repeat), and the damage-skip was reproduced and fixed in a headless integration test, but the exact in-wave experience (pierce projectile + enemy respawn within projectile lifetime) was not run interactively.
3. **CI change is untested on GitHub Actions.** The loop was simulated locally on Windows only; watch the first CI run after push (ubuntu bash loop, `python` from setup-python — expected to work, but not executed there).
4. **Test infrastructure still partial (audit §7):** tests remain standalone scripts, not pytest modules; no linter/type-checker; no headless `GameScene` frame-step smoke test. Recommendations 1–3 and 5 of §7 remain open.
5. **`reload_if_changed()` remains inherently racy on coarse-granularity filesystems** (pre-existing, unchanged by this work): `Game`'s per-frame mtime polling can miss very fast external writes. Documented as an observation; not a regression introduced here.
6. **Singleton/DI refactor remains optional** (audit §6.1, updated): `InputManager` still holds two `SaveSystem` instances and `reload_bindings()` constructs another. All are now harmless because writes refresh from disk first, but the duplicate-instance cleanup is still available as future work.
7. **All other audit findings remain open:** MS-004 through MS-021, the measured font-construction perf item (MS-P1/MS-P2), the theoretical scale items (MS-P4–P6), documentation drift (MS-014), and the multiplayer readiness gate. None were in scope for this session.
8. **`CODEBASE_AUDIT.md` was updated in place** with status markers and a new §12; its historical sections are otherwise preserved. If the project prefers the audit to remain a frozen snapshot, §12 and the status markers can be moved to a separate document — the substantive record is in this report either way.

---

*End of report. Verification claims above are limited to commands actually executed in this session; anything not executed is explicitly listed as unverified in §7.*
