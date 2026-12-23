# Mystic Siege — online co-op tracker

**Status: 0A accepted (automated + operator manual PASS, committed `949d2fe`); 0B accepted (automated + operator manual PASS, committed `949d2fe`); 0C fix implemented (automated `0C-AUTO-12-23` PASS, uncommitted) — manual gate PARTIAL (`0C-MANUAL-12-23-OP`: solo smoke PASS, four controller checks BLOCKED); row 0C NOT accepted.** Branch `online-multiplayer-implementation` at `949d2fe`. No online build, release or 0C manual sign-off. [Plan and gate definitions](ONLINE_MULTIPLAYER_IMPLEMENTATION.md) · [Wire contract](NETWORK_PROTOCOL.md) · [Next-session handoff](ONLINE_MULTIPLAYER_HANDOFF.md) · [Existing local gate](docs/MULTIPLAYER_READINESS_GATE_REVIEW.md).

**Next actionable task: complete the BLOCKED 0C manual steps 2–5 on real hardware** (`0C-MANUAL-12-23-OP`: identical controller ownership, reverse reconnection, remapped Confirm/Start, name-only identity; instructions below). Row 0C cannot be accepted until M PASS; 0D requires row 0C acceptance (A PASS + M PASS) and must not start. Step 1 (solo keyboard smoke) is operator PASS. 0C automated evidence `0C-AUTO-12-23` is recorded below: fail-before `tests/test_controller_claims.py` exit 1 (4 FAIL / 3 PASS), pass-after 7/7 PASS exit 0, `controller-crossover` probe retired (`--repro` now rejects every id with exit 2), all 8 standalone scripts + `run_check.py` exit 0. 0C changes are uncommitted on top of `949d2fe` — the squashed 0A+0B checkpoint commit that was already present at 0C session start with a clean tree (not created by the agent). Do not commit, push or start 0D without authorization; the recommended 0C checkpoint commit is recorded in the handoff but is not authorized.

## Evidence at intake (not phase completion)

- Historical: 2026-04-06 readiness update reports 1P–4P clearance. Later audit/remediation refer to an open gate and did not perform that interactive pass. Keep the original record intact. **Current candidate needs fresh L1 → L2 → L3 → L4 evidence.**
- Review: Windows Python 3.12.10 / pygame-ce 2.5.7 using `.venv/Scripts/python.exe`, dummy SDL. `run_check.py` passed at the repository root (59 `OK:` lines). All five existing standalone scripts passed when launched from temporary working directories; the encoding test itself runs import checks at the repository root. Brief SceneManager lobby→draw/one-step smokes passed for `[0]` and `[0,1]`. Not full runs or hardware tests.
- **FAIL (local, headless):** `W, Up, W, Enter, Enter` as individual keydowns from lobby yielded `[1]` and `KeyError: 1` at `src/ui/hud.py:552`. Corrective packet 0B.
- **FAIL (local, mocked):** remove instance 10 from same-GUID 10/11 pair; `GameScene._disconnect_pause_active()` returned false with assignments `[11,11]`. Corrective packet 0C. Real hardware not tried.
- MS-017 upgrade/reclaim and MS-018 multiple rescues require 0D verification. Scaling and edge visibility still require playtesting. No internet, LAN, packaged, performance, manual readiness or GitHub Actions run was established by this review.

## Phase 0A evidence — automated harness established (2026-12-23)

Evidence ID `0A-AUTO-12-23`. Operator: coding agent (headless session). Commit `258ea57` plus uncommitted new test files (no commit authorized). OS Windows, Python 3.12.10, pygame-ce 2.5.7 (SDL 2.32.10), `.venv/Scripts/python.exe`.

**Files added (tests only, no gameplay edits):** `tests/online_helpers.py`, `tests/test_local_baseline.py`. Pre-existing dirty state preserved untouched: ` M AGENTS.md` and the untracked multiplayer docs.

**Harness isolation:** pins `SDL_VIDEODRIVER`/`SDL_AUDIODRIVER=dummy` before pygame is imported; inserts the repo import root; `isolated_game()` chdirs into a disposable temp dir *before* any SaveSystem-backed singleton and restores cwd + removes the temp dir in `finally`; a `no_sockets()` guard raises on any `socket.socket`/`socket.create_connection` during scenarios; the suite and each probe run as separate processes. Real `saves/progress.json` sha256 `ba5e49168906208e178272aedec2afaff3c75b801e432d6e302317f3062a62d2` verified identical before and after every run; the suite also asserts the cwd is restored.

**Automated results (repo root, `.venv/Scripts/python.exe`):**

- `tests/test_local_baseline.py` → exit 0, 7/7 PASS:
  1. Solo scene chain MainMenu→Lobby→ClassSelect→GameScene via real KEYDOWN events (slot 0 WASD, Knight, Sword, `supports_revive=False`, HUD renders).
  2. 120-frame world update + render (~2.0 s elapsed, Skeleton wave spawned, no movement input, no XP/upgrade state).
  3. Solo lethal damage → fade-out death (alpha decay, weapon frozen), GameOver, isolated save `total_runs=1`.
  4. Two-player chain GameOver→Lobby→ClassSelect→GameScene: unique heroes Knight+Barbarian, slots [0,1], both revive-capable, WASD+arrow configs, compact HUD rects {0,1}.
  5. Movement ownership: held WASD moves only slot 0 (dx=90 px at 180 px/s), held arrows move only slot 1 (dy=−102.5 px at 205 px/s); cross-axis drift < 0.5 px.
  6. Shared XP pool: equidistant orb resolves to slot 0 (+3.0 XP, slot 1 untouched); 50 XP orb → level 2 → owned upgrade menu (4 choices), world frozen while open, slot 1's arrow/Enter events rejected, slot 0's K_d nav + K_SPACE apply, consumed exactly once, world resumes.
  7. Two-player downed state: no fade, weapons frozen for the downed player, alive player's weapon cycles, no revive progress beyond 96 px, all-down → GameOver; save aggregates (`total_runs=2`, `highest_level=2`, `total_time_played` increases).
