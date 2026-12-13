"""Autonomous, fictional fleet encounter in a planet-local frame."""

from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass, field
from math import atan2, cos, radians, sin
from random import Random

import numpy as np


MIN_FLEET_SIZE = 4
MAX_FLEET_SIZE = 60
DEFAULT_FLEET_SIZE = 18
FORMATION_SEPARATION = 3.0
TEAM_COLORS = ((0.27, 0.76, 1.0), (1.0, 0.49, 0.24))
DESTROYER_BEAM_LIFETIME = 0.48
CRUISER_BEAM_LIFETIME = 3.0
CAPITAL_TURN_RATES = (radians(12.0), radians(18.0))
AIM_APPROACH_RATE = 1.05
BEAM_AIM_COSINE = cos(radians(4.0))
WRECK_LIFETIME = 2.1
CAPITAL_RESPAWN_DELAY = 1.0
STRIKE_LAUNCH_TIME = 0.55
CARRIER_READY_TIME = 0.50
FORMATION_ARRIVAL_RADIUS = 2.5
CAPITAL_WARP_DISTANCE_SCALE = 5.0
FLASH_LIFETIME = {"arrival": 0.95, "departure": 0.95, "explosion": 1.45,
                  "capital_explosion": 6.0, "cannon_hit": 0.24, "missile_hit": 0.58,
                  "plasma_hit": 0.82}
CANNON, MISSILE, PLASMA = range(3)
PROJECTILE_IMPACTS = {CANNON: ("cannon_hit", 6.2), MISSILE: ("missile_hit", 15.0),
                      PLASMA: ("plasma_hit", 19.0)}


@dataclass(frozen=True)
class ShipClass:
    name: str
    model: str
    size: float
    speed: float
    hull: float
    reach: float
    cooldown: float
    damage: float


CRUISER = 0
DESTROYER = 1
FIGHTER = 2
BOMBER = 3
SHIP_CLASSES = (
    ShipClass("Battlecruiser", "Executioner.glb", 52.0, 3.8, 360.0, 284.0 * FORMATION_SEPARATION, 0.85, 18.0),
    ShipClass("Destroyer", "Imperial.glb", 28.0, 7.0, 165.0, 218.0 * FORMATION_SEPARATION, 1.35, 6.5),
    ShipClass("Fighter", "Spitfire.glb", 5.5, 72.0, 30.0, 85.0, 0.60, 3.0),
    ShipClass("Bomber", "Omen.glb", 8.0, 43.0, 100.0, 275.0, 1.35, 9.0),
)
FORMATION = (CRUISER, DESTROYER, BOMBER, FIGHTER, FIGHTER, DESTROYER, FIGHTER,
             BOMBER, FIGHTER, FIGHTER, DESTROYER, FIGHTER, BOMBER, FIGHTER,
             FIGHTER, DESTROYER, FIGHTER, BOMBER, FIGHTER, FIGHTER)


def unit(vector, fallback):
    length = float(np.linalg.norm(vector))
    return vector / length if length > 1e-6 else fallback


def turn_toward(heading, direction, turn_rate, dt):
    alignment = float(np.dot(heading, direction))
    tangent = direction - alignment * heading
    tangent_length = float(np.linalg.norm(tangent))
    angle = atan2(tangent_length, alignment)
    max_turn = dt * min(turn_rate, AIM_APPROACH_RATE * angle)
    if angle <= max_turn or angle < 1e-6:
        return direction
    if tangent_length < 1e-6:
        axis = np.eye(3)[np.argmin(np.abs(heading))]
        tangent = np.cross(heading, axis)
        tangent_length = float(np.linalg.norm(tangent))
    return cos(max_turn) * heading + sin(max_turn) * (tangent / tangent_length)


