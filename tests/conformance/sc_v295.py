# SPDX-License-Identifier: MIT
"""Version 2.9.5, which has no music: the sections "2.9.5" of all pages. What it
shares with 2.9.3 is checked by the other files."""
import functools
import struct
import grains
import makebank as mb
import sc_ring
from harness import scenario as any_scenario

scenario = functools.partial(any_scenario, versions=("2.9.5",))


def catch_errors(d):
    d.sim.call("snd989", 100, d.sim.callback(1))
    d.seen = 0


def errors(d, name, *expected):
    """The errors since the last call of this, each (code, number, number)."""
    records = d.sim.trace("callback")
    d.check(name, [(r.a0, r.a1, r.a2) for r in records[d.seen:] if r.id == 1],
            [(*e, 0, 0)[:3] if isinstance(e, tuple) else (e, 0, 0) for e in expected])
    d.seen = len(records)


def export(d, ordinal, *arguments):
    return harness.signed(d.sim.call("snd989", ordinal, *arguments))


@scenario()
def commands_and_exports_end(d):
    """The last command is 0x5F and the last export 118."""
    d.start()
    d.cmd(9, 3, 0x155)
    d.check("results", [(d.cmd(0x0A, 3), d.cmd(n, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0))[1] for n in range(0x5C, 0x60)])
    d.check("unsupported in later versions", (d.cmd(0x0A, 3), d.cmd(0x2B))[1])
    d.check("exports", len(d.sim.exports("snd989")), 119)


@scenario()
def startup_takes_no_flags(d):
    """A second word of command 0 changes nothing: messages stay on."""
    d.start(2)
    d.cmd(0x54, 0, 0, 0)
    d.check("a name that no bank has", d.cmd(0x5C, *struct.unpack("<11I", struct.pack("<8sii16shh4sI", b"NOBODY", 0, 0, b"none", 0, 0, bytes(4), 0))))


@scenario()
def play_by_an_empty_name(d):
    """No bank means none, and not any bank."""
    d.start()
    data = mb.block_bank([mb.sound([mb.play(mb.tone(0))])], names=[("one", 0)], name="FIRST")
    d.bank(data)
    packet = lambda name, sound, flags=0: struct.unpack("<11I", struct.pack("<8sii16shh4sI", name, 0, 0, sound, 0, 0, bytes(4), flags))
    d.check("by its name", d.cmd(0x5C, *packet(b"FIRST", b"one")) != 0, True)
    d.check("without a bank", d.cmd(0x5C, *packet(b"", b"one")), 0)
    d.check("unknown sound", d.cmd(0x5C, *packet(b"FIRST", b"two")), 0)


@scenario()
def ring_region(d):
    """0x3B has the size of a channel's region in the sound chip. 0 is not taken for four times the ring's size."""
    d.start()
    catch_errors(d)
    free = d.cmd(0x4A)
    d.check("a region of 0", d.cmd(0x3B, sc_ring.SLOT, 0, 0x400, 0, 2, sc_ring.VOICE), 0)
    d.check("nothing taken", d.cmd(0x4A) == free, True)
    errors(d, "no region", (0x67, 0))
    d.cmd(0x3C)
    ring = d.cmd(0x3B, sc_ring.SLOT, 0x1000, 0x400, 0, 2, sc_ring.VOICE)
    d.check("taken", (ring != 0, free - d.cmd(0x4A)))
    d.cmd(0x3C)
    d.ticks(3)
    d.check("given back", d.cmd(0x4A) == free, True)
    errors(d, "errors")


@any_scenario()
def random_registers_with_high_below_low(d):
    """The count of numbers is then below 0, and its sign has no effect. Grain 0x1A with a number below
    -1 is the same."""
    from grains import goto_random, grain, mark, random_register, sound, tone, wait
    from sc_blocks_grains import show_all
    d.start()
    ranges = ((12, 10), (12, 9), (100, 0), (3, -3))
    show_all(d, sound([random_register(n, *r) for n, r in enumerate(ranges)]
                      + [tone(volume=-n) for n in (1, 2, 3, 4)] + [wait()]), times=60, ticks=2)
    show_all(d, sound([goto_random(12, 9), wait(), mark(12), tone(volume=30), wait(), mark(13), tone(volume=90), wait()]),
             sound([goto_random(5, 3), wait(), mark(5), tone(volume=60), wait()]), times=12, ticks=2)
    show_all(d, sound([grain(0x1A, -5), tone(), wait()]), times=12, ticks=6)


@any_scenario(versions=("2.9.5",))
def the_lowest_center_note(d):
    """-128 has no positive number in 8 bits; its pitch is not near that of -127."""
    d.start()
    for center in -128, -127:
        b = d.bank(grains.bank(grains.sound([grains.tone(center=center), grains.wait()])))
        h = d.cmd(0x11, b, 0, 1024, 0, 0, 0)
        d.ticks()
        for offset in 0, -300, 3000:
            d.cmd(0x20, h, offset)
            d.check(f"{center} {offset}", (pitch := d.sim.voices()[-1].pitch) > 1000, center == -128)
            d.check("pitch", pitch)
        d.cmd(0x18)
        d.ticks(2)
