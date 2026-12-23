#!/usr/bin/env python3
"""Regression test for MS-002: entity tracking ids must survive address reuse.

Weapon/projectile hit-tracking keyed enemies by ``sprite_id = id(self)``.
CPython recycles object addresses after an object is freed, so a newly
spawned enemy could inherit a dead enemy's id and be silently skipped by an
in-flight piercing projectile or area patch. These tests pin the behavioral
contract: tracking ids stay unique across allocation/free cycles, and a
pierce projectile damages a sequentially spawned replacement enemy.

Runs against an isolated temp dir so the real saves/progress.json is never
touched.
"""

import gc
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import pygame
from pygame.math import Vector2
from settings import HERO_CLASSES, ENEMY_DATA_BY_ID
from src.entities.enemy import Enemy
from src.entities.player import Player
from src.entities.projectile import Projectile

SKELETON_DATA = ENEMY_DATA_BY_ID["Skeleton"]


def _isolated_env():
    """chdir into a fresh temp dir; return the previous cwd for restoration."""
    old_cwd = os.getcwd()
    os.chdir(tempfile.mkdtemp())
    return old_cwd


def test_sprite_ids_unique_across_address_reuse_cycles() -> None:
    pygame.init()
    old_cwd = _isolated_env()
    try:
        all_sprites = pygame.sprite.Group()
        enemy_group = pygame.sprite.Group()
        player = Player(Vector2(100, 100), HERO_CLASSES[0], ())

        def make_enemy():
            return Enemy(Vector2(200, 200), [player], (all_sprites, enemy_group), SKELETON_DATA)

        # Each round: allocate an enemy, free it via refcount drop (kill + del),
        # then allocate another. With id()-based ids, CPython's allocator almost
        # always reuses the freed block for the next same-size allocation.
        for round_idx in range(3):
            first = make_enemy()
            first_id = first.sprite_id
            first.kill()
            del first
            second = make_enemy()
            assert second.sprite_id != first_id, (
                f"round {round_idx}: sprite_id {second.sprite_id} was reused after "
                f"the owning enemy was freed; hit-tracking sets would skip this enemy"
            )
            second.kill()
            del second
    finally:
        os.chdir(old_cwd)
        pygame.quit()


def test_pierce_projectile_damages_sequential_enemies() -> None:
    """An in-flight pierce projectile must damage a replacement enemy spawned
    after the one it already hit (the id-reuse damage-skip failure mode)."""
    pygame.init()
    old_cwd = _isolated_env()
    try:
        all_sprites = pygame.sprite.Group()
        enemy_group = pygame.sprite.Group()
        player = Player(Vector2(100, 100), HERO_CLASSES[0], ())

        def make_enemy():
            return Enemy(Vector2(200, 200), [player], (all_sprites, enemy_group), SKELETON_DATA)

        projectile = Projectile(
            Vector2(200, 200), Vector2(1, 0), 0.0, 50.0,
            all_sprites, enemy_group, pierce=1,
        )

        victim = make_enemy()
        projectile.on_hit(victim, None)  # records victim's tracking id, damages it
        victim.kill()
        del victim

        # Spawn replacements until one takes damage from the in-flight projectile.
        # Pre-fix, a replacement that reuses the victim's id is silently skipped;
        # with the retry this is near-certain to be detected. Post-fix, the very
        # first replacement is always damageable.
        skipped = False
        for attempt in range(5):
            replacement = make_enemy()
            hp_before = replacement.hp
            projectile.on_hit(replacement, None)
            if replacement.hp == hp_before:
                skipped = True
            replacement.kill()
            del replacement
        assert not skipped, (
            "pierce projectile skipped damage on a newly spawned enemy "
            "(tracking-id reuse after address recycling)"
        )
    finally:
        os.chdir(old_cwd)
        pygame.quit()


def main() -> None:
    test_sprite_ids_unique_across_address_reuse_cycles()
    test_pierce_projectile_damages_sequential_enemies()
    print("Entity id stability regression checks passed.")


if __name__ == "__main__":
    main()