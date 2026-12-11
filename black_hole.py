"""Interactive OpenGL viewer for a static Schwarzschild black hole."""

import os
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
PANEL_SIZE = (286, 690)
RESET_RECT = pygame.Rect(24, 532, 238, 35)
PLANET_RESET_RECT = pygame.Rect(24, 570, 238, 35)
DISK_RECT = pygame.Rect(24, 485, 238, 35)
ATMOSPHERE_RECT = pygame.Rect(24, 524, 238, 35)
STAR_RECT = pygame.Rect(24, 288, 238, 34)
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
TRACK_LEFT, TRACK_RIGHT = 31, 255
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
    (CameraMode.FREE, pygame.Rect(24, 96, 82, 30)),
    (CameraMode.STAR, pygame.Rect(112, 96, 61, 30)),
    (CameraMode.ATMOSPHERE, pygame.Rect(179, 96, 83, 30)),
)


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

    @property
    def setting(self):
        return self.choices[self.value] if self.choices else self.value

    def __post_init__(self):
        self.value = self.default

    def set_value(self, value):
        self.value = max(self.minimum, min(self.maximum, value))

    def drag(self, x):
        fraction = (x - TRACK_LEFT) / (TRACK_RIGHT - TRACK_LEFT)
        self.set_value(round(self.minimum + fraction * (self.maximum - self.minimum)))

    def draw(self, panel, font, selected):
        draw_text(panel, font, self.label, (24, self.y - 29))
        draw_text(panel, font, f"{self.setting:,}{self.unit}", (262, self.y - 29),
                  ACCENT, align_right=True)
        x = round(TRACK_LEFT + (TRACK_RIGHT - TRACK_LEFT) *
                  (self.value - self.minimum) / (self.maximum - self.minimum))
        pygame.draw.line(panel, BORDER, (TRACK_LEFT, self.y), (TRACK_RIGHT, self.y), 4)
        pygame.draw.line(panel, ACCENT, (TRACK_LEFT, self.y), (x, self.y), 3)
        if selected:
            pygame.draw.circle(panel, "#554434", (x, self.y), 11)
        pygame.draw.circle(panel, ACCENT, (x, self.y), 6)