- `tests/test_local_baseline.py --repro hud-sparse-slot` → exit 0 (reproduced): lobby `W, Up, W, Enter` + solo `Enter` starts a run with `[slot index 1]`; the first GameScene HUD draw raises `KeyError: 1` at `src/ui/hud.py:552` (`rect = layout[slot.index]`). Probe only — not encoded as a passing regression test; 0B owns the fix and fail-first test.
- `tests/test_local_baseline.py --repro controller-crossover` → exit 0 (reproduced): two same-name/same-GUID FakeJoystick fixtures (instances 10/11) claimed by slots 0/1; after `JOYDEVICEREMOVED(10)`, slot 0 silently remaps onto instance 11 (`[11, 11]`) and `GameScene._disconnect_pause_active()` stays False. Identity fixtures only — NOT physical-controller evidence; 0C owns the fix.
- All five existing standalone scripts → exit 0 (`test_elite_scaling`, `test_enemy_death_drops`, `test_entity_id_stability`, `test_run_check_encoding`, `test_save_lost_update`).
- `run_check.py` → exit 0, "All checks passed!" (59 `OK:` import lines + system info).
- `git diff --check` → exit 0; `git status --short` shows only the pre-existing ` M AGENTS.md`, pre-existing untracked docs, and the two new test files.

**Explicitly not verified:** physical controllers, interactive play, real-display rendering, audio output, packaging, networking. No socket initialization was attempted during any harness run (guard active). The manual gate below is BLOCKED, not passed.

## Phase 0A manual gate — PASS (operator-provided, 2026-12-23)

Evidence ID `0A-MANUAL-12-23-OP`. Operator: human operator, report provided in-session; the coding agent did not independently observe or replay the run. Candidate: `258ea57` + uncommitted Phase 0A test files (same working copy as automated evidence `0A-AUTO-12-23`).

Operator report (verbatim): “I have manually completed the required Phase 0A L1 and contiguous L2 gameplay verification. All required checks passed.” (2026-12-23.)

- **L1 solo smoke:** PASS — operator ran the standard 1P route and all required checks passed.
- **L2 contiguous two-seat smoke:** PASS — operator ran the healthy contiguous 2P route and all required checks passed.
- The operator report did not include separate sparse/identical-pad observations; the two §2 defects remain reproduced by headless probes (`0A-AUTO-12-23`) and stay open for 0B/0C. No further artifact detail (screenshots, save diffs) was provided; recorded as operator testimony.

Row 0A now has A PASS and M PASS on the same candidate → **accepted** (`[x]`). The earlier BLOCKED state (`0A-MANUAL-12-23`) was resolved by this operator run; the procedure originally recorded there is superseded by this PASS record.

The automated `hud-sparse-slot` probe is retired: `tests/test_local_sparse_slots.py` now covers the sparse/contiguous HUD contract as a permanent standalone regression (fail-first proven against `258ea57`), and `tests/test_local_baseline.py --repro hud-sparse-slot` rejects the id as retired. The `controller-crossover` probe stays until 0C lands.

## Phase 0B evidence — HUD placement decoupled from slot identity (2026-12-23, automated)

**Evidence ID: `0B-AUTO-12-23`.** Status: automated evidence PASS; candidate
`258ea57` + uncommitted 0A/0B files. M gate is BLOCKED pending operator
execution. Uncommitted; no 0C started.

- **Scope:** `src/ui/hud.py` only (16 insertions, 2 deletions, CRLF
  convention preserved) + new standalone `tests/test_local_sparse_slots.py`
  + retirement of the 0A `hud-sparse-slot` probe in
  `tests/test_local_baseline.py`. No slot renumbering, no new HUD layouts,
  no gameplay/networking/dependency/tuning changes.
- **Fix:** `HUD.draw` now places panels by the compact draw ordinal of the
  aligned players/XP pair (`enumerate(zip(players, xp_systems))`) instead of
  raw `PlayerSlot.index`; `_get_panel_rects` documents the compact keying.
  Panel identity (P-label, badge color, revive ring, stat/buff readouts,
  threat arrows) still comes from each player's original slot. Spawn offsets,
  XP arbitration, and slot membership are untouched.
- **Fail-first proof:** with `src/ui/hud.py` reverted to the `258ea57` state,
  `tests/test_local_sparse_slots.py` exits 1 with 4/5 checks failing on
  `KeyError: 1` at `src/ui/hud.py:552` (the solo check still passes —
  contiguous layout). After re-applying the fix: 5/5 PASS, exit 0.
- **Coverage (`tests/test_local_sparse_slots.py`, 5 checks, all headless and
  save-isolated):**
  1. All 15 nonempty sorted slot subsets of the 4 hero slots reach
     `GameScene` and draw: panel count == member count, every rect in the
     contiguous `HUD_PANEL_TUPLES` layout, placement order preserved, P-label /
     badge color / `input_config` arrows / hero name stable per original slot.
  2. Solo HUD contract regression guard (compact layout, solo stats, no
     revive ring).
  3. Contiguous 2P run: panels at rects {0,1}, slot-identity mapping intact
     (WASD/arrow configs, spawn offsets).
  4. Non-contiguous sparse run (slot 0 joined, left via same-device Enter,
     pruned, slot 1 joined): run starts with slot membership `[1]`, HUD draws
     at the first compact rect, slot-1 identity preserved (previously
     `KeyError: 1`).
  5. Three virtual controllers claim seats 0/1/2, middle seat removed via
     `JOYDEVICEREMOVED` before start: run starts with `[0, 2]`, HUD panels at
     compact rects with original slot identities (arrows/labels/colors)
     intact.
