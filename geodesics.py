"""Schwarzschild light rays and circular orbits."""

from math import asin, pi, sqrt, tan, tau

import numpy as np

RAYS_PER_SIDE = 1024
ANGLE_STEP = 0.05
ANGLE_STEPS = 300
CRITICAL_IMPACT = sqrt(27.0)
BLACK_HOLE_SOLAR_MASSES = 4_000_000
NOMINAL_SOLAR_GM = 1.3271244e20  # IAU nominal solar mass parameter, m³/s².
LIGHT_SPEED = 299_792_458  # m/s.
GRAVITATIONAL_TIME = BLACK_HOLE_SOLAR_MASSES * NOMINAL_SOLAR_GM / LIGHT_SPEED ** 3


def circular_orbit_period(radius):
    """Schwarzschild coordinate period in seconds at radius in GM/c²."""
    return tau * GRAVITATIONAL_TIME * radius ** 1.5


def shadow_angle(distance):
    """The shadow's angular radius for a static observer outside the photon sphere."""
    return asin(CRITICAL_IMPACT * sqrt(1.0 - 2.0 / distance) / distance)


def shadow_slope(distance):
    """Camera-plane radius of the shadow, in units of focal length."""
    return tan(shadow_angle(distance))


def acceleration(u):
    # The stage can extend past the end of a nearly radial ray.
    u = np.clip(u, 0.0, 0.5)
    return u * (3.0 * u - 1.0)


def ray_table(distance):
    """Return the ending angle in row 0 and samples of u = M/r below it.

    The two sets of columns sample captured and escaping rays separately.
    Quadratic spacing concentrates the samples near the photon sphere.
    """
    critical = shadow_angle(distance)
    grid = np.linspace(0.0, 1.0, RAYS_PER_SIDE)
    angles = np.concatenate((
        critical * (1.0 - grid[::-1] ** 2),
        critical + (pi - critical) * grid ** 2,
    ))

    u = np.full_like(angles, 1.0 / distance)
    # Positive du/dphi launches inward. Negative values launch outward.
    sin_angle = np.maximum(np.sin(angles), 1e-7)
    velocity = sqrt(1.0 - 2.0 / distance) * u * np.cos(angles) / sin_angle
    h = ANGLE_STEP
    active = np.ones(u.shape, dtype=bool)
    table = np.empty((ANGLE_STEPS + 2, u.size), dtype=np.float32)
    table[0] = ANGLE_STEPS * h
    table[1] = u

    left, right = 0, u.size
    for step in range(1, ANGLE_STEPS + 1):
        moving = slice(left, right)
        inverse_radius = u[moving]
        speed = velocity[moving]
        still_tracing = active[moving]
        # Fourth-order Runge-Kutta for u'' = 3u² - u, prime denotes d/dphi.
        k1 = acceleration(inverse_radius)
        k2 = acceleration(inverse_radius + h * 0.5 * speed)
        k3 = acceleration(inverse_radius + h * 0.5 * (speed + h * 0.5 * k1))
        k4 = acceleration(inverse_radius + h * (speed + h * 0.5 * k2))
        next_u = inverse_radius + h * (speed + h / 6.0 * (k1 + k2 + k3))
        next_velocity = speed + h / 6.0 * (k1 + 2.0 * (k2 + k3) + k4)

        ended = still_tracing & ((next_u <= 0.0) | (next_u >= 0.5))
        crossed_boundary = ended.any()
        if crossed_boundary:
            edge = np.where(next_u[ended] >= 0.5, 0.5, 0.0)
            fraction = (edge - inverse_radius[ended]) / (next_u[ended] - inverse_radius[ended])
            table[0, left + np.flatnonzero(ended)] = h * (step - 1 + fraction)
        np.copyto(inverse_radius, next_u, where=still_tracing)
        np.copyto(speed, next_velocity, where=still_tracing)
        table[step + 1] = u

        if crossed_boundary:
            still_tracing[ended] = False
            remaining = np.flatnonzero(still_tracing)
            if remaining.size == 0:
                table[step + 2:] = u
                break
            # The longest paths crowd the critical angle in the middle of the table.
            right = left + remaining[-1] + 1
            left += remaining[0]

    return table
