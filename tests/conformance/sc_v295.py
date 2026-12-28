# SPDX-License-Identifier: MIT
"""Version 2.9.5, which has no music: the sections "2.9.5" of all pages. What it
shares with 2.9.3 is checked by the other files."""
import functools
import struct
import harness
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
def startup_takes_no_flags(d):
    """A second word of command 0 changes nothing: messages stay on."""
    d.start(2)
    d.cmd(0x54, 0, 0, 0)
    d.check("a name that no bank has", d.cmd(0x5C, *struct.unpack("<11I", struct.pack("<8sii16shh4sI", b"NOBODY", 0, 0, b"none", 0, 0, bytes(4), 0))))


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