- **Suite status:** sparse suite 5/5 PASS; `tests/test_local_baseline.py` 7/7
  PASS (probe retired — `--repro hud-sparse-slot` now exits 2 "invalid
  choice"); all 7 standalone scripts exit 0; `run_check.py` exit 0;
  `controller-crossover` repro still exits 0 (0C open, as planned).
- **Save integrity note:** the real `saves/progress.json` legitimately
  advanced during the operator's 0A manual L1/L2 runs (sha256 now
  `fe25be27…`, mtime 2026-12-23 01:18:49 UTC, aggregate `total_runs=5` —
  real gameplay data written by GameOver; gitignored, machine-local). The 0A
  evidence's `ba5e4916…` fingerprint is historical (pre-operator state).
  Harness isolation is re-proven per run: `run_check.py` + both suites leave
  the real save's sha and mtime unchanged.

## Phase 0B manual gate — PASS (operator-provided, 2026-12-23)

**Gate ID: `0B-MANUAL-12-23-OP`.** Status: PASS, operator-provided. The
project owner completed the 0B manual verification and reported:

> "Phase 0B manual verification has been completed by the project owner.
> All three required checks passed:
> - Sparse player slot HUD rendering and identity.
> - Controller removal with remaining sparse player slots.
> - Normal single-player HUD regression."

Recorded exactly as reported. The agent did **not** independently observe,
replay or verify these runs; this is operator testimony, not automated
evidence. Operator: project owner. Date: 2026-12-23. Candidate: `258ea57`
+ uncommitted 0A/0B working-tree changes (same candidate as `0B-AUTO-12-23`
and row 0A acceptance).

Mapping to the requested gate steps (recorded below for reference):
1. Sparse HUD rendering + identity — reported passed.
2. Controller removal with remaining sparse slots — reported passed.
3. Normal single-player HUD regression — reported passed.

Save integrity during the 0B manual window: `saves/progress.json` sha256
and mtime are unchanged from the post-0A state (`fe25be27…`,
2026-12-22 18:18:49 −0700); no additional progress writes were observed.

Row 0B is now `[x]` (A PASS + M PASS, same candidate). The
`hud-sparse-slot` defect is closed; the `controller-crossover` probe stays
until 0C lands.

### Requested steps (recorded while this gate was BLOCKED)

1. **Sparse HUD smoke:** in the lobby press distinct `W`, `Up`, `W`, `Enter`,
   `Enter` (third press joins slot 1; run starts with seat slots `[1]`).
   Verify the HUD renders without error, the panel shows "P2" and the slot-1
   color, the arrow set matches `input_config` (arrows), and score/stat
   readouts sit in the first compact panel rect. Record PASS/FAIL.
2. **Controller identity:** connect three controllers with distinct GUIDs,
   claim seats 0/1/2 in the lobby, remove the middle seat before starting,
   then start the run. Verify the two remaining panels keep their original
   slot labels/colors/arrows and placement stays compact. Record PASS/FAIL.
3. **Solo regression:** one quick solo run; HUD unchanged from baseline.
   Record PASS/FAIL.

Do not mark row 0B M as PASS from automation alone — the result above is
operator testimony; automation (`0B-AUTO-12-23`) is recorded separately.

## Phase 0C evidence — controller-ownership claims centralized (2026-12-23, automated)

**Evidence ID: `0C-AUTO-12-23`.** Status: automated evidence PASS; candidate
`949d2fe` + uncommitted 0C working-tree changes. M gate is BLOCKED pending
operator execution. Nothing committed or pushed; 0D not started.

- **Checkpoint context:** at session start the branch
  `online-multiplayer-implementation` was already at `949d2fe` ("fix:
  establish local multiplayer baseline and sparse-slot HUD support",
  2026-12-22 18:40:58 −0700) with a clean tree — the squashed 0A+0B
  checkpoint alternative from the handoff commit plan, present before this
  session; the agent did not create it. All 0C work below is uncommitted on
  top of `949d2fe`. Working-tree diff of the full 0C candidate (tracked
  files, includes the 0C automated + manual gate records in this
  tracker/handoff): 8 files, +276/−144, plus two new untracked files.
- **Scope:** plan §4 packet 0C files only — `src/utils/input_manager.py`
  (docstring scope note on `resolve_joystick_id()`; no behavior change),
  `src/game_scene.py`, `src/ui/class_select.py`, `src/ui/upgrade_menu.py`,
  `src/entities/player.py`; new `src/core/controller_claims.py` and new
  `tests/test_controller_claims.py`; `tests/test_local_baseline.py`
  (`controller-crossover` probe retired). No new binding format, device IDs
  or UI redesign. CRLF convention preserved for all edited/added source.
- **Fix:** new `core/controller_claims.py` exposes the plan §3 API
  `resolve_claims(slots, manager) -> dict[int, int|None]` and
  `reclaim(slots, slot_index, instance_id, manager) -> bool`. Resolution is
  roster-aware and two-pass: pass 1 reserves original live claims in slot
  order (one device binds at most once), pass 2 auto-rebinds only when
  exactly one seat is unresolved and exactly one unclaimed strong-identity
  candidate exists (GUID or canonical non-`name:` profile key); name-only
  or ambiguous candidates stay unresolved (frozen seat) until explicit
  reclaim. `reclaim()` refuses non-controller slots, already-resolved seats,
  devices claimed by another slot, disconnected devices and implausible
  identities, so it cannot steal a live seat. `GameScene` resolves every
  seat against the full roster; class select includes confirmed **and**
  pending seats; `UpgradeMenu` accepts the whole roster via a new optional
  `slots` argument (falls back to the owner's own slot, preserving solo
  behavior); solo `Player` movement resolves only its own slot (cross-seat
  protection stays with the scene-level disconnect freeze). Unique strong
  reconnect and the standalone single-lookup fallback are preserved.
