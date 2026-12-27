# SPDX-License-Identifier: MIT
"""The driver starts, answers, plays a sound of each kind of bank and shuts down."""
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
