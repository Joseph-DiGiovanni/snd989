# SPDX-License-Identifier: MIT
"""Music in the build of 3.1.7 that has it, and in part in 3.0.0, where it differs from 2.9.8 (docs/spec/50-midi.md, "3.0.0"
and "3.1.7 with music"). The
scenarios of sc_midi.py hold too."""
import functools
import struct
import tempfile

import harness
import makebank as mb
from sc_banks import files, name
from sc_banks3 import catch_errors, disc, errors, export
from sc_midi import KEY, LONG, SLOW, bank, end, on, play, playing, program, tone

scenario = functools.partial(harness.scenario, versions=("3.1.7m",))
WITH_3_0 = ("3.0.0", "3.0.1", "3.1.7m")
FREE = 0x1FAFC0


# ---- playing ----

def squared(x):
    return x * x // 127


def level(velocity, channel, tones, instrument, sound):
    a = 258 * squared(velocity * channel // 127) * squared(tones) // 127
    return min(a * squared(instrument) // 127 * squared(sound) // 127, 0x7FFE)


@scenario(versions=WITH_3_0)
def ramps_by_speed(d):
    """Mode 4 of 0x22: the time is that for 127."""
    d.start()
    for first, goal in ((1024, 0), (1024, 512), (300, 1024)):
        play(d, bank([on() + end()], kind=4), start=False, volume=first)
        d.ticks(3)
        d.cmd(0x22, d.h, goal, 240, 4)
        seen = [d.voice(d.playing()[0])["volume_left"]]
        for _ in range(250):
            d.ticks(1)
            seen.append(d.voice(d.playing()[0])["volume_left"])
        moved = [i for i in range(250) if seen[i + 1] != seen[i]]
        d.check(f"{first} to {goal}", (seen[-1], moved[-1] if moved else 0))


# ---- loading ----

def sound(d, at):
    d.cmd(8)
    h = d.cmd(0x11, at, 0, 0x400, 0, 0, 0)
    d.ticks(2)
    d.check("plays", (h != 0, len(d.playing())), (True, 1))
    d.cmd(0x15, h)
    d.ticks(3)


@scenario(versions=WITH_3_0, options=dict(root=tempfile.gettempdir()), iso=disc)
def sequence_files_by_export(d):
    """Exports 12 to 14 and commands 0x04, 0x05 and 0x07; the bank hook hears nothing of them."""
    d.start()
    catch_errors(d)
    d.sim.write(at := d.sim.alloc(8), [d.sim.callback(2, args=2), 0])
    export(d, 107, at)
    part = mb.sequence(on() + end(), "SONG", "MORE")
    free = d.sim.call("sysmem", 8)
    with files(more=mb.sequence_file(part)) as folder:
        title = name(folder, "more")
        d.sim.write(at := d.sim.alloc(len(title)), title)
        for load in (lambda: export(d, 12, at, 0), lambda: d.cmd(4, 0, title), lambda: d.load(4, 0, title), lambda: export(d, 13, 60, 0),
                     lambda: d.cmd(5, 60, 0), lambda: d.load(5, 60, 0)):
            sequence = load()
            d.check("loaded", sequence != 0, True)
            errors(d, "no bank for it", (0x5B, struct.unpack("<I", b"SONG")[0]))
            export(d, 14, sequence)
    d.sim.free(at)
    d.check("memory", free - d.sim.call("sysmem", 8), 0)
    d.check("hook", [r for r in d.sim.trace("callback") if r.id == 2], [])


@scenario(versions=WITH_3_0)
def shutdown(d):
    """With a group that plays, and sequences of their own."""
    d.start()
    play(d, bank([on() + end()], programs=[mb.program([tone(adsr2=SLOW)])]), start=False)
    d.ticks(4)
    since = d.sim.time + 1e-6
    d.cmd(1)
    d.check("writes", [(r.register, r.where, r.value) for r in d.sim.trace("set_param", "set_switch") if r.time >= since])
    d.start()
    d.at = 0
    play(d, bank([on() + end()]), start=False)
    d.ticks(3)
    d.check("again", (len(d.playing()), d.cmd(0x4A) < FREE), (1, True))
