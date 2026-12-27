# SPDX-License-Identifier: MIT
"""Sounds and handles, docs/spec/30-sounds.md: starting by index and name, limits, stale handles, volume, pan and pitch,
ramps, pause, stop. What the page gives by a rule is also compared with that rule (`expected`)."""
import struct

import makebank as mb
from harness import scenario

KEEP = 0x7FFFFFFF
FULL = 1024
LOOPS, SINGLE = 1, 2    # flags of a block sound
ERROR = 7               # the number of the error callback


# ---- banks ----

LOOP, SHOT = 0, 1                               # makebank's samples


def tone(volume=127, pan=0, low=0, high=127, bend=2, release=0x1FC0, sample=LOOP, priority=64):
    return mb.tone(sample, volume, pan, priority, bend_down=bend, bend_up=bend, adsr1=0x000F, adsr2=release, low=low, high=high)


def play(**options):
    return mb.play(tone(**options))


def words(text, size):
    return struct.unpack(f"<{size // 4}i", text.encode().ljust(size, b"\0"))


def block_bank(*sounds, **options):
    """Sounds are (grains, volume, channel, pan, flags), the last four optional."""
    return mb.block_bank([mb.sound(*(*s, *(127, 0, 0, LOOPS)[len(s) - 1:])) for s in sounds], **options)


def tone_bank(records, *programs):
    """Records are (kind, program, note, fine), and then volume and pan if not full and center."""
    return mb.music_bank([mb.program(p) for p in programs],
                         records=[mb.tone_record(program, note, fine, *(more[:1] or (127,)), 0, *(more[1:] or (0,)), kind=kind)
                                  for kind, program, note, fine, *more in records])


LONG = mb.track((0, mb.note_on(0, 60)), (7936, mb.end()))


# ---- helpers ----

def start(d, bank, index=0, volume=FULL, pan=-1, pitch=0, bend=0):
    return d.cmd(0x11, bank, index, volume, pan, pitch, bend)


def catch_errors(d):
    d.sim.call("snd989", 100, d.sim.callback(ERROR))


def registers(d):
    """Number, volumes and pitch of each voice that sounds."""
    return [(v.number, v.volume_left, v.volume_right, v.pitch) for v in d.sim.voices()]


def busy(d, name, *handles, expected=None):
    d.check(name, [int(d.cmd(0x19, h) == h) for h in handles], expected)


@scenario()
def tone_sound_handles(d):
    d.start()
    bank = d.bank(tone_bank([(k, 0, 60, 0) for k in (1, 2, 3)], [tone()]))
    d.check("handles", [start(d, bank, i) & 0xFFFFFFFF for i in range(3)], [0x80000002, 0x80010002, 0x80020002])


@scenario()
def handles_are_looked_up_only_for_types_with_a_use(d):
    d.start()
    catch_errors(d)
    d.cmd(0x1D, 0x82040001)
    d.cmd(0x1E, 0x81200001, 7680)
    d.cmd(0x1F, 0x82040001, 0)
    d.cmd(0x13, -1)
    d.cmd(0x14, 0x83000001)
    d.cmd(0x1B, -1, 0, 0)
    d.check("errors", len(d.sim.trace("callback")), 0)
    d.cmd(0x24, 0x82040001, 1, 1, 0)
    d.check("a ramp", len(d.sim.trace("callback")), 0)


@scenario()
def tone_sounds(d):
    d.start()
    catch_errors(d)
    tones = [tone(), tone(low=60, high=60), tone(volume=60, pan=90, high=59), tone(volume=50, pan=270, low=61)]
    bank = d.bank(tone_bank([(1, 0, 60, 5, 100, 30), (1, 0, 59, 0), (1, 0, 61, 127), (1, 1, 60, 0), (1, 2, 60, 0)], tones,
                            [tone(high=10)]))
    for i in range(3):
        h = start(d, bank, i)
        d.ticks()
        d.check(f"voices {i}", registers(d))
        d.cmd(0x1B, h, 512, 45)
        d.check(f"volume and pan {i}", registers(d))
        d.cmd(0x1E, h, 8000)
        d.cmd(0x1F, h, -5000)
        d.cmd(0x20, h, 77)
        d.check(f"pitch {i}", [registers(d), d.cmd(0x1D, h)])
        d.cmd(0x15, h)
        d.ticks()
        busy(d, f"stopped {i}", h, expected=[0])
    d.check("no tone, no program", [start(d, bank, 3), start(d, bank, 4)], [0, 0])
    d.check("errors", [r.a0 for r in d.sim.trace("callback")], [78])


@scenario()
def tone_sound_of_33_tones(d):
    d.start()
    bank = d.bank(tone_bank([(1, 0, 60, 0)], [tone() for _ in range(33)]))
    start(d, bank)
    d.ticks()
    d.check("voices", len(d.playing()), 32)


@scenario()
def single_tone_sound(d):
    d.start()
    bank = d.bank(tone_bank([(k, 0, 60, 0) for k in (1, 2, 3)], [tone()]))
    for i, both in ((0, 1), (1, 0), (2, 1)):
        first, second = start(d, bank, i), start(d, bank, i)
        busy(d, f"kind {i + 1}", first, second, expected=[both, 1])


# ---- names ----

def named(d):
    return (d.bank(block_bank([[play(pan=90)]], name="FIRST", names=[("same", 0)])),
            d.bank(block_bank([[play(pan=180)]], [[play(pan=270)]], name="SECOND", names=[("same", 1), ("other", 0), ("cther", 1)],
                              user=[bytes(range(16)), bytes(range(16, 32))])),
            d.bank(block_bank([[play()]])))


def stream(d, sector, volume=FULL, cued=0):
    return d.cmd(0x2C, sector, 0, volume << 16, 0, 2, 0, cued)