- **Fail-first proof:** with the pre-fix resolver behavior,
  `tests/test_controller_claims.py` exits 1 with 4 FAIL / 3 PASS:
  same-GUID disconnect crossover (claim `[11, 11]`,
  `GameScene._disconnect_pause_active()` False), explicit reclaim binding
  across seats at once, class-select crossover, and
  `UpgradeMenu.__init__() got an unexpected keyword argument 'slots'`.
  After the fix: 7/7 PASS, exit 0.
- **Coverage (`tests/test_controller_claims.py`, 7 checks, all headless and
  save-isolated):**
  1. Same-GUID pair, one device removed: seat stays frozen, no crossover.
  2. Both devices removed: explicit reclaim binds one seat at a time.
  3. Name-only identity: never auto-remaps; explicit reclaim only.
  4. Distinct-GUID replacement: unique strong reconnect preserved.
  5. Class select: roster-aware across confirmed and pending seats.
  6. Upgrade menu: full-roster resolution; no steal from another slot.
  7. Solo keyboard movement unchanged.
- **Suite status:** claims suite 7/7 PASS; `tests/test_local_baseline.py`
  7/7 PASS (`--repro controller-crossover` now exits 2 "invalid choice" —
  probe retired per the 0B `hud-sparse-slot` pattern);
  `tests/test_local_sparse_slots.py` 5/5 PASS; all 8 standalone scripts
  exit 0; `run_check.py` exit 0 ("All checks passed!");
  `git diff --check` exit 0.
- **Save integrity:** real `saves/progress.json` sha256 `fe25be27…` and
  mtime 2026-12-22 18:18:49 −0700 verified unchanged before/after every
  harness run (same fingerprint as the 0B record; aggregate `total_runs=5`).
- **Explicitly not verified:** physical controllers, interactive play,
  real-display rendering, audio output, packaging, networking. The manual
  gate below is BLOCKED, not passed. `FakeJoystick` identity fixtures are
  deterministic injections, not physical-controller evidence.

### Requested 0C manual steps (recorded while this gate is BLOCKED)

Per plan §4 packet 0C (M: "Repeat with two same-model pads, remapped
Confirm/Start, during selection and motion. Check name-only requires
explicit confirmation.") and the tracker row requirement (same-model pads,
unplug/replug/reverse). Every manual cell starts with the solo smoke.
Record each PASS/FAIL; never infer from automation.

1. **Solo smoke:** one quick 1P run (keyboard); movement, upgrades and HUD
   unchanged from baseline.
2. **Same-model pair, one removed:** connect two identical controllers,
   claim seats 0 and 1 in the lobby, start the run, then unplug one pad
   mid-run. The unplugged seat must stay frozen (no movement, no silent
   remap onto the surviving pad); the surviving pad must control only its
   own seat. Repeat during selection (class select) as well as motion.
3. **Unplug/replug/reverse:** unplug both pads and replug in reverse order.
   Seats may rebind only via unique strong identity or explicit
   active-owner reclaim (Confirm consumed); never auto-remap on ambiguous
   identity; no duplicate bindings and no wrong-slot actions.
4. **Remapped Confirm/Start:** remap the Confirm/Start buttons on both pads
   and repeat claim/selection/motion; ownership must follow the assigned
   seat, not the button source.
5. **Name-only identity:** with pads exposing name-only identity (no GUID),
   verify no auto-remap occurs and explicit active-owner confirmation is
   required.

Do not mark row 0C M as PASS from automation alone — the fixtures in
`tests/test_controller_claims.py` are identity-only and do not replace these
gates.

## Phase 0C manual gate — PARTIAL (operator-provided, 2026-12-23)

**Gate ID: `0C-MANUAL-12-23-OP`.** Status: PARTIAL — step 1 PASS, steps
2–5 BLOCKED. Row 0C is NOT accepted (A PASS `0C-AUTO-12-23` + M BLOCKED on
the same candidate `949d2fe` + uncommitted 0C working-tree changes).
Operator: project owner, report provided in-session; the coding agent did
not independently observe or replay any run.

Operator report (verbatim):

> 1. Solo keyboard smoke test: PASS
> 2. Identical controller ownership: BLOCKED
> 3. Reverse reconnection: BLOCKED
> 4. Remapped Confirm/Start: BLOCKED
> 5. Name-only controller identity: BLOCKED

Recorded exactly as reported. No reasons for the BLOCKED results were
provided; nothing was inferred. Mapping to the requested steps above:

1. Solo smoke — PASS (operator-reported).
2. Same-model pair, one removed / identical controller ownership — BLOCKED.
3. Unplug/replug/reverse / reverse reconnection — BLOCKED.
4. Remapped Confirm/Start during selection and motion — BLOCKED.
5. Name-only identity explicit confirmation — BLOCKED.

The plan's 0C M-gate requires the same-model-pad ownership/rebind checks,
so row 0C stays `[ ]` until an operator runs steps 2–5 on hardware and
records PASS. BLOCKED stays BLOCKED; automated evidence never substitutes
for the M gate, and the `FakeJoystick` fixtures remain identity-only. The
readiness ledger rows stay NOT RUN — the solo smoke is preliminary evidence
only (analogous to the 0A/0B operator smokes), not a full ordered
L1→L4 attestation.

