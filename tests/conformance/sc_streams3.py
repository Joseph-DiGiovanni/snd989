# SPDX-License-Identifier: MIT
"""Streams as version 2.9.13 plays them (docs/spec/70-streams.md, the section at its end).

The files and commands are those of sc_streams.py. What a scenario expects is worked out from the specification, not
taken from a run."""
import math
from harness import scenario
from sc_streams import FILES, H, SECTOR, call, disc, errors
SINCE_2913 = ("2.9.13",)
PRELOAD_NOT, TWO_VOICES, OWN_VOLUME, IN_IOP, IN_EE = 8, 0x20, 0x40, 0x800, 0x2000


def new_scenario(**options):
    return scenario(**{"iso": disc, "versions": SINCE_2913, **options})


# ---- what is expected ----

def since(d, start=0):
    return d.sim.trace()[start:]


def mark(d):
    return len(d.sim.trace())


def writes(d, start, *registers):
    """(register, voice or core, value) of the writes since a mark."""
    return [(r.register, r.where, r.value) for r in since(d, start) if r.register in registers]


def causes(d, start=0):
    """The errors since a mark, each its cause and first value."""
    return [(r.a0, r.a1) for r in since(d, start) if r.kind == "callback" and r.id == 1]


def pieces(d, start=0):
    """(address, size) of the transfers to the sound chip."""
    return [(r.spu, r.size) for r in since(d, start) if r.kind == "voice_trans"]


def square(x):
    return x * x // 127


def level(v, pan, channel=127, channel_pan=0, part=127, part_pan=0):
    """VOLL and VOLR of a stream's voice that has just been started, its channel's volume being 1024. v, channel and
    part are in 127ths. Output mode 0, angles in the front half only."""
    a = 258 * square(v) * 127 // 127 * square(channel) // 127 * square(part) // 127
    i = (pan + channel_pan + part_pan + 90) % 360
    if i == 180:                        # straight to the right
        return 0, a >> 1
    assert i < 180 and i != 1
    return tuple(a * int(16383 * f(math.radians(i / 2))) // 16383 >> 1 for f in (math.cos, math.sin))


def tail(version):
    return (0x080F, 0x1FC0)


def base(d):
    """The address of the first stream buffer in the sound chip."""
    return pieces(d)[0][0]


@new_scenario()
def drive_speed_before_streaming(d):
    """Exports 62 and 64 without streaming: spindlctrl is 1 until 0x2A has set it."""
    d.start()
    at = d.sim.alloc(2 * SECTOR)

    def read():
        d.check("read", [call(d, 62, FILES["data"][0], 1, at), call(d, 64, 0), call(d, 66)], [1, 0, 0])
        return [r.mode for r in d.sim.trace() if r.kind == "cd_read"][-1] & 255
    d.check("at first", read(), 1)
    d.check("set up", d.cmd(0x2A, 1, 2 * H, 3, 1), 1)
    d.cmd(0x35)
    d.check("after it", read(), 3)


def key_ons(d, start=0):
    return [w[2] for w in writes(d, start, "KON") if w[2]]


def started_with(d, start=0):
    """(tick, VOLL, VOLR) of voice 0 each time it is set up for a file."""
    out, pair = [], []
    for r in since(d, start):
        if r.register in ("VOLL", "VOLR") and r.where == 0:
            pair.append(r.value)
        if r.register == "SSA" and r.where == 0:
            out.append(tuple(pair[-2:]))
    return out


@new_scenario()
def command_without_a_function(d):
    """0x2B and export 120."""
    d.start()
    errors(d)
    d.check("results", [d.cmd(0x2B), call(d, 120)], [0, 0])
    d.check("causes", causes(d), [(0x6C, 0)] * 2)


# ---- files of the games' discs ----

# A VAG and a VPK with two channels.
RETAIL = {}
