# SPDX-License-Identifier: MIT
"""The driver starts, answers, plays a sound of each kind of bank and shuts down."""
import makebank as mb
from harness import scenario


@scenario()
def start_and_shutdown(d):
    """Startup, 60 ticks and shutdown, and all of it a second time."""
    for _ in range(2):
        d.start()
        d.check("marks", (d.reply[0], d.reply[2]), (-1, -1))
        for core in 0, 1:
            d.check(f"core {core}", d.core(core))
        d.ticks(60)
        d.check("ticks since load", d.cmd(0x41))
        d.cmd(1)
        d.check("playing", d.playing(), [])
        d.run(0.1)


@scenario()
def load_only(d):
    """Loading the module touches nothing."""
    d.run(0.5)
    d.check("records", len([r for r in d.sim.trace() if r.kind != "printf"]), 0)


@scenario()
def block_sound(d):
    """A block sound that loops, one that ends, and their bank unloaded."""
    d.start()
    data = mb.block_bank([mb.sound([mb.play(mb.tone(0))], flags=1),
                          mb.sound([mb.play(mb.tone(1, pan=90), delay=5)])])
    bank = d.bank(data)
    d.check("loaded", bank != 0, True)
    d.check("loops", [d.cmd(0x1A, bank, i) != 0 for i in (0, 1)], [True, False])
    sounds = [d.cmd(0x11, bank, i, 0x400, 0, 0, 0) for i in (0, 1)]
    d.check("sounds", [d.handle(h) for h in sounds])
    d.ticks(6)
    d.check("playing", d.playing(), [0, 1])
    d.check("voices", [d.voice(n) for n in d.playing()])
    d.ticks(100)
    d.check("still there", [d.cmd(0x19, h) != 0 for h in sounds], [True, False])
    d.cmd(6, bank)
    d.ticks(10)
    d.check("playing", d.playing(), [])
