# SPDX-License-Identifier: MIT
"""Voices of the versions from 3.1.3 on where they differ from 2.9.8: volumes, theft, the lock, noise, reverb.

As in sc_voices.py, values that docs/spec/20-voices.md gives by a rule are compared with that rule."""
import random
import struct

import harness
import sc_library as library
import sc_streams3 as streams
import sc_voices as old
from harness import scenario
from sc_voices import FREE, LINES, effect_bank, expect, mark, plain, play, registers, tone, trunc, writes

NEW = ("3.1.3", "3.1.4", "3.1.4p24", "3.1.7")
FROM_13 = ("2.9.13", *NEW)
FULL = 0x10000
CURVE = old.NEW_CURVE


# ---- the specification's arithmetic ----

def squared(volume):
    return trunc(volume * volume, 127)


def amplitude(tone_volume, record, volume=0x400):
    """Of a block tone, without anything that moves its volume."""
    a = trunc(258 * squared(record) * squared(tone_volume), 127)
    return trunc(a * squared(volume * 127 >> 10), 127)


def pan_pair(a, pan, table=CURVE, mode=0, before=(0, 0)):
    return old.pan_pair(a, pan, table, mode, before)


def register(value, channel_volume=0x400, factor=FULL):
    if factor < FULL:
        factor = factor * factor >> 16
    g = (channel_volume * channel_volume >> 10) * factor >> 16
    return (trunc(min(value, 32766) * g, 1024) & 0xFFFF) >> 1


def pair(a, pan=0, channel_volume=0x400, factor=FULL, **options):
    return tuple(register(x, channel_volume, factor) for x in pan_pair(a, pan, **options))


# ---- volumes ----

@scenario(versions=NEW)
def volume_product(d):
    """Every volume is squared by itself, and the product goes to the chip as it is."""
    d.start()
    volumes = [(127, 127), (100, 90), (64, 33), (1, 1), (5, 127), (127, 3), (77, 101)]
    bank = d.bank(effect_bank(*[([tone(volume=t)], v, 0, 0) for t, v in volumes]))
    for channel in (0x400, 0x3FF, 0x200, 0x155, 1, 0):
        d.cmd(0x09, 0, channel)
        for i, (t, v) in enumerate(volumes):
            for volume, pan in ((0x400, 0), (0x2AA, 200)):
                h = play(d, bank, i, volume, pan)
                expect(d, f"{channel} {t} {v} {volume}", registers(d, 0)[:2],
                       pair(amplitude(t, v, volume), pan, channel))
                d.cmd(0x15, h)
                d.ticks(2)


@scenario(versions=NEW)
def pan_circle(d):
    """All angles, both tables and all modes, at full volume."""
    d.start()
    bank = d.bank(effect_bank(plain()))
    for table, number in ((CURVE, 0), (LINES, 1)):
        d.cmd(0x53, number)
        for mode in (0, 1, 2, 3):
            d.cmd(0x0B, mode)
            h = play(d, bank)
            before = pan_pair(32766, 0, table, mode)
            got, wanted = [], []
            for angle in [*range(0, 360, 5), *range(359, -1, -8), 180, 90, 270, 185, 175, 180]:
                d.cmd(0x1B, h, 0x400, angle)
                before = pan_pair(32766, angle, table, mode, before)
                got.append(registers(d, 0)[:2])
                wanted.append(tuple(map(register, before)))
            expect(d, f"table {number}, mode {mode}", got, wanted)
            d.cmd(0x15, h)
            d.ticks(3)


@scenario(versions=NEW)
def pan_table_number(d):
    """Command 0x53 with a number that no table has takes the one of constant power. From 3.1.4 on error 0x83 is reported."""
    d.start()
    errors = d.sim.callback(1, args=4)
    d.sim.call("snd989", 100, errors)
    bank = d.bank(effect_bank(plain()))
    for number, table in ((1, LINES), (2, CURVE), (1, LINES), (-1, CURVE), (1, LINES), (0, CURVE)):
        d.cmd(0x53, number)
        h = play(d, bank, 0, 0x400, 40)
        expect(d, f"table {number}", registers(d, 0)[:2], pair(32766, 40, table=table))
        d.cmd(0x15, h)
        d.ticks(2)
    expect(d, "errors", [r.a0 for r in d.sim.trace("callback")], [0x83] * 2 if d.version >= "3.1.4" else [])


