# SPDX-License-Identifier: MIT
"""Loading, linking and unloading banks (docs/spec/40-banks.md)."""

import makebank as mb
from harness import scenario

# Sectors of a music bank and of a block bank.
DISC = (126459, 123171)


NOTES = mb.track((0, mb.note_on(0, 60, 100)), (0x1000, mb.note_on(0, 64, 100)), (0x1000, mb.end()))


def load(d, data, link=True):
    bank = d.bank(data, link=link)
    d.check("loaded", bank != 0, True)
    return bank


def play(d, bank, index=0):
    return d.cmd(0x11, bank, index, 0x400, 0, 0, 0)


# ---- sequences of their own ----

def held(id, key):
    return mb.group([mb.sequence(mb.track((0, mb.note_on(0, key, 100)), (0x4000, mb.end())), id)], id)


def name(folder, title):
    return f"host:{folder}/{title}".encode() + b"\0"


def file_steps(d):
    """How the files were opened, read and closed so far, without the moves in between."""
    return [(r.what, r.argument, r.result if r.what == 2 else 0) for r in d.sim.trace("file") if r.what != 3]


@scenario(iso=True)
def files_of_the_disc(d):
    """cdrom0: names. The disc has no bank as a file."""
    d.start()
    for title in (b"cdrom0:\\SYSTEM.CNF;1\0", b"cdrom0:\\NOTHING.BNK;1\0"):
        d.check(f"{title}", d.load(2, 0, title), 0)
        d.check(f"{title}: last error", d.cmd(0x52))
        d.check(f"{title} from 0x7000", d.load(2, 0x7000, title), 0)
        d.check(f"{title} from 0x7000: last error", d.cmd(0x52))
    d.check("steps", file_steps(d))


# ---- memory that does not suffice ----

def leave(d, size):
    """Takes all of the IOP's memory but one piece of `size` bytes. Calls of exports then have no stack."""
    gap, piece = d.sim.alloc(size), 0x100000
    while piece >= 0x100:
        try:
            d.sim.alloc(piece)
        except MemoryError:
            piece //= 2
    d.sim.free(gap)


@scenario(iso=True)
def disc_byte_reader(d):
    """Export 98 at every kind of place and size."""
    d.start()
    music, _ = DISC
    at = d.sim.alloc(0x3000)
    for sector, offset, size in ((0, 0, 32), (0, 100, 5000), (0, 2047, 2), (1, 0, 2048), (1, 0, 4096),
                                 (0, 4100, 10), (3, 0, 4097), (0, 1, 2048)):
        d.check(f"{sector} {offset} {size}", d.sim.call("snd989", 98, music + sector, offset, size, at))
        d.check(f"{sector} {offset} {size}: data", bytes(d.sim.ram[at:at + size]))