Save integrity during the 0C manual window: the real `saves/progress.json`
legitimately advanced from the operator's solo smoke run — sha256 now
`028b7ca5…`, mtime 2026-12-22 19:05:38 −0700, aggregate `total_runs=6`
(was `fe25be27…` / `total_runs=5` in the 0C automated evidence, which was
harness-verified unchanged at that time). Machine-local and gitignored; no
harness write occurred.

## How to use this file across sessions

1. Inspect branch, status, diff and untracked files. Read AGENTS, handoff, first unchecked packet plus §3 contracts and §5 gates of plan; protocol only as relevant. Recheck source at current head. Read complete files before editing. Do **one** packet; when split, record last green step, local changes, exact next test and remaining risk below. Do not edit completed historical evidence to make a later candidate look green.
2. `[ ]` = not accepted. Change `A` (automated) and `M` (human) separately from `—` (not run) to `PASS`, `FAIL` or `BLOCKED`, with evidence ID. A script is never manual evidence. Each row inherits plan §4 universal contract and §5 baseline. Only check `[x]` once **both** pass on the same candidate, approvals present and done criteria met. Use `BLOCKED` when hardware/operator is unavailable; never promote a row based on code inspection alone.
3. Work down the table in prerequisite order. Documented 0B/0C failures are open work, not a failure of 0A's healthy baseline. Corrective local work may address those specific failures; do not start preparatory seams until 0D or networking until 0F and D1. If a new regression appears, stop; do not work around the gate. Re-run impacted gates after any later change. Update handoff cursor and risks with each report. Never commit or publish without authorization.

## Sequential checklist

Each ID matches a packet in [plan §4](ONLINE_MULTIPLAYER_IMPLEMENTATION.md). `L`, `N`, `F`, `R`, `P`, `I`, `S` reference §5. All manual cells include a solo smoke first. `test_…` scripts live in `tests/`; names below omit prefix and extension. No row's future tests are claimed to exist.

| Accepted / ID | Requires | Work / automated gate | A | Human gate (in addition to shared retests) | M |
|---|---|---|---|---|---|
| [x] 0A | reviewed head | `local_baseline`: isolated 1P then 2P, record repros | PASS (`0A-AUTO-12-23`) | L1 and healthy contiguous L2 smoke | PASS (`0A-MANUAL-12-23-OP`) |
| [x] 0B | 0A | `local_sparse_slots`: all 15 subsets, HUD ordinal | PASS (`0B-AUTO-12-23`) | First/middle vacancy and identity | PASS (`0B-MANUAL-12-23-OP`) |
| [ ] 0C | 0B | `controller_claims`: never remap across live owners | PASS (`0C-AUTO-12-23`) | Same-model pads, unplug/replug/reverse | BLOCKED (`0C-MANUAL-12-23-OP`) |
| [ ] 0D | 0C | `local_interruptions`: held confirm, reclaim, revive, saves | — | L1→L4 incl. MS-017/018 | — |
| [ ] 0E | 0D | `movement_seam`: input staging and offline equivalence | — | L movement, deadzone and knockback | — |
| [ ] 0F | 0E | `scene_order`: exact group, overlay and end ordering | — | **Fresh L1→L4 sign-off after seams** | — |
| [ ] 1A | 0F + D1 | `net_frames`: exact controls, split/invalid frames | — | Golden control review; offline no sockets | — |
| [ ] 1B | 1A | `net_world_schema`: complete tables, zlib bounds | — | Example and measured fixture sizes | — |
| [ ] 1C | 1B | `net_transport`: short writes, fairness, 100 cycles | — | Observe loopback bind/kill/close/rebind | — |
| [ ] 2A | 1C | `net_session`: admission, lock, loaded barrier | — | Inspect two-process redacted trace | — |
| [ ] 2B | 2A | `net_online_scene`: gated setup/exit and device | — | N1 lobby→cancel→local | — |
| [ ] 2C | 2B | `net_movement`: host tick and neutral TTL | — | N1→N2 movement lab | — |
| [ ] 3A | 2C | `net_enemies`: kinds, IDs, waves, cast | — | N2 scripted split/elite/windup | — |
| [ ] 3B | 3A | `net_interpolation`: history, view, discontinuity | — | N2 corners, spread, local comparison | — |
| [ ] 4A | 3B | `net_shots`: eight kinds, pierce, lifetime | — | N2 arrows, knives, axes, hostile shots | — |
| [ ] 4B | 4A | `net_combat`: 14 weapons, marks and status | — | N2 readable attacks/ground effects | — |
| [ ] 4C | 4B | `net_collection`: XP ties/items/buffs | — | N1/N2 competing collectors and Magnet | — |
| [ ] 4D | 4C | `net_hud`: slot/XP adapters, cache, audio | — | L HUD + N2 preferences/indicators | — |
| [ ] 5A | 4D + D2 | `net_offer`: owner-only apply once, frozen ticks | — | N2 queue, timeout, pause, held inputs | — |
| [ ] 5B | 5A | `net_terminal`: revive/priority/result/receipt | — | N2 defeat and victory; unsaved lab | — |
| [ ] 5C | 5B + D3 | `net_atomic_save`: strict read, atomic replace | — | S disposable offline profile/rebind | — |
| [ ] 5D | 5C | `net_progress`: one host write, no guest write | — | N2 + S totals/restart/write failure | — |
| [ ] 6A | 5D + D4 | `net_party`: 3 then 4 seats, fifth denied | — | N2→N3→N4, rotate host | — |
| [ ] 6B | 6A | `net_resume`: hold, deadlines, generation, token | — | N2/N4 link and device loss in all phases | — |
| [ ] 6C | 6B | `net_faults`: delay, faults, bounded resources | — | F/R actual shaping and rehost | — |
| [ ] 7A | 6C + D5 targets | `net_capacity`: dense world CPU, upload and caps | — | P full late-game, spread, fairness | — |
| [ ] 7B | 7A | `net_distribution`: packaging/address safety | — | I two routed networks, both OS roles | — |
| [ ] 7C | 7B + final approvals | `net_release_gate`: gated defaults, CI, artifacts | — | L/N/F/R/P/I/S candidate sign-off | — |

