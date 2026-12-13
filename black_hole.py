"""Interactive OpenGL viewer for a static Schwarzschild black hole."""

import os
import sys
from dataclasses import dataclass
from enum import Enum
from math import atan2, ceil, cos, degrees, hypot, radians, sin, tan, tau
from pathlib import Path
from time import perf_counter

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import moderngl
import pygame

from geodesics import (
    ANGLE_STEP,
    BLACK_HOLE_SOLAR_MASSES,
    GRAVITATIONAL_TIME,
    LIGHT_SPEED,
    circular_orbit_period,
    ray_table,
    shadow_angle,
)
from planet_terrain import (
    TERRAIN_CLEARING_KM,
    TERRAIN_HEIGHT_KM,
    TERRAIN_RADIUS_KM,
    maximum_grade,
    terrain_heightmap,
)

ROOT = Path(__file__).resolve().parent
PANEL_SIZE = (1120, 214)
REVEAL_BUTTON_SIZE = (132, 36)
REVEAL_ZONE_HEIGHT = 72
FULLSCREEN_RECT = pygame.Rect(831, 8, 140, 29)
HIDE_UI_RECT = pygame.Rect(983, 8, 112, 29)
RESET_RECT = pygame.Rect(684, 133, 216, 34)
DISK_RECT = pygame.Rect(684, 51, 216, 30)
ATMOSPHERE_RECT = pygame.Rect(684, 90, 216, 30)
STAR_RECT = pygame.Rect(351, 48, 289, 28)
STAR_RADIUS = 0.78
STAR_CAMERA_HEIGHT = 0.012
STAR_CAMERA_SITE_ANGLE = radians(8)
PLANET_RADIUS_KM = 6371.0
PLANET_EYE_HEIGHT_KM = 0.002
PLANET_SITE_ANGLE = radians(13)
GRAVITATIONAL_LENGTH_KM = GRAVITATIONAL_TIME * LIGHT_SPEED / 1000
ORBIT_TILT = radians(50)
INITIAL_PHASE = radians(150)
INITIAL_PLANET_PHASE = radians(145)
TIME_FACTORS = (1, 10, 30, 60, 120, 300, 600, 1200, 1800, 3600, 7200, 14400, 28800, 57600)
FRAME_INTERVAL = 1.0 / 60.0
DISK_PATTERN_LIFETIME = 192.0
DISK_PATTERN_COUNT = 256
CAMERA_TRACK = (24, 310)
ORBIT_TRACK = (351, 640)
BACKGROUND = "#11151e"
BORDER = "#292f3d"
TEXT = "#f2eee8"
MUTED = "#a7aebd"
ACCENT = "#ffc686"

VERTEX = """
#version 330
out vec2 uv;
void main() {
    const vec2 vertices[3] = vec2[3](vec2(-1,-1), vec2(3,-1), vec2(-1,3));
    vec2 position = vertices[gl_VertexID];
    uv = 0.5 * (position + 1.0);
    gl_Position = vec4(position, 0.0, 1.0);
}
"""

PRESENT = """
#version 330
uniform sampler2D image;
in vec2 uv;
out vec4 pixel;
void main() {
    pixel = texture(image, uv);
}
"""


class CameraMode(Enum):
    FREE = "Free camera"
    STAR = "On star"
    ATMOSPHERE = "Atmosphere"


CAMERA_TABS = (
    (CameraMode.FREE, pygame.Rect(235, 8, 104, 29)),
    (CameraMode.STAR, pygame.Rect(347, 8, 91, 29)),
    (CameraMode.ATMOSPHERE, pygame.Rect(446, 8, 112, 29)),
)


@dataclass(frozen=True)
class WindowLayout:
    scene: pygame.Rect
    dock: pygame.Rect | None
    reveal_button: pygame.Rect


