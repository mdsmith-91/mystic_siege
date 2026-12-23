import math

import pygame
from settings import (
    SCREEN_WIDTH, SCREEN_HEIGHT, HP_COLOR, HP_MED_COLOR, HP_LOW_COLOR, XP_COLOR,
    MAX_WEAPON_SLOTS, HUD_EMPTY_SLOT_BG_COLOR,
    WEAPON_SLOT_LEVEL_BORDER_SEGMENTS, WEAPON_SLOT_LEVEL_BORDER_WIDTH, WEAPON_SLOT_LEVEL_BORDER_GAP,
    WEAPON_SLOT_LEVEL_BORDER_FILLED_COLOR, WEAPON_SLOT_LEVEL_BORDER_EMPTY_COLOR,
    CRIT_CHANCE_BASE, PICKUP_RADIUS, THREAT_ARROW_COLOR,
    HUD_SAFE_TOP, HUD_SAFE_BOTTOM, HUD_SAFE_LEFT, HUD_SAFE_RIGHT,
    WHITE, BLACK, GOLD, UI_BG, REVIVE_DURATION,
    HUD_PANEL_PADDING, HUD_PANEL_BAR_HEIGHT, HUD_PANEL_WEAPON_SLOT_SIZE,
    HUD_PANEL_WEAPON_SLOT_GAP, HUD_PANEL_CORNER_RADIUS, HUD_REVIVE_RING_RADIUS, HUD_REVIVE_RING_WIDTH,
    HUD_WARNING_COLOR, HUD_REVIVE_RING_BG_COLOR, HUD_DOWNED_HP_BAR_COLOR,
    HUD_PANEL_TUPLES,
    PICKUP_BATTLE_RAGE, PICKUP_HASTE, PICKUP_IRON_SKIN,
    HUD_STAT_TEXT_COLORS, HUD_READOUT_FONT_PATH, HUD_DISPLAY_FONT_PATH,
)
from src.utils.resource_loader import ResourceLoader

# Arrow geometry: tip distance from edge, half-width of arrow base
_ARROW_TIP = 15
_ARROW_DEPTH = 14
_ARROW_HALF = 8
_WEAPON_ICON_NAMES = {
    "ArcaneBolt": "arcane",
    "BrambleSeeds": "bramble",
    "Caltrops": "caltrops",
    "ChainFlail": "flail",
    "HolyNova": "nova",
    "Sword": "sword",
    "FlameBlast": "fire",
    "FrostRing": "frost",
    "HexOrb": "hex",
    "LightningChain": "lightning",
    "Longbow": "longbow",
    "ShadowKnives": "knife",
    "Spear": "spear",
    "ThrowingAxes": "axe",
}
_BUFF_STAT_LABELS = {
    PICKUP_BATTLE_RAGE: ("RAGE", (255, 200, 120)),
    PICKUP_IRON_SKIN: ("SKIN", (192, 200, 215)),
    PICKUP_HASTE: ("HASTE", (120, 255, 160)),
}
_BUFF_COLUMN_GAP = 18


