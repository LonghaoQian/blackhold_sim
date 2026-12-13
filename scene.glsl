#version 330

uniform sampler2D rays;
uniform sampler2D sky;
uniform vec3 radial;
uniform vec3 right;
uniform vec3 up;
uniform float distance_m;
uniform float critical_angle;
uniform float angle_step;
uniform vec2 camera_extent;
uniform mat3 look_rotation;
uniform bool show_disk;
uniform vec4 disk_animation;  // Pattern age, previous and current indices, exposure in GM/c³.
uniform float disk_pattern_lifetime;
uniform bool show_star;
uniform vec3 star_position;
uniform float star_radius;
uniform bool show_star_surface;
uniform vec2 star_surface_center;
uniform bool show_planet;
uniform bool show_atmosphere;
uniform vec3 planet_atmosphere; // Local up vector's y and z, then altitude in km.
uniform float planet_radius_km;
uniform sampler2D terrain_map;
uniform vec2 surface_clip; // Near and far planes for fleet depth compositing.
uniform vec4 terrain_bounds; // Radius, maximum height, clearing radius, maximum grade.

in vec2 uv;
out vec4 pixel;

const float PI = 3.14159265359;
const float DISK_INNER = 6.0;
const float DISK_OUTER = 20.0;
const float STAR_GLOW_RADIUS = 1.35;

mat2 sky_rotation(float angle) {
    float c = cos(angle);
    float s = sin(angle);
    return mat2(c, s, -s, c);
}

vec3 stars(vec3 direction) {
    // Orient the galactic plane diagonally across the initial camera view.
    direction.xy = sky_rotation(radians(142.0)) * direction.xy;
    direction.yz = sky_rotation(radians(-38.0)) * direction.yz;
    direction = normalize(direction);
    vec2 st = vec2(
        atan(direction.y, direction.x) / (2.0 * PI) + 0.5,
        0.5 - asin(clamp(direction.z, -1.0, 1.0)) / PI
    );
    return 0.90 * pow(textureLod(sky, st, 0.0).rgb, vec3(0.95));
}

float disk_pattern(float azimuth, float r, float index, vec3 amplitudes) {
    float seed = 2.0 * PI * fract(index * 0.618034);
    vec3 phase = vec3(2.0, 5.0, 9.0) * azimuth
               + vec3(0.50, 1.25, 2.10) * r + vec3(1.0, 3.0, 5.0) * seed;
    return dot(amplitudes, sin(phase));
}

vec3 disk_radiance(float r, vec3 direction, float angular_momentum_z) {
    // Circular orbit emitters in Schwarzschild spacetime, seen by a static camera.
    float lapse_camera = sqrt(1.0 - 2.0 / distance_m);
    float omega = 1.0 / (r * sqrt(r));
    float shift = sqrt(1.0 - 3.0 / r) /
                  (lapse_camera * (1.0 + omega * angular_momentum_z));

    float azimuth = atan(direction.y, direction.x);
    float age = disk_animation.x;
    float angular_exposure = omega * disk_animation.w;
    // Suppress fast variations that the display cannot resolve at high time acceleration.
    vec3 motion_filter = 1.0 - smoothstep(vec3(0.45), vec3(PI),
                                          vec3(2.0, 5.0, 9.0) * angular_exposure);
    vec3 amplitudes = vec3(0.23, 0.13, 0.08) * motion_filter;
    // Advect both patterns at the local circular-orbit rate and renew them smoothly.
    float older = disk_pattern(azimuth - omega * (age + disk_pattern_lifetime),
                               r, disk_animation.y, amplitudes);
    float newer = disk_pattern(azimuth - omega * age, r, disk_animation.z, amplitudes);
    float fluctuations = mix(older, newer, smoothstep(0.0, disk_pattern_lifetime, age));
    float ripples = 0.67 + 0.05 * sin(8.5 * r) + fluctuations;
    float edge = smoothstep(DISK_INNER, 7.1, r) *
                 (1.0 - smoothstep(15.0, DISK_OUTER, r));
    float falloff = pow(8.0 / r, 2.65);
    // The specific intensity scales with g³ and integrating over frequency adds a factor g.
    float intensity = 4.4 * edge * ripples * falloff * pow(shift, 4.0);
    float heat = clamp(pow(7.7 / r, 1.25) * shift, 0.0, 1.2);
    vec3 color = mix(vec3(1.0, 0.27, 0.07), vec3(1.0, 0.89, 0.70),
                     smoothstep(0.30, 1.15, heat));
    return pow(1.0 - exp(-intensity * color), vec3(0.71));
}

