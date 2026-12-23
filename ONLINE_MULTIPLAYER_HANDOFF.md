# Mystic Siege — next coding session

**Cursor: 0A CLOSED. 0B CLOSED (automated `0B-AUTO-12-23` + operator manual `0B-MANUAL-12-23-OP`, uncommitted).** Design baseline `258ea57`; no online feature, new dependency or gameplay source fix has been committed. Next packet: 0C (controller ownership) — not started; requires explicit authorization. This handoff does not authorize committing/pushing or starting 0C+. Check the [tracker](ONLINE_MULTIPLAYER_TRACKER.md) for newer evidence first.

## First ten minutes

1. Read `AGENTS.md`, `CLAUDE.md`, `docs/MULTIPLAYER_READINESS_GATE_REVIEW.md`, tracker and [plan](ONLINE_MULTIPLAYER_IMPLEMENTATION.md) §§1–2, §4 universal rules + 0A, §5 A/L. `docs/MULTIPLAYER_IMPLEMENTATION_V2.md` and `docs/ONLINE_MULTIPLAYER_ASSESSMENT.md` are design history, not current code. Don't run embedded historical prompts.
2. `git status --short --branch`, `git diff --stat`, `git diff`, `git log -5 --oneline`. Preserve other edits. Check Python/pygame-ce in the project environment; this Windows checkout used `.venv/Scripts/python.exe` (3.12.10, pygame-ce 2.5.7); system Python lacked pygame. No dependency changes. Use a disposable working copy without real saves. Run `python run_check.py` and existing `tests/test_*.py` as standalone scripts with dummy SDL per plan §5.
3. Inspect `main.py`, `src/{game,scene_manager,game_scene}.py`, `src/core/player_slot.py`, `src/ui/{lobby_scene,class_select,upgrade_menu,hud,game_over}.py`, `src/utils/input_manager.py`, `src/systems/{xp_system,save_system}.py`, relevant settings, `tests/online_helpers.py`, `tests/test_local_baseline.py`, `tests/test_local_sparse_slots.py` and `tests/test_{enemy_death_drops,save_lost_update}.py`. Read any edit target in full. No need to ingest all weapon files or implement wire types this session.

## Phase 0A status — CLOSED (2026-12-23)

- Added **only** `tests/online_helpers.py` and `tests/test_local_baseline.py` plus tracker/handoff evidence. No gameplay edits, no networking, no dependencies, no save-format changes. Pre-existing ` M AGENTS.md` + untracked docs preserved. Nothing committed.
- Automated evidence `0A-AUTO-12-23`: `tests/test_local_baseline.py` exit 0 (7/7 PASS); `--repro hud-sparse-slot` and `--repro controller-crossover` exit 0 (both §2 defects reproduced as temporary probes); all 5 existing scripts + `run_check.py` exit 0; `git diff --check` exit 0; real save sha256 `ba5e4916…2d2` unchanged before/after.
- Manual evidence `0A-MANUAL-12-23-OP`: operator ran the L1 solo and healthy contiguous L2 smokes on a real display; **all required checks passed**. Recorded as operator testimony (agent did not independently observe). Tracker row 0A is `[x]` (A PASS + M PASS, same candidate).
- Harness isolation notes still apply to future test work: dummy SDL pinned before pygame import; repo import root inserted; `isolated_game()` chdirs into a temp dir before any singleton and restores/removes it in `finally`; `no_sockets()` guard; suite and probes in separate processes (singletons leak within a process).
- The `hud-sparse-slot` temporary probe is retired by 0B (replaced by the permanent `local_sparse_slots` assertions); the `controller-crossover` probe stays until 0C.

## Phase 0B status — CLOSED (2026-12-23; automated + operator manual PASS, uncommitted)

- **Done (automated, evidence `0B-AUTO-12-23`, uncommitted):** `src/ui/hud.py` only (16 insertions, 2 deletions; CRLF convention preserved) — `HUD.draw` places panels by the compact draw ordinal of the aligned players/XP pair instead of raw `PlayerSlot.index`; panel identity (P-label, badge color, revive ring, stat/buff readouts, threat arrows) still comes from each player's original slot; spawn offsets, XP arbitration and slot membership untouched. New standalone `tests/test_local_sparse_slots.py` (5 checks: all 15 nonempty slot subsets, solo contract guard, contiguous 2P, sparse `[1]` after lobby leave/prune, three controllers with middle removed `[0, 2]`) — fail-first proven (4/5 FAIL `KeyError: 1` at `src/ui/hud.py:552`, exit 1 with `hud.py` reverted; 5/5 PASS with the fix). The 0A `hud-sparse-slot` probe is retired (`--repro hud-sparse-slot` now exits 2); `controller-crossover` stays for 0C. All 7 standalone scripts and `run_check.py` exit 0; `git diff --check` clean.
- **Save integrity:** the real `saves/progress.json` legitimately advanced during the operator's 0A manual L1/L2 runs (`total_runs=5`, sha `fe25be27…`, mtime 2026-12-23 01:18:49 UTC — the 0A evidence's `ba5e4916…` is historical, pre-operator state). Harness isolation re-proven per run: `run_check.py` + both suites leave sha/mtime unchanged.
- **Manual evidence `0B-MANUAL-12-23-OP`:** the project owner completed the 0B manual verification and reported **all three required checks passed** (sparse player slot HUD rendering and identity; controller removal with remaining sparse player slots; normal single-player HUD regression). Recorded as operator testimony in the tracker; the agent did **not** independently observe or replay these runs. Tracker row 0B is `[x]` (A PASS + M PASS, same candidate). Save sha/mtime unchanged during the manual window.
- **Scope guard (historical):** 0B stayed inside its boundary — `src/ui/hud.py` only plus tests; no slot renumbering, new layouts or gameplay/tuning/networking/dependency changes. 0C remains separate and unauthorized.

