# SPDX-License-Identifier: MIT
"""Voices of version 2.9.13 where they differ from 2.9.8.

As in sc_voices.py, values that docs/spec/20-voices.md gives by a rule are compared with that rule."""
import sc_voices as old
from harness import scenario
from sc_voices import effect_bank, expect, mark, plain, play, trunc, writes
FROM_13 = ("2.9.13",)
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


@scenario(versions=FROM_13)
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


@scenario(versions=FROM_13)
def split(d):
    """Command 0x0D as before; reserving the voices leaves them silent."""
    d.start()
    m = mark(d)
    d.cmd(0x0D, 1, 1)
    expect(d, "on", [w[1:] for w in writes(d, m)], [("MMIX[1]", 0xF0F)])
    expect(d, "split", [d.cmd(0x44, c, 126) for c in (0, 1, 2, 15, 1)], [24, 0, 25, 26, 1])
    m = mark(d)
    d.cmd(0x0D, 0, 0)
    expect(d, "off", [w[1:] for w in writes(d, m)], [("MMIX[1]", 0xF0C)])
    expect(d, "whole", [d.cmd(0x44, c, 126) for c in (1, 0)], [2, 3])


@scenario(versions=FROM_13)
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


@scenario(versions=FROM_13)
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


@scenario(versions=FROM_13)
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


@scenario(versions=FROM_13)
def reverb_type_of_a_fresh_driver(d):
    """No type at all, -1, is what a core has after the start: it is passed on and changes nothing."""
    d.start()
    since = d.sim.time
    d.cmd(0x0E, 3, -1)
    d.ticks(12)
    expect(d, "writes", [w[1:] for w in reverb_writes(d, since)],
           [("effect", (core, 0xFFFFFFFF, 0, 0, 0, 0)) for core in (0, 1)])
