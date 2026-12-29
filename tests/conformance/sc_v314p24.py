# SPDX-License-Identifier: MIT
"""What pre-release 24 of version 3.1.4 leaves out, and what is only in it (docs/spec/10-module.md, 40-banks.md)."""
import grains
from harness import scenario

ONLY = ("3.1.4p24",)
SILENT = (0x0E, 0x0F, 0x10, 0x2D, 0x2E, 0x2F, 0x34, 0x35, 0x38, 0x3C, 0x3D, 0x3E, 0x50, 0x51, 0x58, 0x5A, 0x62, 0x63, 0x64, 0x69)


@scenario(versions=ONLY)
def loads_look_for_the_end_of_a_transfer(d):
    """Not woken by it, but every 1,666 microseconds: so a load of any small bank takes that long at least."""
    d.start()
    for size in 0x100, 0x1000, 0x8000:
        data = grains.makebank.block_bank([grains.sound([grains.tone()])], [bytes(range(16)) * (size // 16)])
        at = d.ee_data(data)
        since = d.sim.time
        bank = d.load(0x57, at)
        end = next(r.time for r in reversed(d.sim.trace("dma_done")))
        d.check(f"{size:#x} bytes: took 1.6 ms", d.sim.time - since > 0.0016, True)
        d.check(f"{size:#x} bytes: a while after the transfer", d.sim.time - end < 0.0018, True)
        d.cmd(6, bank)
