# SPDX-License-Identifier: MIT
"""What 3.0.0 does with streams unlike 2.9.13 (docs/spec/70-streams.md, "3.0.0")."""
from sc_streams import FILES, errors, finish, play, setup
from sc_streams3 import Source, causes, mark, new_scenario, since, start_source

ONLY = dict(versions=("3.0.0",))
RING_EE_BLOCK, RING_IOP = 0x8000, 0x10000       # two more flags


# ---- files from a ring in the main processor's memory ----

def taken(d, source, start):
    """(from the beginning of the ring, size) of what was fetched from it since a mark."""
    return [(r.ee - source.ring, r.size) for r in since(d, start) if r.kind == "other_data" and r.ee != source.at]


@new_scenario(**ONLY)
def one_kind_of_ring_only(d):
    """The flags 0x8000 and 0x10000 are not looked at: the words are sectors of the disc."""
    setup(d)
    for flag in (RING_EE_BLOCK, RING_IOP):
        start = mark(d)
        handle = play(d, "short", flags=flag)
        finish(d, handle)
        d.check("from the disc", [r.sector for r in since(d, start) if r.kind == "cd_read"], [FILES["short"][0]] * 2)


def refused(offset, *wanted):
    """offset: from the beginning of the block, of what can not be fetched."""
    def run(d):
        setup(d, 2)
        errors(d)
        source = Source(d, FILES["two"][1])
        handle = start_source(d, source)
        d.ticks(3)
        d.check("ended", d.cmd(0x4F, handle), -1)
        d.check("causes", causes(d), list(wanted))
        d.ticks(5)
    return run
