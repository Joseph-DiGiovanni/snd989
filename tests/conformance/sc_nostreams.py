# SPDX-License-Identifier: MIT
"""What is left of streams and of the ring in the builds without them (docs/spec/70-streams.md and 80-ring.md, "3.0.1" and "3.1.4,
pre-release 24")."""
from harness import scenario
from sc_streams import call

NONE = "3.1.4p24"       # the build that has no ring either


def errors(d):
    d.sim.call("snd989", 100, d.sim.callback(1, args=4))


def causes(d):
    return [(r.a0, r.a1) for r in d.sim.trace() if r.kind == "callback"]


def quiet(d, start):
    """Nothing is read, sent or written to the chip since a place in the trace."""
    return [r.kind for r in d.sim.trace()[start:] if r.kind in ("cd_read", "cd_command", "sif_dma", "voice_trans", "block_trans") or r.register]


@scenario(streams=False)
def stream_commands(d):
    """All have the answer 0, those without a result leave the packet and the reply alone, and only 0x2B reports an error."""
    d.start()
    errors(d)
    d.ticks(2)
    start = len(d.sim.trace())
    d.check("set up", d.cmd(0x2A, 2, 0x2000, 1, 1), 0)
    d.check("start", d.cmd(0x2C, 100, 0, 1024 << 16, 0, 2, 0, 0, 0), 0)
    for command in (0x30, 0x31, 0x32, 0x33, 0x4F, 0x19):
        d.check(f"{command:#x}", [d.cmd(command, handle) for handle in (0, 0x84000001)], [0, 0])
    d.check("drive", [d.cmd(0x36, 0), d.cmd(0x36, 1), d.cmd(0x37)], [0, 0, 0])
    d.check("no error", causes(d), [])
    d.check("0x2B", (d.cmd(0x2B), causes(d)), (0, [(0x6C, 0)]))
    d.sim.write(d.packet, [1, 2, 3, 4, 77], d.sim.ee)
    for command, words in ((0x2D, (5,)), (0x2E, (5,)), (0x2F, (5,)), (0x34, ()), (0x35, ()), (0x38, (100, 2, 0x400000)), (0x62, (0, 0)),
                           (0x63, (5, 0, 0, 0)), *([(0x69, ())] if d.version == NONE else [])):
        d.cmd(command, *words)
    d.ticks(20)
    d.check("packet", d.packet_words()[:5], [1, 2, 3, 4, 77])
    d.check("quiet", quiet(d, start), [])
    d.check("in one call", d.batch((0x19, 0), (0x2A, 1, 0x2000, 1, 0), (0x34,), (0x38, 100, 2, 0x400000), (0x36, 1)))


@scenario(streams=False)
def stream_exports(d):
    """They return 0, and the reads of the drive are not there."""
    d.start()
    errors(d)
    at = d.sim.alloc(0x1000)
    d.sim.write(at, b"\x5a" * 0x1000)
    start = len(d.sim.trace())
    for ordinal, words in ((48, (2, 0x2000, 1, 1)), (49, (100, 0, 0, 0, 1024, 0, 2, 0, 0, 0)), (53, (5,)), (58, (5,)), (59, (5,)), (60, (5,)),
                           (61, (0,)), (61, (1,)), (62, (100, 1, at)), (63, (100, 1, 0x400000)), (64, (1,)), (64, (0,)), (65, ()), (66, ()),
                           (99, (5,)), (120, (0,)), *([(127, (at, at))] if d.version == NONE else [])):
        d.check(f"{ordinal}", call(d, ordinal, *words), 0)
    for ordinal in (50, 51, 52, 54, 55, 56, 57, 121, 122):
        call(d, ordinal, 5, 0, 0)
    d.ticks(5)
    d.check("nothing done", [quiet(d, start), causes(d), bytes(d.sim.ram[at:at + 0x1000]) == b"\x5a" * 0x1000], [[], [], True])


@scenario(streams=False)
def transfer_channels(d):
    d.start()
    d.check("88", [call(d, 88) for _ in range(3)], [0, 1, -1])
    call(d, 89, 1)
    d.check("again", [call(d, 88), call(d, 88)], [1, -1])
    call(d, 89, 0)
    call(d, 89, 1)


@scenario(versions=("3.1.4p24",))
def ring_commands(d):
    d.start()
    errors(d)
    free, start = d.sim.call("sysmem", 8), len(d.sim.trace())
    d.check("open", [d.cmd(0x3B, size, 0, 1024, 0, 2, format) for size, format in ((0x6000, 2), (0x400, 3), (6, 2))], [0, 0, 0])
    for command, words in ((0x3E, (0, 0x6000, 0, 0, 0)), (0x58, (512, 90)), (0x5A, (0, 0)), (0x3D, ()), (0x3C, ())):
        d.cmd(command, *words)
    d.check("places", [d.cmd(0x3F), d.cmd(0x40), d.cmd(0x5B)], [0, 0, 0])
    call(d, 112, 512, 90)
    d.check("nothing", [quiet(d, start), causes(d), d.sim.call("sysmem", 8) - free], [[], [], 0])
