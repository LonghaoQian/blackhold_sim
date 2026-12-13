# Orbital Fleet battlefield logic

Orbital Fleet is a spectator battle between the Cobalt and Ember fleets. Both sides launch ships, select targets, fire weapons, and replace losses while the viewer controls the camera and the position of the scene.

Run it from the project directory in PowerShell.

```powershell
.\.venv\Scripts\python.exe fleet_battle.py
```

## Files and responsibilities

| File | Responsibility |
| --- | --- |
| [fleet_battle.py](../fleet_battle.py) | Opens the window, handles the dock and camera settings, and advances the battle each frame. |
| [fleet_simulation.py](../fleet_simulation.py) | Owns ships, wrecks, formation slots, weapons, effects, targeting, and reinforcement timing. |
| [fleet_render.py](../fleet_render.py) | Builds the viewer camera, draws the planet and sky, and renders ship meshes, trails, beams, and flashes. |
| [black_hole.py](../black_hole.py) and [scene.glsl](../scene.glsl) | Supply the lensed Milky Way backdrop, black hole, and surface terrain and atmosphere. |

## Battlefield position and viewer controls

The simulation uses a local frame in kilometers. The X axis separates the fleets, Y points up, and Z gives the scene depth. The base planet is 6,371 km in radius, with its surface 116 km below the base battlefield origin along Y. Fleet motion uses the authored speeds and steering settings in `SHIP_CLASSES` and `Battle.engage()`.

| Control | Behavior |
| --- | --- |
| **Fleet** | Sets the target roster size from 4 to 60 per side. The sizes start linked at 18 each and can be adjusted independently. Selecting this tab keeps the current view. |
| **Battlefield azimuth** and **Battlefield elevation** | Move both fleets together using angles measured from the surface site. Ship models, trails, shots, and flashes receive the same world-space offset in `FleetRenderer.draw_battle()`. |
| **Distance from viewer** | Shows the distance from the active camera to the battle center. Editing it translates the scene along the camera-to-battle sightline. Camera motion updates the reading in `FleetControls.place_battlefield()`. |
| **Surface** | Opens at ground level in a mountain valley. Look controls rotate the camera, and altitude can rise to 100 km. The **Atmosphere** toggle controls scattering and haze. |
| **Orbit** | Gives an external perspective with independent azimuth, elevation, and camera distance sliders. |

Press **Space** to pause, **R** to restart the battle, **U** to show or hide the dock, or **F11** for full screen. While the dock is hidden, moving the pointer to the bottom edge reveals **Show UI**.

## Formation and movement

`FORMATION` repeats a 20-slot pattern. A default 18-slot fleet has one battlecruiser, four destroyers, nine fighters, and four bombers. The lead battlecruisers start 648 km apart. The initial scene places the capital ships first and fills fighter and bomber slots through launches.

Capital ships have stable formation slots. After joining a slot, they drift around it using slow sine and cosine offsets. A fighter or bomber steers toward its selected target with a looping offset and a pull back toward its own formation. `Battle.engage()` smooths velocity changes and caps the desired speed by ship class.

Fighters and bombers launch from either side of a friendly battlecruiser. The launcher prefers a battlecruiser in the same 20-slot group. A freshly warped cruiser can launch after 0.50 s. A newly launched craft inherits the cruiser’s velocity and flies clear along its departure heading for 0.55 s before it starts combat maneuvers. If a fleet loses its last operational battlecruiser, vacant strike-craft slots wait for a cruiser.

## Ship classes and combat

The sizes are the model scale used by the scene. Reach is the engagement range. The beam damage values below apply over the whole beam, and projectile damage applies on a hit.

| Class | GLB model | Size (km) | Speed (km/s) | Hull | Reach (km) | Base damage |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Battlecruiser | `Executioner.glb` | 52 | 3.8 | 360 | 852 | 18 |
| Destroyer | `Imperial.glb` | 28 | 7 | 165 | 654 | 6.5 |
| Fighter | `Spitfire.glb` | 5.5 | 72 | 30 | 85 | 3 |
| Bomber | `Omen.glb` | 8 | 43 | 100 | 275 | 9 |

