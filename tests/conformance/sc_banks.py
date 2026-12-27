# SPDX-License-Identifier: MIT
"""Loading, linking and unloading banks (docs/spec/40-banks.md)."""


def load(d, data, link=True):
    bank = d.bank(data, link=link)
    d.check("loaded", bank != 0, True)
    return bank


def play(d, bank, index=0):
    return d.cmd(0x11, bank, index, 0x400, 0, 0, 0)


def name(folder, title):
    return f"host:{folder}/{title}".encode() + b"\0"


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