## Phase 0B — original packet spec (for reference)

- Scope per plan §4: edit `src/ui/hud.py` **only**, plus new standalone `tests/test_local_sparse_slots.py` (T(local_sparse_slots); standalone script with `main()`, CI runs `python tests/test_*.py` one file at a time). No slot renumbering, new layouts or gameplay changes.
- Steps: (1) recreate the §2 crash as a failing test — sparse subset `[1]` (and all 15 nonempty sorted subsets of 4 slots) must draw with exact panel count, valid non-overlapping rects, unchanged contiguous placement, and stable per-slot identity (labels/colors/arrows/spawn offsets/arbitration by original slot); (2) in `HUD.draw`, index cached panel rects by compact draw ordinal of aligned players/XP, not sparse slot id; (3) cover leave and controller prune.
- A-gate: draw all 15 nonempty sorted slot subsets. M-gate: operator tries `W,Up,W,Enter,Enter` as distinct presses, then three claims/remove-middle/start, inspecting panels, arrows and score labels — record BLOCKED if not run; never infer from automation.
- Done: zero missing/overlapping panels or KeyErrors; contiguous placement equivalent. Stop if a non-HUD path requires compacting existing slot IDs, or on any solo/local regression. Do not start 0C, commit or push without authorization.

## Known 0B/0C defect context

- `hud-sparse-slot` (0B, CLOSED — `0B-AUTO-12-23` + operator manual `0B-MANUAL-12-23-OP`): lobby `W, Up, W, Enter, Enter` leaves slot `[1]`; first GameScene HUD draw raised `KeyError: 1` at `src/ui/hud.py:552` (`layout[slot.index]` built only for compact indices). Fixed: compact draw ordinal for panel rects; slot identity preserved everywhere else. Permanent fail-first regression: `tests/test_local_sparse_slots.py`.
- `controller-crossover` (0C, still open): same-name/GUID fixtures (instances 10/11) claim slots 0/1; after `JOYDEVICEREMOVED(10)`, `resolve_joystick_id` silently remaps slot 0 onto instance 11 (`[11,11]`) and `GameScene._disconnect_pause_active()` stays False. Probe retained in `tests/test_local_baseline.py --repro controller-crossover` until 0C. Fixtures are identity-only, never physical evidence.
- 0D must also check unplugging a non-owner during an upgrade and sequential revive costs. Neither probe is a physical test.

## Checkpoint commit plan (recommended; NOT authorized)

Nothing is committed. Recommended checkpoint for the operator — authorize before any commit:

1. `docs: add online co-op plan, protocol, tracker and handoff` — `NETWORK_PROTOCOL.md`, `ONLINE_MULTIPLAYER_IMPLEMENTATION.md`, `ONLINE_MULTIPLAYER_TRACKER.md`, `ONLINE_MULTIPLAYER_HANDOFF.md`, plus the pre-existing `AGENTS.md` online co-op rules edit.
2. `test: add headless online-multiplayer regression harness and local baselines` — `tests/online_helpers.py`, `tests/test_local_baseline.py` (0A packet; the baseline suite was green on the unfixed HUD per recorded 0A evidence).
3. `fix: decouple HUD panel placement from slot identity for sparse slots` — `src/ui/hud.py`, `tests/test_local_sparse_slots.py` (0B packet; current tree green: all 7 standalone scripts + `run_check.py` exit 0).

Each step is expected to leave the suite green based on recorded evidence; re-run `run_check.py` and all `tests/test_*.py` after each commit when authorized. Never stage `saves/` (gitignored). A single squashed commit (e.g. `feat: online co-op phases 0A–0B harness, docs and HUD sparse-slot fix`) is an acceptable alternative if the operator prefers.

## Stop conditions for the next session

- One packet only. Re-run all scripts and imports after edits, inspect diff/status, record exact successes/failures/missing equipment in the tracker, update this cursor, and stop. Missing manual evidence is **BLOCKED**, never PASS. Do not commit or publish without authorization.

## Boundaries for later sessions

- The historical gate update reports local 1P–4P clearance; the later audit/remediation had no fresh interactive pass. Preserve that record. Require new ordered **1P → 2P → 3P → 4P** evidence after fixes and after seams (0F) plus D1 approval before any networking implementation.
- [Protocol](NETWORK_PROTOCOL.md) is authoritative for wire/state from 1A. Private LAN first, host-authoritative, one local seat/process, one host plus 1–3 guests; no mixed seats, public raw TCP, matchmaking, prediction or host migration. Zero offline networking initialization. One outer online scene owns all resources; only host contains GameScene. No live scene kwargs, no arbitrary serialization, no remote SDL events.
- Preserve offline order/variable dt. Online H alone steps 60 Hz, guests send movement intent 30 Hz and display full worlds 20 Hz. Host alone owns random outcomes, collisions, offers, revive and terminal result. Guests must **never construct `GameOver`** for online results: it writes stats. `BaseEntity.sprite_id` is already monotonic, not universal. Do not redo MS-001–003. `settings.py` owns tunables; protocol changes require review.
