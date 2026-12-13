"""ModernGL renderer for the fleet spectator view."""

from dataclasses import dataclass
from io import BytesIO
import json
from math import atan2, cos, exp, hypot, radians, sin, sqrt, tan
from pathlib import Path
import struct

import moderngl
import numpy as np
import pygame

from black_hole import PLANET_EYE_HEIGHT_KM, PLANET_RADIUS_KM, VERTEX, Renderer, window_layout
from fleet_simulation import (
    CANNON, CRUISER, FIGHTER, FLASH_LIFETIME, MAX_FLEET_SIZE, PLASMA,
    SHIP_CLASSES, TEAM_COLORS, unit,
)


ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets" / "fleet"
ORBIT_NEAR = 4.0
SURFACE_NEAR = 0.08
FAR = 24_000.0
PLANET_CENTER = np.array([0.0, -(PLANET_RADIUS_KM + 116.0), 0.0])
WORLD_UP = np.array([0.0, 1.0, 0.0])
SITE_X, SITE_Z = 84.0, 350.0
SITE_UP = np.array([SITE_X, sqrt(PLANET_RADIUS_KM**2 - SITE_X**2 - SITE_Z**2), SITE_Z])
SITE_UP /= PLANET_RADIUS_KM
SITE_EAST = unit(np.cross(SITE_UP, np.array([0.0, 0.0, 1.0])), np.array([1.0, 0.0, 0.0]))
SITE_NORTH = np.cross(SITE_UP, SITE_EAST)
SURFACE_ORIGIN = PLANET_CENTER + PLANET_RADIUS_KM * SITE_UP
BATTLE_RANGE = float(np.linalg.norm(SURFACE_ORIGIN)) + 70.0
BATTLE_EAST = float(-SURFACE_ORIGIN @ SITE_EAST)
BATTLE_NORTH = float(-SURFACE_ORIGIN @ SITE_NORTH)
BATTLE_AZIMUTH = atan2(BATTLE_EAST, BATTLE_NORTH)
BATTLE_ELEVATION = atan2(float(-SURFACE_ORIGIN @ SITE_UP), hypot(BATTLE_EAST, BATTLE_NORTH))
BLACK_HOLE_ANGLE = radians(13.0)
LIGHT = (0.26, 0.83, 0.49)
EXPLOSION_LIGHTS = 4
PLASMA_COLOR = (0.10, 0.52, 1.0)
PLASMA_CORE = (0.51, 0.82, 1.0)
WARM_LIGHT = (1.0, 0.72, 0.41)

BACKGROUND_FRAGMENT = """
#version 330
uniform sampler2D distant_scene;
uniform sampler2D surface_map;
uniform sampler2D surface_depth;
uniform bool surface_view;
uniform vec3 camera_position;
uniform vec3 camera_forward;
uniform vec3 camera_right;
uniform vec3 camera_up;
uniform vec2 extent;
uniform vec3 key_light;
uniform vec4 planet;
uniform vec2 clip_distances;

in vec2 uv;
out vec4 pixel;

const float PI = 3.14159265359;

void main() {
    if (surface_view) {
        pixel = texture(distant_scene, uv);
        gl_FragDepth = texture(surface_depth, uv).r;
        return;
    }

    vec2 screen = (2.0 * uv - 1.0) * extent;
    vec3 ray = normalize(camera_forward + camera_right * screen.x + camera_up * screen.y);
    vec3 relative = camera_position - planet.xyz;
    float along = dot(relative, ray);
    float impact = sqrt(max(0.0, dot(relative, relative) - along * along));
    float altitude = impact - planet.w;
    vec3 sky = texture(distant_scene, uv).rgb * 0.86;
    vec3 air = vec3(0.19, 0.58, 0.93);
    gl_FragDepth = 1.0;

    if (along >= 0.0 || altitude > 95.0) {
        pixel = vec4(sky, 1.0);
        return;
    }

    if (altitude >= 0.0) {
        float limb = exp(-altitude / 16.0) * (1.0 - smoothstep(55.0, 95.0, altitude));
        pixel = vec4(sky * (1.0 - 0.49 * limb) + air * limb * 0.74, 1.0);
        return;
    }

    float travel = -along - sqrt(max(0.0, planet.w * planet.w - impact * impact));
    vec3 normal = normalize(relative + ray * travel);
    vec3 map_normal = vec3(normal.x, 0.52 * normal.y - 0.8542 * normal.z,
                           0.8542 * normal.y + 0.52 * normal.z);
    vec2 map_uv = vec2(0.5 + atan(map_normal.z, map_normal.x) / (2.0 * PI) + 0.035,
                       0.5 - asin(clamp(map_normal.y, -1.0, 1.0)) / PI);
    vec3 ground = texture(surface_map, map_uv).rgb;
    float day = smoothstep(-0.13, 0.84, dot(normal, normalize(key_light)));
    float edge = pow(1.0 - max(0.0, dot(normal, -ray)), 2.4);
    float fog = min(0.56, 0.12 + 0.46 * edge);
    vec3 color = mix(ground * (0.35 + 0.65 * day), air * (0.49 + 0.34 * day), fog);
    color += air * 0.19 * pow(edge, 6.0);
    float depth = max(clip_distances.x, travel * dot(ray, camera_forward));
    float n = clip_distances.x;
    float f = clip_distances.y;
    gl_FragDepth = clamp(f * (depth - n) / ((f - n) * depth), 0.0, 1.0);
    pixel = vec4(color, 1.0);
}
"""

