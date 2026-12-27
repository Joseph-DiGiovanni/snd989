# SPDX-License-Identifier: MIT
"""Voices: which one is taken, what is written for it and when, how it ends; volume, pan and pitch.

Values that docs/spec/20-voices.md gives by a rule are also compared with that rule here (expect), so that a failure
tells whether the page or a module is wrong."""
import math

import makebank
from harness import scenario

FREE = 0x1FC0           # ADSR2: sustain for ever, release at once
SLOW = 0x1FCD           # the same with a release of some tenths of a second
FAST = 0x000F           # ADSR1: attack at once, sustain at full


FACTOR, WHOLE = 256, 0x7F00         # of a full volume, and what a square is divided by


def expect(d, name, value, wanted):
    """A value the page gives a rule for."""
    d.check(name, value, wanted)


def tone(priority=50, volume=127, adsr1=FAST, adsr2=FREE, **options):
    return makebank.tone(vol=volume, prio=priority, adsr1=adsr1, adsr2=adsr2, **options)


def play(d, bank, sound=0, volume=0x400, pan=0, modifier=0, bend=0):
    return d.cmd(0x11, bank, sound, volume, pan, modifier, bend)


# ---- the specification's arithmetic ----

def trunc(a, b):
    return abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)


CURVE = [(math.floor(16383 * math.cos(math.radians(i / 2))), math.floor(16383 * math.sin(math.radians(i / 2))))
         for i in range(180)]
CURVE[1] = (16382, 182)


def register(value, channel_volume=1024):
    x = trunc(min(value, WHOLE) * channel_volume, 1024)
    return ((-1 if x < 0 else 1) * trunc(x * x, WHOLE) & 0xFFFF) >> 1


# ---- looking ----

def registers(d, voice):
    v = d.sim.voice(voice)
    return v.volume_left, v.volume_right, v.pitch


def writes(d, since):
    """(tick, register, value) of the chip writes since a point of the trace."""
    out = []
    for r in d.sim.trace("set_param", "set_switch", "set_addr", "core_attr", "effect", "clear_effect")[since:]:
        if r.kind in ("effect", "clear_effect"):
            text, value = r.kind, tuple(r.args.values())
        else:
            text, value = f"{r.register}[{r.where}]", r.value
        out.append((r.tick, text, value))
    return out


def mark(d):
    return len(d.sim.trace("set_param", "set_switch", "set_addr", "core_attr", "effect", "clear_effect"))


def busy(d):
    return d.cmd(0x42, 0) | d.cmd(0x42, 1) << 24


def voices_of(mask):
    return [i for i in range(48) if mask >> i & 1]


# ---- which voice ----

@scenario()
def reserve_all(d):
    """Command 0x44 hands out the free voices in order, 0x42 shows them, 0x45 gives one back."""
    d.start()
    expect(d, "none taken", busy(d), 0)
    expect(d, "taken", [d.cmd(0x44, 0, 126) for _ in range(48)], list(range(48)))
    expect(d, "all taken", busy(d), (1 << 48) - 1)
    expect(d, "one more", d.cmd(0x44, 0, 127), -1)
    for v in (40, 7, 23, 24):
        d.cmd(0x45, v)
    expect(d, "masks", (d.cmd(0x42, 0), d.cmd(0x42, 1)), (0x7FFF7F, 0xFEFFFE))
    expect(d, "given back", [d.cmd(0x44, 0, 126) for _ in range(5)], [7, 23, 24, 40, -1])


@scenario()
def ranges(d):
    """Command 0x4E: the range of one channel, both ends included, brought into 0 to 47."""
    d.start()
    d.cmd(0x4E, 2, 10, 12)
    d.cmd(0x4E, 3, -5, 1)
    d.cmd(0x4E, 4, 46, 100)
    d.cmd(0x4E, 5, 5, 5)
    expect(d, "channel 2", [d.cmd(0x44, 2, 126) for _ in range(4)], [10, 11, 12, -1])
    expect(d, "channel 3", [d.cmd(0x44, 3, 126) for _ in range(3)], [0, 1, -1])
    expect(d, "channel 4", [d.cmd(0x44, 4, 126) for _ in range(3)], [46, 47, -1])
    expect(d, "channel 5", [d.cmd(0x44, 5, 126) for _ in range(2)], [5, -1])
    expect(d, "channel 0", [d.cmd(0x44, 0, 126) for _ in range(4)], [2, 3, 4, 6])


@scenario()
def channel_beyond(d):
    """A channel above the last counts as the last for the choice of a voice."""
    d.start()
    d.cmd(0x4E, 7, 30, 31)
    expect(d, "voices", [d.cmd(0x44, c, 126) for c in (40, 16, 99)], [30, 31, -1])


def fill(d, bank, priorities, gap=0):
    """Plays one sound for each priority; sound n has the priority n."""
    out = []
    for p in priorities:
        out.append(play(d, bank, p))
        if gap:
            d.ticks(gap)
    return out


@scenario()
def range_backwards(d):
    """With the first voice above the last only the first can be had, by stealing it, free or not."""
    d.start()
    d.cmd(0x4E, 0, 9, 4)
    expect(d, "a free voice", d.cmd(0x44, 0, 126), 9)
    expect(d, "again", d.cmd(0x44, 0, 126), -1)


@scenario()
def reserved_stealing(d):
    """Reserved voices with a low priority can be stolen."""
    d.start()
    d.cmd(0x4E, 0, 0, 2)
    expect(d, "reserved", [d.cmd(0x44, 0, p) for p in (50, 10, 30)], [0, 1, 2])
    d.ticks(1)
    expect(d, "taken again", [d.cmd(0x44, 0, 40) for _ in range(3)], [1, 2, 1])


@scenario()
def give_back_twice(d):
    """Command 0x45 on a free voice does nothing, and the reserved ones around it stay."""
    d.start()
    expect(d, "reserved", [d.cmd(0x44, 0, 126) for _ in range(3)], [0, 1, 2])
    m = mark(d)
    for _ in range(2):
        d.cmd(0x45, 1)
    d.cmd(0x45, 30)
    expect(d, "left", voices_of(busy(d)), [0, 2])
    d.ticks(2)
    expect(d, "no writes", writes(d, m), [])
    expect(d, "again", [d.cmd(0x44, 0, 126) for _ in range(2)], [1, 3])