## Pending decisions (none approved by this plan)

| ID | Proposed scope | Required by | Decision / owner / date / evidence |
|---|---|---|---|
| D1 | Listen host, private LAN/overlay only, one seat per process, 2–4, independent views | 1A | PENDING |
| D2 | Host pause; guest exit risk; sequential frozen picks, 60 s auto-first | 5A | PENDING |
| D3 | Host-only machine totals, completed runs only, no guest progression | 5C | PENDING |
| D4 | 30 s shared hold, intentional departure/expiry ends run, no migration | 6A | PENDING |
| D5 | Reference hardware, WAN RTT/upload, fairness, presentation and platforms | 7A targets; 7C release | PENDING |

## Human evidence ledger — current candidate

No full readiness-gate interactive row has been marked passed. The 0A packet operator smoke (L1 solo + healthy contiguous L2) is recorded under `0A-MANUAL-12-23-OP`, and the 0B packet operator smoke (sparse HUD identity, controller removal with remaining sparse slots, solo HUD regression) under `0B-MANUAL-12-23-OP`; both are preliminary evidence only. The ledger rows below stay NOT RUN until the local gate owner attests the full ordered L1→L2→L3→L4 evidence. Add separate rows per role/OS/topology and retest after changes; do not overwrite failures. The local gate owner must explicitly attest to ordered L evidence before 1A.

| Gate | State | Candidate, operator, date, evidence reference |
|---|---|---|
| L1 solo | NOT RUN | — |
| L2 local two incl. identical pads | NOT RUN | — |
| L3 local three | NOT RUN | — |
| L4 local four | NOT RUN | — |
| N1 two windows / separate saves | NOT RUN | — |
| N2 two physical LAN machines | NOT RUN | — |
| N3 three seats | NOT RUN | — |
| N4 four physical seats | NOT RUN | — |
| F impairment, interruptions and real reclaim | NOT RUN | — |
| R repeated restart and resource cleanup | NOT RUN | — |
| P late-game frame, bandwidth and spawn review | NOT RUN | — |
| I encrypted private internet route, packaged Windows/Linux | NOT RUN | — |
| S local/host/guest save integrity | NOT RUN | — |

## Append-only session log template

```text
Evidence ID / packet / date / operator / commit + diff description:
OS, Python, pygame-ce, input mix, bind scope + seat count, build pair:
Changed files / last completed step:
Automated commands, exit codes, assertions, redacted artifacts:
Manual actions, observed vs expected, PASS/FAIL/BLOCKED/NOT RUN:
Metrics (RTT, frame p95/p99, bytes, queue age, active tick rate, totals):
Known risks, review needed, previous failures retested:
Next single step and files to read:
```

No credentials, real save contents or private network addresses in this ledger. If shipping evidence fails, keep Online disabled; no broad fix or protocol change without review.

## Session log — 2026-12-23 (Phase 0A automated)

```text
Evidence ID 0A-AUTO-12-23 / packet 0A / 2026-12-23 / operator: coding agent (headless) / commit 258ea57 + uncommitted diff: new tests/online_helpers.py, new tests/test_local_baseline.py; docs: this tracker + handoff cursor; no gameplay edits.
OS Windows, Python 3.12.10, pygame-ce 2.5.7 (SDL 2.32.10), .venv/Scripts/python.exe; input mix: synthetic KEYDOWN/JOY* events + FakeJoystick identity fixtures (no physical devices); bind scope: none (no networking); seats: 1 then 2 (headless); build pair: none (no packaging).
Changed files / last completed step: tests/online_helpers.py (new), tests/test_local_baseline.py (new), ONLINE_MULTIPLAYER_TRACKER.md, ONLINE_MULTIPLAYER_HANDOFF.md; last completed step: 0A automated harness green + both §2 defects reproduced as probes; 0A not accepted (manual gate BLOCKED).
Automated commands, exit codes: run_check.py exit 0 ("All checks passed!", 59 OK lines); tests/test_local_baseline.py exit 0 (7/7 PASS); --repro hud-sparse-slot exit 0 (KeyError: 1 at src/ui/hud.py:552 reproduced); --repro controller-crossover exit 0 ([11,11] + _disconnect_pause_active() False reproduced); all 5 existing standalone scripts exit 0; git diff --check exit 0; git status: only pre-existing M AGENTS.md + untracked docs + 2 new test files.
Manual actions, observed vs expected, PASS/FAIL/BLOCKED/NOT RUN: BLOCKED (0A-MANUAL-12-23) — operator/interactive hardware unavailable; exact L1 solo + L2 two-seat smoke instructions recorded above; nothing manual was run or inferred.
Metrics: not applicable (no gameplay/network metrics in 0A); harness bounds: 120-frame update checks, sub-second movement deltas, one upgrade menu per scenario.
Known risks, review needed, previous failures retested: 0B sparse-slot HUD crash and 0C identical-controller crossover reproduced headlessly and remain OPEN (probes only, not passing tests); singletons leak across scenarios within one process (suite/repro run as separate processes); real save fingerprint verified unchanged before/after all runs; no socket init attempted (guard active); interactive/physical/packaging/network behavior unverified.
Next single step and files to read: operator runs the 0A manual gate (instructions above), record M result with evidence ID; only after row 0A is accepted start 0B — read plan §4 packet 0B, src/ui/hud.py in full, settings.py HUD_PANEL_TUPLES, and add fail-first local_sparse_slots test per plan.
```

