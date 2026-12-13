# Black hole simulator progress

Status recorded on 2026-12-12. The project is a Python and OpenGL desktop viewer for a non-rotating Schwarzschild black hole. It runs offline using textures in `assets`.

**Paused on 2026-12-12.** Development is moving to a separate Unreal Engine 5 C++ project, **OrbitalFleet**, for larger scenes and more objects. This repository stays as a working prototype and a reference for the ray solver, the lensing shader, and the fleet battle logic. The ground anti-air scene and the player-command version from [the design notes](docs/design_idea/fleet_battle.txt) were not started here.

Verified on 2026-12-12 on two machines from a fresh setup: Windows 11 with Intel UHD Graphics 620 (about 37 FPS), and Ubuntu 22.04 with an NVIDIA RTX 3080 (about 60 FPS, frame-capped). On Linux, run the apps with `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

## Shipped features

- **Free camera** orbits the black hole with azimuth, elevation, and distance controls. The renderer bends light from the ESO Milky Way panorama around the black hole.
- **On star** follows an orbiting star and shows its photosphere in the foreground. The look sliders turn the view independently of the orbit.
- **Atmosphere** follows an Earth-sized planet with its own orbit distance, look controls, and a 0–100 km altitude slider. The planet has a mountain range around the viewing valley. **Atmospheric scattering** lets you compare the same terrain and sky with or without haze.
- **Time acceleration** advances the disk, star, and planet in Schwarzschild coordinate time. The inner disk rotates faster than the outer disk, and Doppler beaming brightens the approaching gas.

- The bottom control dock has a **Hide UI** button. The scene fills the window while the dock is hidden, and a translucent **Show UI** button appears when the pointer approaches the bottom edge. **Full screen** and **F11** switch the existing OpenGL window between desktop full screen and windowed mode.

## Orbital Fleet

The spectator battle runs from a separate launcher. A separate player-command version is planned. [Battlefield logic](docs/battlefield-logic.md)

- **Fleet balance.** Cobalt and Ember default to 18 ships each and share one size slider. You can unlink the sizes. Capital reinforcements warp in, and fighters and bombers launch from the sides of friendly battlecruisers at startup and after losses. Launches wait while a fleet has no operational battlecruiser. The dock reports launches and warp activity.
- **Cameras and placement.** The battle opens in **Surface** view from a mountain valley. The surface camera has look controls, a 0–100 km altitude slider, and an atmosphere toggle. **Orbit** gives an external view. **Battlefield azimuth** and **Battlefield elevation** move both fleets and their effects together. **Distance from viewer** measures from the active camera to the battle center. Adjusting it moves the battle along the sightline. Moving the camera updates the reading.
- **Formation.** Capital ships drift around their assigned positions. The lead battlecruisers start 648 km apart. Fighter and bomber meshes are half their earlier size.
- **Combat.** Capital ships pick enemy capital targets at random and slowly turn their bows, ease into alignment, and fire once aimed. They keep the selected target while lining up the first shot. They use guided missiles against capital ships and strike craft. Battlecruiser beams last three seconds. Destroyer beams fire shorter pulses. Bombers have 100 hull and hold a lock on an enemy capital ship for their blue plasma attacks. They rally around their formation when no enemy capital ships are available. Fighters prioritize bombers and alternate between cannons and missiles. Disabled capital ships drift and roll for about two seconds before a six-second explosion. Their replacements wait one second after the explosion, warp in five times farther out than before, and fly toward the original formation slot.
- **Background viewing.** **U** hides or restores the dock. Moving the pointer to the bottom edge reveals **Show UI**. **F11** toggles desktop full screen, **Space** pauses, and **R** restarts the battle.

## Implementation and model assumptions

- [black_hole.py](black_hole.py) handles camera modes, controls, and the shared simulation clock.
- [geodesics.py](geodesics.py) computes circular-orbit periods and integrates the light-ray table using fourth-order Runge–Kutta. [scene.glsl](scene.glsl) looks up those rays and shades the disk, sky, star, and atmosphere.
- [planet_terrain.py](planet_terrain.py) builds the deterministic elevation map in kilometers. The shader intersects the terrain before integrating the visible air path.
- [fleet_battle.py](fleet_battle.py) launches the spectator view and handles the bottom dock and battlefield placement. [fleet_simulation.py](fleet_simulation.py) advances formations, weapons, ship losses, and reinforcements. [fleet_render.py](fleet_render.py) draws the fleet and reuses the black-hole renderer for the surface terrain, atmosphere, and sky.
- Physical time assumes a black hole mass of 4 million Suns. The star and planet views use locally stationary ray frames. The disk texture, photosphere, terrain, and atmospheric lighting are simplified renderings. [Theory](docs/theory.md) · [Code structure](docs/code-structure.md)

## Run and verify

With the local environment set up, launch either view from the project directory in PowerShell.

```powershell
.\.venv\Scripts\python.exe black_hole.py
.\.venv\Scripts\python.exe fleet_battle.py
```

See the [README](README.md) for setup. Rendering requires OpenGL 3.3.

The solver diagnostic returns a `(302, 2048)` ray table and a `9.33°` shadow radius at a camera distance of `31 M`. Rendering checks on Windows with Intel UHD Graphics 620 covered all three camera tabs, the orbit clock, looking away from the black hole, and switching atmospheric scattering at a fixed altitude. Terrain checks verified mountain silhouettes above the spherical horizon and rendered views at 0, 2, and 100 km. [Solver diagnostic](docs/code-structure.md#check-the-solver-without-opening-a-window)

Fleet OpenGL checks on Intel UHD Graphics 620 covered Surface and Orbit rendering, distance from the active camera, laser width, and capital explosions. The latest two 160-second simulations averaged about 17.6 active ships per side. Both teams retargeted, intercepted bombers, and launched plasma bombs. Both sides lost and replaced battlecruisers and destroyers in both runs.

## Git milestones

| Commit | Milestone |
| --- | --- |
| `b3cc83f` | First published simulator with the three camera modes, orbiting bodies, and planet atmosphere. |
| `873b4e4` | Added the atmospheric scattering switch and planetary mountains. |
| `436630d` | Added the project progress log. |
| `a273828` | Added the bottom dock, UI hiding, and full-screen controls. |
| `ebac6df` | Clamped the orbiting star halo input. |
