# SPDX-License-Identifier: MIT
"""What 2.9.13 does and no version before it (the sections "2.9.13" of 20-voices.md, 30-sounds.md, 40-banks.md and
60-blocks.md). More is in sc_sounds3.py and sc_grains3.py."""
import makebank
from grains import *  # noqa: F403
from sc_grains3 import begin, errors, errors_so_far, level, levels, mono, scenario

ONLY = ("2.9.13",)


@scenario(ONLY)
def a_channel_volume_that_is_no_change(d):
    """Command 0x09 with the volume the channel has, after it has been brought into range, writes nothing."""
    d.start()
    b = d.bank(bank(sound([tone(), wait()], channel=3)))
    play(d, b, 0)
    d.ticks(2)
    seen = len(d.sim.trace())
    for channel, volume in (3, 1024), (3, 5000), (16, 1024), (3, 1000), (3, 1000), (16, 0), (16, -5):
        d.cmd(0x09, channel, volume)
    d.check("writes", [r.register for r in d.sim.trace()[seen:] if r.kind == "set_param"], ["VOLL", "VOLR", "MVOLL", "MVOLR"])


@scenario(ONLY)
def children_as_loud_as_a_word_says(d):
    """The volume of a child is at most 127 and never below 0, whatever the grain has."""
    mono(d)
    for volume, base in (300, 127), (-6, 0), (127, 127), (64, 64):
        b, h = begin(d, sound([child(1, volume=volume), wait()]), sound([tone(), wait()]))
        d.ticks(2)
        d.check(f"{volume}", [x for _, x in levels(d)], [level(1024, base, 127)])
        d.cmd(0x18)
        d.ticks(2)


@scenario(ONLY)
def a_load_from_iop_memory_without_sound_memory(d):
    """0x59 says that it has failed, and leaves nothing behind. Later versions do not return then."""
    d.start()
    errors(d)
    data = makebank.block_bank([makebank.sound([wait()])], [makebank.adpcm([4000, -4000] * 14336)])
    at = d.sim.alloc(len(data))
    d.sim.write(at, data)
    d.cmd(0x47, d.cmd(0x4B) - 0x400)
    free = d.sim.call("sysmem", 8)
    d.check("result", (d.load(0x59, at), d.cmd(0x52)), (0, 0x103))
    d.check("errors", [code for code, _ in errors_so_far(d)], [0x20, 0x1A, 0x12])
    d.check("memory", (d.sim.call("sysmem", 8) - free, d.cmd(0x4A)), (0, 0x400))