## Session log — 2026-12-23 (Phase 0B automated)

```text
Evidence ID 0B-AUTO-12-23 / packet 0B / 2026-12-23 / operator: coding agent (headless) / commit 258ea57 + uncommitted diff: src/ui/hud.py (compact draw-ordinal panel placement, 16 insertions / 2 deletions, HUD-only); new tests/test_local_sparse_slots.py; tests/test_local_baseline.py (hud-sparse-slot probe retired); docs: this tracker + handoff cursor; no gameplay edits.
OS Windows, Python 3.12.10, pygame-ce 2.5.7 (SDL 2.32.10), .venv/Scripts/python.exe; input mix: synthetic KEYDOWN/JOY* events + FakeJoystick identity fixtures (no physical devices); bind scope: none (no sockets; guard active); seats: solo + all 15 nonempty slot subsets (1-4 players) + sparse [1] and [0,2] runs; build pair: none (no packaging).
Changed files / last completed step: src/ui/hud.py, tests/test_local_sparse_slots.py, tests/test_local_baseline.py, ONLINE_MULTIPLAYER_TRACKER.md, ONLINE_MULTIPLAYER_HANDOFF.md; last completed step: 0B fix green with fail-first proof (4/5 FAIL KeyError: 1 pre-fix at src/ui/hud.py:552; 5/5 PASS post-fix); 0B not accepted (M gate BLOCKED).
Automated commands, exit codes: tests/test_local_sparse_slots.py exit 0 (5/5 PASS; pre-fix exit 1, 4/5 FAIL); tests/test_local_baseline.py exit 0 (7/7 PASS; --repro hud-sparse-slot now exits 2 invalid choice); --repro controller-crossover exit 0 (0C still open); all 7 standalone scripts exit 0; run_check.py exit 0 ("All checks passed!"); git diff --check exit 0; git status: pre-existing M AGENTS.md + untracked docs + new test files + M src/ui/hud.py only.
Manual actions, observed vs expected, PASS/FAIL/BLOCKED/NOT RUN: BLOCKED (0B-MANUAL-12-23) — operator sparse HUD smoke (W,Up,W,Enter,Enter), three-controller remove-middle identity check and solo regression not recorded; instructions above; automation is not evidence for the M gate. Save integrity: real saves/progress.json legitimately advanced by the operator's 0A manual runs (total_runs=5, sha fe25be27..., mtime 2026-12-23 01:18:49 UTC); harness re-verified per run that run_check.py + both suites leave sha/mtime unchanged.
Metrics: not applicable (no gameplay/network metrics in 0B); harness bounds: 15 subset scenarios, one GameScene construction per subset, sub-second draw checks.
Known risks, review needed, previous failures retested: 0B sparse-slot HUD crash fixed in HUD-only scope and retested green (fail-first proven); 0C identical-controller crossover still reproduced and OPEN (probe retained); sparse HUD placement is now compact-ordinal based — operator must visually confirm P-labels stay tied to original slots; nothing committed or pushed.
Next single step and files to read: operator executes 0B-MANUAL-12-23 steps 1-3 above and records the M result; after row 0B acceptance start 0C — read plan §4 packet 0C, src/utils/input_manager.py (resolve_joystick_id, get_reconnect_candidate_ids), src/game_scene.py (_resolved_controller_id_for_slot, _disconnect_pause_active), and add fail-first controller_claims test; do not commit or publish without authorization.
```

## Session log — 2026-12-23 (Phase 0B manual gate, operator-provided)

```text
Evidence ID 0B-MANUAL-12-23-OP / packet 0B manual gate / 2026-12-23 / operator: project owner (human; agent did not independently observe or replay) / candidate 258ea57 + uncommitted 0A/0B working-tree changes.
Report received via session message, recorded verbatim above in the "Phase 0B manual gate — PASS" section: all three required checks passed (sparse player slot HUD rendering and identity; controller removal with remaining sparse player slots; normal single-player HUD regression).
Automated commands, exit codes: none run for this evidence; 0B automated evidence remains 0B-AUTO-12-23 (sparse suite 5/5 PASS, baseline 7/7 PASS, all 7 standalone scripts exit 0, run_check.py exit 0, controller-crossover repro exit 0).
Manual actions, observed vs expected, PASS/FAIL/BLOCKED/NOT RUN: PASS (operator-reported) for all three requested steps: sparse HUD rendering + identity, controller removal with remaining sparse slots, solo HUD regression. Not independently verified by the agent; operator testimony only. Save integrity: saves/progress.json sha256/mtime unchanged during the 0B manual window (fe25be27..., 2026-12-22 18:18:49 -0700); no additional writes observed.
Metrics: not applicable (no gameplay/network metrics recorded by operator).
Known risks, review needed, previous failures retested: hud-sparse-slot closed by 0B (automated fail-first + operator manual PASS); controller-crossover still OPEN for 0C; readiness ledger L/N/F/R/P/I/S rows remain NOT RUN; nothing committed or pushed.
Next single step and files to read: operator authorizes 0C — read plan §4 packet 0C, src/utils/input_manager.py (resolve_joystick_id, get_reconnect_candidate_ids, build_controller_input_config), src/game_scene.py (_resolved_controller_id_for_slot, _disconnect_pause_active), and add fail-first controller_claims test per plan; checkpoint commit plan recommended in handoff but not authorized.
```

## Session log — 2026-12-23 (Phase 0C automated)