@scenario(versions=NEW)
def channel_volumes(d):
    """The square of a channel's volume reaches its voices at once; 15 is no channel and 16 the master."""
    d.start()
    bank = d.bank(effect_bank(plain(0), plain(14), plain(15), plain(0, 90)))
    for i in range(4):
        play(d, bank, i)
    d.ticks(1)
    amplitudes = [32766, 32766, 32766, amplitude(127, 90)]
    for channel, volume in ((0, 0x300), (14, 0x123), (15, 0x100), (16, 0x200), (0, 0x500), (14, -3)):
        d.cmd(0x09, channel, volume)
        m = mark(d)
        volumes = [d.cmd(0x0A, c) for c in (0, 14)]
        expect(d, f"{channel} to {volume}", [registers(d, v)[:2] for v in range(4)],
               [pair(a, 0, v) for a, v in zip(amplitudes, [*volumes, 0x400, volumes[0]])])
        expect(d, "asking writes nothing", writes(d, m), [])
    c = d.sim.core(1)
    expect(d, "master", (c.volume_left, c.volume_right), (0x200 * 16383 // 1024,) * 2)


@scenario(versions=NEW)
def duck(d):
    """A ducker's factor is squared as well."""
    d.start()
    bank = d.bank(effect_bank(plain(2), plain(1)))
    d.cmd(0x60, 0, 1, 1 << 2, 0x4000, 0x10000, 0x10000, 0)     # to a quarter in half a second and back
    play(d, bank, 0)
    d.ticks(8)
    expect(d, "at rest", registers(d, 0)[:2], pair(32766))
    h = play(d, bank, 1)
    step, factor, got, wanted = (FULL - 0x4000) // 30, FULL, [], []
    for i in range(160):
        d.ticks(1)
        if d.cmd(0x41) % 4 == 0:
            factor = max(factor - step, 0x4000)
        got.append(registers(d, 0)[:2])
        wanted.append(pair(32766, factor=factor))
    expect(d, "down", got, wanted)
    expect(d, "the trigger", registers(d, 1)[:2], pair(32766))
    d.cmd(0x15, h)
    d.ticks(200)
    expect(d, "back", registers(d, 0)[:2], pair(32766))
    d.cmd(0x60, 0, -1)


@scenario(versions=NEW)
def duckers_together(d):
    """Two duckers with a channel in common: the lower level holds, also when one of them rests; paused sounds and other
    owners' voices do not trigger."""
    d.start()
    bank = d.bank(effect_bank(plain(0), plain(1), plain(2), plain(3)))
    d.cmd(0x60, 0, 1, 0b1001, 0x8000, 0x8000, 0x10000, 0)
    d.cmd(0x60, 1, 2, 0b0001, 0x4000, 0x10000, 0x10000, 0)
    play(d, bank, 0)
    first = play(d, bank, 1)
    play(d, bank, 3)
    d.ticks(80)                 # the first rests at half
    expect(d, "one", [registers(d, v)[0] for v in (0, 2)], [pair(32766, factor=0x8000)[0]] * 2)
    second = play(d, bank, 2)
    d.ticks(160)
    expect(d, "both", [registers(d, v)[0] for v in (0, 2)], [pair(32766, factor=f)[0] for f in (0x4000, 0x8000)])
    d.cmd(0x13, second)         # paused: no longer a trigger
    d.ticks(160)
    expect(d, "second paused", [registers(d, v)[0] for v in (0, 2)], [pair(32766, factor=0x8000)[0]] * 2)
    d.cmd(0x60, 0, -1)
    d.ticks(4)
    expect(d, "first off", [registers(d, v)[0] for v in (0, 2)], [pair(32766)[0]] * 2)
    d.cmd(0x14, second)
    d.cmd(0x15, first)
    d.ticks(160)
    expect(d, "second goes on", [registers(d, v)[0] for v in (0, 2)], [pair(32766, factor=f)[0] for f in (0x4000, FULL)])
    d.cmd(0x44, 1, 100)         # a reserved voice does not count
    d.ticks(20)
    expect(d, "reserved", registers(d, 2)[0], pair(32766)[0])


@scenario(streams=True, versions=NEW, iso=streams.disc)
def what_triggers_a_ducker(d):
    """A stream does, but not while it is paused. A sound that has been stopped does until its voices are free."""
    streams.setup(d, 2)
    bank = d.bank(effect_bank(plain(1), plain(3, adsr2=old.SLOW)))
    d.cmd(0x60, 0, 2, 0b10, 0x8000, 0x10000, 0x10000, 0)
    play(d, bank)
    quiet = lambda: registers(d, 0)[0] < pair(32766)[0]
    d.ticks(60)
    expect(d, "nothing", quiet(), False)
    stream = streams.play(d, "long")
    d.ticks(60)
    expect(d, "a stream", quiet(), True)
    d.cmd(0x13, stream)
    d.ticks(60)
    expect(d, "paused", quiet(), False)
    d.cmd(0x18)
    d.ticks(4)
    d.cmd(0x60, 0, 3, 0b10, 0x8000, 0, 0, 0)
    play(d, bank)
    first = d.cmd(0x42, 0)
    h = play(d, bank, 1)
    d.ticks(8)
    d.cmd(0x15, h)
    for i in range(120):
        d.ticks(4)
        sounding = d.cmd(0x42, 0) != first
        d.ticks(4)
        expect(d, f"released {i}", quiet(), sounding) if sounding == (d.cmd(0x42, 0) != first) else None
    expect(d, "over", sounding, False)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def ducked_voices_are_written_once(d):
    """Two duckers that move in the same run: each voice gets its volumes once, in every fourth tick."""
    d.start()
    bank = d.bank(effect_bank(plain(0), plain(1), plain(2)))
    for number, trigger in (0, 1), (1, 2):
        d.cmd(0x60, number, trigger, 1, 0x4000, 0x10000, 0x10000, 0)
    for i in range(3):
        play(d, bank, i)
    d.ticks(4)
    m = mark(d)
    d.ticks(8)
    expect(d, "writes", [n for _, n, _ in writes(d, m)], ["VOLL[0]", "VOLR[0]"] * 2)


def next_run(d):
    """Goes on to the end of the next tick in which the duckers run."""
    d.ticks(4 - d.cmd(0x41) % 4)


@scenario(versions=(*FROM_13, "3.0.0", "3.0.1"))
def duckers_at_random(d):
    """Which voices are written in each run and with what: each channel's lowest level, if its factor has changed. In
    2.9.13 to 3.0.1 only if a ducker that is on was triggered or on its way back, and in the last two not without a voice."""
    old_rule = d.version < "3.1.3"
    d.start()
    bank = d.bank(effect_bank(*(plain(c) for c in range(7))))
    for seed in range(6):
        r = random.Random(seed)
        duckers, factors, volumes, sounds = [None] * 4, [FULL] * 7, [0x400] * 7, []
        got, wanted = [], []
        next_run(d)
        for _ in range(60):
            kind = r.random()
            if kind < 0.25 and len(sounds) < 20:
                channel = r.randrange(7)
                sounds.append((play(d, bank, channel), channel))
            elif kind < 0.32 and sounds:
                d.cmd(0x15, sounds.pop(r.randrange(len(sounds)))[0])
            elif kind < 0.38:
                channel = r.randrange(7)
                volumes[channel] = r.choice([0, 300, 0x400])
                d.cmd(0x09, channel, volumes[channel])
            elif kind < 0.45:
                number = r.randrange(4)
                duckers[number] = None
                d.cmd(0x60, number, -1, 0, 0, 0, 0, 0)
            elif kind < 0.58:
                number, trigger, mask = r.randrange(4), r.randrange(7), r.randrange(1 << 15)
                target = r.choice([0x2000, 0x8000, 0xFFFF, FULL])
                times = [r.choice([0, 0x4000, 0x10000]) for _ in range(2)]
                duckers[number] = [trigger, mask, target, *(max(1, (FULL - target) // max(1, t * 30 >> 16)) for t in times), FULL]
                d.cmd(0x60, number, trigger, mask, target, *times, 0)
            d.ticks(3)
            start, active = mark(d), False
            d.ticks(1)
            for ducker in filter(None, duckers if sounds or not d.version.startswith("3.0") else ()):
                trigger, _, target, down, up, now = ducker
                if any(c == trigger for _, c in sounds):
                    active, ducker[5] = True, max(target, now - down)
                elif now != FULL:
                    active, ducker[5] = True, min(FULL, now + up)
            after = factors
            if active or not old_rule:
                after = [min([x[5] for x in duckers if x and x[1] >> c & 1], default=FULL) for c in range(7)]
            value = lambda c: old.register(23168, volumes[c] * after[c] >> 16) if old_rule else pair(32766, 0, volumes[c], after[c])[0]
            wanted.append(sorted(value(c) for _, c in sounds if after[c] != factors[c]))
            got.append(sorted(v for _, name, v in writes(d, start) if name.startswith("VOLL")))
            factors = after
        expect(d, f"written, {seed}", got, wanted)
        for number in range(4):         # and all back to where it was
            d.cmd(0x60, number, -1, 0, 0, 0, 0, 0)
        d.cmd(0x18)
        d.cmd(0x60, 0, 0, 0x7FFF, FULL, 0, 0, 0)          # triggered at the full level
        play(d, bank)
        d.ticks(8)
        d.cmd(0x18)
        d.ticks(12)
        d.cmd(0x60, 0, -1, 0, 0, 0, 0, 0)
        for channel in range(7):
            d.cmd(0x09, channel, 0x400)


@scenario(versions=("2.9.13", "3.0.0", "3.0.1"))
def ducker_that_is_switched_off(d):
    """Its channels stay low, for new sounds too, until a ducker that is on moves."""
    d.start()
    bank = d.bank(effect_bank(plain(1), plain(2), plain(3)))
    low, full = old.register(23168, 0x100), old.register(23168)
    volumes = lambda: [d.voice(v)["volume_left"] for v in d.playing()]
    play(d, bank)
    play(d, bank, 1)
    d.cmd(0x60, 0, 2, 0b10, 0x4000, 0, 0, 0)
    d.ticks(8)
    expect(d, "lowered", volumes(), [low, full])
    start = mark(d)
    d.cmd(0x60, 0, 2, 0b10, 0x4000, 0, 0, 0)
    d.ticks(12)
    expect(d, "set anew", (volumes(), writes(d, start)), ([low, full], []))
    d.cmd(0x60, 0, -1, 0, 0, 0, 0, 0)
    d.ticks(12)
    play(d, bank)
    d.ticks(8)
    expect(d, "switched off", volumes(), [low, full, low])
    d.cmd(0x60, 1, 3, 0b1000, 0x4000, 0, 0, 0)
    d.ticks(8)
    expect(d, "another that rests", volumes(), [low, full, low])
    d.cmd(0x60, 1, 3, 0, 0x4000, 0, 0, 0)
    play(d, bank, 2)
    d.ticks(8)
    expect(d, "one with an empty mask", volumes(), [low, full, low, full])
    d.cmd(0x60, 1, 3, 0b1000, 0x4000, 0, 0, 0)
    d.ticks(8)
    expect(d, "another is triggered", volumes(), [full, full, full, low])


@scenario(versions=("2.9.13",), iso=streams.disc)
def pauses_and_duckers(d):
    """What is paused triggers nothing, but voices of a paused sound are written."""
    streams.setup(d, 2)
    bank = d.bank(effect_bank(plain(1), plain(2)))
    low, full = old.register(23168, 0x100), old.register(23168)
    lowered = play(d, bank)
    d.cmd(0x60, 0, 2, 0b10, 0x4000, 0, 0, 0)
    for name, start, go_on in (("sound", lambda: play(d, bank, 1), 0x14), ("stream", lambda: streams.play(d, "long"), 0x2E)):
        trigger = start()
        d.ticks(40)
        expect(d, f"{name} plays", registers(d, 0)[0], low)
        d.cmd(0x13, trigger)
        d.ticks(8)
        expect(d, "paused", registers(d, 0)[0], full)
        d.cmd(0x13, lowered)
        d.cmd(go_on, trigger)
        d.ticks(8)
        expect(d, "goes on, the other paused", registers(d, 0)[0], low)
        d.cmd(0x14, lowered)
        d.cmd(0x15, trigger)
        d.ticks(40)
        expect(d, "stopped", registers(d, 0)[0], full)
    streams.play(d, "long", flags=1)
    d.ticks(40)
    expect(d, "cued", registers(d, 0)[0], full)


@scenario(versions=NEW)
def paused_voices_stay_silent(d):
    """A channel's volume is not written to the voices of a paused sound; it counts when the sound goes on."""
    d.start()
    bank = d.bank(effect_bank(plain(0), plain(0)))
    h = play(d, bank)
    play(d, bank, 1)
    d.ticks(2)
    d.cmd(0x13, h)
    d.cmd(0x09, 0, 0x200)
    expect(d, "paused", registers(d, 0), (0, 0, 0))
    expect(d, "the other", registers(d, 1)[:2], pair(32766, 0, 0x200))
    d.cmd(0x14, h)
    expect(d, "goes on", registers(d, 0)[:2], pair(32766, 0, 0x200))


# ---- taking a voice ----

@scenario(versions=("3.0.0", "3.0.1", *NEW))
def silent_when_taken(d):
    """A voice is silent from the moment it is taken, whoever takes it, and what it played is not heard on."""
    d.start()
    full = 0x1FFE if d.version < "3.1.3" else 0x2D40
    bank = d.bank(effect_bank(plain(priority=20), plain(priority=30)))
    d.cmd(0x4E, 0, 0, 0)
    first = play(d, bank)
    d.ticks(3)
    m = mark(d)
    expect(d, "reserved", d.cmd(0x44, 0, 25), 0)
    expect(d, "writes", [w[1:] for w in writes(d, m)], [("VOLL[0]", 0), ("VOLR[0]", 0), ("NON[0]", 0)])
    expect(d, "the sound", d.cmd(0x19, first), 0)
    expect(d, "not stolen", play(d, bank, 1), 0)
    d.cmd(0x45, 0)
    m = mark(d)
    play(d, bank, 1)
    expect(d, "start", [w[1:] for w in writes(d, m)],
           [("VOLL[0]", 0), ("VOLR[0]", 0), ("NON[0]", 0), ("VOLL[0]", full), ("VOLR[0]", full),
            ("VMIXL[0]", 0xFFFFFF), ("VMIXR[0]", 0xFFFFFF), ("NON[0]", 0), ("PITCH[0]", 0x1000),
            *[("LSAX[0]", 0x5000)] * (d.version == "3.0.0"), ("SSA[0]", 0x5040), ("ADSR1[0]", 0xF), ("ADSR2[0]", FREE)])


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def split(d):
    """Command 0x0D as before; reserving the voices leaves them silent. Without reverb the mixer stays as it is."""
    d.start()
    reverb = d.version not in harness.NO_REVERB
    m = mark(d)
    d.cmd(0x0D, 1, 1)
    expect(d, "on", [w[1:] for w in writes(d, m)], [("MMIX[1]", 0xF0F)] * reverb)
    expect(d, "split", [d.cmd(0x44, c, 126) for c in (0, 1, 2, 15, 1)], [24, 0, 25, 26, 1])
    m = mark(d)
    d.cmd(0x0D, 0, 0)
    expect(d, "off", [w[1:] for w in writes(d, m)], [("MMIX[1]", 0xF0C)] * reverb)
    expect(d, "whole", [d.cmd(0x44, c, 126) for c in (1, 0)], [2, 3])


@scenario(streams=True, versions=NEW, iso=streams.disc)
def voices_a_stream_has_left(d):
    """From the tick after the stop until it is silent such a voice can not be stolen: it is passed over, and as the first
    of the range, with priority 0, it shields the others."""
    for place, stolen in (0, False), (1, True):
        streams.setup(d, 2) if not place else None
        d.cmd(0x4E, 2, place, place)
        d.cmd(0x4E, 0, 0, 1)
        bank = d.bank(effect_bank(plain(priority=100), plain(priority=110)))
        stream = streams.play(d, "long")
        d.ticks(30)
        sound = play(d, bank)
        d.ticks(2)
        d.cmd(0x15, stream)
        d.ticks(1)
        expect(d, "state", d.sim.call("snd989", 69, place), 1)
        expect(d, f"started, the stream's was {place}", play(d, bank, 1) != 0, stolen)
        expect(d, "the other is stolen", d.cmd(0x19, sound), 0 if stolen else sound)
        d.cmd(0x18)
        d.ticks(4)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def priority_of_a_byte(d):
    """With a game volume below 0 the priority that falls with it goes round below -128, and one below 0 neither steals nor
    is stolen."""
    d.start()
    bank = d.bank(effect_bank(plain(priority=125, flags=6), plain(priority=50)))
    d.cmd(0x4E, 0, 0, 0)
    for volume, priority in (1024, 125), (500, 65), (-1024, 122), (-1100, 112), (-1267, 90), (-10, None), (-300, None):
        sound = play(d, bank, 0, volume)
        expect(d, f"{volume}: started", sound != 0, True)
        got = next((p for p in range(126) if d.sim.call("snd989", 72, 0, p) == 0), None)
        expect(d, f"{volume}: stolen by", got, priority)
        d.cmd(0x45, 0) if got is not None else None
        d.cmd(0x18)
        d.ticks(2)
        play(d, bank, 1)
        expect(d, f"{volume}: steals", play(d, bank, 0, volume) != 0, priority is not None)
        d.cmd(0x18)
        d.ticks(2)
    d.cmd(0x4E, 0, 0, 1)                    # one below 0 is not the lowest
    play(d, bank, 0, -10)
    other = play(d, bank, 1)
    expect(d, "of two", (d.sim.call("snd989", 72, 0, 60), d.cmd(0x19, other)), (1, 0))


# ---- the lock ----

@scenario(versions=NEW)
def lock_belongs_to_a_thread(d):
    """The thread of the commands can take the lock again, and commands that need it go on."""
    d.start()
    bank = d.bank(effect_bank(plain()))
    d.ticks(2)
    before = d.cmd(0x41)
    expect(d, "taken", [d.cmd(0x43) for _ in range(3)], [1, 1, 1])
    d.ticks(6)
    expect(d, "held", d.cmd(0x41) - before, 0)
    if d.version < "3.1.7":        # one release is enough
        d.cmd(0x46)
        d.ticks(1)
        expect(d, "one release", d.cmd(0x41) - before, 7)
    else:                           # as many as it was taken
        d.cmd(0x46)
        d.cmd(0x46)
        d.ticks(1)
        expect(d, "two releases", d.cmd(0x41) - before, 0)
        d.cmd(0x46)
        d.ticks(1)
        expect(d, "three releases", d.cmd(0x41) - before, 8)
    d.cmd(0x43)
    before = d.cmd(0x41)
    h = play(d, bank)               # takes the lock and gives it back
    d.ticks(4)
    expect(d, "ticks after a sound", d.cmd(0x41) - before, 4 if d.version < "3.1.7" else 0)
    d.cmd(0x46)
    d.ticks(2)
    d.check("sounds", d.playing(), [0])
    d.cmd(0x15, h)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def lock_of_another_thread(d):
    """Export 71 fails while another thread has the lock. 3.1.3 and 3.1.4 let anyone release it; 3.1.7 reports error 0x84 and
    keeps it."""
    d.start()
    call = lambda n, *a: d.sim.call("snd989", n, *a)
    d.sim.call("snd989", 100, d.sim.callback(1, args=4))
    expect(d, "taken by a command", d.cmd(0x43), 1)
    expect(d, "not by another thread", call(71, 0, 0), 0)
    before = d.cmd(0x41)
    call(74)
    d.ticks(3)
    freed = d.version < "3.1.7"
    expect(d, "ticks", d.cmd(0x41) - before, 3 if freed else 0)
    expect(d, "errors", [r.a0 for r in d.sim.trace("callback")], [] if freed else [0x84])
    expect(d, "now", call(71, 0, 0), int(freed))


@scenario(versions=("3.1.4", "3.1.4p24", "3.1.7"))
def pair_by_export(d):
    """Export 131 at all angles and modes, with every sign of the pair that was there."""
    d.start()
    at = d.sim.alloc(4)
    q = squared(127), squared(100), squared(90)
    for quiet in (False, True):
        loudness = 0 if quiet else trunc(trunc(258 * q[0] * q[2], 127) * q[1], 127)
        for mode in (0, 1, 2, 3):
            d.cmd(0x0B, mode)
            got, wanted = [], []
            for angle in (0, 40, 90, 135, 179, 180, 200, 269, 270, 300, 359):
                for before in ((0, 0), (1000, 2000), (-1000, 2000), (2000, -1000), (-5, -7), (-3000, 0)):
                    d.sim.write(at, struct.pack("<2h", *before))
                    d.sim.call("snd989", 131, 0 if quiet else 127, angle, 100, 0, 90, 360, at, 0)
                    got.append(struct.unpack("<2h", d.sim.read(at, 4)))
                    wanted.append(pan_pair(loudness, angle, CURVE, mode, before))
            wrong = [(g, w) for g, w in zip(got, wanted) if g != w]
            expect(d, f"mode {mode}, quiet {quiet}", wrong[:3], [])


@scenario(versions=("3.1.7",), skip=("callback",))
def lock_from_interrupts(d):
    """An interrupt handler can not release the lock, nor can anybody release a free one: error 0x84."""
    d.start()
    library.catch_errors(d)
    d.cmd(0x46)
    library.errors(d, "free", [[0x84, 0, 0, 0]])
    d.cmd(0x43)
    thread = library.wait_for_lock(d)
    d.ticks(2)
    before = d.cmd(0x41)
    library.in_an_interrupt(d, d.sim.function("snd989", library.UNLOCK))
    library.errors(d, "refused", [[0x84, 0, 0, 0]])
    d.ticks(3)
    expect(d, "no tick", d.cmd(0x41), before)
    expect(d, "waits", library.returned(d, thread), None)
    d.cmd(0x46)
    expect(d, "has it", library.returned(d, thread), 1)
    library.errors(d, "errors", [])
    expect(d, "the command does not", d.cmd(0x43), 0)


CHANGES = ((0x09, 3, 0x200), (0x11, "bank", 1, 0x400, 0, 0, 0), (0x13, "sound"), (0x14, "sound"), (0x15, "sound"), (0x16, 1),
           (0x18,), (0x1B, "sound", 0x300, 0), (0x1E, "sound", 5), (0x1F, "sound", 5), (0x20, "sound", 5),
           (0x21, "sound", 1, 100, 0, 0, 0), (0x22, "sound", 0, 0, 0), (0x24, "sound", 10, 0), (0x25, "sound", 10, 0),
           (0x5C, "bank", 0, 0x300, 45, 1, 0, 0, 0, 0, 0, 3), (0x61, 1), (6, "bank"))
OTHERS = ((0x0A, 3), (0x0F, 1, 1, 1), (0x16, 8), (0x10, 1, 1, 10, 1), (0x19, "sound"), (0x1A, "bank", 0), (0x22, "sound", 0, 10, 0),
          (0x24, "sound", 10, 10), (0x25, "sound", 10, 10), (0x41,), (0x42, 0), (0x44, 0, 100), (0x45, 5), (0x47, 64),
          (0x4E, 0, 0, 47), (0x50, 1, 0, 0, 0, 0), (0x53, 0), (0x60, 0, -1), (0x67, 1, 1), (8,))


@scenario(versions=NEW)
def commands_that_release_the_lock(d):
    """In 3.1.3 a command that changes a sound or a channel's volume at once releases the lock that 0x43 has taken; in 3.1.4 not
    the first stop of a sound with a voice, in 3.1.7 none."""
    d.start()
    for commands in CHANGES, OTHERS:
        for command in commands:
            bank = d.bank(effect_bank(plain(), plain()))
            names = dict(bank=bank, sound=play(d, bank))
            d.ticks(1)
            d.cmd(0x43)
            before = d.cmd(0x41)
            d.cmd(*[names.get(x, x) for x in command])
            d.ticks(3)
            expect(d, " ".join(map(str, command)), d.cmd(0x41) > before, commands is CHANGES and d.version < "3.1.7" and command[0] not in {"3.1.4": (0x15, 0x18, 0x61, 6), "3.1.4p24": (0x15, 0x61)}.get(d.version, ()))
            d.cmd(0x46)
            d.cmd(0x18)
            d.cmd(6, bank) if command[0] != 6 else None


KEYED_OFF = (0x15, "sound"), (0x61, 1), (0x5E, "sound", 0, 1)


@scenario(versions=NEW)
def commands_that_wait_for_the_lock(d):
    """While another thread has the lock, the commands that would use it wait, and only those."""
    d.start()
    stale = 0x85123456
    lock, unlock = (d.sim.function("snd989", n) for n in (library.LOCK, library.UNLOCK))
    hold = library.caller(d, (lock, 1), (d.sim.function("thbase", 33), 30000), (unlock, 0))
    goes_on = {"3.1.3": (), "3.1.4": ((0x15, "sound"), (0x18,), (0x61, 1), (0x5E, "sound", 0, 1), (6, "bank")),
               "3.1.7": KEYED_OFF, "3.1.4p24": KEYED_OFF}[d.version.number]
    commands = [c for c in CHANGES if c not in goes_on]
    for waits, group in (True, commands), (False, (*OTHERS, *goes_on, (0x15, stale), (0x1B, stale, 0x300, 0), (0x43,),
                                                       (0x11, "bank", 99, 0x400, 0, 0, 0), (6, "other"))):
        for command in group:
            bank = d.bank(effect_bank(plain(), plain()))
            other = d.bank(effect_bank(plain()))
            names = dict(bank=bank, other=other, sound=play(d, bank))
            d.ticks(1)
            thread = d.sim.start_call(hold)
            d.run(0.001)
            words = [names.get(x, x) & 0xFFFFFFFF for x in command[1:]]
            call = d.sim.rpc_start(harness.COMMANDS, command[0], words, 12)
            d.run(0.02)
            waiting = d.sim.rpc_poll(call) is None
            expect(d, " ".join(map(str, command)), waiting, waits)
            d.sim.finish_call(thread)
            d.sim.rpc_result(call) if waiting else None
            d.cmd(0x18)
            for b in [b for b in (bank, other) if command[0] != 6 or names[command[1]] != b]:
                d.cmd(6, b)


@scenario(versions=NEW)
def lock_with_interrupts_off(d):
    """The lock can be taken with interrupts off if it is free; error 0x7C comes all the same, with the second argument."""
    d.start()
    d.sim.call("snd989", 100, d.sim.callback(1, args=2))
    lock, off = d.sim.function("snd989", library.LOCK), d.sim.function("intrman", 8)
    code = [0x27BDFFE0, 0xAFBF0018, 0x3C020000 | off >> 16, 0x34420000 | off & 0xFFFF, 0x0040F809, 0,
            0x3C020000 | lock >> 16, 0x34420000 | lock & 0xFFFF, 0x24040001, 0x24050123, 0x0040F809, 0,     # (1, 0x123)
            0x8FBF0018, 0, 0x03E00008, 0x27BD0020]
    d.sim.write(at := d.sim.alloc(64), code)
    expect(d, "taken", d.sim.call_address(at), 1)
    d.sim.call("intrman", 9)
    expect(d, "error", [(r.a0, r.a1) for r in d.sim.trace("callback")], [(0x7C, 0x123)])
    expect(d, "not by a command", d.cmd(0x43), 0)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def exports(d):
    """States of voices, keys by hand and the pan of MIDI."""
    d.start()
    bank = d.bank(effect_bank(plain(flags=1)))
    call = lambda n, *a: d.sim.call("snd989", n, *a)
    expect(d, "reserve", call(72, 0, 126), 0)
    h = play(d, bank)
    expect(d, "states", [call(69, v) for v in range(3)], [3, 1, 0])
    m = mark(d)
    call(90, 0, 5, 0)
    call(90, 1, 6, 1)
    call(91, 0, 7)
    call(90, 0, 8, 0)
    call(91, 0, 8)
    d.ticks(1)
    expect(d, "keys", [v for _, _, v in writes(d, m)], [0x180, 0, 2, 2, 0x40, 0x40, 0x22, 0x40])
    expect(d, "pan", [call(84, p) for p in range(128)],
           [p * 90 // 64 + 270 if p < 64 else (p - 64) * 90 // 63 for p in range(128)])
    call(73, 0)
    expect(d, "free", call(69, 0), 0)
    d.cmd(0x15, h)


@scenario(versions=("3.1.4", "3.1.4p24", "3.1.7"))
def volume_exports(d):
    """Exports 130 to 132: the pan table in use, a pair of volumes from three volumes and three angles, and what a
    channel's volume makes of a value."""
    d.start()
    call = lambda n, *a: harness.signed(d.sim.call("snd989", n, *a))
    s16 = lambda v: (v & 0xFFFF ^ 0x8000) - 0x8000
    at = d.sim.alloc(8)
    for number, table in ((1, LINES), (0, CURVE)):
        d.cmd(0x53, number)
        d.sim.run(0)
        place = d.sim.call("snd989", 130)
        words = [s16(v) for w in d.sim.words(place, 180) for v in (w, w >> 16)]
        expect(d, "table", list(zip(words[::2], words[1::2])), table)
    for volumes, angles, flags in (((127, 127, 127), (0, 0, 0), 7), ((100, 90, 127), (300, 100, 20), 0),
                                   ((64, 127, 33), (-90, 10, -700), 5)):
        d.sim.write(at, [0])
        call(131, volumes[0], angles[0], volumes[1], angles[1], volumes[2], angles[2], at, flags)
        a = 258 * squared(volumes[0])
        for v in (volumes[2], volumes[1]):
            a = trunc(a * squared(v), 127)
        word = d.sim.words(at, 1)[0]
        expect(d, f"pair {volumes} {angles}", (s16(word), s16(word >> 16)), pan_pair(min(a, 32766), sum(angles)))
    d.cmd(0x09, 3, 0x300)
    d.sim.free(at)
    for value in (32766, -32766, 1234, -5, 0):
        expect(d, f"value {value}", [call(132, value, c) for c in (0, 3, 15)],
               [value, trunc(value * (0x300 * 0x300 >> 10), 1024), value])


# ---- reverb ----

SIZES = {1: 9920, 2: 8000, 3: 18496, 7: 98368}


def reverb_writes(d, since=0):
    out = []
    for r in d.sim.trace("set_param", "set_addr", "core_attr", "effect", "clear_effect", "clean_effect"):
        if r.time >= since and not (r.kind == "set_param" and r.register not in ("EVOLL", "EVOLR")):
            out.append((r.tick, r.kind if "effect" in r.kind else f"{r.register}[{r.where}]",
                        r.value if r.register else tuple(r.args.values())))
    return out


@scenario(versions=("3.1.7",))
def reverb_by_the_tick(d):
    """The command does not wait: the tick clears the memory, asks for the end of it, and only then switches the
    effect on."""
    d.start()
    d.ticks(2)
    since, tick = d.sim.time, d.sim.tick
    d.cmd(0x0E, 2, 3)
    d.cmd(0x0F, 2, 100, 200)
    expect(d, "at once", [w[1:] for w in reverb_writes(d, since)],
           [("EEA[1]", 0x1FFFFF), ("effect", (1, 3, 0, 0, 0, 0))])
    d.ticks(1)
    w = reverb_writes(d, since)[2:]
    expect(d, "cleared", w, [(tick + 1, "clean_effect", (1, 0, 3))])
    d.ticks(4)
    w = reverb_writes(d, since)[3:]
    expect(d, "switched on", [x[1:] for x in w], [("EVOLL[1]", 100), ("EVOLR[1]", 200), ("EFFECT_ENABLE[1]", 1)])
    d.check("when", w[0][0] - tick)
    since = d.sim.time
    d.cmd(0x0F, 2, 300, 400)
    expect(d, "depth at once", [x[1:] for x in reverb_writes(d, since)], [("EVOLL[1]", 300), ("EVOLR[1]", 400)])
    d.ticks(12)


@scenario(versions=("3.1.7",), options={"spu_rate": 200000})
def reverb_waits_for_the_memory(d):
    """However long the clearing takes: the depth is held back until it is over, both cores by themselves."""
    d.start()
    d.ticks(2)
    since, tick = d.sim.time, d.sim.tick
    d.cmd(0x50, 3, 1, 0x700, 5, 6)
    d.ticks(40)
    w = reverb_writes(d, since)
    d.check("writes", w)
    expect(d, "order", [n for _, n, _ in w],
           ["EEA[0]", "effect", "EEA[1]", "effect", "clean_effect", "clean_effect", "EVOLL[0]", "EVOLR[0]",
            "EFFECT_ENABLE[0]", "EVOLL[1]", "EVOLR[1]", "EFFECT_ENABLE[1]"])
    expect(d, "channels", [v for _, n, v in w if n == "clean_effect"], [(0, 0, 1), (1, 1, 1)])
    ticks = SIZES[1] / 200000 * 240
    expect(d, "waited", ticks < w[6][0] - tick < ticks + 3, True)


@scenario(versions=("3.1.7",))
def reverb_without_a_channel(d):
    """With both transfer channels taken the command returns, and the tick tries until it gets one."""
    d.start()
    call = lambda n, *a: harness.signed(d.sim.call("snd989", n, *a))
    expect(d, "channels", [call(88) for _ in range(3)], [0, 1, -1])
    since = d.sim.time
    d.cmd(0x0E, 1, 2)
    d.ticks(20)
    expect(d, "nothing", [n for _, n, _ in reverb_writes(d, since)], ["EEA[0]", "effect"])
    call(89, 1)
    d.ticks(5)
    expect(d, "then", [(n, v) for _, n, v in reverb_writes(d, since)][2:],
           [("clean_effect", (0, 1, 2)), ("EVOLL[0]", 0), ("EVOLR[0]", 0), ("EFFECT_ENABLE[0]", 1)])
    expect(d, "given back", call(88), 1)


@scenario(versions=("3.1.3", "3.1.4"))
def reverb_waits_for_a_channel(d):
    """With both transfer channels taken the command looks again every 33 ms."""
    d.start()
    call = lambda n, *a: harness.signed(d.sim.call("snd989", n, *a))
    expect(d, "channels", [call(88) for _ in range(3)], [0, 1, -1])
    since = d.sim.time
    c = d.sim.rpc_start(harness.COMMANDS, 0x0E, [1, 2], 12)
    d.ticks(20)
    expect(d, "waits", d.sim.rpc_poll(c) is None, True)
    expect(d, "the loading service does not", d.load(0x6A, 0, 0, 0, 0), 0)
    call(89, 0)
    before = d.sim.time
    d.sim.rpc_result(c)
    expect(d, "within 34 ms", d.sim.time - before < 0.034, True)
    expect(d, "cleared", [(n, v) for _, n, v in reverb_writes(d, since)][-1], ("clear_effect", (0, 0, 2)))
    d.ticks(12)


@scenario(versions=("3.1.7",))
def reverb_type_twice(d):
    """Of two types in the same tick only the last one is cleared, once; a type that the core has already clears nothing."""
    d.start()
    d.ticks(2)
    d.cmd(0x0E, 2, 3)
    d.cmd(0x0E, 2, 1)
    d.ticks(20)
    expect(d, "cleared", [v for _, n, v in reverb_writes(d) if n == "clean_effect"], [(1, 0, 1)])
    since = d.sim.time
    d.cmd(0x0E, 2, 1)
    d.ticks(20)
    expect(d, "the same", [w[1:] for w in reverb_writes(d, since)], [("effect", (1, 1, 0, 0, 0, 0))])
    expect(d, "channels", [harness.signed(d.sim.call("snd989", 88)) for _ in range(3)], [0, 1, -1])


@scenario(versions=[v for v in ("3.0.0", "3.0.1", *FROM_13) if v not in harness.NO_REVERB])
def reverb_type_of_a_fresh_driver(d):
    """No type at all, -1, is what a core has after the start: it is passed on and changes nothing."""
    d.start()
    since = d.sim.time
    d.cmd(0x0E, 3, -1)
    d.ticks(12)
    expect(d, "writes", [w[1:] for w in reverb_writes(d, since)],
           [("effect", (core, 0xFFFFFFFF, 0, 0, 0, 0)) for core in (0, 1)])
