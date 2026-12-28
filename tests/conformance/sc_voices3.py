# SPDX-License-Identifier: MIT
"""Voices of the versions from 3.1.3 on where they differ from 2.9.8: volumes, theft, the lock, noise, reverb.

As in sc_voices.py, values that docs/spec/20-voices.md gives by a rule are compared with that rule."""
import random

import harness
import sc_library as library
import sc_streams3 as streams
import sc_voices as old
from harness import scenario
from sc_voices import FREE, effect_bank, expect, mark, plain, play, registers, trunc, writes

NEW = ("3.1.3",)
FROM_13 = ("2.9.13", "3.1.3")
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


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3"))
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


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3"))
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


# ---- taking a voice ----

@scenario(versions=("3.0.0", "3.0.1", "3.1.3"))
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


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def split(d):
    """Command 0x0D as before; reserving the voices leaves them silent. Without reverb the mixer stays as it is."""
    d.start()
    m = mark(d)
    d.cmd(0x0D, 1, 1)
    expect(d, "on", [w[1:] for w in writes(d, m)], [("MMIX[1]", 0xF0F)] * True)
    expect(d, "split", [d.cmd(0x44, c, 126) for c in (0, 1, 2, 15, 1)], [24, 0, 25, 26, 1])
    m = mark(d)
    d.cmd(0x0D, 0, 0)
    expect(d, "off", [w[1:] for w in writes(d, m)], [("MMIX[1]", 0xF0C)] * True)
    expect(d, "whole", [d.cmd(0x44, c, 126) for c in (1, 0)], [2, 3])


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3"))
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


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def lock_of_another_thread(d):
    """Export 71 fails while another thread has the lock. Anyone can release it."""
    d.start()
    call = lambda n, *a: d.sim.call("snd989", n, *a)
    d.sim.call("snd989", 100, d.sim.callback(1, args=4))
    expect(d, "taken by a command", d.cmd(0x43), 1)
    expect(d, "not by another thread", call(71, 0, 0), 0)
    before = d.cmd(0x41)
    call(74)
    d.ticks(3)
    expect(d, "ticks", d.cmd(0x41) - before, 3)
    expect(d, "errors", [r.a0 for r in d.sim.trace("callback")], [])
    expect(d, "now", call(71, 0, 0), int(True))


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


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3"))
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


# ---- reverb ----

SIZES = {1: 9920, 2: 8000, 3: 18496, 7: 98368}


def reverb_writes(d, since=0):
    out = []
    for r in d.sim.trace("set_param", "set_addr", "core_attr", "effect", "clear_effect", "clean_effect"):
        if r.time >= since and not (r.kind == "set_param" and r.register not in ("EVOLL", "EVOLR")):
            out.append((r.tick, r.kind if "effect" in r.kind else f"{r.register}[{r.where}]",
                        r.value if r.register else tuple(r.args.values())))
    return out


@scenario(versions=("3.1.3",))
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


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def reverb_type_of_a_fresh_driver(d):
    """No type at all, -1, is what a core has after the start: it is passed on and changes nothing."""
    d.start()
    since = d.sim.time
    d.cmd(0x0E, 3, -1)
    d.ticks(12)
    expect(d, "writes", [w[1:] for w in reverb_writes(d, since)],
           [("effect", (core, 0xFFFFFFFF, 0, 0, 0, 0)) for core in (0, 1)])
