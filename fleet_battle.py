"""Launch the orbital fleet spectator simulation."""

import numpy as np
import pygame

from black_hole import (
    ACCENT, BACKGROUND, BORDER, MUTED, PANEL_SIZE, TEXT,
    Controls, Slider, draw_centered_label, draw_text, open_window, window_layout,
)
from fleet_render import BATTLE_RANGE, SURFACE_ORIGIN, FleetRenderer, battlefield_basis
from fleet_simulation import Battle, DEFAULT_FLEET_SIZE, MAX_FLEET_SIZE, MIN_FLEET_SIZE, unit


TABS = (
    ("Fleet", pygame.Rect(226, 8, 86, 29)),
    ("Orbit", pygame.Rect(322, 8, 98, 29)),
    ("Surface", pygame.Rect(430, 8, 108, 29)),
)
ATMOSPHERE_BUTTON = pygame.Rect(551, 8, 121, 29)
PAUSE_BUTTON = pygame.Rect(685, 8, 74, 29)
RESTART_BUTTON = pygame.Rect(769, 8, 113, 29)
HIDE_BUTTON = pygame.Rect(892, 8, 96, 29)
BALANCE_BUTTON = pygame.Rect(25, 165, 157, 29)
CONTROL_TRACK = (25, 529)
FLEET_SIZE_TRACK = (25, 247)
BATTLEFIELD_TRACK = (283, 529)
DEFAULT_DISTANCE_LIMIT = 2000
TEAM_LABELS = ("Cobalt", "Ember")
TEAM_TEXT = ("#7fd4ff", "#ffa475")


