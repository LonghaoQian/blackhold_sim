# Black hole simulator code structure

Python handles the camera controls and integrates light rays. OpenGL shades the pixels using the resulting ray table. At a fixed distance, every azimuth and elevation shares the same radial solutions because the Schwarzschild metric is spherically symmetric.

## Project files

| File | Responsibility |
| --- | --- |
| [black_hole.py](../black_hole.py) | Opens the pygame window, handles sliders and camera state, advances the star's orbit, uploads data with ModernGL, and presents the scene and controls. |
| [geodesics.py](../geodesics.py) | Computes the circular orbital period and analytic shadow boundary, and integrates photon trajectories with NumPy. |
| [scene.glsl](../scene.glsl) | Looks up each pixel's trajectory and shades the disk, the orbiting star, the star map, and the shadow. |
| [assets/milky_way_eso.jpg](../assets/milky_way_eso.jpg) | ESO/S. Brunier's photographic Milky Way panorama used for escaping light rays. |
| [planet_terrain.py](../planet_terrain.py) | Generates the local mountain elevation map in kilometers. |
| [requirements.txt](../requirements.txt) | Lists NumPy, pygame-ce, and ModernGL. |
| [README.md](../README.md) | Contains Windows setup and launch commands. |

## A frame from input to display

```mermaid
flowchart LR
    Event["Mouse, keyboard, or window event"] --> Controls["Controls.handle"]
    Timer["Elapsed time"] --> Orbit["Controls.advance_time"]
    Period["geodesics.circular_orbit_period"] --> Orbit
    Orbit --> Renderer
    Controls --> Renderer["Renderer.draw"]
    Renderer --> Scene["Renderer.draw_scene"]
    Scene -->|"Distance changed"| Rays["geodesics.ray_table"]
    Rays -->|"Float texture"| Shader["scene.glsl"]
    Scene -->|"Camera basis, star position, and uniforms"| Shader
    Shader --> Frame["Scene framebuffer"]
    Renderer --> Panel["Controls.draw"]
    Frame --> Window["Window"]
    Panel --> Window
```

`main()` redraws in response to events and schedules animation frames while the disk or star is visible or the camera is following the planet. `Controls.handle()` maps mouse coordinates to the panel, updates the active slider, and handles the star and disk switches and camera reset. The camera state is a tuple of azimuth, elevation, and distance. The free camera defaults to `(26°, 12°, 52 M)`. The star defaults to a radius of `36 M`. `geodesics.circular_orbit_period()` computes its physical period from radius and the modeled black hole mass. `Controls.advance_time()` adds `2π × elapsed_seconds × time_acceleration / orbit_period` to the star’s phase. `Controls.orbit_direction` maps that phase onto a circular orbit tilted `50°` from the disk plane. The same clock advances the disk in units of `GM/c³`. `Controls.disk_animation` supplies the current age and two pattern indices to the shader, which blends between them and advects the emission at the local orbital frequency.

**On star** uses `Controls.star_view` to place the camera just above the photosphere and compute the star’s center in the inward-facing frame. The look sliders rotate the camera independently of that position. `Renderer.draw_scene()` builds the rotation matrix from those angles. The shader uses the rotated ray both for the distant scene and for the local sphere intersection that shades the foreground. The tabs retain their camera settings when you switch between them.

**Atmosphere** uses `Controls.planet_view` and a separate orbital phase and distance. It sends the camera’s height in kilometers and local up direction to `scene.glsl`. `shade_planet()` checks the local mountain elevation map before falling back to the spherical surface. Its terrain hit also sets the atmospheric path length. When atmospheric scattering is enabled, it blends the ground or distant ray-traced image with single scattering and extinction over the visible air path.

`Renderer.draw_scene()` computes the camera's outward radial, right, and up vectors. The view points opposite its outward radial vector and uses a perspective projection. The renderer uploads a new ray table on startup or when the distance changes. Changes to azimuth, elevation, look direction, window size, disk animation, or star position reuse the table at a fixed camera radius. Riding the star likewise reuses the table while the orbit radius stays fixed. When the scene state matches the previous frame, the renderer reuses the scene framebuffer even if the control panel needs a redraw.

`window_layout()` computes the scene viewport, the bottom dock, and the reveal button in window coordinates. `Renderer.draw()` presents the scene above the dock and uploads the control texture when it needs refreshing. With the dock hidden, the scene fills the window. Mouse input near the bottom edge controls a small alpha-blended **Show UI** overlay, and `main()` swaps the window buffers.

## The ray table

`shadow_angle(R)` returns the critical launch angle `α_crit`. `shadow_slope(R)` expresses it as a focal-plane slope for diagnostics. `ray_table(R)` integrates `u = 1/r` as a function of orbital angle `φ` for launch angles from 0 to π radians. The 2,048 sampled angles fall in two ranges, one on each side of `α_crit`, with more samples near the boundary. Keeping the ranges separate keeps texture interpolation on the same side of the capture threshold.

The returned NumPy array has shape `(302, 2048)` and type `float32`. Each column is one launch angle. Row 0 stores the angle where the ray reaches the horizon or escapes, or the angle limit of `15 rad`. Row 1 stores `u` at the camera. Row `j + 1` stores the sample at `φ = j × 0.05 rad` for `j = 0 … 300`. When a ray crosses either boundary between steps, the solver interpolates its ending angle and stops advancing that column.

ModernGL uploads the array as a single-channel texture with width 2,048 and height 302. The shader computes the column coordinate from the launch angle using the inverse of Python's quadratic spacing, then samples the ending angle in row 0. Changes to angle spacing or to the row layout need corresponding changes in both the Python solver and the GLSL lookup.

## What the fragment shader reads

1. `main()` maps the pixel to the camera plane and rotates its viewing ray into the inward-facing frame. Its lateral components give the tangent direction of that ray's orbital plane.
2. `trace()` reconstructs the unit vector from the black hole to the ray at any angle as `radial × cos(φ) + tangent × sin(φ)`. The direction has zero vertical component at crossings of the disk plane, which occur every `π` radians for a ray inclined to that plane.
3. With the disk enabled, `trace()` tests crossings before the ray ends and looks up `u` at each angle. It uses `disk_radiance()` for the first crossing with radius between `6 M` and `20 M`.
4. If no disk is visible along the ray, the shader uses the analytic capture threshold. It returns black on the captured side and calls `stars()` on the escaping side. The final table angle supplies the direction at infinity, or an approximation when integration reaches the angle limit.

5. With the star enabled, `shade_star()` projects the star into the ray’s orbital plane and searches the corresponding angular intervals for the closest point on the ray. The first disk crossing limits this search, so an orbit behind the disk appears occluded. The shader adds a blue-white core and halo for rays that pass close enough to the star.

## Check the solver without opening a window

Run this from the project directory with the local Python environment:

```powershell
.\.venv\Scripts\python.exe -B -c "from math import atan, degrees; from geodesics import ray_table, shadow_slope; print(ray_table(31).shape, round(degrees(atan(shadow_slope(31))), 2))"
```

The expected output is `(302, 2048) 9.33`. The last value is the shadow's angular radius in degrees. To see the rendering counterpart, launch the viewer, select `31 M` in **Free camera**, and toggle off the disk and orbiting star. The shadow stays circular as you orbit at that distance while the lensed sky changes behind it.

See the [theory guide](theory.md) for the derivation of the orbit equation and shadow boundary.
