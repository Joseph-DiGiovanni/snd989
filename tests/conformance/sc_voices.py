# SPDX-License-Identifier: MIT
"""Voices: which one is taken, what is written for it and when, how it ends; volume, pan and pitch.

Values that docs/spec/20-voices.md gives by a rule are also compared with that rule here (expect), so that a failure
tells whether the page or a module is wrong."""
import math
import struct

import makebank
from harness import scenario

FREE = 0x1FC0           # ADSR2: sustain for ever, release at once
SLOW = 0x1FCD           # the same with a release of some tenths of a second
FAST = 0x000F           # ADSR1: attack at once, sustain at full
KEEP = 0x7FFFFFFF       # a volume that leaves the volume as it is


FACTOR, WHOLE = 256, 0x7F00         # of a full volume, and what a square is divided by


def expect(d, name, value, wanted):
    """A value the page gives a rule for."""
    d.check(name, value, wanted)


# ---- banks ----

LOOP, SHOT = 0, 1       # makebank's samples: one sounds until it is stopped, the other runs out


def tone(priority=50, volume=127, adsr1=FAST, adsr2=FREE, **options):
    return makebank.tone(vol=volume, prio=priority, adsr1=adsr1, adsr2=adsr2, **options)


def tone_bank(records, program):
    """A music bank with one program, (volume, pan, tones); a record is (kind, note, fine, volume, channel, pan)."""
    volume, pan, tones = program
    return makebank.music_bank([makebank.program(tones, volume, pan)], records=[
        makebank.tone_record(0, note, fine, v, channel, p, kind) for kind, note, fine, v, channel, p in records])


def play(d, bank, sound=0, volume=0x400, pan=0, modifier=0, bend=0):
    return d.cmd(0x11, bank, sound, volume, pan, modifier, bend)


# ---- the specification's arithmetic ----

def trunc(a, b):
    return abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)


CURVE = [(math.floor(16383 * math.cos(math.radians(i / 2))), math.floor(16383 * math.sin(math.radians(i / 2))))
         for i in range(180)]
CURVE[1] = (16382, 182)
def pan_pair(a, pan, table=CURVE, mode=0, before=(0, 0)):
    if a == 0:
        return 0, 0
    if mode == 1:
        return a, a
    i, (l0, r0) = (pan + 90) % 360, before
    if i < 180:
        left, right = (trunc(a * x, 16383) for x in table[i])
        if l0 < 0 and r0 < 0 or (l0 < 0 or r0 < 0) and (l0 if abs(l0) > abs(r0) else r0) < 0:
            return -left, -right
        return left, right
    right, left = (trunc(a * x, 16383) for x in table[i - 180])
    if mode == 2:
        return left, right
    if (l0 < 0) == (r0 < 0):
        invert_right = right > left if l0 < 0 else right < left
    else:
        invert_right = r0 < 0
    return (left, -right) if invert_right else (-left, right)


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


@scenario()
def stop_all_takes_reserved(d):
    """Command 0x18 silences and frees reserved voices, except those of priority 127."""
    d.start()
    expect(d, "reserved", [d.cmd(0x44, 0, p) for p in (127, 126, 50)], [0, 1, 2])
    m = mark(d)
    d.cmd(0x18)
    d.ticks(2)
    expect(d, "left", voices_of(busy(d)), [0])
    w = writes(d, m)
    expect(d, "volumes", [x[2] for x in w[:96]], [0] * 96)
    expect(d, "key off", [x[2] for x in w[96:]], [0xFFFFFF, 0xFFFFFF])


# ---- tone sounds ----

TONES = [tone(volume=127, pan=0, low=0, high=60, flags=1), tone(volume=100, pan=90, low=60, high=60, center=60),
         tone(volume=50, pan=0, low=61, high=127), tone(volume=80, pan=270, low=59, high=61, priority=70)]
RECORDS = [(1, 60, 0, 127, 0, 0), (1, 61, 20, 90, 2, 30), (2, 60, 0, 100, 0, 0), (3, 62, -5, 127, 0, 180),
           (1, 60, 0, 40, 7, 0)]


@scenario()
def tone_sounds(d):
    """A plain tone sound starts every tone of its program that covers the note, both ends included."""
    d.start()
    bank = d.bank(tone_bank(RECORDS, (110, 10, TONES)))
    for i, (kind, note, fine, volume, channel, pan) in enumerate(RECORDS):
        for v, p in ((0x400, -1), (0x155, 77), (KEEP, -2)):
            h = play(d, bank, i, v, p, 50, -3000)
            expect(d, "started", h != 0, True)
            v, p = 0x400 if v == KEEP else v, pan if p in (-1, -2) else p
            wanted = []
            for t in TONES:
                _, tv, _, _, tp, low, high = struct.unpack("<BbbbhBB", t[:8])
                if low <= note <= high:
                    a = trunc(trunc(FACTOR * (v * volume >> 10) * tv, 127) * 110, 127)
                    pair = pan_pair(a, p + 10 + tp)
                    wanted.append(tuple(map(register, pair)) if channel < 7 else
                                  tuple((x & 0xFFFF) >> 1 for x in pair))
            taken = voices_of(busy(d))
            expect(d, f"volumes {i}", [registers(d, x)[:2] for x in taken], wanted)
            d.check(f"pitches {i}", [registers(d, x)[2] for x in taken])
            d.ticks(2)
            d.cmd(0x1B, h, -60, 200)
            d.cmd(0x1E, h, 64 * 128 + 3)
            d.cmd(0x1F, h, 0x4000)
            d.cmd(0x20, h, -77)
            d.check(f"changed {i}", [registers(d, x) for x in taken])
            d.cmd(0x13, h)
            d.cmd(0x1B, h, KEEP, -1)
            d.cmd(0x14, h)
            d.check(f"after a pause {i}", [registers(d, x) for x in taken])
            d.cmd(0x15, h)
            d.ticks(3)
            expect(d, "all free", busy(d), 0)


@scenario()
def tone_sounds_once(d):
    """Kind 2 stops the sounds of its own record first, kinds 1 and 3 do not."""
    d.start()
    bank = d.bank(tone_bank(RECORDS, (127, 0, TONES)))
    for i in (0, 2, 3):
        a = play(d, bank, i)
        d.ticks(2)
        b = play(d, bank, i)
        expect(d, f"record {i}", (d.cmd(0x19, a) != 0, d.cmd(0x19, b) != 0), (i != 2, True))
        d.cmd(0x18)
        d.ticks(2)