float inverse_radius_at(float angle, float column, vec2 table_size) {
    float row = (angle / angle_step + 1.5) / table_size.y;
    return textureLod(rays, vec2(column, row), 0.0).r;
}

float star_plane_distance_squared(float angle, vec2 center, float column, vec2 table_size) {
    float inverse_radius = inverse_radius_at(angle, column, table_size);
    vec2 point = vec2(cos(angle), sin(angle)) / max(inverse_radius, 1e-6);
    vec2 offset = point - center;
    return dot(offset, offset);
}

vec3 shade_star(vec3 color, vec3 tangent, float column, vec2 table_size, float limit) {
    // Project the star onto the ray's orbit plane and bound the angles that can hit it.
    float height = dot(star_position, cross(radial, tangent));
    float height_squared = height * height;
    float glow_squared = STAR_GLOW_RADIUS * STAR_GLOW_RADIUS;
    if (height_squared >= glow_squared) {
        return color;
    }

    vec2 center = vec2(dot(star_position, radial), dot(star_position, tangent));
    float angle = mod(atan(center.y, center.x), 2.0 * PI);
    float half_span = asin(sqrt(glow_squared - height_squared) / length(center));
    float nearest_squared = glow_squared;

    // The same direction can be visited on subsequent turns around the black hole.
    for (int lap = -1; lap <= 2; ++lap) {
        float middle = angle + float(lap) * 2.0 * PI;
        float first = max(0.0, middle - half_span);
        float last = min(limit, middle + half_span);
        if (first >= last) {
            continue;
        }

        float start_distance = star_plane_distance_squared(first, center, column, table_size);
        float end_distance = star_plane_distance_squared(last, center, column, table_size);
        // Over this narrow interval the ray is nearly straight at the star's radius.
        // Refine the point of closest approach on the tabulated curve.
        int refinements = first < angle_step ? 12 : 7;
        for (int step = 0; step < refinements; ++step) {
            float left = mix(first, last, 1.0 / 3.0);
            float right_angle = mix(first, last, 2.0 / 3.0);
            if (star_plane_distance_squared(left, center, column, table_size) <
                star_plane_distance_squared(right_angle, center, column, table_size)) {
                last = right_angle;
            } else {
                first = left;
            }
        }
        float middle_distance = star_plane_distance_squared(0.5 * (first + last),
                                                            center, column, table_size);
        float miss_squared = min(middle_distance, min(start_distance, end_distance));
        nearest_squared = min(nearest_squared, height_squared + miss_squared);
    }

    float surface_distance = nearest_squared / (star_radius * star_radius);
    float surface = 1.0 - smoothstep(0.78, 1.0, surface_distance);
    // Rounding can put nearest_squared a few ULPs above glow_squared.  A
    // fractional power of that negative residue becomes NaN and draws a black
    // wedge along the star's orbital plane on some OpenGL drivers.
    float halo_base = max(0.0, 1.0 - nearest_squared / glow_squared);
    float halo = 0.45 * pow(halo_base, 2.5);
    vec3 light = mix(vec3(0.56, 0.78, 1.0), vec3(1.0),
                     1.0 - clamp(surface_distance, 0.0, 1.0));
    return mix(color + halo * vec3(0.29, 0.57, 1.0), light, surface);
}

vec3 trace(vec3 direction) {
    // The local ray's positive z axis points inward from the camera.
    float launch_angle = atan(length(direction.xy), max(abs(direction.z), 1e-8));
    launch_angle = direction.z < 0.0 ? PI - launch_angle : launch_angle;
    vec3 tangent = normalize(right * direction.x + up * direction.y + 1e-8 * right);
    vec2 table_size = vec2(textureSize(rays, 0));
    float half_width = 0.5 * table_size.x;
    bool escaped = launch_angle > critical_angle;

    float column;
    if (escaped) {
        float x = sqrt((launch_angle - critical_angle) / (PI - critical_angle));
        column = half_width + x * (half_width - 1.0);
    } else {
        float x = sqrt(1.0 - launch_angle / critical_angle);
        column = (1.0 - x) * (half_width - 1.0);
    }

    float tx = (column + 0.5) / table_size.x;
    float end_angle = textureLod(rays, vec2(tx, 0.5 / table_size.y), 0.0).r;

    float visible_until = end_angle;
    bool disk_hit = false;
    vec3 color = vec3(0.0);
    if (show_disk) {
        // z(phi) = radial.z cos(phi) + tangent.z sin(phi) becomes zero
        // every pi radians. Visit the disk-plane crossings in light-ray order.
        float crossing = mod(atan(-radial.z, tangent.z), PI);
        if (crossing < 1e-5) {
            crossing += PI;
        }
        float impact = distance_m * sin(launch_angle) / sqrt(1.0 - 2.0 / distance_m);
        float momentum_z = impact * cross(radial, tangent).z;

        for (int index = 0; index < 5 && crossing < end_angle; ++index) {
            float inverse_radius = inverse_radius_at(crossing, tx, table_size);
            if (inverse_radius > 1.0 / DISK_OUTER && inverse_radius < 1.0 / DISK_INNER) {
                vec3 disk_direction = radial * cos(crossing) + tangent * sin(crossing);
                color = disk_radiance(1.0 / inverse_radius, disk_direction, momentum_z);
                visible_until = crossing;
                disk_hit = true;
                break;
            }
            crossing += PI;
        }
    }

    if (!disk_hit && escaped) {
        color = stars(radial * cos(end_angle) + tangent * sin(end_angle));
    }
    if (show_star) {
        color = shade_star(color, tangent, tx, table_size, visible_until);
    }
    return color;
}