def draw_text(surface, font, text, position, color=TEXT, *, align_right=False):
    glyphs = font.render(text, True, color)
    if align_right:
        position = (position[0] - glyphs.get_width(), position[1])
    surface.blit(glyphs, position)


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
            Slider("Azimuth", -180, 180, 26, "°", 166),
            Slider("Elevation", -82, 82, 12, "°", 212),
            Slider("Distance", 22, 140, 52, " M", 258),
        )
        self.look_sliders = (
            Slider("Look left / right", -180, 180, 0, "°", 166),
            Slider("Look up / down", -90, 90, 0, "°", 218),
        )
        self.planet_look_sliders = (
            Slider("Look left / right", -180, 180, 0, "°", 166),
            Slider("Look up / down", -90, 90, 0, "°", 212),
        )
        self.altitude = Slider("Altitude", 0, 100, 2, " km", 258)
        self.star_orbit_distance = Slider("Star orbit distance", 26, 100, 36, " M", 362)
        self.planet_orbit_distance = Slider("Planet orbit distance", 26, 140, 64, " M", 362)
        self.time_acceleration = Slider("Time acceleration", 0, len(TIME_FACTORS) - 1,
                                        TIME_FACTORS.index(3600), "×", 413, choices=TIME_FACTORS)
        self.camera_mode = CameraMode.FREE
        self.show_star = True
        self.star_phase = INITIAL_PHASE
        self.planet_phase = INITIAL_PLANET_PHASE
        self.disk_time = 0.0
        self.show_disk = True
        self.show_atmosphere = True
        self.active = None
        self.focus = None
        self.surface = pygame.Surface(PANEL_SIZE)
        self.title_font = pygame.font.SysFont("segoeui", 28, bold=True)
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
    def reset_rect(self):
        return PLANET_RESET_RECT if self.on_planet else RESET_RECT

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

    def handle(self, event, view_width, panel_width, height):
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
        x = (event.pos[0] - view_width) * PANEL_SIZE[0] / panel_width
        y = event.pos[1] * PANEL_SIZE[1] / height
        if event.type == pygame.MOUSEMOTION:
            if self.active:
                self.active.drag(x)
                return True
            return False
        if event.button != 1:
            return False
        for slider in self.active_sliders:
            if TRACK_LEFT - 12 <= x <= TRACK_RIGHT + 12 and abs(y - slider.y) <= 15:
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
        if self.reset_rect.collidepoint(x, y):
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
        pygame.draw.rect(self.surface, ACCENT if enabled else BORDER,
                         (226, y - 8, 34, 17), border_radius=9)
        pygame.draw.circle(self.surface, BACKGROUND if enabled else MUTED,
                           (251 if enabled else 235, y), 6)

    def draw(self):
        panel = self.surface
        panel.fill(BACKGROUND)
        pygame.draw.line(panel, BORDER, (0, 0), (0, PANEL_SIZE[1]))
        draw_text(panel, self.title_font, "Schwarzschild", (24, 22))
        mass = f"Black hole mass  {BLACK_HOLE_SOLAR_MASSES:,} Suns"
        draw_text(panel, self.body_font, mass, (25, 59), MUTED)
        pygame.draw.line(panel, BORDER, (24, 86), (262, 86))
        for mode, rect in CAMERA_TABS:
            selected = self.camera_mode is mode
            if selected:
                pygame.draw.rect(panel, "#392d26", rect, border_radius=6)
            pygame.draw.rect(panel, ACCENT if selected else BORDER, rect, width=1, border_radius=6)
            label_x = rect.centerx - self.body_font.size(mode.value)[0] // 2
            draw_text(panel, self.body_font, mode.value, (label_x, rect.y + 5), ACCENT if selected else TEXT)

        for slider in self.view_sliders:
            slider.draw(panel, self.label_font, slider is self.focus)
        if self.on_star:
            draw_text(panel, self.small_font, "0° faces the black hole", (24, 245), MUTED)

        pygame.draw.line(panel, BORDER, (24, 274), (262, 274))
        self.draw_switch("Orbiting star", STAR_RECT, self.show_star)
        for slider in self.orbit_sliders:
            slider.draw(panel, self.label_font, slider is self.focus)

        period = self.orbit_period
        period_label = "Planet orbit period" if self.on_planet else "Star orbit period"
        draw_text(panel, self.small_font, period_label, (24, 430), MUTED)
        draw_text(panel, self.small_font, format_duration(period), (262, 430), align_right=True)
        draw_text(panel, self.small_font, "One orbit on screen", (24, 450), MUTED)
        draw_text(panel, self.small_font, format_duration(period / self.time_acceleration.setting),
                  (262, 450), align_right=True)

        pygame.draw.line(panel, BORDER, (24, 477), (262, 477))
        self.draw_switch("Accretion disk", DISK_RECT, self.show_disk)
        if self.on_planet:
            self.draw_switch("Atmospheric scattering", ATMOSPHERE_RECT, self.show_atmosphere)
        pygame.draw.rect(panel, BORDER, self.reset_rect, width=1, border_radius=6)
        reset_label = "Reset camera" if self.camera_mode is CameraMode.FREE else "Center on black hole"
        draw_text(panel, self.label_font, reset_label, (37, self.reset_rect.y + 7))

        pygame.draw.line(panel, BORDER, (24, 620), (262, 620))
        draw_text(panel, self.small_font, "Horizon  2 M", (24, 634), MUTED)
        draw_text(panel, self.small_font, "Photon sphere  3 M", (262, 634), MUTED, align_right=True)
        draw_text(panel, self.small_font, "1 M = GM / c²", (24, 655), MUTED)
        draw_text(panel, self.small_font, "ESO/S. Brunier", (262, 655), MUTED, align_right=True)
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
        self.rays = None
        self.target = None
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
                   look_angles=(0, 0), show_atmosphere=True):
        azimuth, elevation, distance = camera
        scene_state = (camera, show_disk, view_size, star_position,
                       disk_animation if show_disk else None, star_surface_center, planet_atmosphere,
                       look_angles, show_atmosphere if planet_atmosphere is not None else None)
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
        if self.target is None or self.target.size != render_size:
            if self.target is not None:
                self.framebuffer.release()
                self.target.release()
            self.target = self.gl.texture(render_size, 4)
            self.target.repeat_x = self.target.repeat_y = False
            self.framebuffer = self.gl.framebuffer(color_attachments=[self.target])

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
        self.scene["look_rotation"] = (cy, 0.0, -sy, -sy * sp, cp, -cy * sp,
                                       sy * cp, sp, cy * cp)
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
        self.scene_quad.render(vertices=3)
        self.rendered_state = scene_state

    def draw(self, controls, width, height, view_width, *, update_panel=True):
        star_surface_center = planet_atmosphere = None
        if controls.on_star:
            camera, star_surface_center = controls.star_view
        elif controls.on_planet:
            camera, planet_atmosphere = controls.planet_view
        else:
            camera = controls.camera
        visible_star = None if controls.on_star else controls.star_position
        self.draw_scene(camera, controls.show_disk, (view_width, height), visible_star,
                        disk_animation=controls.disk_animation, star_surface_center=star_surface_center,
                        planet_atmosphere=planet_atmosphere, look_angles=controls.look_angles,
                        show_atmosphere=controls.show_atmosphere)
        if update_panel:
            self.panel.write(pygame.image.tobytes(controls.draw(), "RGB", flipped=True))
        self.gl.screen.use()
        self.gl.viewport = (0, 0, view_width, height)
        self.target.use(0)
        self.present_quad.render(vertices=3)
        self.gl.viewport = (view_width, 0, width - view_width, height)
        self.panel.use(0)
        self.present_quad.render(vertices=3)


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
            width, height = pygame.display.get_window_size()
            drawable = visible and width >= 3 and height >= 1
            animating = drawable and (controls.show_star or controls.show_disk or controls.on_planet)
            if drawable:
                panel_width = min(PANEL_SIZE[0], max(1, width // 3))
                view_width = width - panel_width
                now = perf_counter()
                if dirty or (animating and now >= next_frame):
                    renderer.draw(controls, width, height, view_width, update_panel=dirty)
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
                ):
                    return
                if event.type == pygame.WINDOWMINIMIZED:
                    visible = False
                if event.type == pygame.WINDOWRESTORED:
                    visible = True
                    dirty = True
                if event.type in (pygame.WINDOWEXPOSED, pygame.WINDOWRESIZED, pygame.WINDOWSIZECHANGED):
                    dirty = True
                if drawable:
                    dirty |= controls.handle(event, view_width, panel_width, height)
    finally:
        pygame.quit()


if __name__ == "__main__":
    main()
