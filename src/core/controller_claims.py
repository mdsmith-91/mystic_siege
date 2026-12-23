"""Roster-aware controller claim resolution for local multiplayer (Phase 0C).

SDL joystick instance ids are transient: unplugging and replugging the same
physical pad can produce a new instance id, and two pads of the same model can
report the same GUID/name. Resolving one stored claim in isolation (the former
per-lookup ``InputManager.resolve_joystick_id`` remap used by movement, menus
and HUD hints) can silently bind a slot whose device disconnected onto a
device that is already claimed by another slot in the same roster. That
crossover lets one physical controller drive two heroes and hides the
disconnect from the pause/reclaim flow.

These helpers resolve every controller claim of a roster together:

* Original live claims are reserved first, in list order.
* Auto-remap is only allowed for a *single* unresolved slot, and only onto a
  *unique, unclaimed, strong-identity* (GUID or non-name profile key) live
  candidate. With two or more unresolved seats, identity between identical
  devices cannot be proved, so every seat stays unresolved until an explicit
  reclaim.
* Name-only or ambiguous candidates never auto-remap; they stay unresolved
  (frozen seat) until an explicit reclaim binds them.
* :func:`reclaim` is the explicit path: an unclaimed, connected, plausible
  device binds at most one unresolved slot and can never steal a device that
  another slot already resolves to.

Side effect (intentional, matching the historical per-slot remap): a slot that
is auto-remapped or explicitly reclaimed gets its ``input_config`` rewritten to
the new device, so later lookups stay consistent.

Callers bound to a roster (GameScene, ClassSelect, UpgradeMenu) must pass the
whole roster; a player's own movement path passes only its slot, relying on
the scene-level disconnect freeze for cross-seat protection.
"""

from src.core.player_slot import PlayerSlot


def _controller_slots(slots: list[PlayerSlot]) -> list[PlayerSlot]:
    """Return the slots that carry a controller claim, in list order."""
    return [
        slot
        for slot in slots
        if slot.input_config is not None and slot.input_config.get("type") == "controller"
    ]


def _is_strong_identity(slot: PlayerSlot, manager) -> bool:
    """True when the claim's stored identity is stable enough to auto-rebind.

    A GUID is always strong. Otherwise only a non-``name:`` canonical profile
    key counts; name-only identity is too unstable for automatic reassignment.
    """
    cfg = slot.input_config
    if cfg.get("guid"):
        return True
    profile_key = cfg.get("profile_key")
    if profile_key is None:
        return False
    canonical = manager.canonicalize_profile_key(profile_key)
    return canonical is not None and not canonical.startswith("name:")


def _candidate_ids(slot: PlayerSlot, manager) -> list[int]:
    """Live devices that plausibly match this slot's stored claim."""
    cfg = slot.input_config
    return manager.get_reconnect_candidate_ids(
        joystick_id=None,
        profile_key=cfg.get("profile_key"),
        guid=cfg.get("guid"),
        name=cfg.get("name"),
    )


def resolve_claims(slots: list[PlayerSlot], manager) -> dict[int, int | None]:
    """Resolve every controller claim in ``slots`` against live devices.

    Returns ``{slot.index: joystick_id | None}`` for controller slots only.
    Slots that are not controller claims are absent from the result.
    """
    controller_slots = _controller_slots(slots)
    resolved: dict[int, int | None] = {}
    claimed: set[int] = set()

    # Pass 1: reserve original live claims first, in list order. A device is
    # only bound once; later slots can never inherit it.
    for slot in controller_slots:
        joystick_id = slot.input_config.get("joystick_id")
        if joystick_id is not None and joystick_id not in claimed and manager.is_joystick_connected(joystick_id):
            resolved[slot.index] = joystick_id
            claimed.add(joystick_id)

    # Pass 2: auto-rebind. Only allowed when exactly one seat is unresolved
    # (two identical devices cannot be proved to belong to two seats), and only
    # onto a unique, unclaimed, strong-identity candidate.
    unresolved = [slot for slot in controller_slots if resolved.get(slot.index) is None]
    if len(unresolved) == 1:
        slot = unresolved[0]
        unclaimed = [iid for iid in _candidate_ids(slot, manager) if iid not in claimed]
        if len(unclaimed) == 1 and _is_strong_identity(slot, manager):
            joystick_id = unclaimed[0]
            resolved[slot.index] = joystick_id
            claimed.add(joystick_id)
            if joystick_id != slot.input_config.get("joystick_id"):
                slot.input_config = manager.build_controller_input_config(joystick_id)

    for slot in controller_slots:
        resolved.setdefault(slot.index, None)
    return resolved


def reclaim(slots: list[PlayerSlot], slot_index: int, instance_id: int, manager) -> bool:
    """Explicitly bind an unclaimed plausible device to one unresolved slot.

    Rejected when the slot is not a controller slot, already resolves to a
    live device, ``instance_id`` is not connected, is claimed by another slot,
    or is not a plausible identity candidate for the slot. On success the
    slot's ``input_config`` is rewritten to the new device.
    """
    target = next((slot for slot in slots if slot.index == slot_index), None)
    if target is None:
        return False
    cfg = target.input_config
    if cfg is None or cfg.get("type") != "controller":
        return False

    claims = resolve_claims(slots, manager)
    if claims.get(slot_index) is not None:
        return False  # already resolved; nothing to reclaim

    claimed = {joystick_id for joystick_id in claims.values() if joystick_id is not None}
    if instance_id in claimed:
        return False  # live seat owned by another slot — never steal

    if not manager.is_joystick_connected(instance_id):
        return False

    if instance_id not in _candidate_ids(target, manager):
        return False  # implausible identity for this claim

    target.input_config = manager.build_controller_input_config(instance_id)
    return True