SHIP_VERTEX = """
#version 330
uniform mat4 view_projection;
uniform vec3 battlefield_offset;
uniform float model_size;

in vec3 vertex;
in vec3 normal;
in vec2 mesh_uv;
in vec3 ship_position;
in vec3 ship_heading;
in vec3 ship_color;
in float ship_scale;
in float ship_roll;

out vec3 surface_normal;
out vec3 position_world;
out vec2 uv;
out vec3 team_color;

void main() {
    vec3 nose = normalize(ship_heading);
    vec3 axis = abs(nose.y) > 0.97 ? vec3(0.0, 0.0, 1.0) : vec3(0.0, 1.0, 0.0);
    vec3 wing = normalize(cross(axis, nose));
    vec3 up = cross(nose, wing);
    float c = cos(ship_roll);
    float s = sin(ship_roll);
    mat3 pose = mat3(c * wing + s * up, c * up - s * wing, nose);
    position_world = ship_position + battlefield_offset + pose * vertex * model_size * ship_scale;
    surface_normal = pose * normal;
    uv = mesh_uv;
    team_color = ship_color;
    gl_Position = view_projection * vec4(position_world, 1.0);
}
"""

SHIP_FRAGMENT = """
#version 330
uniform sampler2D paint;
uniform vec3 key_light;
uniform vec3 camera_position;
uniform float surface_air;
uniform vec4 explosion_lights[4];
uniform vec3 explosion_colors[4];

in vec3 surface_normal;
in vec3 position_world;
in vec2 uv;
in vec3 team_color;
out vec4 pixel;

void main() {
    vec3 sample_color = texture(paint, uv).rgb;
    float low = min(sample_color.r, min(sample_color.g, sample_color.b));
    float high = max(sample_color.r, max(sample_color.g, sample_color.b));
    float tint = smoothstep(0.06, 0.36, high - low);
    float value = dot(sample_color, vec3(0.25, 0.63, 0.12));
    vec3 metal = vec3(0.20, 0.26, 0.34) + value * vec3(0.64, 0.72, 0.82);
    vec3 panel = team_color * (0.61 + 0.40 * value);
    vec3 normal = normalize(surface_normal);
    vec3 to_eye = normalize(camera_position - position_world);
    vec3 light = normalize(key_light);
    float diffuse = max(dot(normal, light), 0.0);
    float sheen = pow(max(dot(normal, normalize(light + to_eye)), 0.0), 26.0);
    float rim = pow(1.0 - max(dot(normal, to_eye), 0.0), 3.0);
    vec3 color = mix(metal, panel, 0.23 + 0.70 * tint) * (0.38 + 0.77 * diffuse);
    color += vec3(0.85, 0.90, 1.0) * sheen * 0.23 + team_color * (0.10 + 0.18 * rim);
    for (int i = 0; i < 4; ++i) {
        vec3 offset = explosion_lights[i].xyz - position_world;
        float distance_squared = max(dot(offset, offset), 4.0);
        float facing = max(0.12, dot(normal, offset * inversesqrt(distance_squared)));
        color += explosion_colors[i] * facing * explosion_lights[i].w
                 / (1.0 + 0.00045 * distance_squared);
    }

    float haze = 1.0 - exp(-surface_air * 0.12 / max(0.15, -to_eye.y));
    color = mix(color, vec3(0.25, 0.40, 0.58), haze);
    pixel = vec4(min(color, 1.0), 1.0);
}
"""

