# SPDX-License-Identifier: MIT
"""Music from 3.0.0 on, where it differs from 2.9.8 (docs/spec/50-midi.md, "3.0.0"). The scenarios of sc_midi.py hold too."""
import functools
import struct
import tempfile

import harness
import makebank as mb
from sc_banks import files, name
from sc_banks3 import catch_errors, disc, errors, export
from sc_midi import end, on

scenario = functools.partial(harness.scenario, versions=())
WITH_3_0 = ("3.0.0",)
FREE = 0x1FAFC0


# ---- playing ----

def squared(x):
    return x * x // 127


def level(velocity, channel, tones, instrument, sound):
    a = 258 * squared(velocity * channel // 127) * squared(tones) // 127
    return min(a * squared(instrument) // 127 * squared(sound) // 127, 0x7FFE)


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
