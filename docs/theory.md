# Schwarzschild black hole theory

The viewer traces light backward from a pinhole camera to find what the camera sees. Each ray can reach the star map, encounter the orbiting star or glowing disk, or fall into the black hole. Rays that curve around the hole can bring light from the far side of the disk into view.

## Einstein's equations and the Schwarzschild metric

Einstein's field equations relate the curvature of spacetime to matter and energy. Outside a spherical mass, the vacuum equations are `Gμν = 0` when the cosmological constant is zero. The viewer starts from their analytic Schwarzschild solution for a static, spherically symmetric geometry. It treats the disk as a light source moving in that fixed geometry. [Reall, Black Holes, chapter 2](https://www.damtp.cam.ac.uk/user/hsr1000/black_holes_lectures_2014.pdf#page=19)

The viewer uses the gravitational radius `r_g = GM_phys / c²` as its length unit. Here `M_phys` is the physical mass. The UI writes the unit as `M`. The coordinate `r` gives the radius of a sphere with area `4πr²` in these units. Its difference between two points generally differs from the proper radial distance between those points. With time also expressed in geometric units, the metric is:

```text
f(r) = 1 − 2/r
ds²  = −f(r) dt² + dr²/f(r) + r²(dθ² + sin²θ dφ²)
```

| Radius | Meaning |
| --- | --- |
| `2 M` | Event horizon. Light inside cannot reach a distant observer. |
| `3 M` | Photon sphere. A photon can circle the hole here, but a small perturbation changes its orbit. |
| `6 M` | Innermost stable circular orbit for massive particles and the inner edge of the modeled disk. |

## The light ray equation

A light ray follows a null geodesic, so `ds² = 0` along its path. Spherical symmetry keeps each ray in a plane through the center. Choose coordinates with that plane at `θ = π/2`, and let `φ = 0` at the camera. Time translation and rotation symmetry give conserved energy magnitude `E` and angular momentum magnitude `L`. For a nonradial ray, the null condition and `dφ/dλ = L/r²` give the following equations, with `λ` an affine parameter:

```text
(dr/dλ)² = E² − L² f(r)/r²

u = 1/r
b = L/E

(du/dφ)² = 1/b² − u²(1 − 2u)
d²u/dφ²  = 3u² − u
```

