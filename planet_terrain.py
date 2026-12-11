"""Build the local planetary elevation map in kilometers."""

import numpy as np


TERRAIN_RADIUS_KM = 72.0
TERRAIN_CLEARING_KM = 4.0
TERRAIN_HEIGHT_KM = 5.4
TERRAIN_SIZE = 384


def terrain_heightmap():
    """Return a deterministic mountain landscape with a flat observation site."""
    spacing = 2.0 * TERRAIN_RADIUS_KM / TERRAIN_SIZE
    coordinates = (np.arange(TERRAIN_SIZE) + 0.5) * spacing - TERRAIN_RADIUS_KM
    east, north = np.meshgrid(coordinates, coordinates)
    distance = np.hypot(east, north)

    ridge_line = 25.0 + 3.4 * np.sin(east / 8.3) + 2.5 * np.sin(east / 3.9)
    foothills = 0.84 * np.exp(-((north - ridge_line) / 9.4) ** 2)
    foothills *= 0.78 + 0.22 * np.cos(east / 5.0)
    height = foothills.copy()

    # East, north, summit height, and the two foothill radii, all in kilometers.
    peaks = (
        (-39, 33, 3.5, 13, 11), (-29, 24, 3.0, 10, 9),
        (-19, 23, 4.2, 11, 12), (-11, 18, 3.0, 8, 9),
        (-6, 28, 4.8, 13, 12), (3, 25, 4.0, 9, 11),
        (10, 31, 4.7, 12, 13), (19, 23, 3.4, 11, 10),
        (25, 34, 4.4, 10, 11), (36, 28, 3.1, 13, 11),
        (-22, 43, 4.8, 12, 13), (-1, 45, 4.2, 15, 12), (17, 46, 4.9, 14, 13),
        (-26, 3, 2.4, 10, 12), (24, -4, 2.6, 12, 10),
        (-30, -25, 3.1, 14, 12), (-13, -27, 3.9, 13, 11),
        (4, -31, 4.1, 14, 12), (21, -28, 3.5, 12, 10),
    )
    for x, y, summit, east_radius, north_radius in peaks:
        offset_x = east - x
        offset_y = north - y
        azimuth = np.arctan2(offset_y, offset_x)
        radius = np.hypot(offset_x / east_radius, offset_y / north_radius)
        spurs = 1.0 + 0.16 * np.sin(5 * azimuth + x) + 0.08 * np.sin(9 * azimuth - y)
        profile = np.clip(1.0 - radius / spurs, 0.0, 1.0)
        height = np.maximum(height, summit * profile ** 1.18)

    strata = 0.92 + 0.075 * np.sin(east * 1.75 + north * 0.66)
    strata += 0.048 * np.sin(east * 2.61 - north * 1.08)
    height = height * strata + 0.24 * foothills
    clearing = np.clip((distance - TERRAIN_CLEARING_KM) / 4.0, 0.0, 1.0)
    border = np.clip((TERRAIN_RADIUS_KM - spacing - distance) / 10.0, 0.0, 1.0)
    height *= clearing**2 * (3.0 - 2.0 * clearing) * border**2 * (3.0 - 2.0 * border)
    return np.clip(height, 0.0, TERRAIN_HEIGHT_KM).astype(np.float32)


def maximum_grade(heightmap):
    spacing = 2.0 * TERRAIN_RADIUS_KM / heightmap.shape[0]
    east_grade = np.max(np.abs(np.diff(heightmap, axis=1))) / spacing
    north_grade = np.max(np.abs(np.diff(heightmap, axis=0))) / spacing
    return float(np.hypot(east_grade, north_grade))