LINE_VERTEX = """
#version 330
uniform mat4 view_projection;
uniform vec3 battlefield_offset;
in vec3 position;
in vec4 line_color;
out vec4 color;
void main() {
    gl_Position = view_projection * vec4(position + battlefield_offset, 1.0);
    color = line_color;
}
"""

LINE_FRAGMENT = """
#version 330
in vec4 color;
out vec4 pixel;
void main() {
    pixel = color;
}
"""

LASER_GEOMETRY = """
#version 330
layout(lines) in;
layout(triangle_strip, max_vertices = 4) out;

uniform vec2 viewport_size;
uniform float halo_radius;
in vec4 color[];
flat out vec4 beam_color;
noperspective out float cross_pixels;

void beam_vertex(vec4 position, vec2 offset, float side) {
    beam_color = color[0];
    cross_pixels = side * halo_radius;
    gl_Position = position + vec4(side * offset * position.w, 0.0, 0.0);
    EmitVertex();
}

void main() {
    vec4 start = gl_in[0].gl_Position;
    vec4 end = gl_in[1].gl_Position;
    float near_start = start.z + start.w;
    float near_end = end.z + end.w;
    if (near_start <= 0.0 && near_end <= 0.0) return;
    if (near_start < 0.0) {
        start = mix(start, end, near_start / (near_start - near_end));
    } else if (near_end < 0.0) {
        end = mix(end, start, near_end / (near_end - near_start));
    }

    vec2 along = (end.xy / end.w - start.xy / start.w) * viewport_size;
    float span = length(along);
    if (span < 0.001) return;
    vec2 side = vec2(-along.y, along.x) / span;
    vec2 offset = side * (2.0 * halo_radius) / viewport_size;
    beam_vertex(start, offset, -1.0);
    beam_vertex(start, offset, 1.0);
    beam_vertex(end, offset, -1.0);
    beam_vertex(end, offset, 1.0);
    EndPrimitive();
}
"""

LASER_FRAGMENT = """
#version 330
uniform float halo_radius;
flat in vec4 beam_color;
noperspective in float cross_pixels;
out vec4 pixel;

void main() {
    float r = abs(cross_pixels);
    // The solid core is three pixels wide. The halo falls off outside it.
    float core = 1.0 - smoothstep(1.0, 2.0, r);
    float halo = exp(-0.17 * r * r) * (1.0 - smoothstep(0.72 * halo_radius, halo_radius, r));
    vec3 radiance = mix(beam_color.rgb, vec3(1.0), 0.87 * core);
    float brightness = min(1.0, beam_color.a * (1.15 * core + 0.65 * halo));
    pixel = vec4(radiance, brightness);
}
"""

FLARE_VERTEX = """
#version 330
uniform mat4 view_projection;
uniform vec3 battlefield_offset;
uniform vec3 camera_right;
uniform vec3 camera_up;
in vec3 position;
in float radius;
in vec3 flare_color;
in vec3 attributes;
out vec2 point;
out vec3 color;
flat out vec3 effect;

void main() {
    const vec2 corners[6] = vec2[6](vec2(-1,-1), vec2(1,-1), vec2(1,1),
                                   vec2(-1,-1), vec2(1,1), vec2(-1,1));
    point = corners[gl_VertexID];
    vec3 world = position + battlefield_offset + radius * (camera_right * point.x + camera_up * point.y);
    color = flare_color;
    effect = attributes;
    gl_Position = view_projection * vec4(world, 1.0);
}
"""