@dataclass(eq=False)
class Ship:
    team: int
    kind: int
    slot: int
    position: np.ndarray
    formation: np.ndarray
    heading: np.ndarray
    hull: float
    cooldown: float
    phase: float
    arrival: float
    velocity: np.ndarray = field(default_factory=lambda: np.zeros(3))
    trail: deque = field(default_factory=lambda: deque(maxlen=16))
    next_missile: bool = False
    missile_cooldown: float = 0.0
    attack_target: Ship | None = None
    retarget_at: float | None = None
    joining_formation: bool = False

    @property
    def muzzle(self):
        return self.position + self.heading * (SHIP_CLASSES[self.kind].size * 0.40)


@dataclass
class Wreck:
    ship: Ship
    spin: float
    age: float = 0.0


@dataclass
class Beam:
    start: np.ndarray
    end: np.ndarray
    team: int
    kind: int
    age: float = 0.0
    source: Ship | None = None
    target: Ship | None = None
    damage: float = 0.0

    @property
    def duration(self):
        return CRUISER_BEAM_LIFETIME if self.kind == CRUISER else DESTROYER_BEAM_LIFETIME


@dataclass
class Projectile:
    start: np.ndarray
    end: np.ndarray
    arc: np.ndarray
    target: Ship
    team: int
    kind: int
    damage: float
    duration: float
    age: float = 0.0

    def point(self, fraction):
        return self.start + (self.end - self.start) * fraction + self.arc * (4.0 * fraction * (1.0 - fraction))


@dataclass
class Flash:
    position: np.ndarray
    team: int
    kind: str
    radius: float
    seed: float
    age: float = 0.0