Using the second-order form lets the solver follow through a turning point, where `du/dφ` passes through zero as the ray bends back out. Bruneton derives the same orbit equation using the horizon as the length unit. His inverse-radius variable is twice the one in this project. [Bruneton, sections 3.2 and 3.3](https://ebruneton.github.io/black_hole_shader/paper.pdf#page=2)

## Camera direction and shadow size

Let `R` be the camera's Schwarzschild radius and `α` a pixel's local angle from the direction straight inward. At each frame the ray solver uses the locally stationary frame at the camera position. Its orthonormal basis gives the impact parameter and initial ray conditions:

```text
q = tan(α)
b = R sin(α) / √f(R)

u(0)  = 1/R
u′(0) = √f(R) cos(α) / (R sin(α))
```

The launch angle runs from `0°` straight inward to `180°` straight outward. Inward rays increase `u` at first, and outward rays decrease it. Turning the camera changes these launch angles while its position stays fixed.

The term `u²(1 − 2u)` peaks at `u = 1/3` with value `1/27`. That gives the critical impact parameter `b_crit = √27 ≈ 5.196 M`. For inward rays launched outside the photon sphere, `b < b_crit` leads to capture and `b > b_crit` allows escape. The apparent shadow radius follows from `sin(α_crit) = b_crit √f(R) / R`. At a camera distance of `31 M`, the shadow's angular **radius** is about **9.33°**. Turn the disk off to see the circular boundary clearly. [Bruneton, section 3.3.1](https://ebruneton.github.io/black_hole_shader/paper.pdf#page=3)

## From a ray to a pixel

- **Sky.** For a ray that reaches `u = 0`, its final orbital angle gives the direction at infinity. The shader converts that direction to longitude and latitude to sample the ESO Milky Way panorama. Neighboring pixels can point in very different directions near the shadow, stretching and wrapping the stars. [ESO/S. Brunier, The Milky Way panorama](https://www.eso.org/public/images/eso0932a/)
- **Disk.** The renderer places a thin, opaque annulus in the `z = 0` plane between `6 M` and `20 M`. It takes the first visible disk crossing along the backward ray. The light-ray equation permits rays from the far side of the disk to arrive above or below the shadow. [Bruneton, section 3.3.3](https://ebruneton.github.io/black_hole_shader/paper.pdf#page=4)
- **Orbiting star.** The viewer moves a small luminous sphere along a tilted circular path. The shader searches for close approaches along each curved ray before its first disk crossing or endpoint, so foreground material and the black hole can hide the star. Each frame uses a single star position for all rays.
- **Shadow.** A ray classified as captured produces a black pixel when it encounters neither the disk nor the orbiting star before capture. The shadow's apparent size comes from the photon capture threshold.

Python integrates the light-ray equation with fourth-order Runge–Kutta at intervals of `0.05 rad` in `φ`. The renderer interpolates between these samples. At the critical orbit, rays can spend arbitrarily long near `r = 3`, so the table caps the integration at `15 rad`. The analytic shadow boundary still sets which pixels are eligible to sample the sky. The [code structure guide](code-structure.md) explains how that table reaches the shader.

## Disk rotation and Doppler beaming

The disk uses the same circular-orbit angular speed as the star, `Ω = r^(-3/2)` in geometric units. The inner gas rotates faster than the outer gas, so features shear as they move. The shader advects a procedural brightness pattern around the black hole and gradually renews it as it winds up. **Time acceleration** scales the elapsed Schwarzschild time for both the disk and star.

The frequency ratio `g = ν_received / ν_emitted` combines gravitational time dilation with the Doppler shift of the rotating gas. For an emitter at radius `r` and a locally stationary camera at radius `R`, the shader evaluates:

```text
g = √(1 − 3/r) / [√(1 − 2/R) × (1 + Ω b_z)]
```

Here `b_z` is the signed ratio of axial angular momentum to energy magnitude for the backward ray. Light emitted by gas moving toward the camera has a larger `g` than light from receding gas at the same radius. The shader uses `g⁴` for bolometric beaming, since the specific intensity scales as `g³` and the frequency interval contributes another factor of `g`. It also uses `g` to shift the displayed palette. The emission pattern and colors are illustrative, and each frame shades the disk at a single simulation time. [Bruneton, section 3.4.2](https://ebruneton.github.io/black_hole_shader/paper.pdf#page=5)

## The star's orbital period

The star follows a circular timelike geodesic inclined `50°` to the disk. In the orbital plane the radial geodesic equation at constant radius `R` balances the `t` and `φ` terms. With `G = c = M_phys = 1`, this gives `(dφ/dt)² = 1/R³`. The period measured in Schwarzschild coordinate time is:

```text
R        = orbital radius in units of GM_phys/c²
t_g      = GM_phys/c³
T_orbit  = 2π t_g R^(3/2)
T_screen = T_orbit / time_acceleration
```

Schwarzschild coordinate time agrees with the clock of a stationary observer infinitely far away. The app assumes a black hole of `4,000,000` solar masses, giving `t_g ≈ 19.70 s`. At `36 M`, one orbit takes about `7 h 26 m`, or `7.43 s` on screen at `3,600×`. The radius slider spans `26–100 M`, keeping the star outside the disk's `20 M` outer edge. [Reall, Black Holes, section 2.3](https://www.damtp.cam.ac.uk/user/hsr1000/black_holes_lectures_2014.pdf#page=20) · [IAU nominal solar mass parameter](https://arxiv.org/abs/1605.09788)

**On star** places the camera just above the photosphere on the side facing the black hole. At zero look angles the black hole sits above the local horizon, with the near edge of the photosphere visible toward the bottom. Turning the camera can bring the surface, the black hole, or the sky behind the observer into view. The foreground uses a local sphere intersection and an illustrative surface texture. The distant scene uses stationary-frame light rays at each successive camera position, an approximation that omits aberration due to the camera's orbital velocity.

## The planet and its atmosphere

**Atmosphere** places the camera above an Earth-sized planet with a radius of 6,371 km. The planet follows its own circular Schwarzschild orbit, with an adjustable radius and the same physical clock as the star and disk. Its viewing site stays on the side facing the black hole. The altitude slider covers 0 to 100 km, with a 2-meter eye height at the surface setting. [NASA Earth fact sheet](https://nssdc.gsfc.nasa.gov/planetary/factsheet/earthfact.html)

The distant black hole, disk, and sky use the same bent light rays as the other camera modes. The renderer then traces the nearby line of sight through a spherical atmosphere. A ray that reaches solid ground stops there. Each ray accumulates extinction and single scattering from air molecules and aerosols, using respective scale heights of 8 km and 1.2 km. The disk’s illumination is approximated as arriving from the direction of the black hole. The terrain includes a procedural mountain heightfield on the spherical planet near the viewing site. The camera starts above a flat valley, so the altitude slider measures height from the local surface. [Bruneton and Neyret, atmospheric scattering](https://diglib.eg.org/items/0af15b7c-795a-4cca-97d3-4cc9b99126e4)