class FleetControls:
    def __init__(self):
        self.fleet_sliders = tuple(
            Slider(f"{team} fleet size", MIN_FLEET_SIZE, MAX_FLEET_SIZE, DEFAULT_FLEET_SIZE,
                   " ships", y, track=FLEET_SIZE_TRACK)
            for team, y in zip(TEAM_LABELS, (89, 144))
        )
        self.shared_size = Slider("Ships per side", MIN_FLEET_SIZE, MAX_FLEET_SIZE,
                                  DEFAULT_FLEET_SIZE, " ships", 89, track=FLEET_SIZE_TRACK)
        self.battlefield_sliders = (
            Slider("Battlefield azimuth", -180, 180, 0, "°", 89, track=BATTLEFIELD_TRACK),
            Slider("Battlefield elevation", -8, 65, 0, "°", 144, track=BATTLEFIELD_TRACK),
        )
        self.viewer_distance = Slider("Distance from viewer", 0, DEFAULT_DISTANCE_LIMIT,
                                      round(BATTLE_RANGE), " km", 199, track=BATTLEFIELD_TRACK)
        self.displayed_distance = self.viewer_distance.value
        self.battlefield_coordinates = np.array([0.0, 0.0, BATTLE_RANGE])
        self.orbit_sliders = (
            Slider("Azimuth", -180, 180, 20, "°", 83, track=CONTROL_TRACK),
            Slider("Elevation", -6, 72, 12, "°", 129, track=CONTROL_TRACK),
            Slider("Distance", 235, 1000, 550, " km", 175, track=CONTROL_TRACK),
        )
        self.surface_sliders = (
            Slider("Look left / right", -180, 180, -13, "°", 83, track=CONTROL_TRACK),
            Slider("Look up / down", -90, 90, 16, "°", 129, track=CONTROL_TRACK),
            Slider("Altitude", 0, 100, 0, " km", 175, track=CONTROL_TRACK),
        )
        self.tab = self.view = "Surface"
        self.balance = True
        self.show_atmosphere = True
        self.ui_visible = True
        self.reveal_visible = False
        self.paused = False
        self.restart_requested = False
        self.active = None
        self.focus = None
        self.surface = pygame.Surface(PANEL_SIZE)
        self.title_font = pygame.font.SysFont("segoeui", 22, bold=True)
        self.label_font = pygame.font.SysFont("segoeui", 16, bold=True)
        self.body_font = pygame.font.SysFont("segoeui", 15)
        self.small_font = pygame.font.SysFont("segoeui", 13)

    @property
    def camera(self):
        sliders = self.surface_sliders if self.view == "Surface" else self.orbit_sliders
        return tuple(slider.value for slider in sliders)

    def place_battlefield(self, camera):
        angles = tuple(slider.value for slider in self.battlefield_sliders)
        basis = battlefield_basis(angles)
        center = SURFACE_ORIGIN + basis @ self.battlefield_coordinates
        distance = self.viewer_distance
        if distance.value != self.displayed_distance:
            # Move along the current sightline only when the distance slider is edited.
            direction = unit(center - camera.eye, camera.forward)
            center = camera.eye + distance.value * direction
            self.battlefield_coordinates = basis.T @ (center - SURFACE_ORIGIN)

        self.displayed_distance = round(float(np.linalg.norm(center - camera.eye)))
        if self.active is not distance:
            ceiling = 500 * ((self.displayed_distance + 499) // 500)
            distance.maximum = max(DEFAULT_DISTANCE_LIMIT, ceiling)
        distance.set_value(self.displayed_distance)
        return center

    @property
    def limits(self):
        if self.balance:
            return (self.shared_size.value,) * 2
        return tuple(slider.value for slider in self.fleet_sliders)

    @property
    def sliders(self):
        if self.tab == "Fleet":
            sizes = (self.shared_size,) if self.balance else self.fleet_sliders
            return (*sizes, *self.battlefield_sliders, self.viewer_distance)
        return self.surface_sliders if self.tab == "Surface" else self.orbit_sliders

    in_reveal_zone = staticmethod(Controls.in_reveal_zone)

    def set_ui_visible(self, visible):
        self.ui_visible = visible
        self.reveal_visible = False
        self.active = self.focus = None

    def toggle_balance(self):
        if self.balance:
            for slider in self.fleet_sliders:
                slider.set_value(self.shared_size.value)
        else:
            self.shared_size.set_value(round(sum(self.limits) / 2))
        self.balance = not self.balance
        self.active = self.focus = None

    def handle(self, event, size):
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_SPACE:
                self.paused = not self.paused
            elif event.key == pygame.K_r:
                self.restart_requested = True
            elif event.key == pygame.K_u:
                self.set_ui_visible(not self.ui_visible)
            elif not self.ui_visible:
                return
            elif event.key == pygame.K_TAB:
                step = -1 if event.mod & pygame.KMOD_SHIFT else 1
                index = self.sliders.index(self.focus) if self.focus else (0 if step < 0 else -1)
                self.focus = self.sliders[(index + step) % len(self.sliders)]
            elif self.focus and event.key in (pygame.K_LEFT, pygame.K_RIGHT):
                self.focus.set_value(self.focus.value + (1 if event.key == pygame.K_RIGHT else -1))
            return

        if not self.ui_visible:
            Controls.handle_hidden_ui(self, event, size)
            return

        if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            self.active = None
            return
        if event.type not in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEMOTION):
            return
        dock = window_layout(size, True).dock
        x = (event.pos[0] - dock.x) * PANEL_SIZE[0] / dock.width
        y = (event.pos[1] - dock.y) * PANEL_SIZE[1] / dock.height
        if event.type == pygame.MOUSEMOTION:
            if self.active:
                self.active.drag(x)
            return
        if event.button != 1 or not dock.collidepoint(event.pos):
            return
        for label, rect in TABS:
            if rect.collidepoint(x, y):
                self.tab = label
                if label != "Fleet":
                    self.view = label
                self.active = self.focus = None
                return

        if HIDE_BUTTON.collidepoint(x, y):
            self.set_ui_visible(False)
        elif self.view == "Surface" and ATMOSPHERE_BUTTON.collidepoint(x, y):
            self.show_atmosphere = not self.show_atmosphere
        elif self.tab == "Fleet" and BALANCE_BUTTON.collidepoint(x, y):
            self.toggle_balance()
        elif PAUSE_BUTTON.collidepoint(x, y):
            self.paused = not self.paused
        elif RESTART_BUTTON.collidepoint(x, y):
            self.restart_requested = True
        else:
            for slider in self.sliders:
                if slider.hit(x, y):
                    self.active = self.focus = slider
                    slider.drag(x)
                    break

    def draw(self, battle, fps):
        panel = self.surface
        panel.fill(BACKGROUND)
        pygame.draw.line(panel, BORDER, (0, 0), (PANEL_SIZE[0], 0))
        pygame.draw.line(panel, BORDER, (24, 45), (1096, 45))
        draw_text(panel, self.title_font, "Orbital Fleet", (24, 8))
        buttons = [(rect, label, self.tab == label) for label, rect in TABS]
        buttons.extend((
            (PAUSE_BUTTON, "Resume" if self.paused else "Pause", False),
            (RESTART_BUTTON, "Restart battle", False),
            (HIDE_BUTTON, "Hide UI", False),
        ))
        if self.view == "Surface":
            label = "Atmosphere on" if self.show_atmosphere else "Atmosphere off"
            buttons.append((ATMOSPHERE_BUTTON, label, self.show_atmosphere))
        if self.tab == "Fleet":
            label = "Fleet sizes linked" if self.balance else "Fleet sizes separate"
            buttons.append((BALANCE_BUTTON, label, self.balance))
        for rect, name, selected in buttons:
            if selected:
                pygame.draw.rect(panel, "#392d26", rect, border_radius=6)
            pygame.draw.rect(panel, ACCENT if selected else BORDER, rect, width=1, border_radius=6)
            draw_centered_label(panel, self.body_font, name, rect, ACCENT if selected else TEXT)
        draw_text(panel, self.label_font, f"{fps:3.0f} FPS", (1096, 12), ACCENT, align_right=True)

        for slider in self.sliders:
            slider.draw(panel, self.label_font, slider is self.focus)
        pygame.draw.line(panel, BORDER, (560, 59), (560, 194))
        counts = [0, 0]
        for ship in battle.ships:
            counts[ship.team] += 1
        for team, x in enumerate((587, 827)):
            draw_text(panel, self.label_font, TEAM_LABELS[team], (x, 58), TEAM_TEXT[team])
            draw_text(panel, self.title_font, f"{counts[team]} in orbit", (x, 80))
            draw_text(panel, self.body_font, f"{battle.losses[team]} lost", (x, 112), MUTED)
        activity = (f"{battle.strike_launches} launches   ·   {battle.warp_ins} warp arrivals"
                    f"   ·   {battle.warp_outs} departures")
        draw_text(panel, self.small_font, activity, (587, 155), MUTED)
        draw_text(panel, self.small_font, "Ship models by Quaternius   ·   Planet imagery by NASA",
                  (587, 183), MUTED)
        return panel