class Battle:
    def __init__(self, limits=(DEFAULT_FLEET_SIZE, DEFAULT_FLEET_SIZE), seed=None):
        self.random = Random(seed)
        self.limits = self.bounded_limits(limits)
        self.ships = []
        self.wrecks = []
        self.capital_respawn_at = {}
        self.beams = []
        self.projectiles = []
        self.flashes = []
        self.losses = [0, 0]
        self.warp_ins = 0
        self.strike_launches = 0
        self.warp_outs = 0
        self.time = 0.0
        self.next_trail = 0.0
        self.next_reinforcement = [0.7, 1.0]
        self.next_retreat = [6.2, 8.1]
        for team, count in enumerate(self.limits):
            for slot in range(count):
                if self.kind_for_slot(slot) < FIGHTER:
                    self.spawn(team, slot, initial=True)

    @staticmethod
    def bounded_limits(limits):
        return tuple(max(MIN_FLEET_SIZE, min(MAX_FLEET_SIZE, int(value))) for value in limits)

    def set_limits(self, limits):
        next_limits = self.bounded_limits(limits)
        for team, limit in enumerate(next_limits):
            if limit < self.limits[team]:
                self.next_retreat[team] = min(self.next_retreat[team], self.time)
        self.limits = next_limits

    @staticmethod
    def kind_for_slot(slot):
        return FORMATION[slot % len(FORMATION)]

    def spawn(self, team, slot, initial=False, carrier=None):
        kind = self.kind_for_slot(slot)
        if kind >= FIGHTER and carrier is None:
            return
        model = SHIP_CLASSES[kind]
        side = -1 if team == 0 else 1
        spread = self.random.uniform
        wave, index = divmod(slot, len(FORMATION))
        if kind == CRUISER:
            formation = np.array([side * (108 + 17 * wave), 9.0 + 8 * wave, 36.0 - 53 * wave])
        elif kind == DESTROYER:
            rank = FORMATION[:index].count(DESTROYER)
            formation = np.array([side * (72 + 32 * wave + 17 * (rank % 2)),
                                  -13.0 + 15 * (rank % 2) + 8 * wave,
                                  -83.0 + 49 * rank + 14 * wave])
        else:
            formation = np.array([side * spread(61, 133), spread(-20, 25), spread(-89, 95)])
        formation[0] *= FORMATION_SEPARATION
        position = formation.copy()
        joining_formation = not initial and kind < FIGHTER
        if joining_formation:
            warp_offset = np.array([side * model.size * spread(0.48, 0.74),
                                    spread(-4.0, 6.0), spread(-10.0, 10.0)])
            position += CAPITAL_WARP_DISTANCE_SCALE * warp_offset
        heading = np.array([-float(side), 0.0, 0.0])
        if carrier is not None:
            up = np.array([0.0, 1.0, 0.0])
            right = unit(np.cross(up, carrier.heading), np.array([0.0, 0.0, 1.0]))
            wing = (1.0 if slot % 2 else -1.0) * right
            size = SHIP_CLASSES[carrier.kind].size
            position = carrier.position + size * (0.10 * carrier.heading + 0.22 * wing - 0.12 * up)
            heading = unit(carrier.heading + 0.46 * wing - 0.10 * up, carrier.heading)

        ship = Ship(team, kind, slot, position, formation, heading, model.hull, spread(0.25, 1.8),
                    spread(0.0, 6.28), self.time - (2.0 if initial else 0.0),
                    joining_formation=joining_formation)
        if carrier is not None:
            ship.velocity = carrier.velocity + 0.76 * model.speed * heading
            self.strike_launches += 1
        ship.next_missile = (team + slot) % 2 == 0
        if kind < FIGHTER:
            ship.missile_cooldown = spread(6.0, 12.0) if kind == CRUISER else spread(3.5, 7.0)
        self.ships.append(ship)
        if not initial and carrier is None:
            self.add_flash(position, team, "arrival", max(15.0, model.size * 0.64))
            self.warp_ins += 1

    def add_flash(self, position, team, kind, radius):
        self.flashes.append(Flash(position.copy(), team, kind, radius, self.random.random()))

    def warp_out(self, ship):
        self.ships.remove(ship)
        self.add_flash(ship.position, ship.team, "departure", max(14.0, SHIP_CLASSES[ship.kind].size * 0.65))
        self.next_reinforcement[ship.team] = self.time + self.random.uniform(0.65, 1.35)
        self.warp_outs += 1

    def update_arrivals(self, fleets):
        deficits = [max(0, limit - len(members)) for limit, members in zip(self.limits, fleets)]
        self.capital_respawn_at = {slot: ready for slot, ready in self.capital_respawn_at.items()
                                   if ready > self.time}
        blocked_slots = {(wreck.ship.team, wreck.ship.slot) for wreck in self.wrecks}
        blocked_slots.update(self.capital_respawn_at)
        for team, members in enumerate(fleets):
            limit = self.limits[team]
            surplus = [ship for ship in members if ship.slot >= limit]
            if surplus and self.time >= self.next_retreat[team]:
                self.warp_out(max(surplus, key=lambda ship: ship.slot))
                self.next_retreat[team] = self.time + 0.20
                continue

            occupied = {ship.slot for ship in members}
            missing = [slot for slot in range(limit) if slot not in occupied and (team, slot) not in blocked_slots]
            if missing and (self.time >= self.next_reinforcement[team] or not members):
                slot = min(missing, key=lambda index: (min(self.kind_for_slot(index), FIGHTER), index))
                carrier = None
                if self.kind_for_slot(slot) >= FIGHTER:
                    carriers = [ship for ship in members
                                if ship.kind == CRUISER and self.time - ship.arrival >= CARRIER_READY_TIME]
                    if not carriers:
                        continue
                    wave = slot // len(FORMATION)
                    carrier = min(carriers, key=lambda ship: abs(wave - ship.slot // len(FORMATION)))
                self.spawn(team, slot, carrier=carrier)
                extra_losses = max(0, deficits[team] - deficits[1 - team])
                urgency = 1.0 + 0.35 * (len(missing) - 1) + 0.25 * extra_losses
                delay = self.random.uniform(0.24, 0.48) / urgency
                self.next_reinforcement[team] = self.time + delay
            elif len(members) >= limit and self.time >= self.next_retreat[team]:
                escorts = [ship for ship in members if ship.kind >= FIGHTER]
                if escorts:
                    self.warp_out(min(escorts, key=lambda ship: ship.hull / SHIP_CLASSES[ship.kind].hull))
                self.next_retreat[team] = self.time + self.random.uniform(6.0, 9.5)

    def launch_projectile(self, ship, target, target_position, distance, damage, kind):
        range_fraction = distance / SHIP_CLASSES[ship.kind].reach
        if kind == MISSILE:
            duration = 0.64 + 0.88 * range_fraction
            arc = np.array([0.0, 11.0 + 0.07 * distance, 13.0 * sin(ship.phase)])
            end = target_position.copy()
        elif kind == PLASMA:
            duration = 0.36 + 0.45 * range_fraction
            arc = np.array([0.0, -7.0 - 0.05 * distance, 0.0])
            end = target_position + target.velocity * duration
        else:
            duration = 0.14 + 0.38 * range_fraction
            arc = np.zeros(3)
            end = target_position + target.velocity * duration
        self.projectiles.append(Projectile(ship.muzzle, end, arc, target, ship.team, kind, damage, duration))

    def update_beams(self, dt, incoming, active):
        visible = []
        for beam in self.beams:
            if beam.source is not None:
                if beam.source not in active:
                    continue
                beam.start = beam.source.muzzle
                if beam.target in active:
                    beam.end = beam.target.position.copy()
                    exposure = min(dt, beam.duration - beam.age)
                    incoming[beam.target] += beam.damage * exposure / beam.duration
            beam.age += dt
            if beam.age < beam.duration:
                visible.append(beam)
        self.beams = visible

    def update_projectiles(self, dt, incoming, active):
        if not self.projectiles:
            return
        flying = []
        for projectile in self.projectiles:
            projectile.age += dt
            target = projectile.target
            missile = projectile.kind == MISSILE
            target_active = target in active
            if projectile.age < projectile.duration:
                if missile and target_active:
                    remaining = projectile.duration - projectile.age
                    steer = min(1.0, dt / max(remaining, 0.10))
                    projectile.end += (target.position - projectile.end) * steer
                flying.append(projectile)
                continue

            impact = target.position if missile and target_active else projectile.end
            if target_active and (missile or np.linalg.norm(target.position - impact)
                                  <= 0.72 * SHIP_CLASSES[target.kind].size):
                incoming[target] += projectile.damage
            kind, radius = PROJECTILE_IMPACTS[projectile.kind]
            self.add_flash(impact, projectile.team, kind, radius)
        self.projectiles = flying

    def update_wrecks(self, dt):
        tumbling = []
        for wreck in self.wrecks:
            ship = wreck.ship
            elapsed = min(dt, WRECK_LIFETIME - wreck.age)
            wreck.age += elapsed
            ship.velocity[1] -= 1.4 * elapsed
            ship.position += ship.velocity * elapsed
            yaw = 0.35 * wreck.spin * elapsed
            x, y, z = ship.heading
            ship.heading = np.array([x * cos(yaw) + z * sin(yaw), y, z * cos(yaw) - x * sin(yaw)])
            if wreck.age < WRECK_LIFETIME:
                tumbling.append(wreck)
            else:
                self.capital_respawn_at[(ship.team, ship.slot)] = self.time + CAPITAL_RESPAWN_DELAY
                self.add_flash(ship.position, ship.team, "capital_explosion", SHIP_CLASSES[ship.kind].size * 2.85)
        self.wrecks = tumbling

    def select_capital_target(self, ship, enemies, enemy_indices, distances, in_range):
        held = enemy_indices.get(ship.attack_target)
        if held is not None and in_range[held] and (ship.retarget_at is None or self.time < ship.retarget_at):
            return held
        candidates = [index for index in np.flatnonzero(in_range) if enemies[index].kind < FIGHTER]
        if not candidates:
            ship.attack_target = None
            return int(np.argmin(distances))
        chosen = self.random.choice(candidates)
        ship.attack_target = enemies[chosen]
        ship.retarget_at = None
        return chosen

    def launch_capital_missile(self, ship, enemies, positions, distances, in_range):
        candidates = np.flatnonzero(in_range)
        if not len(candidates):
            return
        chosen = self.random.choice(candidates)
        self.launch_projectile(ship, enemies[chosen], positions[chosen], float(np.sqrt(distances[chosen])),
                               0.85 * SHIP_CLASSES[ship.kind].damage, MISSILE)
        low, high = (10.0, 16.0) if ship.kind == CRUISER else (4.5, 7.5)
        ship.missile_cooldown = self.random.uniform(low, high)

    def engage(self, ship, target, target_position, dt, firing=None):
        model = SHIP_CLASSES[ship.kind]
        sight = target_position - ship.position
        distance = float(np.linalg.norm(sight))
        aim = unit(sight, ship.heading)
        wave = self.time + ship.phase

        if ship.kind >= FIGHTER:
            phase_speed = 1.36 if ship.kind == FIGHTER else 0.82
            loop = np.array([44.0 * cos(wave * phase_speed),
                             16.0 * sin(wave * phase_speed * 1.19),
                             30.0 * sin(wave * phase_speed)])
            goal = target_position + 0.15 * (ship.formation - target_position) + loop
        else:
            goal = ship.formation.copy()
            if ship.joining_formation:
                ship.joining_formation = np.linalg.norm(goal - ship.position) > FORMATION_ARRIVAL_RADIUS
            if not ship.joining_formation:
                drift = 0.36 if ship.kind == CRUISER else 0.63
                goal += drift * np.array([7.0 * sin(wave * 0.19),
                                          4.0 * sin(wave * 0.24),
                                          10.0 * cos(wave * 0.21)])
        goal[1] = max(-46.0, goal[1])
        travel = goal - ship.position
        velocity = unit(travel, ship.heading) * min(model.speed, float(np.linalg.norm(travel)) * 0.9)
        ship.velocity += (velocity - ship.velocity) * min(1.0, dt * (2.4 if ship.kind >= FIGHTER else 1.3))
        ship.position += ship.velocity * dt

        capital_target = target is not None and target.kind < FIGHTER
        if ship.kind < FIGHTER:
            if firing is not None:
                aim_point = target_position if firing.target is target else firing.end
                forward = unit(aim_point - ship.position, ship.heading)
            elif capital_target:
                forward = unit(target_position - ship.position, ship.heading)
            else:
                forward = np.array([1.0 if ship.team == 0 else -1.0, 0.0, 0.0])
            ship.heading = turn_toward(ship.heading, forward, CAPITAL_TURN_RATES[ship.kind], dt)
        else:
            forward = unit(ship.velocity, aim)
            turn = min(1.0, dt * 5.5)
            ship.heading = unit(ship.heading * (1.0 - turn) + forward * turn, forward)

        ship.cooldown -= dt
        if (target is None or firing is not None or distance >= model.reach or self.time - ship.arrival <= 0.40
                or ship.cooldown > 0.0 or (ship.kind != FIGHTER and not capital_target)):
            return
        if ship.kind < FIGHTER:
            beam_direction = unit(target_position - ship.muzzle, ship.heading)
            if np.dot(ship.heading, beam_direction) < BEAM_AIM_COSINE:
                return

        ship.cooldown = model.cooldown * self.random.uniform(0.68, 1.4)
        damage = model.damage * self.random.uniform(0.68, 1.28)
        if ship.kind < FIGHTER:
            beam = Beam(ship.muzzle, target_position.copy(), ship.team, ship.kind,
                        source=ship, target=target, damage=damage)
            if ship.kind == CRUISER:
                ship.cooldown += beam.duration
            if ship.retarget_at is None:
                ship.retarget_at = self.time + self.random.uniform(4.0, 7.0)
            self.beams.append(beam)
            return
        if ship.kind == BOMBER:
            kind = PLASMA
        else:
            kind = MISSILE if ship.next_missile else CANNON
            ship.next_missile = not ship.next_missile
        self.launch_projectile(ship, target, target_position, distance, damage, kind)

    def step(self, dt):
        previous_time = self.time
        self.time += dt
        self.update_wrecks(dt)
        launching = set()
        for ship in self.ships:
            remaining = ship.arrival + STRIKE_LAUNCH_TIME - previous_time
            if ship.kind >= FIGHTER and remaining > 0.0:
                ship.position += ship.velocity * min(dt, remaining)
                launching.add(ship)
        fleets = tuple([ship for ship in self.ships if ship.team == team] for team in (0, 1))
        positions = tuple(np.array([ship.position for ship in members]) for members in fleets)
        incoming = Counter()
        firing_beams = {beam.source: beam for beam in self.beams}
        for team, members in enumerate(fleets):
            enemies = fleets[1 - team]
            if not enemies:
                for ship in members:
                    if ship.joining_formation:
                        self.engage(ship, None, ship.formation, dt)
                continue
            if not members:
                continue
            targets = positions[1 - team]
            offsets = positions[team][:, None, :] - targets[None, :, :]
            distances = np.sum(offsets * offsets, axis=2)
            enemy_kinds = np.array([ship.kind for ship in enemies])
            enemy_capitals = np.flatnonzero(enemy_kinds < FIGHTER)
            enemy_indices = {ship: index for index, ship in enumerate(enemies)}
            assignments = np.zeros(len(enemies))
            for index, ship in enumerate(members):
                if ship in launching:
                    continue
                ranges = distances[index]
                firing = firing_beams.get(ship)
                if ship.kind < FIGHTER:
                    in_range = ranges < SHIP_CLASSES[ship.kind].reach ** 2
                    if firing is None:
                        target = self.select_capital_target(ship, enemies, enemy_indices, ranges, in_range)
                    else:
                        target = enemy_indices.get(firing.target)
                        if target is None:
                            target = int(np.argmin(ranges))
                    ship.missile_cooldown -= dt
                    if ship.missile_cooldown <= 0.0 and self.time - ship.arrival > 0.40:
                        self.launch_capital_missile(ship, enemies, targets, ranges, in_range)
                elif ship.kind == BOMBER:
                    target = enemy_indices.get(ship.attack_target)
                    if target is None:
                        if not len(enemy_capitals):
                            ship.attack_target = None
                            self.engage(ship, None, ship.formation, dt)
                            continue
                        approach = ranges[enemy_capitals] + 2400.0 * assignments[enemy_capitals]
                        weights = 1.0 / (10_000.0 + approach)
                        target = self.random.choices(enemy_capitals, weights=weights)[0]
                        ship.attack_target = enemies[target]
                    assignments[target] += 1
                else:
                    preferences = ranges + 2400.0 * assignments + 1_000_000.0 * (enemy_kinds != BOMBER)
                    target = int(np.argmin(preferences))
                    assignments[target] += 1
                self.engage(ship, enemies[target], targets[target], dt, firing)

        active = set(self.ships)
        self.update_beams(dt, incoming, active)
        self.update_projectiles(dt, incoming, active)
        survivors = []
        for ship in self.ships:
            # A depleted fleet has time to recover as reinforcements arrive.
            own_strength = len(fleets[ship.team]) / self.limits[ship.team]
            damage_scale = 0.35 + 0.65 * own_strength
            ship.hull -= incoming[ship] * min(1.0, damage_scale)
            if ship.hull > 0:
                survivors.append(ship)
            else:
                size = SHIP_CLASSES[ship.kind].size
                if ship.kind < FIGHTER:
                    spin = self.random.uniform(0.45, 0.76) * self.random.choice((-1.0, 1.0))
                    ship.velocity += (0.0, -1.8, 6.0 * spin)
                    self.wrecks.append(Wreck(ship, spin))
                else:
                    self.add_flash(ship.position, ship.team, "explosion", max(12.0, size * 1.40))
                self.losses[ship.team] += 1
        self.ships = survivors
        self.update_arrivals(tuple([ship for ship in survivors if ship.team == team] for team in (0, 1)))
        if self.time >= self.next_trail:
            self.next_trail = self.time + 0.043
            for ship in self.ships:
                if ship.kind >= FIGHTER:
                    ship.trail.append(ship.position - ship.heading * SHIP_CLASSES[ship.kind].size * 0.40)
        for flash in self.flashes:
            flash.age += dt
        self.flashes = [flash for flash in self.flashes if flash.age < FLASH_LIFETIME[flash.kind]]