float surface_hash(vec3 p) {
    p = fract(p * 0.1031);
    p += dot(p, p.yzx + 19.19);
    return fract((p.x + p.y) * p.z);
}

float surface_noise(vec3 position) {
    vec3 cell = floor(position);
    vec3 f = fract(position);
    vec3 w = f * f * (3.0 - 2.0 * f);
    float lower = mix(
        mix(surface_hash(cell), surface_hash(cell + vec3(1, 0, 0)), w.x),
        mix(surface_hash(cell + vec3(0, 1, 0)), surface_hash(cell + vec3(1, 1, 0)), w.x),
        w.y
    );
    cell.z += 1.0;
    float upper = mix(
        mix(surface_hash(cell), surface_hash(cell + vec3(1, 0, 0)), w.x),
        mix(surface_hash(cell + vec3(0, 1, 0)), surface_hash(cell + vec3(1, 1, 0)), w.x),
        w.y
    );
    return mix(lower, upper, w.z);
}

vec3 shade_star_surface(vec3 direction, vec3 background) {
    // Intersect the nearby photosphere in the inward-facing local frame.
    direction = normalize(direction);
    vec3 center = vec3(0.0, star_surface_center);
    float projection = dot(direction, center);
    float closest_squared = max(dot(center, center) - projection * projection, 0.0);
    float gap = sqrt(closest_squared) - star_radius;
    float pixel_width = max(fwidth(gap), 1e-6);
    float atmosphere_width = 0.006;
    if (projection <= 0.0 || gap > atmosphere_width) {
        return background;
    }

    float glow = 0.48 * (1.0 - smoothstep(0.0, atmosphere_width, gap));
    vec3 rim = mix(background, vec3(0.52, 0.75, 1.0), glow);
    float coverage = 1.0 - smoothstep(-pixel_width, pixel_width, gap);
    if (coverage <= 0.0) {
        return rim;
    }

    float surface_depth = projection - sqrt(max(star_radius * star_radius - closest_squared, 0.0));
    vec3 normal = normalize(surface_depth * direction - center);
    float cells = 0.75 * surface_noise(normal * 58.0) +
                  0.25 * surface_noise(normal * 143.0);
    vec3 surface_color = mix(vec3(0.35, 0.55, 0.82), vec3(0.95, 0.98, 1.0),
                             smoothstep(0.13, 0.87, cells));
    float limb = sqrt(clamp(dot(normal, -direction), 0.0, 1.0));
    surface_color *= mix(0.73, 1.0, limb);
    return mix(rim, surface_color, coverage);
}

float terrain_height(vec2 horizontal_km) {
    return textureLod(terrain_map, 0.5 + horizontal_km / (2.0 * terrain_bounds.x), 0.0).r;
}

float terrain_clearance(float distance_km, float altitude, float observer_radius, float projected,
                        vec2 horizontal_direction) {
    float radial_offset = distance_km * (2.0 * projected + distance_km);
    float radius = sqrt(observer_radius * observer_radius + radial_offset);
    float height = altitude + radial_offset / (radius + observer_radius);
    return height - terrain_height(horizontal_direction * distance_km);
}

