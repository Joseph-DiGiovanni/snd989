# SPDX-License-Identifier: MIT
"""How long a pan ramp takes that replaces another in mode 3 (30-sounds.md, 0x23), also from a pan outside 0 to 359."""
import sc_sounds
import sc_streams
from harness import scenario

# The pan set by 0x1B, then goal and direction of a ramp in 30 ticks, then of the one that replaces it, in 11 ticks and mode 3.
CASES = [(first, goal, way, new_goal, new_way) for first in (-357, 400, 20) for goal, way in ((82, 0), (300, -1))
         for new_goal, new_way in ((333, 0), (10, 1), (10, -1))]


def divide(a, b):
    return abs(a) // abs(b) * (1 if (a >= 0) == (b >= 0) else -1)


def match(distance, way):
    """The distance made to match the direction 1 or -1."""
    if way > 0 and distance < 0:
        return distance + 360
    if way < 0 and distance > 0:
        return distance - 360
    return distance


def ticks_of(pan, old_goal, goal, way, ticks):
    """The tick in which the ramp ends, by the page."""
    distance, up = match(goal - pan, way or 1), way or 1
    if way == 0 and abs(distance) > 180:
        distance, up = distance - 360, -1
    ticks = max(1, abs(divide(distance * ticks, match(goal - old_goal, up))))
    slow = abs(distance) < ticks
    period = ticks // abs(distance) if slow else 1
    step = (1 if distance > 0 else -1) if slow else divide(distance * 32, ticks)
    tick = 0
    while True:
        tick += period
        new = pan + step if slow else (pan * 32 + step) // 32
        ends = (pan - goal) * (new - goal) <= 0
        shift = -360 if new >= 360 else 360 if new < 0 else 0
        pan, new = pan + shift, new + shift
        if ends or (pan - goal) * (new - goal) <= 0:
            return tick
        pan = new


def replace(d, begin, outside):
    """A sound for each case; `outside` says whether the driver keeps a pan as it was given."""
    for case in CASES:
        first, goal, way, new_goal, new_way = case
        if first < -90 and outside and d.version < "2.8.2":
            first = -80         # 2.6.8 reads outside its pan table below -90
        h = begin()
        d.cmd(0x1B, h, 0x7FFFFFFF, first)
        d.cmd(0x23, h, goal, way, 30, 0)
        d.cmd(0x23, h, new_goal, new_way, 11, 3)
        t = d.sim.tick
        d.ticks(60)
        written = [r.tick - t for r in d.sim.trace("set_param") if r.tick > t and r.register == "VOLL"]
        d.check(f"{case}: ends", max(written, default=0), ticks_of(first if outside else first % 360, goal, new_goal, new_way, 11))
        d.cmd(0x18)
        d.ticks(3)


@scenario()
def of_a_block_sound(d):
    """Pre-release 24 of 3.1.4 and 3.1.7 keep the pan as it was given."""
    d.start()
    b = d.bank(sc_sounds.block_bank([[sc_sounds.play()]]))

    def begin():
        h = sc_sounds.start(d, b)
        d.ticks(3)
        return h
    replace(d, begin, d.version > "3.1.4")


@scenario(music=True)
def of_a_sequence(d):
    d.start()
    b = d.bank(sc_sounds.sequences_bank(127))

    def begin():
        h = sc_sounds.start(d, b)
        d.ticks(3)
        return h
    replace(d, begin, True)


@sc_streams.stream_scenario()
def of_a_stream(d):
    """From 2.9.8 on its pan is brought into the range."""
    sc_streams.setup(d, 4)

    def begin():
        h = sc_streams.play(d, "long", "long2")
        d.ticks(60)
        return h
    replace(d, begin, d.version < "2.9.8")


@scenario(music=True)
def of_a_whole_turn(d):
    """From 360 to 0 there is no way to go once the distance has been made to match: a running ramp ends. Only mode 4, whose ticks become 0,
    sets the pan, and that no longer in 3.1.7."""
    d.start()
    h = sc_sounds.start(d, d.bank(sc_sounds.sequences_bank(127)))
    d.ticks(3)
    for first, goal, way in (360, 0, 0), (360, 0, 1), (0, 360, -1):
        for running in False, True:
            for mode in 0, 3, 4:
                d.cmd(0x1B, h, 0x7FFFFFFF, first)
                if running:
                    d.cmd(0x23, h, 90, 0, 1000, 0)
                before = len(d.sim.trace("set_param"))

                def written():
                    return sum(r.register == "VOLL" for r in d.sim.trace("set_param")[before:])
                d.cmd(0x23, h, goal, way, 30, mode)
                once = int(mode == 4 and d.version < "3.1.4p24")
                name = f"{first} to {goal}, way {way}, mode {mode}, running {running}"
                d.check(name, written(), once)
                d.ticks(60)
                d.check(f"{name}: later", written(), once)
