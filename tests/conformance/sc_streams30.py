# SPDX-License-Identifier: MIT
"""What 3.0.0 does with streams unlike 2.9.13 (docs/spec/70-streams.md, "3.0.0")."""
import harness
import makebank
import sc_streams as old
from grains import sound, tone, wait
from sc_streams import FILES, H, HEADER, LOOP, SECTOR, call, errors, finish, play, setup, vag
from sc_streams3 import RING_EE, Source, causes, mark, new_scenario, pieces, since, start_source

ONLY = dict(versions=("3.0.0",))
RING_EE_BLOCK, RING_IOP = 0x8000, 0x10000       # two more flags


@new_scenario(iso=old.disc, **ONLY)
def piece_that_waits_goes_behind_a_bank(d):
    """The end of a bank's transfer gives the channel to a piece that waits."""
    setup(d, 2)
    errors(d)
    data = makebank.block_bank([sound([tone(), wait()])], [vag(0x30000 // 16 * 28)[HEADER:]])
    at = d.sim.alloc(len(data))
    d.sim.write(at, data)
    handle = play(d, "long")
    while not d.cmd(0x31, handle):
        d.ticks(1)
    d.ticks(33)                             # two before the first change of halves
    d.check("a channel", call(d, 88), 0)
    start = mark(d)
    load = d.sim.rpc_start(harness.LOADS, 0x59, [at, 0, 0], 4)
    d.ticks(20)
    d.check("the bank", d.sim.rpc_poll(load) is not None, True)
    d.check("the piece", [p[1] == H for p in pieces(d, start)], [False, True])
    d.ticks(100)
    d.check("goes on", (d.cmd(0x4F, handle), causes(d)), (1, []))
    call(d, 89, 0)
    d.cmd(0x2F, handle)
    finish(d, handle)


# ---- files from a ring in the main processor's memory ----

def taken(d, source, start):
    """(from the beginning of the ring, size) of what was fetched from it since a mark."""
    return [(r.ee - source.ring, r.size) for r in since(d, start) if r.kind == "other_data" and r.ee != source.at]


@new_scenario(**ONLY)
def loop_from_a_ring(d):
    """The file stands in the ring again at the next multiple of H. What is passed over is not counted in the last word."""
    setup(d)
    errors(d)
    data = FILES["two"][1]
    source = Source(d, data.ljust(2 * H, b"\0") * 40, 4 * H)
    start = mark(d)
    handle = start_source(d, source, RING_EE | LOOP)
    written = 0
    for _ in range(300):                    # the address tells how far the driver is
        d.ticks(1)
        _, ring, at, _ = source.words()
        written += (at - ring - written) % (4 * H)
        source._write(written + 4 * H - source.written)
    rest = len(data) - H
    d.check("taken", taken(d, source, start)[:5],
            [(0, SECTOR), (0, H), (H, rest), (2 * H, H), (3 * H, rest)])
    _, ring, at, count = source.words()
    rounds, more = divmod(count, len(data))
    # what is passed over gets into the block only with the next piece
    d.check("not counted", (at - ring) % (4 * H), (rounds * 2 * H + (more or rest - H)) % (4 * H))
    d.check("goes on", (rounds > 3, d.cmd(0x4F, handle), causes(d)), (True, 1, []))
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario(**ONLY)
def short_loop_from_a_ring(d):
    """A VAG or a pair that fits in one half is taken once."""
    setup(d, 2)
    errors(d)
    data = FILES["short"][1]
    for second in (None, Source(d, data)):
        source = Source(d, data)
        handle = start_source(d, source, RING_EE | LOOP, second)
        d.ticks(200)
        d.check("taken", [s.words()[3] for s in (source, second) if s], [len(data)] * (2 if second else 1))
        d.check("plays on", d.cmd(0x4F, handle), 1)
        d.cmd(0x2F, handle)
        finish(d, handle)
    d.check("causes", causes(d), [])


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


# Driver.ee_data gives out the main processor's memory from its fifth megabyte on: first the ring, then the block.
_RING, _BLOCK = 0x400000, 0x40C000
for _name, _at, _causes in (("block", _BLOCK, [(0x72, 0), (0x6E, 0)]), ("header", _RING, [(0x6E, 0)]),
                            ("second piece", _RING + H, [(0x6E, 0)])):
    new_scenario(name=f"ring that can not be read, {_name}", options=dict(other_fault=_at), **ONLY)(refused(_at, *_causes))
