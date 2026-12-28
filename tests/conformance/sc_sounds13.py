# SPDX-License-Identifier: MIT
"""What 2.9.13 does and no version before it (the sections "2.9.13" of 20-voices.md, 30-sounds.md, 40-banks.md and
60-blocks.md). More is in sc_sounds3.py and sc_grains3.py."""
import makebank
from grains import *  # noqa: F403
from sc_grains3 import errors, errors_so_far, scenario

ONLY = ("2.9.13",)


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
