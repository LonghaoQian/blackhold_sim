# Schwarzschild black hole viewer

In **Free camera**, use **Azimuth** and **Elevation** to orbit the black hole and **Distance** to move the camera inward or outward. The **Accretion disk** switch lets you see the shadow and lensed stars on their own. The **Orbit distance** slider sets the star’s radius. The orbit stays outside the disk and its physical period follows from the radius and the assumed black hole mass of 4 million Suns. **Time acceleration** controls the motion of the star, planet, and disk. Gas closer to the black hole rotates faster, and the side moving toward the camera appears brighter through relativistic Doppler beaming. The panel shows the star’s physical and on-screen periods. **On star** puts the camera just above the photosphere. Use **Look left / right** and **Look up / down** to turn from that position. **Center on black hole** resets those angles to 0°. Select **Free camera** to restore the external view.

In **Atmosphere**, use the look sliders to turn above a planet orbiting the black hole. **Altitude** shows your height above the surface in kilometers and ranges from 0 to 100 km. At low altitudes, mountain ridges rise above the horizon. **Planet orbit distance** sets the planet’s circular orbit independently of the star’s orbit. Use **Atmospheric scattering** to toggle haze and extinction at the current altitude. Switch off **Orbiting star** to hide it and pause its motion. Use **Tab** and the arrow keys to adjust the sliders with the keyboard. Press **Esc** to leave full screen or close the window when it is already windowed.

The controls are docked at the bottom. Click **Hide UI** to use the whole window for the scene. Move the pointer near the bottom edge and click the translucent **Show UI** button to bring the dock back. **H** also toggles the dock. Click **Full screen** or press **F11** to switch between windowed and full-screen mode. **F11** also works while the dock is hidden.

## Run on Windows

From this folder, use the included local environment when present.

```powershell
.\.venv\Scripts\python.exe black_hole.py
```

For a fresh setup, install Python 3.12 and uv, then run these commands from this folder.

```powershell
uv venv --python 3.12
uv pip install -r requirements.txt
.\.venv\Scripts\python.exe black_hole.py
```

The window uses OpenGL 3.3. The photographic Milky Way panorama is included in `assets` and the app runs offline.

## Run the fleet battle

```powershell
.\.venv\Scripts\python.exe fleet_battle.py
```

The battle opens in **Surface** view from a mountain valley. Use the look and altitude sliders to watch from ground level or climb up to 100 km. Toggle **Atmosphere** to change the haze, or use **Orbit** for an external view.

**Fleet** links the Cobalt and Ember fleet sizes by default. Unlink them to set each side independently. Battlecruisers launch their fighters and bombers at the start and replace lost strike craft. Launches wait for a battlecruiser to arrive if a fleet loses its last one. Capital ships warp in as reinforcements. The lead battlecruisers start 648 km apart. Capital ships drift near their formation positions as the smaller fighters and bombers maneuver around them. **Battlefield azimuth** and **Battlefield elevation** move the whole battle across the sky. **Distance from viewer** shows the range from the current camera to the center of the battle. Adjust it to bring both fleets and their effects closer or send them farther away. The range updates as you move the camera. Capital ships randomly pick enemy capital ships, then turn their bows to aim before firing their beams. They launch guided missiles at both capital ships and strike craft. Fighters intercept bombers with cannons and missiles. Bombers have 100 hull and keep a capital ship locked for their bright blue plasma attacks. Disabled capital ships drift and roll before exploding. Replacements wait one second after the explosion before warping in. Replacement battlecruisers warp in about 125–192 km behind their formation slots, and destroyers about 67–104 km behind theirs. They fly back into formation.

Use **Hide UI** or **U** for a full-window view. Move the pointer to the bottom edge to reveal **Show UI**. Press **F11** for desktop full screen, **Space** to pause, or **R** to restart the battle.

This spectator scene stages two autonomous fleets above an Earth-like planet. Ship scale is exaggerated for visibility, and the black hole and Milky Way form the distant ray-traced backdrop.

- Four ship models are from **Quaternius**, CC0. [Ultimate Spaceships Pack](https://quaternius.com/packs/ultimatespaceships.html) · [GLB source files](https://github.com/trebeljahr/quaternius-showcase/tree/main/public/glb/spaceships_pack)
- The planet uses Reto Stöckli’s NASA Goddard imagery. [NASA Blue Marble](https://science.nasa.gov/svs/blue-marble-a-seamless-image-mosaic-of-the-earth-wms/)

## Documentation

- [Schwarzschild black hole theory](docs/theory.md) derives the ray equation and explains the shadow and lensed disk.
- [Black hole simulator code structure](docs/code-structure.md) follows camera input through the Python solver and GPU renderer.
- [Orbital Fleet battlefield logic](docs/battlefield-logic.md) explains fleet movement, weapons, replacements, viewer controls, and rendering.


## Light rays

The Schwarzschild metric is the static, spherical vacuum solution to the Einstein field equations. In units of the gravitational radius `GM/c²`, the horizon is at `r = 2`, the unstable circular photon orbit is at `r = 3`, and the innermost stable circular orbit of matter is at `r = 6`. The camera distance is the Schwarzschild radial coordinate in these units.

A ray traced backward from an observer at radius `R` starts with `u = 1/R` and `du/dφ = sqrt(1 − 2/R) cos(α) / (R sin(α))`, where `u = 1/r`, `φ` is the angle in the ray's orbital plane, and `α` is the camera's local angle from the direction toward the black hole. Python integrates the null-geodesic equation `d²u/dφ² = 3u² − u` using fourth-order Runge–Kutta. Rays stop at the horizon or at infinity, with a 15-radian integration limit very close to the critical photon orbit. The GPU uses the ray table to find the first visible disk crossing or the direction on the background sky. Relativistic frequency shifts affect the appearance of the disk. Its emission profile and colors are illustrative.

## Sources

- The 6,000 × 3,000 background photograph is **ESO/S. Brunier**, licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The renderer rotates the panorama, adjusts its brightness, and bends the light rays that sample it. [The Milky Way panorama](https://www.eso.org/public/images/eso0932a/)
- The original `assets/starmap_4k.jpg` texture comes from [NASA Goddard Scientific Visualization Studio, Deep Star Maps](https://science.nasa.gov/svs/deep-star-maps/), by Ernie Wright and Tom Bridgman. [Original 4096 × 2048 JPEG](https://assets.science.nasa.gov/content/dam/science/cds/svs/a000000/a003800/a003895/starmap_4k.jpg).
- [Harvey Reall, Black Holes lecture notes](https://www.damtp.cam.ac.uk/user/hsr1000/black_holes_lectures_2014.pdf), chapter 2, for the Schwarzschild metric and null geodesics.
- [Eric Bruneton, Real-time High-Quality Rendering of Non-Rotating Black Holes](https://arxiv.org/abs/2010.08735), for using planar geodesics and lookup tables in interactive rendering.