FLARE_FRAGMENT = """
#version 330
in vec2 point;
in vec3 color;
flat in vec3 effect;
out vec4 pixel;

void main() {
    float r = length(point);
    if (r > 1.0) discard;
    float fade = 1.0 - smoothstep(0.76, 1.0, r);
    float kind = effect.x;
    float age = clamp(effect.y, 0.0, 1.0);
    float angle = atan(point.y, point.x);
    float light;
    vec3 radiance = color;
    if (kind < 0.5) {
        light = (0.75 * exp(-20.0 * r * r) + 0.32 * exp(-5.2 * r * r)) * effect.z;
        radiance = mix(color, vec3(1.0), 0.72 * exp(-27.0 * r * r));
    } else if (kind < 2.5) {
        float opening = kind < 1.5 ? age : 1.0 - age;
        float radius = 0.13 + 0.58 * opening;
        float ring = exp(-1100.0 * (r - radius) * (r - radius));
        float rays = pow(abs(cos(angle * 2.0)), 34.0) * exp(-2.5 * r);
        light = (0.80 * ring + 0.38 * rays + 0.50 * exp(-10.0 * r * r))
                  * pow(sin(3.14159265 * age), 0.70);
        radiance = mix(color, vec3(0.91, 0.95, 1.0), 0.68 * ring);
    } else if (kind < 3.5 || kind > 4.5) {
        bool plasma = kind > 4.5;
        float pulse = exp(-7.0 * age);
        float core = 4.5 * exp(-24.0 * r * r) * pulse;
        float halo = 0.95 * exp(-5.6 * r * r) * exp(-3.4 * age);
        float ring_radius = 0.16 + 0.72 * age;
        float ring = exp(-275.0 * (r - ring_radius) * (r - ring_radius));
        float ember = pow(max(0.0, sin(17.0 * angle + 8.0 * effect.z)), 24.0);
        float rays = pow(abs(cos(angle * 2.0)), 30.0) * exp(-3.1 * r) * pulse;
        light = core + halo + 0.67 * rays
                + (0.48 * ring + 0.70 * ember * exp(-21.0 * (r - ring_radius) * (r - ring_radius)))
                  * (1.0 - age);
        vec3 edge = plasma ? vec3(0.08, 0.40, 1.0) : vec3(1.0, 0.36, 0.075);
        vec3 center = plasma ? vec3(0.49, 0.80, 1.0) : vec3(1.0, 0.98, 0.92);
        radiance = mix(edge, center, clamp(core * 0.58 + halo * 0.68, 0.0, 1.0));
    } else {
        float lifetime = 1.0 - smoothstep(0.65, 1.0, age);
        float expansion = 1.0 - exp(-3.0 * age);
        float fire_radius = 0.15 + 0.52 * expansion;
        float mottling = 0.82 + 0.18 * sin(11.0 * angle + 11.0 * r + 6.28 * effect.z);
        float fireball = 1.6 * exp(-3.6 * pow(r / fire_radius, 2.0)) * exp(-1.7 * age);
        float white_flash = 3.8 * exp(-9.0 * age - 19.0 * r * r);
        float shock_radius = 0.10 + 0.84 * sqrt(age);
        float shock_distance = r - shock_radius;
        float shock = exp(-480.0 * shock_distance * shock_distance) * (1.0 - age);
        float shards = pow(max(0.0, sin(17.0 * angle + 17.0 * effect.z)), 21.0);
        float debris_radius = 0.10 + expansion * (0.48 + 0.22 * sin(7.0 * angle));
        float debris_distance = r - debris_radius;
        float debris = shards * exp(-68.0 * debris_distance * debris_distance);
        light = lifetime * (white_flash + fireball * mottling + 0.65 * shock + 0.95 * debris);
        radiance = mix(vec3(1.0, 0.32, 0.06), vec3(1.0, 0.98, 0.91),
                       clamp(white_flash * 0.7 + fireball * 0.35, 0.0, 1.0));
    }
    pixel = vec4(radiance, min(1.0, light * fade));
}
"""


@dataclass
class Camera:
    eye: np.ndarray
    forward: np.ndarray
    right: np.ndarray
    up: np.ndarray
    extent: tuple[float, float]
    matrix: np.ndarray


def orbit_camera(angles, size):
    azimuth, elevation, distance = angles
    azimuth, elevation = radians(azimuth), radians(elevation)
    eye = distance * np.array([sin(azimuth) * cos(elevation), sin(elevation),
                              cos(azimuth) * cos(elevation)])
    forward = -eye / distance
    right = unit(np.cross(forward, WORLD_UP), np.array([1.0, 0.0, 0.0]))
    return perspective_camera(eye, forward, right, size, ORBIT_NEAR)


def battlefield_basis(angles):
    """Return the right, up, and forward axes for the battlefield angles."""
    azimuth, elevation = map(radians, angles)
    azimuth += BATTLE_AZIMUTH
    elevation += BATTLE_ELEVATION
    horizontal = cos(azimuth) * SITE_NORTH + sin(azimuth) * SITE_EAST
    direction = cos(elevation) * horizontal + sin(elevation) * SITE_UP
    right = cos(azimuth) * SITE_EAST - sin(azimuth) * SITE_NORTH
    return np.column_stack((right, np.cross(right, direction), direction))