- **Battlecruisers and destroyers** randomly select an enemy capital ship within reach and hold that choice while they aim. They turn their bows at up to 12°/s and 18°/s, respectively, and ease into alignment. A beam can start when the muzzle is within 4° of the target. An active beam follows its target from the firing ship’s muzzle. Battlecruiser beams last 3.0 s and destroyer beams last 0.48 s.
- **Capital-ship missiles** use a separate timer and can target any enemy ship in range. After firing, a battlecruiser waits 10–16 s before its next missile, and a destroyer waits 4.5–7.5 s.
- **Fighters** prioritize enemy bombers and alternate between cannon rounds and guided missiles. They seek other opponents when bombers are unavailable.
- **Bombers** choose an enemy capital ship, with nearby candidates more likely to be selected, and keep that lock until the target is lost. They fire blue plasma bombs and circle near their formation when no capital target is available.

Guided missiles adjust their flight toward the target. Cannon rounds and plasma bombs predict an impact point from the target’s motion at launch. A cannon or plasma hit requires the target to be within 72% of its model size from that point at impact. Beam damage accrues over the time the beam is active. `Battle.step()` accumulates damage from both sides and applies it together. A fleet below its target size takes a smaller fraction of incoming damage as its roster falls, giving replacements time to arrive.

## Losses, warp-ins, and returning to formation

```mermaid
flowchart LR
    Active["Capital ship in combat"] --> Wreck["Wreck drifts and rolls for 2.1 s"]
    Wreck --> Explosion["Explosion starts"]
    Explosion --> Wait["Slot held for another 1.0 s"]
    Wait --> Warp["Replacement warps in behind the slot"]
    Warp --> Return["Replacement flies toward the slot"]
    Return --> Active
```

A destroyed capital ship leaves the active roster immediately. Its wreck inherits its motion, rolls and sinks during the tumble, then explodes with a six-second flash, expanding shockwave, and glowing debris. The one-second replacement timer begins when the explosion starts. The formation slot stays reserved throughout the tumble and the wait. A fighter or bomber explodes immediately and its vacancy can be filled by a new carrier launch.

Capital replacements warp in behind their original positions. The rearward offset is about 125–192 km for a battlecruiser and 67–104 km for a destroyer, with additional vertical and lateral variation. The normal approach resumes formation drift once the ship is within 2.5 km of its slot.

`Battle.update_arrivals()` assigns at most one arrival per side per simulation step, serves available capital slots ahead of strike craft, and shortens the reinforcement interval when more slots are open. If both sides have the same vacancy count, the interval is based on the number of available slots. An extra deficit compared with the other fleet speeds up the next arrival further. Surplus ships warp out when a fleet size is reduced. A full fleet periodically rotates out a damaged fighter or bomber and launches a replacement.

## Frame order and rendering

1. The pygame loop reads input and calculates elapsed time, capped at 0.067 s per frame. The battle advances while it is running. The camera and dock can still redraw while it is paused.
2. `Battle.step()` moves wrecks and departing strike craft, then takes position snapshots for target selection. Ships maneuver and fire, and the simulation advances beams and projectiles and applies their hits together.
3. The simulation records losses, checks for arrivals and departures, samples fighter and bomber trails, and expires old effects. The dock shows active ships, losses, launches, warp arrivals, and departures.
4. `FleetRenderer.draw_background()` uses the shared Schwarzschild renderer for the distant black hole and Milky Way. In **Surface**, it also uses the terrain color and depth from the mountain view. In **Orbit**, it shades the spherical planet with the NASA Blue Marble texture and an atmospheric limb.
5. `FleetRenderer.draw_battle()` draws instanced ship meshes with depth testing, then adds trails, weapon beams, and glow. Surface terrain can hide ships and effects behind the horizon. The battlecruiser laser uses a three-pixel core with a wider halo. The four strongest active impact and explosion lights can illuminate nearby hulls. The renderer presents the scene and bottom dock.

See the related [black hole code structure](code-structure.md) and [Schwarzschild theory](theory.md) for the background renderer and ray calculations.

## Check the simulation without a window

Run a seeded battle from the project directory. This prints the active fleet counts, strike-craft launches, and capital warp arrivals after five simulated seconds.

```powershell
@'
from collections import Counter
from fleet_simulation import Battle

battle = Battle(seed=7)
for _ in range(300):
    battle.step(1 / 60)

print(Counter(ship.team for ship in battle.ships))
print(f"{battle.strike_launches} launches, {battle.warp_ins} warp arrivals")
'@ | .\.venv\Scripts\python.exe -B -
```