def window_layout(size, ui_visible):
    width, height = size
    button_width = min(width, REVEAL_BUTTON_SIZE[0])
    button_height = min(height, REVEAL_BUTTON_SIZE[1])
    margin = min(12, height - button_height)
    button = pygame.Rect((width - button_width) // 2, height - button_height - margin,
                         button_width, button_height)
    dock = None
    scene_height = height
    if ui_visible:
        scale = min(1.0, width / PANEL_SIZE[0], (height // 2) / PANEL_SIZE[1])
        dock_width = max(1, round(PANEL_SIZE[0] * scale))
        dock_height = max(1, round(PANEL_SIZE[1] * scale))
        scene_height -= dock_height
        dock = pygame.Rect((width - dock_width) // 2, scene_height, dock_width, dock_height)
    return WindowLayout(pygame.Rect(0, 0, width, scene_height), dock, button)


@dataclass
class Slider:
    label: str
    minimum: int
    maximum: int
    default: int
    unit: str
    y: int
    value: int = 0
    choices: tuple[int, ...] = ()
    track: tuple[int, int] = CAMERA_TRACK

    @property
    def setting(self):
        return self.choices[self.value] if self.choices else self.value

    def __post_init__(self):
        self.value = self.default

    def set_value(self, value):
        self.value = max(self.minimum, min(self.maximum, value))

    def hit(self, x, y):
        left, right = self.track
        return left - 10 <= x <= right + 10 and abs(y - self.y) <= 12

    def drag(self, x):
        left, right = self.track
        fraction = (x - left) / (right - left)
        self.set_value(round(self.minimum + fraction * (self.maximum - self.minimum)))

    def draw(self, panel, font, selected):
        left, right = self.track
        draw_text(panel, font, self.label, (left, self.y - 26))
        draw_text(panel, font, f"{self.setting:,}{self.unit}", (right, self.y - 26),
                  ACCENT, align_right=True)
        x = round(left + (right - left) * (self.value - self.minimum) / (self.maximum - self.minimum))
        pygame.draw.line(panel, BORDER, (left, self.y), (right, self.y), 4)
        pygame.draw.line(panel, ACCENT, (left, self.y), (x, self.y), 3)
        if selected:
            pygame.draw.circle(panel, "#554434", (x, self.y), 11)
        pygame.draw.circle(panel, ACCENT, (x, self.y), 6)


def draw_text(surface, font, text, position, color=TEXT, *, align_right=False):
    glyphs = font.render(text, True, color)
    if align_right:
        position = (position[0] - glyphs.get_width(), position[1])
    surface.blit(glyphs, position)


def draw_centered_label(surface, font, text, rect, color=TEXT):
    label = font.render(text, True, color)
    surface.blit(label, label.get_rect(center=rect.center))


def format_duration(seconds):
    if seconds < 60:
        return f"{seconds:.2f}".rstrip("0").rstrip(".") + " s"
    hours, minutes = divmod(round(seconds / 60), 60)
    return f"{hours} h {minutes:02d} m" if hours else f"{minutes} m"


def orbit_direction(phase):
    transverse = sin(phase)
    return (cos(phase), transverse * cos(ORBIT_TILT), transverse * sin(ORBIT_TILT))


def mounted_camera(phase, orbital_radius, arm, site_angle):
    radial = orbital_radius - arm * sin(site_angle)
    height = arm * cos(site_angle)
    rise = atan2(height, radial)
    x, y, z = orbit_direction(phase)
    camera = (degrees(atan2(y, x)), degrees(atan2(z, hypot(x, y)) + rise), hypot(radial, height))
    return camera, site_angle - rise


class Controls:
    def __init__(self):
        self.camera_sliders = (
            Slider("Azimuth", -180, 180, 26, "°", 82),
            Slider("Elevation", -82, 82, 12, "°", 127),
            Slider("Distance", 22, 140, 52, " M", 172),
        )
        self.look_sliders = (
            Slider("Look left / right", -180, 180, 0, "°", 82),
            Slider("Look up / down", -90, 90, 0, "°", 127),
        )
        self.planet_look_sliders = (
            Slider("Look left / right", -180, 180, 0, "°", 82),
            Slider("Look up / down", -90, 90, 0, "°", 127),
        )
        self.altitude = Slider("Altitude", 0, 100, 2, " km", 172)
        self.star_orbit_distance = Slider("Star orbit distance", 26, 100, 36, " M", 108, track=ORBIT_TRACK)
        self.planet_orbit_distance = Slider("Planet orbit distance", 26, 140, 64, " M", 108, track=ORBIT_TRACK)
        self.time_acceleration = Slider("Time acceleration", 0, len(TIME_FACTORS) - 1,
                                        TIME_FACTORS.index(3600), "×", 150,
                                        choices=TIME_FACTORS, track=ORBIT_TRACK)
        self.camera_mode = CameraMode.FREE
        self.show_star = True
        self.star_phase = INITIAL_PHASE
        self.planet_phase = INITIAL_PLANET_PHASE
        self.disk_time = 0.0
        self.show_disk = True
        self.show_atmosphere = True
        self.ui_visible = True
        self.reveal_visible = False
        self.window = pygame.Window.from_display_module()
        self.active = None
        self.focus = None
        self.surface = pygame.Surface(PANEL_SIZE)
        self.title_font = pygame.font.SysFont("segoeui", 22, bold=True)
        self.label_font = pygame.font.SysFont("segoeui", 16, bold=True)
        self.body_font = pygame.font.SysFont("segoeui", 15)
        self.small_font = pygame.font.SysFont("segoeui", 13)

    @property
    def on_star(self):
        return self.camera_mode is CameraMode.STAR

    @property
    def on_planet(self):
        return self.camera_mode is CameraMode.ATMOSPHERE

    @property
    def view_sliders(self):
        if self.on_planet:
            return (*self.planet_look_sliders, self.altitude)
        return self.look_sliders if self.on_star else self.camera_sliders

    @property
    def orbit_distance(self):
        return self.planet_orbit_distance if self.on_planet else self.star_orbit_distance

    @property
    def orbit_sliders(self):
        return (self.orbit_distance, self.time_acceleration)

    @property
    def active_sliders(self):
        return (*self.view_sliders, *self.orbit_sliders)

    @property
    def look_angles(self):
        if self.camera_mode is CameraMode.FREE:
            return (0, 0)
        yaw, pitch = self.view_sliders[:2]
        return (yaw.value, pitch.value)

    @property
    def star_view(self):
        arm = STAR_RADIUS + STAR_CAMERA_HEIGHT
        camera, pitch = mounted_camera(self.star_phase, self.star_orbit_distance.value, arm,
                                       STAR_CAMERA_SITE_ANGLE)
        # The local center components use up and forward, with zero right offset.
        return camera, (-arm * cos(pitch), -arm * sin(pitch))

    @property
    def planet_view(self):
        altitude_km = max(self.altitude.value, PLANET_EYE_HEIGHT_KM)
        arm = (PLANET_RADIUS_KM + altitude_km) / GRAVITATIONAL_LENGTH_KM
        camera, pitch = mounted_camera(self.planet_phase, self.planet_orbit_distance.value, arm,
                                       PLANET_SITE_ANGLE)
        return camera, (cos(pitch), sin(pitch), altitude_km)

    @property
    def camera(self):
        if self.on_star:
            return self.star_view[0]
        if self.on_planet:
            return self.planet_view[0]
        return tuple(slider.value for slider in self.camera_sliders)

    @property
    def star_position(self):
        if not self.show_star:
            return None
        return tuple(self.star_orbit_distance.value * direction for direction in orbit_direction(self.star_phase))

    @property
    def orbit_period(self):
        return circular_orbit_period(self.orbit_distance.value)

    @property
    def disk_animation(self):
        generation, age = divmod(self.disk_time, DISK_PATTERN_LIFETIME)
        previous = (generation - 1) % DISK_PATTERN_COUNT
        exposure = FRAME_INTERVAL * self.time_acceleration.setting / GRAVITATIONAL_TIME
        return (age, previous, generation, exposure)

    def advance_time(self, elapsed):
        simulated_seconds = elapsed * self.time_acceleration.setting
        disk_cycle = DISK_PATTERN_LIFETIME * DISK_PATTERN_COUNT
        self.disk_time = (self.disk_time + simulated_seconds / GRAVITATIONAL_TIME) % disk_cycle
        if self.show_star:
            turns = simulated_seconds / circular_orbit_period(self.star_orbit_distance.value)
            self.star_phase = (self.star_phase + tau * turns) % tau
        planet_turns = simulated_seconds / circular_orbit_period(self.planet_orbit_distance.value)
        self.planet_phase = (self.planet_phase + tau * planet_turns) % tau

    def select_camera(self, mode):
        self.camera_mode = mode
        if self.on_star:
            self.show_star = True
        self.active = self.focus = None

    def set_ui_visible(self, visible):
        self.ui_visible = visible
        self.reveal_visible = False
        self.active = self.focus = None

    def toggle_fullscreen(self):
        try:
            if pygame.display.is_fullscreen():
                self.window.set_windowed()
            else:
                self.window.set_fullscreen(desktop=True)
        except pygame.error as error:
            print(f"Could not change full-screen mode. {error}", file=sys.stderr)
            return False
        self.active = self.focus = None
        return True

    @staticmethod
    def in_reveal_zone(position, size):
        x, y = position
        width, height = size
        return 0 <= x < width and max(0, height - REVEAL_ZONE_HEIGHT) <= y < height

    def handle_hidden_ui(self, event, size):
        previous = self.reveal_visible
        if event.type in (pygame.WINDOWLEAVE, pygame.WINDOWFOCUSLOST, pygame.WINDOWMINIMIZED):
            self.reveal_visible = False
        elif event.type in (pygame.MOUSEMOTION, pygame.MOUSEBUTTONDOWN):
            self.reveal_visible = self.in_reveal_zone(event.pos, size)
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and self.reveal_visible:
                if window_layout(size, False).reveal_button.collidepoint(event.pos):
                    self.set_ui_visible(True)
                    return True
        elif event.type in (pygame.WINDOWENTER, pygame.WINDOWRESIZED, pygame.WINDOWSIZECHANGED):
            self.reveal_visible = pygame.mouse.get_focused() and self.in_reveal_zone(pygame.mouse.get_pos(), size)
        return previous != self.reveal_visible

    def handle(self, event, size):
        if event.type == pygame.KEYDOWN and (
            event.key == pygame.K_F11 or (event.key == pygame.K_ESCAPE and pygame.display.is_fullscreen())
        ):
            return self.toggle_fullscreen()
        if event.type == pygame.KEYDOWN and event.key == pygame.K_h:
            self.set_ui_visible(not self.ui_visible)
            if not self.ui_visible and pygame.mouse.get_focused():
                self.reveal_visible = self.in_reveal_zone(pygame.mouse.get_pos(), size)
            return True
        if not self.ui_visible:
            return self.handle_hidden_ui(event, size)
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_TAB:
                direction = -1 if event.mod & pygame.KMOD_SHIFT else 1
                sliders = self.active_sliders
                index = sliders.index(self.focus) if self.focus else (0 if direction < 0 else -1)
                self.focus = sliders[(index + direction) % len(sliders)]
                return True
            if self.focus and event.key in (pygame.K_LEFT, pygame.K_RIGHT):
                self.focus.set_value(self.focus.value + (1 if event.key == pygame.K_RIGHT else -1))
                return True
        if event.type == pygame.MOUSEBUTTONUP and event.button == 1 and self.active:
            self.active = None
            return True
        if event.type not in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEMOTION):
            return False
        dock = window_layout(size, True).dock
        x = (event.pos[0] - dock.x) * PANEL_SIZE[0] / dock.width
        y = (event.pos[1] - dock.y) * PANEL_SIZE[1] / dock.height
        if event.type == pygame.MOUSEMOTION:
            if self.active:
                self.active.drag(x)
                return True
            return False
        if event.button != 1 or not dock.collidepoint(event.pos):
            return False
        if FULLSCREEN_RECT.collidepoint(x, y):
            return self.toggle_fullscreen()
        if HIDE_UI_RECT.collidepoint(x, y):
            self.set_ui_visible(False)
            self.reveal_visible = self.in_reveal_zone(event.pos, size)
            return True
        for slider in self.active_sliders:
            if slider.hit(x, y):
                self.active = self.focus = slider
                slider.drag(x)
                return True
        if STAR_RECT.collidepoint(x, y):
            self.show_star = not self.show_star
            if self.on_star and not self.show_star:
                self.select_camera(CameraMode.FREE)
            return True
        for mode, rect in CAMERA_TABS:
            if rect.collidepoint(x, y):
                self.select_camera(mode)
                return True
        if DISK_RECT.collidepoint(x, y):
            self.show_disk = not self.show_disk
            return True
        if self.on_planet and ATMOSPHERE_RECT.collidepoint(x, y):
            self.show_atmosphere = not self.show_atmosphere
            return True
        if RESET_RECT.collidepoint(x, y):
            reset_sliders = self.planet_look_sliders if self.on_planet else self.view_sliders
            for slider in reset_sliders:
                slider.set_value(slider.default)
            self.focus = self.active = None
            if self.camera_mode is CameraMode.FREE:
                self.show_disk = True
            return True
        return False

    def draw_switch(self, label, rect, enabled):
        y = rect.centery
        draw_text(self.surface, self.label_font, label, (rect.left, y - 9))
        switch_x = rect.right - 34
        pygame.draw.rect(self.surface, ACCENT if enabled else BORDER,
                         (switch_x, y - 8, 34, 17), border_radius=9)
        pygame.draw.circle(self.surface, BACKGROUND if enabled else MUTED,
                           (switch_x + (25 if enabled else 9), y), 6)

    def draw(self):
        panel = self.surface
        panel.fill(BACKGROUND)
        pygame.draw.line(panel, BORDER, (0, 0), (PANEL_SIZE[0], 0))
        pygame.draw.line(panel, BORDER, (24, 45), (1096, 45))
        draw_text(panel, self.title_font, "Schwarzschild", (24, 8))
        mass = f"{BLACK_HOLE_SOLAR_MASSES:,} solar masses"
        draw_text(panel, self.body_font, mass, (583, 13), MUTED)
        pygame.draw.rect(panel, BORDER, FULLSCREEN_RECT, width=1, border_radius=5)
        fullscreen_label = "Exit full screen" if pygame.display.is_fullscreen() else "Full screen"
        draw_centered_label(panel, self.body_font, fullscreen_label, FULLSCREEN_RECT)
        pygame.draw.rect(panel, BORDER, HIDE_UI_RECT, width=1, border_radius=5)
        draw_centered_label(panel, self.body_font, "Hide UI", HIDE_UI_RECT)
        for x in (329, 662, 921):
            pygame.draw.line(panel, BORDER, (x, 56), (x, 196))
        for mode, rect in CAMERA_TABS:
            selected = self.camera_mode is mode
            if selected:
                pygame.draw.rect(panel, "#392d26", rect, border_radius=6)
            pygame.draw.rect(panel, ACCENT if selected else BORDER, rect, width=1, border_radius=6)
            draw_centered_label(panel, self.body_font, mode.value, rect, ACCENT if selected else TEXT)

        for slider in self.view_sliders:
            slider.draw(panel, self.label_font, slider is self.focus)
        if self.on_star:
            draw_text(panel, self.small_font, "0° faces the black hole", (24, 150), MUTED)
        self.draw_switch("Orbiting star", STAR_RECT, self.show_star)
        for slider in self.orbit_sliders:
            slider.draw(panel, self.label_font, slider is self.focus)

        period = self.orbit_period
        period_label = "Planet orbit period" if self.on_planet else "Star orbit period"
        draw_text(panel, self.small_font, period_label, (351, 167), MUTED)
        draw_text(panel, self.small_font, format_duration(period), (640, 167), align_right=True)
        draw_text(panel, self.small_font, "One orbit on screen", (351, 186), MUTED)
        draw_text(panel, self.small_font, format_duration(period / self.time_acceleration.setting),
                  (640, 186), align_right=True)

        self.draw_switch("Accretion disk", DISK_RECT, self.show_disk)
        if self.on_planet:
            self.draw_switch("Atmospheric scattering", ATMOSPHERE_RECT, self.show_atmosphere)
        pygame.draw.rect(panel, BORDER, RESET_RECT, width=1, border_radius=6)
        reset_label = "Reset camera" if self.camera_mode is CameraMode.FREE else "Center on black hole"
        draw_centered_label(panel, self.label_font, reset_label, RESET_RECT)

        draw_text(panel, self.small_font, "Horizon", (944, 59), MUTED)
        draw_text(panel, self.small_font, "2 M", (1095, 59), align_right=True)
        draw_text(panel, self.small_font, "Photon sphere", (944, 82), MUTED)
        draw_text(panel, self.small_font, "3 M", (1095, 82), align_right=True)
        draw_text(panel, self.small_font, "1 M = GM / c²", (944, 107), MUTED)
        draw_text(panel, self.small_font, "ESO/S. Brunier", (944, 137), MUTED)
        return panel


class Renderer:
    def __init__(self, gl):
        self.gl = gl
        self.scene = gl.program(vertex_shader=VERTEX, fragment_shader=(ROOT / "scene.glsl").read_text())
        present = gl.program(vertex_shader=VERTEX, fragment_shader=PRESENT)
        self.scene_quad = gl.vertex_array(self.scene, [])
        self.present_quad = gl.vertex_array(present, [])

        sky = pygame.image.load(ROOT / "assets" / "milky_way_eso.jpg")
        self.sky = gl.texture(sky.get_size(), 3, pygame.image.tobytes(sky, "RGB"))
        self.sky.repeat_y = False
        heightmap = terrain_heightmap()
        self.terrain = gl.texture((heightmap.shape[1], heightmap.shape[0]), 1, heightmap, dtype="f4")
        self.terrain.repeat_x = self.terrain.repeat_y = False
        self.panel = gl.texture(PANEL_SIZE, 3)
        self.panel.repeat_x = self.panel.repeat_y = False

        button = pygame.Surface(REVEAL_BUTTON_SIZE, pygame.SRCALPHA)
        button_rect = button.get_rect()
        pygame.draw.rect(button, (17, 21, 30, 155), button_rect, border_radius=7)
        pygame.draw.rect(button, (255, 198, 134, 150), button_rect, width=1, border_radius=7)
        button_font = pygame.font.SysFont("segoeui", 16, bold=True)
        draw_centered_label(button, button_font, "Show UI", button_rect)
        self.reveal_button = gl.texture(REVEAL_BUTTON_SIZE, 4, pygame.image.tobytes(button, "RGBA", flipped=True))
        self.reveal_button.repeat_x = self.reveal_button.repeat_y = False
        self.rays = None
        self.target = None
        self.terrain_depth = None
        self.framebuffer = None
        self.rendered_state = None
        self.scene["rays"] = 0
        self.scene["sky"] = 1
        self.scene["terrain_map"] = 2
        self.scene["terrain_bounds"] = (TERRAIN_RADIUS_KM, TERRAIN_HEIGHT_KM,
                                         TERRAIN_CLEARING_KM, maximum_grade(heightmap))
        self.scene["star_radius"] = STAR_RADIUS
        self.scene["planet_radius_km"] = PLANET_RADIUS_KM
        self.scene["disk_pattern_lifetime"] = DISK_PATTERN_LIFETIME
        self.scene["angle_step"] = ANGLE_STEP

    def draw_scene(self, camera, show_disk, view_size, star_position=None, *,
                   disk_animation=None, star_surface_center=None, planet_atmosphere=None,
                   look_angles=(0, 0), show_atmosphere=True, look_basis=None, surface_clip=None):
        azimuth, elevation, distance = camera
        scene_state = (camera, show_disk, view_size, star_position,
                       disk_animation if show_disk else None, star_surface_center, planet_atmosphere,
                       look_angles, show_atmosphere if planet_atmosphere is not None else None,
                       look_basis, surface_clip)
        if self.rendered_state == scene_state:
            return
        if self.rendered_state is None or self.rendered_state[0][2] != distance:
            table = ray_table(distance)
            if self.rays is None:
                self.rays = self.gl.texture((table.shape[1], table.shape[0]), 1, dtype="f4")
                self.rays.repeat_x = self.rays.repeat_y = False
            self.rays.write(table)
            self.scene["distance_m"] = distance
            self.scene["critical_angle"] = shadow_angle(distance)

        width, height = view_size
        scale = min(1.0, 1280 / max(view_size))
        render_size = (max(1, round(width * scale)), max(1, round(height * scale)))
        if (self.target is None or self.target.size != render_size
                or (surface_clip is not None and self.terrain_depth is None)):
            if self.target is not None:
                self.framebuffer.release()
                self.target.release()
            if self.terrain_depth is not None:
                self.terrain_depth.release()
            self.target = self.gl.texture(render_size, 4)
            self.target.repeat_x = self.target.repeat_y = False
            self.terrain_depth = None
            if surface_clip is not None:
                self.terrain_depth = self.gl.depth_texture(render_size)
                self.terrain_depth.compare_func = ""
                self.terrain_depth.filter = moderngl.NEAREST, moderngl.NEAREST
            self.framebuffer = self.gl.framebuffer(color_attachments=[self.target],
                                                   depth_attachment=self.terrain_depth)

        azimuth, elevation = radians(azimuth), radians(elevation)
        self.scene["radial"] = (cos(elevation) * cos(azimuth),
                                cos(elevation) * sin(azimuth), sin(elevation))
        self.scene["right"] = (-sin(azimuth), cos(azimuth), 0.0)
        self.scene["up"] = (-sin(elevation) * cos(azimuth),
                            -sin(elevation) * sin(azimuth), cos(elevation))
        aspect = width / height
        vertical = min(tan(radians(25.0)), 2.4 / max(1.0, aspect))
        self.scene["camera_extent"] = (aspect * vertical, vertical)

        yaw, pitch = map(radians, look_angles)
        cy, sy = cos(yaw), sin(yaw)
        cp, sp = cos(pitch), sin(pitch)
        # Column-major right, up, and forward vectors in the inward-facing local frame.
        self.scene["look_rotation"] = look_basis or (cy, 0.0, -sy, -sy * sp, cp, -cy * sp,
                                                      sy * cp, sp, cy * cp)
        self.scene["surface_clip"] = surface_clip or (0.0, 0.0)
        self.scene["show_disk"] = show_disk
        if show_disk:
            self.scene["disk_animation"] = disk_animation or (0.0, DISK_PATTERN_COUNT - 1, 0.0, 0.0)
        self.scene["show_star"] = star_position is not None
        if star_position is not None:
            self.scene["star_position"] = star_position
        self.scene["show_star_surface"] = star_surface_center is not None
        if star_surface_center is not None:
            self.scene["star_surface_center"] = star_surface_center
        self.scene["show_planet"] = planet_atmosphere is not None
        if planet_atmosphere is not None:
            self.scene["planet_atmosphere"] = planet_atmosphere
            self.scene["show_atmosphere"] = show_atmosphere
            self.terrain.use(2)
        self.rays.use(0)
        self.sky.use(1)
        self.framebuffer.use()
        self.gl.viewport = (0, 0, *render_size)
        if surface_clip is not None:
            self.framebuffer.clear(depth=1.0)
            self.gl.enable(moderngl.DEPTH_TEST)
        self.scene_quad.render(vertices=3)
        if surface_clip is not None:
            self.gl.disable(moderngl.DEPTH_TEST)
        self.rendered_state = scene_state

    def present(self, texture, rect, window_height):
        self.gl.viewport = (rect.x, window_height - rect.bottom, rect.width, rect.height)
        texture.use(0)
        self.present_quad.render(vertices=3)

    def draw(self, controls, size, *, update_panel=True):
        layout = window_layout(size, controls.ui_visible)
        _, height = size
        star_surface_center = planet_atmosphere = None
        if controls.on_star:
            camera, star_surface_center = controls.star_view
        elif controls.on_planet:
            camera, planet_atmosphere = controls.planet_view
        else:
            camera = controls.camera
        visible_star = None if controls.on_star else controls.star_position
        self.draw_scene(camera, controls.show_disk, layout.scene.size, visible_star,
                        disk_animation=controls.disk_animation, star_surface_center=star_surface_center,
                        planet_atmosphere=planet_atmosphere, look_angles=controls.look_angles,
                        show_atmosphere=controls.show_atmosphere)
        self.gl.screen.use()
        if layout.dock is not None:
            self.gl.clear(17 / 255, 21 / 255, 30 / 255, 1.0)
        self.present(self.target, layout.scene, height)
        if layout.dock is not None:
            if update_panel:
                self.panel.write(pygame.image.tobytes(controls.draw(), "RGB", flipped=True))
            self.present(self.panel, layout.dock, height)
        elif controls.reveal_visible:
            self.gl.enable(moderngl.BLEND)
            self.gl.blend_func = (moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA)
            self.present(self.reveal_button, layout.reveal_button, height)
            self.gl.disable(moderngl.BLEND)


def open_window():
    pygame.display.init()
    pygame.font.init()
    pygame.display.set_caption("Schwarzschild Black Hole")
    pygame.display.gl_set_attribute(pygame.GL_CONTEXT_MAJOR_VERSION, 3)
    pygame.display.gl_set_attribute(pygame.GL_CONTEXT_MINOR_VERSION, 3)
    pygame.display.gl_set_attribute(pygame.GL_CONTEXT_PROFILE_MASK, pygame.GL_CONTEXT_PROFILE_CORE)
    desktop_width, desktop_height = pygame.display.get_desktop_sizes()[0]
    window_size = (min(1140, desktop_width - 48), min(690, desktop_height - 90))
    pygame.display.set_mode(window_size, pygame.OPENGL | pygame.DOUBLEBUF | pygame.RESIZABLE)
    return moderngl.create_context(require=330)


def main():
    try:
        gl = open_window()
    except (pygame.error, ValueError) as error:
        raise SystemExit(f"Could not open an OpenGL 3.3 window. {error}") from error

    try:
        controls = Controls()
        renderer = Renderer(gl)
        dirty = True
        visible = True
        last_update = next_frame = perf_counter()
        while True:
            size = pygame.display.get_window_size()
            drawable = visible and size[0] >= 3 and size[1] >= 2
            animating = drawable and (controls.show_star or controls.show_disk or controls.on_planet)
            if drawable:
                now = perf_counter()
                if dirty or (animating and now >= next_frame):
                    renderer.draw(controls, size, update_panel=dirty)
                    pygame.display.flip()
                    next_frame = now + FRAME_INTERVAL
                    dirty = False

            if animating:
                timeout_ms = max(1, ceil((next_frame - perf_counter()) * 1000))
                event = pygame.event.wait(timeout_ms)
            else:
                event = pygame.event.wait()

            now = perf_counter()
            controls.advance_time(now - last_update)
            last_update = now
            for event in (event, *pygame.event.get()):
                if event.type == pygame.QUIT or (
                    event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE
                    and not pygame.display.is_fullscreen()
                ):
                    return
                if event.type == pygame.WINDOWMINIMIZED:
                    visible = False
                if event.type == pygame.WINDOWRESTORED:
                    visible = True
                    dirty = True
                if event.type in (pygame.WINDOWEXPOSED, pygame.WINDOWRESIZED, pygame.WINDOWSIZECHANGED):
                    dirty = True
                    size = pygame.display.get_window_size()
                if size[0] >= 3 and size[1] >= 2:
                    dirty |= controls.handle(event, size)
    finally:
        pygame.quit()


if __name__ == "__main__":
    main()