def surface_camera(angles, size):
    yaw, pitch, altitude = angles
    yaw, pitch = radians(yaw), radians(pitch)
    altitude = max(altitude, PLANET_EYE_HEIGHT_KM)
    eye = SURFACE_ORIGIN + altitude * SITE_UP
    horizontal = cos(yaw) * SITE_NORTH + sin(yaw) * SITE_EAST
    forward = cos(pitch) * horizontal + sin(pitch) * SITE_UP
    right = cos(yaw) * SITE_EAST - sin(yaw) * SITE_NORTH
    camera = perspective_camera(eye, forward, right, size, SURFACE_NEAR)

    black_hole = cos(BLACK_HOLE_ANGLE) * SITE_NORTH + sin(BLACK_HOLE_ANGLE) * SITE_UP
    sky_basis = (SITE_EAST, np.cross(SITE_EAST, black_hole), black_hole)
    look_basis = tuple(float(np.dot(axis, basis))
                       for axis in (camera.right, camera.up, camera.forward) for basis in sky_basis)
    atmosphere = (cos(BLACK_HOLE_ANGLE), sin(BLACK_HOLE_ANGLE), altitude)
    return camera, look_basis, atmosphere


def perspective_camera(eye, forward, right, size, near):
    up = np.cross(right, forward)
    aspect = size[0] / size[1]
    vertical = min(tan(radians(25.0)), 2.4 / max(1.0, aspect))
    extent = (vertical * aspect, vertical)
    view = np.eye(4)
    view[:3, :3] = (right, up, -forward)
    view[:3, 3] = -view[:3, :3] @ eye
    projection = np.array([
        [1.0 / extent[0], 0.0, 0.0, 0.0],
        [0.0, 1.0 / extent[1], 0.0, 0.0],
        [0.0, 0.0, -(FAR + near) / (FAR - near), -2.0 * FAR * near / (FAR - near)],
        [0.0, 0.0, -1.0, 0.0],
    ])
    return Camera(eye, forward, right, up, extent, (projection @ view).T.astype("f4").copy())


def load_mesh(path):
    """Read the bundled GLB meshes with their embedded base-color images."""
    data = path.read_bytes()
    if data[:4] != b"glTF":
        raise ValueError(f"Invalid GLB model {path.name}")
    json_size = struct.unpack_from("<I", data, 12)[0]
    model = json.loads(data[20:20 + json_size])
    binary = memoryview(data)[28 + json_size:]
    primitive = model["meshes"][0]["primitives"][0]

    def attribute(index, width, dtype):
        accessor = model["accessors"][index]
        view = model["bufferViews"][accessor["bufferView"]]
        offset = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
        dtype = np.dtype(dtype)
        stride = view.get("byteStride", width * dtype.itemsize)
        return np.ndarray((accessor["count"], width), dtype, binary, offset,
                          (stride, dtype.itemsize))

    attrs = primitive["attributes"]
    position = attribute(attrs["POSITION"], 3, "<f4").copy()
    lower, upper = position.min(axis=0), position.max(axis=0)
    position = (position - (lower + upper) * 0.5) / max(upper - lower)
    normals = attribute(attrs["NORMAL"], 3, "<f4")
    coords = attribute(attrs["TEXCOORD_0"], 2, "<f4")
    vertices = np.column_stack((position, normals, coords)).astype("f4")
    index_component = model["accessors"][primitive["indices"]]["componentType"]
    index_dtype = {5121: "u1", 5123: "<u2", 5125: "<u4"}[index_component]
    indices = attribute(primitive["indices"], 1, index_dtype).copy()
    material = model["materials"][primitive["material"]]["pbrMetallicRoughness"]
    texture = model["textures"][material["baseColorTexture"]["index"]]
    image_view = model["bufferViews"][model["images"][texture["source"]]["bufferView"]]
    start = image_view.get("byteOffset", 0)
    image = pygame.image.load(BytesIO(binary[start:start + image_view["byteLength"]]), "paint.png")
    return vertices, indices, image


class ShipMesh:
    def __init__(self, gl, program, spec):
        vertices, indices, image = load_mesh(ASSETS / spec.model)
        self.vertices = gl.buffer(vertices)
        self.indices = gl.buffer(indices)
        self.instances = gl.buffer(reserve=2 * MAX_FLEET_SIZE * 11 * 4, dynamic=True)
        self.paint = gl.texture(image.get_size(), 3, pygame.image.tobytes(image, "RGB"))
        self.paint.build_mipmaps()
        self.array = gl.vertex_array(program, [
            (self.vertices, "3f 3f 2f", "vertex", "normal", "mesh_uv"),
            (self.instances, "3f 3f 3f 1f 1f/i", "ship_position", "ship_heading", "ship_color",
             "ship_scale", "ship_roll"),
        ], index_buffer=self.indices, index_element_size=indices.dtype.itemsize)

    def draw(self, instances):
        if not instances:
            return
        data = np.asarray(instances, dtype="f4")
        self.instances.write(data)
        self.paint.use(0)
        self.array.render(instances=len(data))


