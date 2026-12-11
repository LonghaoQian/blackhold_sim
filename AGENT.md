# Black hole simulator progress

Status recorded on 2026-12-11. The project is a Python and OpenGL desktop viewer for a non-rotating Schwarzschild black hole. It runs offline using textures in `assets`.

## Shipped features

- **Free camera** orbits the black hole with azimuth, elevation, and distance controls. The renderer bends light from the ESO Milky Way panorama around the black hole.
- **On star** follows an orbiting star and shows its photosphere in the foreground. The look sliders turn the view independently of the orbit.
- **Atmosphere** follows an Earth-sized planet with its own orbit distance, look controls, and a 0–100 km altitude slider. The planet has a mountain range around the viewing valley. **Atmospheric scattering** lets you compare the same terrain and sky with or without haze.
- **Time acceleration** advances the disk, star, and planet in Schwarzschild coordinate time. The inner disk rotates faster than the outer disk, and Doppler beaming brightens the approaching gas.

- The bottom control dock has a **Hide UI** button. The scene fills the window while the dock is hidden, and a translucent **Show UI** button appears when the pointer approaches the bottom edge. **Full screen** and **F11** switch the existing OpenGL window between desktop full screen and windowed mode.

## Implementation and model assumptions

- [black_hole.py](black_hole.py) handles camera modes, controls, and the shared simulation clock.
- [geodesics.py](geodesics.py) computes circular-orbit periods and integrates the light-ray table using fourth-order Runge–Kutta. [scene.glsl](scene.glsl) looks up those rays and shades the disk, sky, star, and atmosphere.
- [planet_terrain.py](planet_terrain.py) builds the deterministic elevation map in kilometers. The shader intersects the terrain before integrating the visible air path.
- Physical time assumes a black hole mass of 4 million Suns. The star and planet views use locally stationary ray frames. The disk texture, photosphere, terrain, and atmospheric lighting are simplified renderings. [Theory](docs/theory.md) · [Code structure](docs/code-structure.md)

## Run and verify

With the local environment set up, run this from the project directory in PowerShell.

```powershell
.\.venv\Scripts\python.exe black_hole.py
```

See the [README](README.md) for setup. Rendering requires OpenGL 3.3.

The solver diagnostic returns a `(302, 2048)` ray table and a `9.33°` shadow radius at a camera distance of `31 M`. Rendering checks on Windows with Intel UHD Graphics 620 covered all three camera tabs, the orbit clock, looking away from the black hole, and switching atmospheric scattering at a fixed altitude. Terrain checks verified mountain silhouettes above the spherical horizon and rendered views at 0, 2, and 100 km. [Solver diagnostic](docs/code-structure.md#check-the-solver-without-opening-a-window)

## Git milestones

| Commit | Milestone |
| --- | --- |
| `b3cc83f` | First published simulator with the three camera modes, orbiting bodies, and planet atmosphere. |
| `873b4e4` | Added the atmospheric scattering switch and planetary mountains. |