class HUD:
    def __init__(self):
        loader = ResourceLoader.instance()
        self.font_16 = loader.load_font(HUD_READOUT_FONT_PATH, 16)
        self.font_14 = loader.load_font(HUD_READOUT_FONT_PATH, 14)
        self.font_32 = loader.load_font(HUD_DISPLAY_FONT_PATH, 32)
        self.font_20 = loader.load_font(HUD_READOUT_FONT_PATH, 20)
        self.font_48 = loader.load_font(HUD_DISPLAY_FONT_PATH, 48)
        self._text_cache: dict[tuple[int, str, tuple[int, int, int]], pygame.Surface] = {}
        self._panel_surface_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._weapon_icon_cache: dict[tuple[str, int], pygame.Surface] = {}
        self._panel_rect_cache: dict[int, dict[int, pygame.Rect]] = {}
        self._weapon_slot_offset_cache: dict[tuple[int, int], tuple[int, tuple[int, ...]]] = {}

    def _render_text(
        self,
        font: pygame.font.Font,
        text: str,
        color: tuple[int, int, int],
    ) -> pygame.Surface:
        key = (id(font), text, color)
        cached = self._text_cache.get(key)
        if cached is None:
            cached = font.render(text, True, color)
            self._text_cache[key] = cached
        return cached

    def _get_panel_surface(self, size: tuple[int, int]) -> pygame.Surface:
        cached = self._panel_surface_cache.get(size)
        if cached is None:
            cached = pygame.Surface(size, pygame.SRCALPHA)
            pygame.draw.rect(
                cached,
                UI_BG,
                cached.get_rect(),
                border_radius=HUD_PANEL_CORNER_RADIUS,
            )
            self._panel_surface_cache[size] = cached
        return cached

    def _weapon_icon_name(self, weapon) -> str | None:
        return _WEAPON_ICON_NAMES.get(weapon.__class__.__name__)

    def _get_panel_rects(self, player_count: int) -> dict[int, pygame.Rect]:
        """Panel rects for a player count, keyed by compact draw ordinal.

        ``HUD_PANEL_TUPLES[player_count]`` is keyed ``0..player_count-1``.
        ``HUD.draw`` consumes these keys as the compact draw ordinals of the
        aligned players/XP pair, never as raw ``PlayerSlot.index`` values, so
        runs with non-contiguous slot membership still get valid placements.
        """
        cached = self._panel_rect_cache.get(player_count)
        if cached is None:
            cached = {
                slot_index: pygame.Rect(rect_tuple)
                for slot_index, rect_tuple in HUD_PANEL_TUPLES[player_count].items()
            }
            self._panel_rect_cache[player_count] = cached
        return cached

    def _get_weapon_slot_offsets(self, slot_size: int) -> tuple[int, tuple[int, ...]]:
        cache_key = (slot_size, HUD_PANEL_WEAPON_SLOT_SIZE)
        cached = self._weapon_slot_offset_cache.get(cache_key)
        if cached is None:
            slot_width = max(slot_size, HUD_PANEL_WEAPON_SLOT_SIZE)
            offsets = tuple(
                index * (slot_width + HUD_PANEL_WEAPON_SLOT_GAP)
                for index in range(MAX_WEAPON_SLOTS)
            )
            cached = (slot_width, offsets)
            self._weapon_slot_offset_cache[cache_key] = cached
        return cached

    def _get_weapon_icon(self, weapon, slot_size: int) -> pygame.Surface | None:
        icon_name = self._weapon_icon_name(weapon)
        if icon_name is None:
            return None

        icon_size = max(16, slot_size - 10)
        cache_key = (icon_name, icon_size)
        cached = self._weapon_icon_cache.get(cache_key)
        if cached is None:
            cached = ResourceLoader.instance().load_image(
                f"assets/sprites/ui/{icon_name}.png",
                scale=(icon_size, icon_size),
            )
            self._weapon_icon_cache[cache_key] = cached
        return cached

    def _build_edge_arrow(self, view_rect: pygame.Rect, screen_pos: pygame.Vector2):
        screen_left = view_rect.left
        screen_right = view_rect.right
        screen_top = view_rect.top
        screen_bottom = view_rect.bottom
        # Sliding-axis clamps — keep arrow body inside safe zones on each edge
        clamp_x_min = HUD_SAFE_LEFT   + _ARROW_TIP + _ARROW_HALF
        clamp_x_max = SCREEN_WIDTH  - HUD_SAFE_RIGHT  - _ARROW_TIP - _ARROW_HALF
        clamp_y_min = HUD_SAFE_TOP    + _ARROW_TIP + _ARROW_HALF
        clamp_y_max = SCREEN_HEIGHT - HUD_SAFE_BOTTOM - _ARROW_TIP - _ARROW_HALF
        cx = screen_pos.x
        cy = screen_pos.y

        offscreen_left = cx < 0
        offscreen_right = cx > SCREEN_WIDTH
        offscreen_top = cy < 0
        offscreen_bottom = cy > SCREEN_HEIGHT

        if not (offscreen_left or offscreen_right or offscreen_top or offscreen_bottom):
            return None, None

        if offscreen_left:
            ay = max(clamp_y_min, min(clamp_y_max, cy))
            tip = (HUD_SAFE_LEFT + _ARROW_TIP, ay)
            poly = [
                tip,
                (HUD_SAFE_LEFT + _ARROW_TIP + _ARROW_DEPTH, ay - _ARROW_HALF),
                (HUD_SAFE_LEFT + _ARROW_TIP + _ARROW_DEPTH, ay + _ARROW_HALF),
            ]
        elif offscreen_right:
            ay = max(clamp_y_min, min(clamp_y_max, cy))
            tip = (SCREEN_WIDTH - HUD_SAFE_RIGHT - _ARROW_TIP, ay)
            poly = [
                tip,
                (SCREEN_WIDTH - HUD_SAFE_RIGHT - _ARROW_TIP - _ARROW_DEPTH, ay - _ARROW_HALF),
                (SCREEN_WIDTH - HUD_SAFE_RIGHT - _ARROW_TIP - _ARROW_DEPTH, ay + _ARROW_HALF),
            ]
        elif offscreen_top:
            ax = max(clamp_x_min, min(clamp_x_max, cx))
            tip = (ax, HUD_SAFE_TOP + _ARROW_TIP)
            poly = [
                tip,
                (ax - _ARROW_HALF, HUD_SAFE_TOP + _ARROW_TIP + _ARROW_DEPTH),
                (ax + _ARROW_HALF, HUD_SAFE_TOP + _ARROW_TIP + _ARROW_DEPTH),
            ]
        else:
            ax = max(clamp_x_min, min(clamp_x_max, cx))
            tip = (ax, SCREEN_HEIGHT - HUD_SAFE_BOTTOM - _ARROW_TIP)
            poly = [
                tip,
                (ax - _ARROW_HALF, SCREEN_HEIGHT - HUD_SAFE_BOTTOM - _ARROW_TIP - _ARROW_DEPTH),
                (ax + _ARROW_HALF, SCREEN_HEIGHT - HUD_SAFE_BOTTOM - _ARROW_TIP - _ARROW_DEPTH),
            ]

        return poly, tip

    def draw_threat_arrows(self, screen, enemy_group, camera, players=None):
        """Draw arrows at screen edges pointing toward offscreen enemies and downed teammates."""
        view_rect = camera.get_view_rect()

        arrows_drawn = 0
        for enemy in enemy_group:
            if arrows_drawn >= 8:
                break
            if (
                enemy.rect.right >= view_rect.left
                and enemy.rect.left <= view_rect.right
                and enemy.rect.bottom >= view_rect.top
                and enemy.rect.top <= view_rect.bottom
            ):
                continue

            poly, _tip = self._build_edge_arrow(view_rect, camera.world_to_screen(enemy.pos))
            if poly is None:
                continue

            pygame.draw.polygon(screen, THREAT_ARROW_COLOR, poly)
            arrows_drawn += 1

        if not players or len(players) <= 1:
            return

        for player in players:
            poly, tip = self._build_edge_arrow(view_rect, camera.world_to_screen(player.pos))
            if poly is None or tip is None:
                continue

            slot = getattr(player, "slot", None)
            slot_color = getattr(slot, "color", GOLD)
            pygame.draw.polygon(screen, slot_color, poly)
            outline_color = WHITE if player.is_downed else BLACK
            pygame.draw.polygon(screen, outline_color, poly, 2)

            label = self._render_text(self.font_14, f"P{slot.index + 1}" if slot is not None else "REV", WHITE)
            label_rect = label.get_rect()
            label_rect.center = (int(tip[0]), int(tip[1]))
            if tip[0] <= HUD_SAFE_LEFT + _ARROW_TIP + 1:
                label_rect.midleft = (int(poly[1][0] + 4), int(tip[1]))
            elif tip[0] >= SCREEN_WIDTH - HUD_SAFE_RIGHT - _ARROW_TIP - 1:
                label_rect.midright = (int(poly[1][0] - 4), int(tip[1]))
            elif tip[1] <= HUD_SAFE_TOP + _ARROW_TIP + 1:
                label_rect.midtop = (int(tip[0]), int(poly[1][1] + 2))
            else:
                label_rect.midbottom = (int(tip[0]), int(poly[1][1] - 2))
            screen.blit(label, label_rect)

    def _draw_bar(
        self,
        screen,
        rect: pygame.Rect,
        ratio: float,
        fill_color: tuple[int, int, int],
        background_color: tuple[int, int, int] = HUD_EMPTY_SLOT_BG_COLOR,
    ) -> None:
        pygame.draw.rect(screen, background_color, rect, border_radius=4)
        ratio = max(0.0, min(1.0, ratio))
        fill_width = int(rect.width * ratio)
        if fill_width > 0:
            fill_rect = pygame.Rect(rect.x, rect.y, fill_width, rect.height)
            pygame.draw.rect(screen, fill_color, fill_rect, border_radius=4)

    def _draw_shared_info(self, screen, wave_manager, show_fps: bool, fps: float) -> None:
        timer_text = wave_manager.get_elapsed_str()
        timer_surface = self._render_text(self.font_32, timer_text, WHITE)
        timer_shadow = self._render_text(self.font_32, timer_text, BLACK)
        tx = SCREEN_WIDTH // 2 - timer_surface.get_width() // 2
        screen.blit(timer_shadow, (tx + 2, 12))
        screen.blit(timer_surface, (tx, 10))

        warning = wave_manager.get_warning()
        if warning:
            warning_surface = self._render_text(self.font_48, warning, HUD_WARNING_COLOR)
            warning_shadow = self._render_text(self.font_48, warning, BLACK)
            wx = SCREEN_WIDTH // 2 - warning_surface.get_width() // 2
            screen.blit(warning_shadow, (wx + 3, 203))
            screen.blit(warning_surface, (wx, 200))

        if show_fps:
            fps_text = self._render_text(self.font_16, f"FPS {fps:.0f}", WHITE)
            fps_rect = fps_text.get_rect(midtop=(SCREEN_WIDTH // 2, 50))
            screen.blit(fps_text, fps_rect)

    def _draw_weapon_slots(
        self,
        screen,
        player,
        left: int,
        top: int,
        slot_size: int,
    ) -> None:
        slot_width, slot_offsets = self._get_weapon_slot_offsets(slot_size)
        for i, slot_offset in enumerate(slot_offsets):
            slot_x = left + slot_offset
            slot_rect = pygame.Rect(slot_x, top, slot_width, slot_size)
            pygame.draw.rect(screen, HUD_EMPTY_SLOT_BG_COLOR, slot_rect, border_radius=4)

            if i >= len(player.weapons):
                pygame.draw.rect(screen, WEAPON_SLOT_LEVEL_BORDER_EMPTY_COLOR, slot_rect, 1, border_radius=4)
                continue

            weapon = player.weapons[i]
            icon = self._get_weapon_icon(weapon, slot_size)
            if icon is not None:
                screen.blit(icon, icon.get_rect(center=slot_rect.center))
            else:
                letter = weapon.name[0] if weapon.name else "?"
                letter_font = self.font_16 if slot_size >= 36 else self.font_14
                text = self._render_text(letter_font, letter, WHITE)
                screen.blit(text, text.get_rect(center=slot_rect.center))

            self._draw_weapon_level_border(screen, slot_rect, weapon.level)

    def _draw_weapon_level_border(
        self,
        screen,
        slot_rect: pygame.Rect,
        weapon_level: int,
    ) -> None:
        border_width = WEAPON_SLOT_LEVEL_BORDER_WIDTH
        segment_gap = WEAPON_SLOT_LEVEL_BORDER_GAP
        filled_segments = max(
            0,
            min(WEAPON_SLOT_LEVEL_BORDER_SEGMENTS, weapon_level - 1),
        )

        segment_rects = (
            pygame.Rect(
                slot_rect.left + segment_gap,
                slot_rect.top,
                max(1, slot_rect.width - (segment_gap * 2)),
                border_width,
            ),
            pygame.Rect(
                slot_rect.right - border_width,
                slot_rect.top + segment_gap,
                border_width,
                max(1, slot_rect.height - (segment_gap * 2)),
            ),
            pygame.Rect(
                slot_rect.left + segment_gap,
                slot_rect.bottom - border_width,
                max(1, slot_rect.width - (segment_gap * 2)),
                border_width,
            ),
            pygame.Rect(
                slot_rect.left,
                slot_rect.top + segment_gap,
                border_width,
                max(1, slot_rect.height - (segment_gap * 2)),
            ),
        )

        for index, segment_rect in enumerate(segment_rects):
            color = (
                WEAPON_SLOT_LEVEL_BORDER_FILLED_COLOR
                if index < filled_segments
                else WEAPON_SLOT_LEVEL_BORDER_EMPTY_COLOR
            )
            pygame.draw.rect(screen, color, segment_rect, border_radius=border_width)

    def _draw_revive_indicator(self, screen, player, slot_color, camera) -> None:
        if not player.is_downed or camera is None:
            return

        view_rect = camera.get_view_rect()
        if not view_rect.collidepoint(int(player.pos.x), int(player.pos.y)):
            return

        center = camera.world_to_screen(player.pos)
        ring_rect = pygame.Rect(0, 0, HUD_REVIVE_RING_RADIUS * 2, HUD_REVIVE_RING_RADIUS * 2)
        ring_rect.center = (int(center.x), int(center.y))
        pygame.draw.circle(screen, HUD_REVIVE_RING_BG_COLOR, ring_rect.center, HUD_REVIVE_RING_RADIUS, HUD_REVIVE_RING_WIDTH)

        if REVIVE_DURATION > 0 and player.revive_timer > 0:
            progress = max(0.0, min(1.0, player.revive_timer / REVIVE_DURATION))
            pygame.draw.arc(
                screen,
                slot_color,
                ring_rect,
                -math.pi / 2,
                (-math.pi / 2) + (2 * math.pi * progress),
                HUD_REVIVE_RING_WIDTH,
            )

    def _stat_lines(self, player) -> list[tuple[str, tuple[int, int, int]]]:
        stat_lines = []
        if player.speed > player.base_speed:
            spd_pct = int(player.speed / player.base_speed * 100) if player.base_speed else 100
            stat_lines.append((f"SPD  {spd_pct}%", HUD_STAT_TEXT_COLORS["speed_pct"]))
        if player.armor > 0:
            stat_lines.append((f"ARM  {int(player.armor)}%", HUD_STAT_TEXT_COLORS["armor"]))
        if player.damage_taken_multiplier < player.base_damage_taken_multiplier:
            damage_reduction = 1.0 - (player.damage_taken_multiplier / player.base_damage_taken_multiplier)
            stat_lines.append((f"DR  {round(damage_reduction * 100)}%", HUD_STAT_TEXT_COLORS["armor"]))
        if player.cooldown_reduction > 0:
            stat_lines.append((f"CDR  {int(player.cooldown_reduction * 100)}%", HUD_STAT_TEXT_COLORS["cooldown_reduction"]))
        if player.damage_multiplier > 1.0:
            damage_pct = round((player.damage_multiplier - 1.0) * 100)
            stat_lines.append((f"DMG  +{damage_pct}%", HUD_STAT_TEXT_COLORS["base_damage_bonus_pct"]))
        if player.crit_chance > CRIT_CHANCE_BASE:
            stat_lines.append((f"CRIT  {round(player.crit_chance * 100)}%", HUD_STAT_TEXT_COLORS["crit_chance"]))
        if player.regen_rate > 0:
            stat_lines.append((f"REGEN  {player.regen_rate:.1f}/s", HUD_STAT_TEXT_COLORS["regen_rate"]))
        if player.spell_damage_multiplier > 1.0:
            spell_pct = round((player.spell_damage_multiplier - 1.0) * 100)
            stat_lines.append((f"SPELL  +{spell_pct}%", HUD_STAT_TEXT_COLORS["spell_damage_multiplier_pct"]))
        if player.physical_damage_multiplier > 1.0:
            physical_pct = round((player.physical_damage_multiplier - 1.0) * 100)
            stat_lines.append((f"PHYS  +{physical_pct}%", HUD_STAT_TEXT_COLORS["physical_damage_multiplier_pct"]))
        if getattr(player, "dot_damage_multiplier", 1.0) > 1.0:
            dot_pct = round((player.dot_damage_multiplier - 1.0) * 100)
            stat_lines.append((f"DOT  +{dot_pct}%", HUD_STAT_TEXT_COLORS["dot_damage_bonus_pct"]))
        if getattr(player, "area_size_bonus_pct", 0.0) > 0.0:
            aoe_pct = round(player.area_size_bonus_pct * 100)
            stat_lines.append((f"AOE  +{aoe_pct}%", HUD_STAT_TEXT_COLORS["area_size_bonus_pct"]))
        if player.projectile_pierce_bonus > 0:
            stat_lines.append((f"PRC  +{int(player.projectile_pierce_bonus)}", HUD_STAT_TEXT_COLORS["projectile_pierce_bonus"]))
        if player.xp_multiplier > 1.0:
            xp_pct = round((player.xp_multiplier - 1.0) * 100)
            stat_lines.append((f"XP  +{xp_pct}%", HUD_STAT_TEXT_COLORS["xp_multiplier_pct"]))
        if player.pickup_radius > PICKUP_RADIUS:
            stat_lines.append((f"RAD  {int(player.pickup_radius)}", HUD_STAT_TEXT_COLORS["pickup_radius_pct"]))
        return stat_lines

    def _buff_lines(self, player) -> list[tuple[str, tuple[int, int, int]]]:
        buff_lines = []
        for buff_id, remaining in player.get_active_buffs():
            label, color = _BUFF_STAT_LABELS.get(buff_id, (buff_id.upper(), WHITE))
            buff_lines.append((f"{label}  {max(1, math.ceil(remaining))}s", color))
        return buff_lines

    def _draw_stat_lines(
        self,
        screen,
        stat_lines: list[tuple[str, tuple[int, int, int]]],
        start_x: int,
        start_y: int,
        align_right: bool = False,
    ) -> None:
        stat_y = start_y
        for label, color in stat_lines:
            surf = self._render_text(self.font_14, label, color)
            if align_right:
                screen.blit(surf, (start_x - surf.get_width(), stat_y))
            else:
                screen.blit(surf, (start_x, stat_y))
            stat_y += 16

    def _draw_panel_stat_lines(
        self,
        screen,
        player,
        rect: pygame.Rect,
    ) -> None:
        stat_lines = self._stat_lines(player)
        buff_lines = self._buff_lines(player)
        if not stat_lines and not buff_lines:
            return

        align_right = rect.centerx >= SCREEN_WIDTH // 2
        if rect.centery < SCREEN_HEIGHT // 2:
            start_y = rect.bottom + 6
        else:
            total_height = max(len(stat_lines), len(buff_lines)) * 16
            start_y = rect.top - total_height - 6

        stat_width = 0
        if stat_lines:
            stat_width = max(
                self._render_text(self.font_14, label, color).get_width()
                for label, color in stat_lines
            )
        buff_width = 0
        if buff_lines:
            buff_width = max(
                self._render_text(self.font_14, label, color).get_width()
                for label, color in buff_lines
            )

        if align_right:
            stat_start_x = rect.right
            buff_start_x = stat_start_x - stat_width - _BUFF_COLUMN_GAP
        else:
            stat_start_x = rect.left
            buff_start_x = stat_start_x + stat_width + _BUFF_COLUMN_GAP

        if stat_lines and buff_lines:
            self._draw_stat_lines(screen, stat_lines, stat_start_x, start_y, align_right)
            self._draw_stat_lines(screen, buff_lines, buff_start_x, start_y, align_right)
        elif stat_lines:
            self._draw_stat_lines(screen, stat_lines, stat_start_x, start_y, align_right)
        elif buff_lines:
            self._draw_stat_lines(screen, buff_lines, stat_start_x, start_y, align_right)

    def _draw_player_panel(self, screen, player, xp_system, rect: pygame.Rect, slot, camera, show_stat_bonuses: bool) -> None:
        panel_surface = self._get_panel_surface(rect.size)
        screen.blit(panel_surface, rect.topleft)
        pygame.draw.rect(screen, slot.color, rect, 2, border_radius=HUD_PANEL_CORNER_RADIUS)

        inner_x = rect.x + HUD_PANEL_PADDING
        inner_y = rect.y + HUD_PANEL_PADDING
        inner_width = rect.width - HUD_PANEL_PADDING * 2

        title = self._render_text(self.font_16, f"P{slot.index + 1}  {player.hero_class.upper()}", WHITE)
        kills = self._render_text(self.font_14, f"KILLS {player.kill_count}", GOLD)
        screen.blit(title, (inner_x + 20, inner_y))
        screen.blit(kills, (rect.right - HUD_PANEL_PADDING - kills.get_width(), inner_y + 2))
        pygame.draw.circle(screen, slot.color, (inner_x + 8, inner_y + 10), 6)

        hp_y = inner_y + 24
        hp_rect = pygame.Rect(inner_x, hp_y, inner_width, HUD_PANEL_BAR_HEIGHT)
        hp_ratio = max(0.0, player.hp / player.max_hp) if player.max_hp else 0.0
        if player.is_downed:
            hp_color = HUD_DOWNED_HP_BAR_COLOR
        elif hp_ratio > 0.5:
            hp_color = HP_COLOR
        elif hp_ratio > 0.25:
            hp_color = HP_MED_COLOR
        else:
            hp_color = HP_LOW_COLOR
        self._draw_bar(screen, hp_rect, hp_ratio, hp_color)
        hp_label = "DOWNED" if player.is_downed else f"HP  {max(0, int(player.hp))} / {int(player.max_hp)}"
        screen.blit(self._render_text(self.font_14, hp_label, WHITE), (inner_x, hp_rect.bottom + 1))

        xp_rect = pygame.Rect(inner_x, hp_rect.bottom + 18, inner_width, HUD_PANEL_BAR_HEIGHT)
        self._draw_bar(screen, xp_rect, xp_system.xp_progress(), XP_COLOR)
        lvl_text = self._render_text(self.font_14, f"LVL {xp_system.current_level}", WHITE)
        status_y = xp_rect.bottom + 1
        screen.blit(lvl_text, (inner_x, status_y))

        if player.is_downed:
            progress = 0
            if REVIVE_DURATION > 0:
                progress = int((player.revive_timer / REVIVE_DURATION) * 100)
            revive_text = self._render_text(
                self.font_14,
                f"REVIVE {max(0, min(100, progress))}%",
                slot.color,
            )
            screen.blit(revive_text, (rect.right - HUD_PANEL_PADDING - revive_text.get_width(), xp_rect.bottom + 2))

        slot_size = HUD_PANEL_WEAPON_SLOT_SIZE
        slot_width, slot_offsets = self._get_weapon_slot_offsets(slot_size)
        total_slots_width = slot_width + slot_offsets[-1] if slot_offsets else slot_width
        weapon_left = rect.centerx - total_slots_width // 2
        weapon_top = status_y + self.font_14.get_height() + 4
        self._draw_weapon_slots(screen, player, weapon_left, weapon_top, slot_size)
        self._draw_revive_indicator(screen, player, slot.color, camera)
        if show_stat_bonuses:
            self._draw_panel_stat_lines(screen, player, rect)

    def draw(self, screen, players, xp_systems, wave_manager, show_stat_bonuses=False, show_fps=False, fps=0, camera=None):
        """Draw all in-game overlay UI in screen space (no camera offset)."""
        if not players or not xp_systems:
            return

        # Panel placement uses the compact draw ordinal of the aligned
        # players/XP pair, not the (possibly sparse) PlayerSlot.index, so a
        # run started with non-contiguous slots (e.g. after a lobby leave or
        # controller prune) cannot miss a layout rect. Panel identity — P-label,
        # badge color, revive ring, stat/buff readouts and threat arrows —
        # still comes from each player's original slot; spawn offsets and XP
        # arbitration live outside the HUD and are unaffected.
        layout = self._get_panel_rects(len(players))
        for draw_ordinal, (player, xp_system) in enumerate(zip(players, xp_systems)):
            slot = player.slot
            if slot is None:
                continue
            rect = layout[draw_ordinal]
            self._draw_player_panel(screen, player, xp_system, rect, slot, camera, show_stat_bonuses)

        self._draw_shared_info(screen, wave_manager, show_fps, fps)