class FleetRenderer:
    def __init__(self, gl):
        self.gl = gl
        self.backdrop = Renderer(gl)
        self.background = gl.program(vertex_shader=VERTEX, fragment_shader=BACKGROUND_FRAGMENT)
        self.background_quad = gl.vertex_array(self.background, [])
        self.background["distant_scene"] = 0
        self.background["surface_map"] = 1
        self.background["surface_depth"] = 2
        self.background["planet"] = (*PLANET_CENTER, PLANET_RADIUS_KM)
        self.background["clip_distances"] = (ORBIT_NEAR, FAR)
        self.background["key_light"] = LIGHT
        earth = pygame.image.load(ASSETS / "blue_marble.png")
        self.planet_surface = gl.texture(earth.get_size(), 3, pygame.image.tobytes(earth, "RGB"))
        self.planet_surface.repeat_y = False

        self.ship_program = gl.program(vertex_shader=SHIP_VERTEX, fragment_shader=SHIP_FRAGMENT)
        self.ship_program["paint"] = 0
        self.ship_program["key_light"] = LIGHT
        self.meshes = [ShipMesh(gl, self.ship_program, spec) for spec in SHIP_CLASSES]
        self.line_program = gl.program(vertex_shader=LINE_VERTEX, fragment_shader=LINE_FRAGMENT)
        self.line_buffer = gl.buffer(reserve=2 * 1024 * 1024, dynamic=True)
        self.lines = gl.vertex_array(self.line_program, [
            (self.line_buffer, "3f 4f", "position", "line_color"),
        ])
        self.laser_program = gl.program(vertex_shader=LINE_VERTEX, geometry_shader=LASER_GEOMETRY,
                                        fragment_shader=LASER_FRAGMENT)
        self.laser_program["halo_radius"] = 4.5
        self.laser_buffer = gl.buffer(reserve=8192, dynamic=True)
        self.lasers = gl.vertex_array(self.laser_program, [
            (self.laser_buffer, "3f 4f", "position", "line_color"),
        ])
        self.flare_program = gl.program(vertex_shader=FLARE_VERTEX, fragment_shader=FLARE_FRAGMENT)
        self.flare_buffer = gl.buffer(reserve=512 * 1024, dynamic=True)
        self.flares = gl.vertex_array(self.flare_program, [
            (self.flare_buffer, "3f 1f 3f 3f/i", "position", "radius", "flare_color", "attributes"),
        ])
        self.color = self.depth = self.framebuffer = None
        self.gl.depth_func = "<="

    def ensure_target(self, size):
        if self.color is not None and self.color.size == size:
            return
        if self.framebuffer is not None:
            self.framebuffer.release()
            self.depth.release()
            self.color.release()
        self.color = self.gl.texture(size, 4)
        self.color.repeat_x = self.color.repeat_y = False
        self.depth = self.gl.depth_renderbuffer(size)
        self.framebuffer = self.gl.framebuffer(color_attachments=[self.color], depth_attachment=self.depth)

    def draw_background(self, camera, controls, view_size, surface):
        if surface is None:
            azimuth, elevation, _ = controls.camera
            sky_look = (azimuth - 9.0, -elevation + 1.0)
            self.backdrop.draw_scene((26, 12, 71), True, view_size, look_angles=sky_look)
        else:
            look_basis, atmosphere = surface
            self.backdrop.draw_scene((26, 12, 71), True, view_size, planet_atmosphere=atmosphere,
                                     look_basis=look_basis, surface_clip=(SURFACE_NEAR, FAR),
                                     show_atmosphere=controls.show_atmosphere)
        self.ensure_target(self.backdrop.target.size)
        self.framebuffer.use()
        self.gl.viewport = (0, 0, *self.color.size)
        self.framebuffer.clear(depth=1.0)
        self.gl.enable(moderngl.DEPTH_TEST)
        self.background["surface_view"] = surface is not None
        if surface is not None:
            self.backdrop.terrain_depth.use(2)
        self.background["camera_position"] = tuple(camera.eye)
        self.background["camera_forward"] = tuple(camera.forward)
        self.background["camera_right"] = tuple(camera.right)
        self.background["camera_up"] = tuple(camera.up)
        self.background["extent"] = camera.extent
        self.backdrop.target.use(0)
        self.planet_surface.use(1)
        self.background_quad.render(vertices=3)

    def draw_battle(self, battle, camera, surface_air, offset):
        offset_uniform = tuple(offset)
        for program in (self.ship_program, self.line_program, self.laser_program, self.flare_program):
            program["battlefield_offset"] = offset_uniform
        groups = [[] for _ in SHIP_CLASSES]
        flares = []
        lines = []
        lasers = []

        def add_line(start, end, color, start_alpha, end_alpha):
            lines.append((*start, *color, start_alpha))
            lines.append((*end, *color, end_alpha))

        for ship in battle.ships:
            spec = SHIP_CLASSES[ship.kind]
            team = TEAM_COLORS[ship.team]
            growth = 1.0 if ship.kind >= FIGHTER else max(0.06, min(1.0, (battle.time - ship.arrival - 0.11) * 3.5))
            groups[ship.kind].append((*ship.position, *ship.heading, *team, growth, 0.0))
            engine = ship.position - ship.heading * (spec.size * growth * 0.44)
            flares.append((*engine, max(1.4, spec.size * 0.14), *team, 0.0, 0.0, 0.86 * growth))

            if ship.kind >= FIGHTER:
                trail = ship.trail
                length = len(trail)
                for index in range(1, length):
                    alpha = 0.56 * index / length
                    add_line(trail[index - 1], trail[index], team, max(0.0, alpha - 0.07), alpha)

        for wreck in battle.wrecks:
            ship = wreck.ship
            spec = SHIP_CLASSES[ship.kind]
            roll = wreck.age * wreck.spin
            groups[ship.kind].append((*ship.position, *ship.heading, *TEAM_COLORS[ship.team], 1.0, roll))
            fire = ship.position - ship.heading * (spec.size * 0.24)
            flicker = 0.73 + 0.23 * sin(19.0 * wreck.age + ship.phase)
            flares.append((*fire, spec.size * 0.30, 1.0, 0.38, 0.08, 0.0, 0.0, flicker))
            for index in range(1, 4):
                spark = fire - ship.velocity * min(wreck.age, index * 0.24) + WORLD_UP * index * 0.8
                flares.append((*spark, spec.size * 0.11, 1.0, 0.57, 0.19, 0.0, 0.0, flicker / index))

        self.ship_program["view_projection"].write(camera.matrix)
        self.ship_program["camera_position"] = tuple(camera.eye)
        self.ship_program["surface_air"] = surface_air

        for beam in battle.beams:
            color = TEAM_COLORS[beam.team]
            age = beam.age / beam.duration
            if beam.kind == CRUISER:
                intensity = min(1.0, max(0.0, beam.duration - beam.age) / 0.35) ** 0.55
                lasers.extend(((*beam.start, *color, intensity), (*beam.end, *color, intensity)))
                flares.append((*beam.end, 9.0, *color, 0.0, 0.0, intensity))
            else:
                intensity = max(0.0, 1.0 - age) ** 0.6
                add_line(beam.start, beam.end, color, 0.85 * intensity, intensity)
                flares.append((*beam.end, 5.8, *color, 0.0, 0.0, intensity))

        for projectile in battle.projectiles:
            age = projectile.age
            progress = age / projectile.duration
            head = projectile.point(progress)
            if projectile.kind == CANNON:
                hot = (1.0, 0.67, 0.26)
                tail = projectile.point(max(0.0, progress - 0.12))
                add_line(tail, head, hot, 0.10, 1.0)
                flares.append((*head, 4.0, *hot, 0.0, 0.0, 1.0))
                if age < 0.15:
                    flares.append((*projectile.start, 7.5, *hot, 0.0, 0.0, 1.0 - age / 0.15))
            elif projectile.kind == PLASMA:
                tail = projectile.point(max(0.0, progress - 0.18))
                add_line(tail, head, PLASMA_COLOR, 0.08, 0.96)
                flares.append((*head, 11.0, *PLASMA_COLOR, 0.0, 0.0, 1.0))
                flares.append((*head, 4.8, *PLASMA_CORE, 0.0, 0.0, 1.0))
            else:
                color = TEAM_COLORS[projectile.team]
                tail = max(0.0, progress - 0.52)
                last = projectile.point(tail)
                for index in range(1, 8):
                    fraction = index / 7
                    point = projectile.point(tail + (progress - tail) * fraction)
                    add_line(last, point, color, 0.73 * (index - 1) / 7, 0.73 * fraction)
                    last = point
                exhaust = projectile.point(max(0.0, progress - 0.035))
                flares.append((*exhaust, 5.8, *color, 0.0, 0.0, 1.0))
                flares.append((*head, 3.4, 1.0, 0.94, 0.72, 0.0, 0.0, 1.0))

        lights = []
        for flash in battle.flashes:
            age = flash.age / FLASH_LIFETIME[flash.kind]
            if flash.kind == "cannon_hit":
                flares.append((*flash.position, flash.radius, 1.0, 0.62, 0.25, 0.0, 0.0, 1.0 - age))
                continue
            kind = {"arrival": 1.0, "departure": 2.0, "explosion": 3.0, "missile_hit": 3.0,
                    "capital_explosion": 4.0, "plasma_hit": 5.0}[flash.kind]
            flares.append((*flash.position, flash.radius, *TEAM_COLORS[flash.team],
                           kind, age, flash.seed))
            if kind >= 3.0:
                if kind == 4.0:
                    power = min(7.5, 0.12 * flash.radius) * (1.0 - age) * exp(-5.2 * age)
                else:
                    power = min(4.8, 0.12 * flash.radius) * exp(-8.0 * age)
                light_color = PLASMA_COLOR if flash.kind == "plasma_hit" else WARM_LIGHT
                lights.append(((*(flash.position + offset), power), light_color))

        lights.sort(key=lambda light: light[0][3], reverse=True)
        active_lights = lights[:EXPLOSION_LIGHTS]
        active_lights.extend([((0.0, 0.0, 0.0, 0.0), WARM_LIGHT)] * (EXPLOSION_LIGHTS - len(active_lights)))
        self.ship_program["explosion_lights"].value = tuple(light[0] for light in active_lights)
        self.ship_program["explosion_colors"].value = tuple(light[1] for light in active_lights)
        for spec, mesh, instances in zip(SHIP_CLASSES, self.meshes, groups):
            self.ship_program["model_size"] = spec.size
            mesh.draw(instances)

        self.gl.enable(moderngl.BLEND)
        self.gl.blend_func = (moderngl.SRC_ALPHA, moderngl.ONE)
        self.framebuffer.depth_mask = False
        if lines:
            vertices = np.asarray(lines, dtype="f4")
            self.line_buffer.write(vertices)
            self.line_program["view_projection"].write(camera.matrix)
            self.lines.render(mode=moderngl.LINES, vertices=len(vertices))
        if lasers:
            vertices = np.asarray(lasers, dtype="f4")
            self.laser_buffer.write(vertices)
            self.laser_program["view_projection"].write(camera.matrix)
            self.laser_program["viewport_size"] = self.color.size
            self.lasers.render(mode=moderngl.LINES, vertices=len(vertices))
        if flares:
            instances = np.asarray(flares, dtype="f4")
            self.flare_buffer.write(instances)
            self.flare_program["view_projection"].write(camera.matrix)
            self.flare_program["camera_right"] = tuple(camera.right)
            self.flare_program["camera_up"] = tuple(camera.up)
            self.flares.render(vertices=6, instances=len(instances))
        self.framebuffer.depth_mask = True
        self.gl.disable(moderngl.BLEND | moderngl.DEPTH_TEST)

    def draw(self, controls, battle, size, fps):
        layout = window_layout(size, controls.ui_visible)
        height = size[1]
        surface = None
        surface_air = 0.0
        if controls.view == "Surface":
            camera, look_basis, atmosphere = surface_camera(controls.camera, layout.scene.size)
            surface = (look_basis, atmosphere)
            if controls.show_atmosphere:
                surface_air = exp(-atmosphere[2] / 8.0)
        else:
            camera = orbit_camera(controls.camera, layout.scene.size)
        self.draw_background(camera, controls, layout.scene.size, surface)
        self.draw_battle(battle, camera, surface_air, controls.place_battlefield(camera))
        self.gl.screen.use()
        self.gl.clear(0.067, 0.082, 0.118, 1.0)
        self.backdrop.present(self.color, layout.scene, height)
        if layout.dock is not None:
            panel = controls.draw(battle, fps)
            self.backdrop.panel.write(pygame.image.tobytes(panel, "RGB", flipped=True))
            self.backdrop.present(self.backdrop.panel, layout.dock, height)
        elif controls.reveal_visible:
            self.gl.enable(moderngl.BLEND)
            self.gl.blend_func = (moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA)
            self.backdrop.present(self.backdrop.reveal_button, layout.reveal_button, height)
            self.gl.disable(moderngl.BLEND)
