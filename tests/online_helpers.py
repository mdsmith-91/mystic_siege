#!/usr/bin/env python3
"""Headless local-multiplayer baseline harness for Mystic Siege (Phase 0A).

Test infrastructure only. This module makes no gameplay source changes, adds
no networking, no new dependencies, and no save-format changes. It exists so
``tests/test_local_baseline.py`` (and future online-multiplayer baseline
tests) can exercise the real scene chain and gameplay systems without a
display, audio device, or controller hardware.

Isolation contract
------------------
* ``SDL_VIDEODRIVER`` / ``SDL_AUDIODRIVER`` are pinned to ``dummy`` *before*
  pygame is first imported in the process. ``settings.py`` imports pygame, so
  nothing that imports game modules may be imported before this module in a
  test process.
* ``SaveSystem`` resolves ``saves/progress.json`` relative to the process
  working directory, and the ``InputManager`` / ``AudioManager`` /
  ``ResourceLoader`` singletons capture save state at first construction.
  ``isolated_game()`` therefore chdirs into a disposable temp directory
  *before* yielding a session, so every scenario reads and writes only the
  temp save and never the repository's ``saves/progress.json``.
* The repo import root is inserted on ``sys.path`` so the module works when
  invoked as a standalone script from any cwd (CI runs ``tests/test_*.py``
  directly, not via pytest).

What this harness does NOT verify
---------------------------------
Physical controllers, interactive play, or rendering correctness on real
hardware. Joystick fixtures (``FakeJoystick``) inject deterministic
controller *identity* data only; they are not a substitute for the manual
device-identity verification gates recorded in
``docs/MULTIPLAYER_READINESS_GATE_REVIEW.md``.
"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Headless SDL drivers must be pinned before pygame (or any module that
# imports pygame, e.g. settings.py) is imported for the first time.
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from settings import (
    AUDIO_FREQUENCY,
    AUDIO_FREQUENCY_LINUX,
    AUDIO_SIZE,
    AUDIO_CHANNELS,
    AUDIO_BUFFER,
    AUDIO_BUFFER_LINUX,
    SCREEN_WIDTH,
    SCREEN_HEIGHT,
)
from src.scene_manager import SceneManager
from src.utils.input_manager import InputManager

# One 60 Hz frame, matching the game's nominal tick for baseline stepping.
DEFAULT_DT = 1.0 / 60.0


def press(key: int) -> pygame.event.Event:
    """Build one real-shaped KEYDOWN event for scene handling.

    The event is constructed (not posted to pygame's internal queue) so a
    test can deliver exactly one event per update without queue double-drain.
    Menu scenes consume discrete KEYDOWN events; held-key movement is
    simulated separately via ``held_keys()`` because ``Player._read_input``
    polls ``pygame.key.get_pressed()``.
    """
    return pygame.event.Event(pygame.KEYDOWN, key=key, mod=0, unicode="", scancode=0)


class PressedKeyState:
    """Indexable stand-in for ``pygame.key.get_pressed()`` while keys held."""

    def __init__(self, pressed_keys):
        self._pressed = frozenset(pressed_keys)

    def __getitem__(self, key):
        return 1 if key in self._pressed else 0


@contextmanager
def held_keys(*keys):
    """Simulate held keyboard keys for movement polling.

    Patches ``pygame.key.get_pressed`` for the duration of the block and
    restores the original afterwards. Only movement polling is affected;
    menu scenes consume discrete KEYDOWN events.
    """
    original = pygame.key.get_pressed
    pygame.key.get_pressed = lambda: PressedKeyState(keys)
    try:
        yield
    finally:
        pygame.key.get_pressed = original


class FakeJoystick:
    """Duck-typed stand-in for ``pygame.joystick.Joystick``.

    Used only to inject deterministic controller-identity fixtures for
    headless defect reproduction and controller-ownership checks. No claim
    of physical-controller behaviour is made from these fixtures.
    """

    def __init__(self, instance_id: int, name: str, guid: str):
        self._instance_id = instance_id
        self._name = name
        self._guid = guid

    def get_instance_id(self) -> int:
        return self._instance_id

    def get_name(self) -> str:
        return self._name

    def get_guid(self) -> str:
        return self._guid

    def get_numbuttons(self) -> int:
        return 15

    def get_numaxes(self) -> int:
        return 2

    def get_numhats(self) -> int:
        return 0

    def get_button(self, index: int) -> int:
        return 0

    def get_axis(self, index: int) -> float:
        return 0.0

    def get_hat(self, index: int):
        return (0, 0)


class HarnessSession:
    """One isolated baseline scenario: temp cwd + headless display + manager.

    Attributes
    ----------
    temp_dir:
        Disposable working directory entered before any save-backed
        singleton is constructed.
    screen:
        The dummy-driver display surface scenes draw into.
    input_manager:
        The process-wide ``InputManager`` singleton, constructed inside the
        temp cwd so its ``SaveSystem`` binding is isolated.
    manager:
        A fresh ``SceneManager`` (its constructor creates ``MainMenu``).
    """

    def __init__(self, temp_dir: str, screen: pygame.Surface):
        self.temp_dir = temp_dir
        self.screen = screen
        self.input_manager = InputManager.instance()
        self.manager = SceneManager()

    @property
    def save_path(self) -> str:
        return os.path.join(self.temp_dir, "saves", "progress.json")

    def read_save(self):
        """Return the temp-dir save data, or None if not yet written."""
        if not os.path.exists(self.save_path):
            return None
        with open(self.save_path, encoding="utf-8") as handle:
            return json.load(handle)

    @property
    def current_scene(self):
        return self.manager.current_scene


@contextmanager
def no_sockets():
    """Forbid socket creation inside the block (Phase 0A 'no socket init').

    Patches ``socket.socket`` and ``socket.create_connection`` so any attempt
    to open a network connection raises. Both are restored on exit. The local
    baseline harness and defect probes run entirely under this guard.
    """
    import socket

    real_socket = socket.socket
    real_create = socket.create_connection

    def _blocked(*args, **kwargs):
        raise AssertionError(
            "socket creation attempted inside the offline baseline harness"
        )

    socket.socket = _blocked
    socket.create_connection = _blocked
    try:
        yield
    finally:
        socket.socket = real_socket
        socket.create_connection = real_create


def _ensure_headless_display() -> pygame.Surface:
    """Initialize pygame (mirroring main.py) and return the display surface."""
    if not pygame.get_init():
        import sys as _sys

        audio_freq = AUDIO_FREQUENCY_LINUX if _sys.platform == "linux" else AUDIO_FREQUENCY
        audio_buffer = AUDIO_BUFFER_LINUX if _sys.platform == "linux" else AUDIO_BUFFER
        pygame.mixer.pre_init(audio_freq, AUDIO_SIZE, AUDIO_CHANNELS, audio_buffer)
        pygame.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode((SCREEN_WIDTH, SCREEN_HEIGHT))
    return pygame.display.get_surface()


@contextmanager
def isolated_game():
    """Yield a ``HarnessSession`` inside a disposable cwd with headless display.

    The temp directory is created and entered *before* any SaveSystem-backed
    singleton is constructed, and the previous cwd is restored on exit. The
    temp directory is always removed, even on assertion failure.
    """
    old_cwd = os.getcwd()
    temp_dir = tempfile.mkdtemp(prefix="mystic_siege_baseline_")
    try:
        os.chdir(temp_dir)
        with no_sockets():
            screen = _ensure_headless_display()
            yield HarnessSession(temp_dir, screen)
    finally:
        os.chdir(old_cwd)
        shutil.rmtree(temp_dir, ignore_errors=True)


def register_fake_joystick(session: HarnessSession, instance_id: int, name: str, guid: str):
    """Inject a fake controller into the shared InputManager (test fixture).

    Registers the joystick the same way a real ``JOYDEVICEADDED`` does, so
    slot-claiming logic can resolve it, without requiring hardware.
    """
    joy = FakeJoystick(instance_id, name, guid)
    session.input_manager._register_joystick(joy)
    return joy


def disconnect_fake_joystick(session: HarnessSession, instance_id: int, dt: float = DEFAULT_DT):
    """Deliver a real JOYDEVICEREMOVED through ``InputManager.update()``."""
    event = pygame.event.Event(pygame.JOYDEVICEREMOVED, instance_id=instance_id)
    session.input_manager.update(dt, [event])


def step_scene(session: HarnessSession, dt: float = DEFAULT_DT, events=None, render: bool = True):
    """Advance one frame, mirroring ``Game.run()``'s per-frame contract.

    ``InputManager.update`` -> ``SceneManager.update`` (same event list) ->
    ``SceneManager.draw``. This is the exact pipeline the game loop runs, so
    scene transitions, owned-input dispatch, and HUD rendering all execute
    for real.
    """
    event_list = list(events or ())
    session.input_manager.update(dt, event_list)
    session.manager.update(dt, event_list)
    if render:
        session.manager.draw(session.screen)


def drive(session: HarnessSession, key: int, dt: float = DEFAULT_DT, render: bool = True):
    """Deliver exactly one real-shaped KEYDOWN event in one update."""
    step_scene(session, dt=dt, events=[press(key)], render=render)


def repo_save_fingerprint():
    """Return ``(exists, sha256)`` for the repo's real save, if present.

    Baseline tests use this to prove the harness never writes the real
    ``saves/progress.json``.
    """
    path = REPO_ROOT / "saves" / "progress.json"
    if not path.exists():
        return (False, None)
    return (True, hashlib.sha256(path.read_bytes()).hexdigest())
