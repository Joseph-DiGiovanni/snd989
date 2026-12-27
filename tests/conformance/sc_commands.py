# SPDX-License-Identifier: MIT
"""Commands and exports one by one, batches, unloading, music, pauses and shutdowns: 10-module.md, 20-voices.md, 40-banks.md
and 50-midi.md."""
import re
import harness
from harness import scenario
from sc_banks import name
from sc_reverb import mark, what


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


@scenario(args=("nonsense",))
def unknown_argument(d):
    """One that begins with no known name is reported."""
    d.start()
    d.check("reported", re.search(r"(cause|error) 7\b", d.sim.printed()) is not None, True)


@scenario()
def batches_of_commands(d):
    """Each command has 28 bytes of arguments and then its number."""
    d.start()
    results = d.batch((9, 3, 0x155), (0x0A, 3), (0x41,), (9, 3, 0x200), (0x0A, 3))
    d.check("results", (results[1], results[4]), (0x155, 0x200))
    d.check("tick", results[2] == d.cmd(0x41), True)
    for count in 1, 2, 38:
        for i in range(count):
            d.cmd(9, i % 7, 5 * i)
        d.check(f"{count}", d.batch(*((0x0A, i % 7) for i in range(count))), [d.cmd(0x0A, i % 7) for i in range(count)])
    d.check("marks", (d.batch((0x0A, 0)) and d.reply), [-1, 5 * 35, -1])


@scenario()
def sound_memory_by_the_library(d):
    d.start()
    first = export(d, 75, 0x100)
    d.check("places", (first, export(d, 76, 0x8000, 0x100), export(d, 76, 0x8000, 0x100)), (0x5040, 0x8000, 0))
    d.check("free", (export(d, 78), export(d, 79)), (0x200000 - 0x5040 - 0x200, 0x200000 - 0x8100))
    export(d, 77, first, 0x100)
    d.check("free after", (export(d, 78), export(d, 79)), (0x200000 - 0x5040 - 0x100, 0x200000 - 0x8100))


@scenario()
def digital_output_leaves_the_mixer(d):
    d.start()
    for flags in (0, 0), (0, 1), (1, 0), (1, 1), (2, 1):
        since = mark(d)
        d.cmd(0x0D, *flags)
        d.check(f"{flags}", what(d, since), [])


@scenario()
def first_voice_reserved(d):
    """Voice 0 is in state 2 when it is reserved, the others in state 3. It is given back like the others."""
    d.start()
    d.check("reserved", [d.cmd(0x44, 2, 5) for _ in range(3)], [0, 1, 2])
    d.check("states", [export(d, 69, n) for n in range(4)], [2, 3, 3, 0])
    for n in range(3):
        d.cmd(0x45, n)
    d.check("free", [export(d, 69, n) for n in range(4)], [0] * 4)


@scenario()
def memory_of_size_0(d):
    """0x47 gives the place that a piece would get, and takes nothing. 0x49 does so for a size of 0 without an error."""
    d.start()
    catch_errors(d)
    free = d.cmd(0x4A)
    d.check("place", (d.cmd(0x47, 0), d.cmd(0x47, 0), d.cmd(0x4A) == free), (0x5040, 0x5040, True))
    d.check("a piece", d.cmd(0x47, 64), 0x5040)
    d.cmd(0x49, 0x5040, 0)
    d.check("still taken", free - d.cmd(0x4A), 64)
    d.cmd(0x49, 0x5040, 64)
    d.check("given back", d.cmd(0x4A) == free, True)
    errors(d, "no errors")


@scenario()
def registers_of_music_are_not_checked(d):
    """0x29 for no music does nothing, whatever the register, and tells nothing."""
    d.start()
    catch_errors(d)
    for number in 15, 16, -1:
        d.cmd(0x29, 0, number, 5)
    errors(d, "no errors")