def main():
    gl = open_window()
    try:
        pygame.display.set_caption("Orbital Fleet Battle")
        controls = FleetControls()
        renderer = FleetRenderer(gl)
        battle = Battle(controls.limits)
        window = pygame.Window.from_display_module()
        clock = pygame.time.Clock()

        while True:
            dt = min(clock.tick(60) / 1000.0, 0.067)
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return
                if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                    if pygame.display.is_fullscreen():
                        window.set_windowed()
                        continue
                    return
                if event.type == pygame.KEYDOWN and event.key == pygame.K_F11:
                    if pygame.display.is_fullscreen():
                        window.set_windowed()
                    else:
                        window.set_fullscreen(desktop=True)
                    continue
                size = pygame.display.get_window_size()
                if size[0] >= 3 and size[1] >= 2:
                    controls.handle(event, size)

            if controls.restart_requested:
                battle = Battle(controls.limits)
                controls.restart_requested = False
            if not controls.paused:
                if battle.limits != controls.limits:
                    battle.set_limits(controls.limits)
                battle.step(dt)
            size = pygame.display.get_window_size()
            if size[0] >= 3 and size[1] >= 2:
                renderer.draw(controls, battle, size, clock.get_fps())
                pygame.display.flip()
    finally:
        pygame.quit()


if __name__ == "__main__":
    main()