```text
Evidence ID 0C-AUTO-12-23 / packet 0C / 2026-12-23 / operator: coding agent (headless) / commit 949d2fe + uncommitted diff: new src/core/controller_claims.py, new tests/test_controller_claims.py; modified src/game_scene.py, src/ui/class_select.py, src/ui/upgrade_menu.py, src/entities/player.py, src/utils/input_manager.py (resolve_joystick_id docstring scope note only), tests/test_local_baseline.py (controller-crossover probe retired); docs: this tracker + handoff cursor; no gameplay-scope creep beyond 0C, no networking, no dependencies, no save-format changes, no new binding format/device IDs/UI redesign.
OS Windows, Python 3.12.10, pygame-ce 2.5.7 (SDL 2.32.10), .venv/Scripts/python.exe; input mix: synthetic KEYDOWN/JOY* events + FakeJoystick identity fixtures (no physical devices); bind scope: none (no sockets; guard active); seats: solo + 2 same-GUID pads with removal/reclaim/reverse/name-only scenarios; build pair: none (no packaging).
Changed files / last completed step: src/core/controller_claims.py (new), tests/test_controller_claims.py (new), src/game_scene.py, src/ui/class_select.py, src/ui/upgrade_menu.py, src/entities/player.py, src/utils/input_manager.py, tests/test_local_baseline.py, ONLINE_MULTIPLAYER_TRACKER.md, ONLINE_MULTIPLAYER_HANDOFF.md; last completed step: 0C fix green with fail-first proof (pre-fix exit 1: 4 FAIL / 3 PASS incl. [11,11] crossover, reclaim steal, class-select crossover, UpgradeMenu slots TypeError; post-fix 7/7 PASS exit 0); 0C not accepted (M gate BLOCKED).
Automated commands, exit codes: tests/test_controller_claims.py exit 0 (7/7 PASS; pre-fix run exit 1); tests/test_local_baseline.py exit 0 (7/7 PASS; --repro controller-crossover now exits 2 invalid choice — probe retired); tests/test_local_sparse_slots.py exit 0 (5/5 PASS); remaining 5 standalone scripts exit 0 (all 8 total); run_check.py exit 0 ("All checks passed!"); git diff --check exit 0; git status: pre-existing committed state 949d2fe + 6 modified tracked files + 2 new untracked files only.
Manual actions, observed vs expected, PASS/FAIL/BLOCKED/NOT RUN: BLOCKED (0C manual gate) — same-model pad unplug/replug/reverse, remapped Confirm/Start during selection and motion, and name-only explicit-confirmation checks not recorded; instructions above; automation is not evidence for the M gate. Save integrity: real saves/progress.json sha256 fe25be27... and mtime 2026-12-22 18:18:49 -0700 verified unchanged before/after all harness runs.
Metrics: not applicable (no gameplay/network metrics in 0C); harness bounds: deterministic fake-device injection, sub-second scene steps, one GameScene construction per scenario, singleton fixtures reset between checks.
Known risks, review needed, previous failures retested: controller-crossover fixed in 0C scope and retested green (fail-first proven); unresolved seats now stay frozen until strong unique identity or explicit reclaim, so operator must confirm no class-select deadlock or profile rewrite on real hardware; 0D (upgrade interruption, MS-017/018) and all networking remain untouched; readiness ledger L/N/F/R/P/I/S rows remain NOT RUN; nothing committed or pushed.
Next single step and files to read: operator executes the 0C manual steps above (solo smoke first) and records the M result with an evidence ID; only after row 0C is accepted start 0D — read plan §4 packet 0D and src/systems/upgrade_system.py / src/game_scene.py interruption paths; do not commit or publish without authorization (recommended 0C checkpoint commit recorded in handoff).
```

## Session log — 2026-12-23 (Phase 0C manual gate, operator-provided)

```text
Evidence ID 0C-MANUAL-12-23-OP / packet 0C manual gate / 2026-12-23 / operator: project owner (human; agent did not independently observe or replay) / candidate 949d2fe + uncommitted 0C working-tree changes.
Report received via session message, recorded verbatim above in the "Phase 0C manual gate — PARTIAL" section: solo keyboard smoke PASS; identical controller ownership, reverse reconnection, remapped Confirm/Start and name-only controller identity all BLOCKED. No reasons provided for the BLOCKED results; nothing inferred.
Automated commands, exit codes: none run for this evidence; 0C automated evidence remains 0C-AUTO-12-23 (claims suite 7/7 PASS, baseline 7/7 PASS, sparse 5/5 PASS, all 8 standalone scripts exit 0, run_check.py exit 0, --repro controller-crossover exit 2 retired).
Manual actions, observed vs expected, PASS/FAIL/BLOCKED/NOT RUN: PASS (operator-reported) for step 1 solo smoke only; steps 2-5 BLOCKED (operator-reported) — same-model ownership/rebind, remapped Confirm/Start and name-only checks not run on hardware; BLOCKED stays BLOCKED until an operator runs them. Save integrity: real saves/progress.json legitimately advanced during the operator manual window (solo smoke): sha256 028b7ca5..., mtime 2026-12-22 19:05:38 -0700, total_runs 5->6; the 0C automated fingerprint fe25be27... is historical (harness-verified unchanged at the time).
Metrics: not applicable (no gameplay/network metrics recorded by operator).
Known risks, review needed, previous failures retested: row 0C remains unaccepted (A PASS + M BLOCKED, same candidate); 0D cannot start until 0C M PASS; readiness ledger L/N/F/R/P/I/S rows remain NOT RUN (solo smoke is preliminary evidence only); nothing committed or pushed.
Next single step and files to read: operator completes 0C manual steps 2-5 on real hardware (same-model pair one-removed, unplug/replug/reverse, remapped Confirm/Start during selection and motion, name-only explicit confirmation) and records the M result; alternatively the operator may authorize the recommended 0C checkpoint commit for the current candidate — neither is assumed here.
```