float intersect_mountains(float altitude, float observer_radius, float projected,
                          vec2 horizontal_direction, float sphere_distance) {
    float horizontal_speed = length(horizontal_direction);
    if (horizontal_speed < 1e-5) {
        return -1.0;
    }

    float shell_gap = (altitude - terrain_bounds.y) * (observer_radius + planet_radius_km + terrain_bounds.y);
    float discriminant = projected * projected - shell_gap;
    if (discriminant < 0.0 || (shell_gap > 0.0 && projected >= 0.0)) {
        return -1.0;
    }
    float shell_root = sqrt(discriminant);
    float start = terrain_bounds.z / horizontal_speed;
    if (shell_gap > 0.0) {
        start = max(start, shell_gap / (-projected + shell_root));
    }
    float finish = min(terrain_bounds.x / horizontal_speed, -projected + shell_root);
    if (sphere_distance >= 0.0) {
        finish = min(finish, sphere_distance);
    }

    float radial_speed = (abs(projected) + finish) / planet_radius_km;
    float clearance_rate = max(0.05, radial_speed + terrain_bounds.w * horizontal_speed);
    float previous = start;
    float distance_km = start;
    for (int step = 0; step < 88 && distance_km < finish; ++step) {
        float gap = terrain_clearance(distance_km, altitude, observer_radius, projected,
                                      horizontal_direction);
        if (gap <= 0.0) {
            for (int refine = 0; refine < 6; ++refine) {
                float middle = 0.5 * (previous + distance_km);
                if (terrain_clearance(middle, altitude, observer_radius, projected,
                                      horizontal_direction) > 0.0) {
                    previous = middle;
                } else {
                    distance_km = middle;
                }
            }
            return distance_km;
        }
        previous = distance_km;
        distance_km += clamp(gap / clearance_rate, 0.38, 5.0);
    }
    return -1.0;
}

vec3 planet_ground(vec3 point, float distance_km, vec2 horizontal_km, vec3 forward) {
    float areas = surface_noise(point * 0.011 + vec3(3.1, 8.7, 1.9));
    float vegetation = surface_noise(point * 0.09);
    float relief = surface_noise(point * 0.45);
    float detail = surface_noise(point * 9.0) * (1.0 - smoothstep(0.03, 4.0, distance_km));
    float coast = smoothstep(0.29, 0.36, areas + 0.12 * vegetation);
    vec3 ocean = vec3(0.006, 0.029, 0.047);
    vec3 rock = vec3(0.21, 0.125, 0.064);
    vec3 vegetation_color = vec3(0.054, 0.100, 0.039);
    vec3 land = mix(rock, vegetation_color, smoothstep(0.20, 0.76, vegetation));
    land *= 0.58 + 0.70 * relief + 0.33 * detail;
    float elevation = terrain_height(horizontal_km);
    vec3 normal = normalize(point);
    if (elevation > 0.01) {
        float spacing = 2.0 * terrain_bounds.x / float(textureSize(terrain_map, 0).x);
        vec2 east = vec2(spacing, 0.0);
        vec2 north = vec2(0.0, spacing);
        float de = (terrain_height(horizontal_km + east) - terrain_height(horizontal_km - east)) / (2.0 * spacing);
        float dn = (terrain_height(horizontal_km + north) - terrain_height(horizontal_km - north)) / (2.0 * spacing);
        normal = normalize(normal - vec3(de, 0.0, 0.0) - dn * forward);
        vec3 stone = mix(vec3(0.065, 0.075, 0.078), vec3(0.28, 0.22, 0.16), relief);
        float snow = smoothstep(2.75, 4.05, elevation + 0.40 * (vegetation - 0.5));
        snow *= 1.0 - smoothstep(0.58, 1.4, length(vec2(de, dn)));
        vec3 mountain = mix(stone, vec3(0.77, 0.82, 0.85), snow);
        land = mix(land, mountain, smoothstep(0.15, 1.5, elevation));
        coast = max(coast, smoothstep(0.0, 0.3, elevation));
    }
    // The accretion disk illuminates the planet from the direction of the black hole.
    float light = 0.30 + 2.5 * max(normal.z, 0.0);
    return mix(ocean, land, coast) * light;
}

