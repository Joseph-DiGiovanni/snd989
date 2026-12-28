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
    for source in "ee", "iop":
        bank = d.bank(data, source)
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


@scenario(music=True)
def music(d):
    """A group of two parts: the first starts the second, which plays three notes and repeats."""
    d.start()
    tracks = [mb.track((0, mb.script(0x13, 0, 5, 0x11, 1)), (0, mb.end())),
              mb.track((0, mb.program_change(0, 0)), (0, mb.note_on(0, 60, 100)), (240, mb.note_off(0, 60)),
                       (0, mb.note_on(0, 64, 100)),
                       (240, mb.note_off(0, 64)), (0, mb.note_on(0, 67, 100)), (240, mb.note_off(0, 67)),
                       (240, mb.end()))]
    bank = d.bank(mb.music_bank([mb.program([mb.tone(0), mb.tone(1, vol=80)])], tracks))
    d.check("loaded", bank != 0, True)
    h = d.cmd(0x11, bank, 0, 0x400, -1, 0, 0)
    d.check("music", d.handle(h), "#1")
    d.ticks(30)
    d.check("register 0", d.cmd(0x28, h, 0), 5)
    d.check("voices", [d.voice(n) for n in d.playing()])
    d.ticks(480)
    d.check("still there", d.cmd(0x19, h) != 0, True)
    d.cmd(0x15, h)
    d.ticks(20)
    d.check("playing", d.playing(), [])