vec3 shade_planet(vec3 direction, float forward_cosine) {
    direction = normalize(direction);
    const float atmosphere_top_km = 120.0;
    const vec2 scale_height_km = vec2(8.0, 1.2);
    const vec3 rayleigh = vec3(0.0058, 0.0135, 0.0331);
    const float mie_scattering = 0.0024;
    const float mie_extinction = 0.0032;
    const int steps = 12;

    float altitude = planet_atmosphere.z;
    float observer_radius = planet_radius_km + altitude;
    vec3 observer = observer_radius * vec3(0.0, planet_atmosphere.xy);
    float projected = dot(observer, direction);
    // Factor the radius differences to retain precision near the surface.
    float ground_gap = altitude * (2.0 * planet_radius_km + altitude);
    float ground_discriminant = projected * projected - ground_gap;
    float sphere_distance = -1.0;
    if (projected < 0.0 && ground_discriminant >= 0.0) {
        sphere_distance = ground_gap / (-projected + sqrt(ground_discriminant));
    }
    vec3 forward = vec3(0.0, -planet_atmosphere.y, planet_atmosphere.x);
    vec2 horizontal_direction = vec2(direction.x, dot(direction, forward));
    float mountain_distance = intersect_mountains(altitude, observer_radius, projected,
                                                  horizontal_direction, sphere_distance);
    float distance_km = mountain_distance >= 0.0 ? mountain_distance : sphere_distance;
    vec3 background;
    if (distance_km >= 0.0) {
        if (surface_clip.x > 0.0) {
            float n = surface_clip.x;
            float f = surface_clip.y;
            float depth = max(n, distance_km * forward_cosine);
            gl_FragDepth = clamp(f * (depth - n) / ((f - n) * depth), 0.0, 1.0);
        }
        background = planet_ground(observer + direction * distance_km, distance_km,
                                   horizontal_direction * distance_km, forward);
        if (!show_atmosphere) {
            return pow(clamp(background, 0.0, 1.0), vec3(1.0 / 2.2));
        }
    } else {
        vec3 sky_color = trace(direction);
        if (!show_atmosphere) {
            return sky_color;
        }
        background = pow(clamp(sky_color, 0.0, 1.0), vec3(2.2));
        float top_gap = (atmosphere_top_km - altitude)
                      * (2.0 * planet_radius_km + atmosphere_top_km + altitude);
        distance_km = sqrt(projected * projected + top_gap) - projected;
    }

    vec2 optical_depth = vec2(0.0);
    vec3 molecular_light = vec3(0.0);
    vec3 aerosol_light = vec3(0.0);
    float start = 0.0;
    for (int step = 0; step < steps; ++step) {
        float fraction = float(step + 1) / float(steps);
        // Denser sampling at the viewer and at the surface on downward rays.
        float end = distance_km * smoothstep(0.0, 1.0, fraction);
        float sample_distance = 0.5 * (start + end);
        vec3 position = observer + direction * sample_distance;
        float radial_distance = length(position);
        float sample_altitude = max(0.0, altitude + sample_distance * (2.0 * projected + sample_distance)
                                                / (radial_distance + observer_radius));
        vec2 density = exp(-sample_altitude / scale_height_km);
        vec2 segment = density * (end - start);
        // Approximate the incoming path length by the local zenith angle.
        float light_zenith = max(position.z / radial_distance, 0.035);
        vec2 light_depth = density * scale_height_km / light_zenith;
        vec2 combined = optical_depth + 0.5 * segment + light_depth;
        vec3 transmission = exp(-(rayleigh * combined.x + mie_extinction * combined.y));
        molecular_light += transmission * segment.x;
        aerosol_light += transmission * segment.y;
        optical_depth += segment;
        start = end;
    }

    float scattering_cosine = direction.z;
    float phase_rayleigh = 3.0 / (16.0 * PI) * (1.0 + scattering_cosine * scattering_cosine);
    const float g = 0.73;
    float phase_mie = (1.0 - g * g) /
                      (4.0 * PI * pow(1.0 + g * g - 2.0 * g * scattering_cosine, 1.5));
    vec3 light = 4.4 * vec3(1.0, 0.93, 0.84)
               * (phase_rayleigh * rayleigh * molecular_light + phase_mie * mie_scattering * aerosol_light);
    vec3 transmission = exp(-(rayleigh * optical_depth.x + mie_extinction * optical_depth.y));
    return pow(clamp(background * transmission + light, 0.0, 1.0), vec3(1.0 / 2.2));
}

void main() {
    vec2 screen = (2.0 * uv - 1.0) * camera_extent;
    vec3 view_ray = vec3(screen, 1.0);
    vec3 direction = look_rotation * view_ray;
    gl_FragDepth = 1.0;
    if (show_planet) {
        pixel = vec4(shade_planet(direction, 1.0 / length(view_ray)), 1.0);
        return;
    }
    vec3 color = trace(direction);
    if (show_star_surface) {
        color = shade_star_surface(direction, color);
    }
    pixel = vec4(color, 1.0);
}
