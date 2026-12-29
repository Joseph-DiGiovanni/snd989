# SPDX-License-Identifier: MIT
"""Sounds and handles from 2.9.13 on: limits on instances, volumes, ramps, families, stopping (30-sounds.md, "2.9.13",
"3.1.3" and "3.1.4")."""
import struct

import sc_streams
from grains import *  # noqa: F403
from sc_grains3 import (FROM_13, NEW, RELEASE, begin, errors, errors_so_far, key_ons, level, levels, mono, scenario, writes)
BY_SPEED = ("3.1.4p24",)

LONG_RELEASE = 0x1FCE                   # so that a tone can be heard for some time after its key-off
LIMITED, QUIETEST, OLDEST = 8, 0x10, 0x20
MID = "3.1.4", "3.1.4p24"


def states(d, handles):
    return [int(d.cmd(0x19, h) == h) for h in handles]


def start(d, b, index=0, volume=1024, pan=0):
    return d.cmd(0x11, b, index, volume, pan, 0, 0)


HOLD = [tone(), wait()]


# ---- limits ----

@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def a_limit_refuses(d):
    """Flag 8 alone: as many as the record says; an ended one makes room; limit 0 lets none play; without the flag the number
    means nothing."""
    d.start()
    b = d.bank(limited(bank(sound(HOLD, flags=LIMITED), sound(HOLD, flags=LIMITED), sound(HOLD), sound(HOLD, flags=LIMITED)), [2, 0, 1, -3]))
    hs = [start(d, b) for _ in range(4)]
    d.check("two of four", [int(h != 0) for h in hs], [1, 1, 0, 0])
    d.check("none", start(d, b, 1), 0)
    d.check("negative", start(d, b, 3), 0)
    d.check("no limit", [int(start(d, b, 2) != 0) for _ in range(3)], [1, 1, 1])
    d.cmd(0x15, hs[0])
    d.ticks(5)
    d.check("again", int(start(d, b) != 0), 1)
    d.check("the others", states(d, hs[:2]), [0, 1])


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def the_quietest_goes(d):
    """Flag 0x10: the one with the lowest volume the game gave, if the new one's is higher; of equals the one that became
    active first."""
    d.start()
    b = d.bank(limited(bank(sound(HOLD, flags=LIMITED | QUIETEST)), [3]))
    hs = [start(d, b, 0, v) for v in (500, 300, 300)]
    d.check("not a quieter one", start(d, b, 0, 299), 0)
    d.check("not as quiet", start(d, b, 0, 300), 0)
    hs.append(start(d, b, 0, 301))
    d.ticks(5)
    d.check("the first of 300", states(d, hs), [1, 0, 1, 1])
    d.cmd(0x1B, hs[0], 100, 0)
    hs.append(start(d, b, 0, 200))
    d.ticks(5)
    d.check("by the present volume", states(d, hs), [0, 0, 1, 1, 1])


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def the_oldest_goes(d):
    """Flag 0x20: the one with the earliest tick, whatever the volumes. With flag 0x10 too, each in the order they became
    active takes the place of the choice before it if it is quieter or older."""
    d.start()
    b = d.bank(limited(bank(sound(HOLD, flags=LIMITED | OLDEST), sound(HOLD, flags=LIMITED | OLDEST | QUIETEST)), [3, 3]))
    hs = []
    for v in 900, 100, 500, 1, 1:
        hs.append(start(d, b, 0, v))
        d.ticks(5)
    d.check("the last three", states(d, hs), [0, 0, 1, 1, 1])
    d.cmd(0x18)
    d.ticks(2)
    hs = []
    for v in 300, 200, 400, 1, 100:
        hs.append(start(d, b, 1, v))
        d.ticks(5)
    d.check("both flags", states(d, hs), [1, 0, 1, 0, 1])


@scenario()
def one_that_gives_way(d):
    """It is released with its children, and its release part starts no tones and no children."""
    d.start()
    b = d.bank(limited(bank(sound([tone(), child(1), wait(), release_part(), set_register(-1, 4), tone(volume=50), child(1)], flags=LIMITED | OLDEST),
                            sound([tone(volume=20), wait()])), [1]))
    t = d.sim.tick
    first = start(d, b)
    d.ticks(3)
    second = start(d, b)
    d.ticks(5)
    d.check("handles", states(d, [first, second]), [0, 1])
    d.check("the part ran", d.cmd(0x66, 1) & 0xFF, 4)
    d.check("key ons", [len(v) for _, v in key_ons(d, t)], [2, 2])
    d.check("voices", len(d.playing()), 2)


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def children_count_too(d):
    """A child's start has the same limits, by the volume it gets."""
    d.start()
    b = d.bank(limited(bank(sound(HOLD, flags=LIMITED), sound([child(0, 60), child(0, 60), wait()]), sound(HOLD, flags=LIMITED | QUIETEST),
                            sound([child(2, 60), wait()], volume=100)), [1, 0, 1, 0]))
    first = start(d, b)
    parent = start(d, b, 1)
    d.ticks(2)
    d.check("one", len(d.playing()), 1)
    d.cmd(0x18)
    d.ticks(2)
    first = start(d, b, 2, 500)
    parent = start(d, b, 3, 600)
    d.ticks(4)
    d.check("too quiet", (states(d, [first]), len(d.playing())), ([1], 1))
    d.cmd(0x15, parent)
    parent = start(d, b, 3, 700)
    d.ticks(4)
    d.check("louder", (states(d, [first]), len(d.playing())), ([0], 1))


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def limits_and_branches(d):
    """A sound that has branched counts for the record it was started from and for the one it plays; a child's start and a
    branch look only at what each one plays."""
    d.start()
    b = d.bank(limited(bank(sound([wait(2), branch_to(1), wait()], flags=LIMITED), sound(HOLD, flags=LIMITED), sound([child(0), wait()]),
                            sound([wait(1), branch_to(1), wait()])), [1, 1]))
    first = start(d, b)
    d.ticks(5)
    d.check("the first record", start(d, b, 0), 0)
    d.check("the second record", start(d, b, 1), 0)
    other = start(d, b, 3)
    d.ticks(3)
    d.check("a branch is refused, which ends the sound", states(d, [first, other]), [1, 0])
    parent = start(d, b, 2)
    d.ticks()
    d.cmd(0x13, parent)
    d.cmd(0x15, first)
    d.ticks(4)
    d.cmd(0x14, parent)
    d.ticks(4)
    d.check("the child plays", len(d.playing()), 1)


def branch_to(index, delay=0):
    return grain(8, delay=delay, data=struct.pack("<iiii", 0, 0, 0, index))


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def releases_count_in_3_1_3(d):
    """One that plays its release part, or from 3.1.4 on dies away: 3.1.3 counts the first, 3.1.4 both."""
    d.start()
    b = d.bank(limited(bank(sound([tone(), wait(), release_part(), tone(ONE_SHOT)], flags=LIMITED), sound([tone(adsr2=LONG_RELEASE), wait()], flags=LIMITED)),
                       [1, 1]))
    for i, wanted in (0, False), (1, d.version not in MID):
        h = start(d, b, i)
        d.ticks(3)
        d.cmd(0x15, h)
        d.ticks(2)
        d.check(f"started {i}", start(d, b, i) != 0, wanted)
        d.cmd(0x18)
        d.ticks(2)


# ---- volume ----

@scenario()
def volumes_below_zero_are_on_the_same_scale(d):
    mono(d)
    b, h = begin(d, sound(HOLD, volume=100))
    d.ticks()
    for v in -1024, -500, -127, -1, -4000, -32767:
        d.cmd(0x1B, h, v, -2)
        d.check(f"{v}", levels(d), [(0, level(-v, 100, 127, version=d.version))])


@scenario()
def volume_ramps(d):
    """The present and the wanted volume are the game's, on the scale of 1024, so the time is right."""
    mono(d)
    for game, target, ticks in (1024, 0, 240), (0, 1024, 240), (1024, 512, 60), (100, 90, 50), (200, 2000, 30), (1000, 995, 100), (1024, 0, 1), (1024, 0, 900):
        b, h = begin(d, sound(HOLD, volume=127), volume=game)
        d.ticks()
        t = d.sim.tick
        d.cmd(0x22, h, target, ticks, 0)
        now, distance, wanted = game, target - game, []
        if abs(distance) < ticks:
            period = ticks // abs(distance)
            wanted = [(period * (i + 1), game + (i + 1) * (1 if distance > 0 else -1)) for i in range(abs(distance))]
        else:
            step = int(distance * 32 / ticks)
            tick = 0
            while now != target:
                tick += 1
                now = now * 32 + step >> 5 if abs(step) >= 2 else now + step
                now = min(now, target) if step > 0 else max(now, target)
                wanted.append((tick, now))
        d.ticks(wanted[-1][0] + 5)
        d.check(f"{game} to {target} in {ticks}", [(when, value) for when, _, value in writes(d, t, "VOLL")],
                [(when, level(v, 127, 127, version=d.version)) for when, v in wanted])
        d.cmd(0x18)
        d.ticks(2)


@scenario()
def a_new_volume_ends_the_ramp(d):
    """A volume from 0 up in 0x1B does; one below 0, "keep" and a pan do not."""
    mono(d)
    for volume, pan, moves in (1024, -2, False), (-1024, -2, True), (KEEP_VOLUME, 90, True):
        b, h = begin(d, sound(HOLD))
        d.ticks()
        d.cmd(0x22, h, 0, 200, 0)
        d.ticks(5)
        d.cmd(0x1B, h, volume, pan)
        t = d.sim.tick
        d.ticks(5)
        d.check(f"{volume} {pan}", len(writes(d, t + 1, "VOLL")) > 0, moves)
        d.cmd(0x18)
        d.ticks(2)


@scenario()
def ramps_of_a_parent_end_those_of_its_children(d):
    """Each step sets the children's volumes from 0 up; their handles are guessed here."""
    mono(d)
    b, h = begin(d, sound([child(1), wait()]), sound(HOLD, volume=100))
    kid = h + 0x10000
    d.check("child", states(d, [kid]), [1])
    d.cmd(0x22, kid, 0, 100, 0)
    d.ticks(3)
    d.cmd(0x22, h, 1000, 5, 0)
    d.ticks(20)
    d.check("level", levels(d), [(0, level(1000, 127, 127))])


@scenario()
def a_fade_to_the_end_takes_the_children_along(d):
    """-4: the sound is stopped with all below it, also when the volume is 0 at once; not when it is 0 before."""
    d.start()
    kids = sound([tone(), child(1), wait()]), sound([tone(volume=60), wait()])
    b, h = begin(d, *kids)
    d.ticks(2)
    d.cmd(0x22, h, -4, 20, 0)
    d.ticks(18)
    d.check("before", (states(d, [h]), len(d.playing())), ([1], 2))
    d.ticks(5)
    d.check("after", (states(d, [h]), d.playing()), ([0], []))
    b, h = begin(d, *kids, volume=0)
    d.ticks(2)
    d.cmd(0x22, h, -4, 20, 0)
    d.ticks(30)
    d.check("silent before", states(d, [h]), [1])
    d.cmd(0x22, h, -4, 0, 0)
    d.ticks(4)
    d.check("at once", states(d, [h]), [0])


@scenario(versions=FROM_13)
def ramps_are_given_back(d):
    """The 64 ramps last for any number of sounds that end while theirs run."""
    d.start()
    b = d.bank(bank(sound(HOLD)))
    for _ in range(100):
        h = start(d, b)
        d.cmd(0x22, h, 0, 1000, 0)
        d.cmd(0x23, h, 90, 0, 1000, 0)
        d.ticks()
        d.cmd(0x18)
    h = start(d, b)
    d.cmd(0x1F, h, 100)
    d.cmd(0x25, h, 0, 50, 0)
    d.ticks(10)
    d.check("a ramp still takes its time", d.sim.call("snd989", 37, h), 80)


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def bend_ramps(d):
    """Steps of 1 with a period, both ways, and one that replaces another in mode 3: the time is for the way between the two
    targets."""
    d.start()
    b, h = begin(d, sound(HOLD))

    def bend():
        return (d.sim.call("snd989", 37, h) & 0xFFFF ^ 0x8000) - 0x8000

    for target, ticks, seen in (5, 50, [0, 0, 1, 1, 2]), (-1, 60, [5, 5, 4, 4, 3]):
        d.cmd(0x25, h, target, ticks, 0)
        out = []
        for _ in range(5):
            out.append(bend())
            d.ticks(5)
        d.check(f"to {target}", out, seen)
        d.ticks(80)
        d.check("there", bend(), target)
    d.cmd(0x1F, h, 0)
    d.cmd(0x25, h, 10000, 100, 0)
    d.ticks(10)
    d.check("a tenth", bend(), 1000)
    d.cmd(0x25, h, 0, 50, 3)                    # 1000 * 50 / 10000 ticks
    d.ticks(1)
    d.check("back", bend(), 800)
    d.ticks(4)
    d.check("back at 0", bend(), 0)
    d.cmd(0x25, h, 10000, 100, 0)
    d.ticks(10)
    d.cmd(0x25, h, 10000, 100, 3)
    d.check("the same target in mode 3", bend(), 10000)


@scenario(BY_SPEED)
def ramps_by_speed(d):
    """Mode 4: the time is that of the whole range, 1024 for the volume and 65535 for the bend."""
    mono(d)
    b, h = begin(d, sound(HOLD), volume=1000)
    d.ticks()
    t = d.sim.tick
    d.cmd(0x22, h, 488, 200, 4)                 # 512 of 1024: 100 ticks
    d.ticks(110)
    steps = writes(d, t, "VOLL")
    d.check("volume", (steps[0][2], steps[-1][0], steps[-1][2]), (level(994, 127, 127), 86, level(488, 127, 127)))
    t = d.sim.tick
    d.cmd(0x25, h, 16384, 400, 4)               # a quarter: 100 ticks
    d.ticks(110)
    d.check("bend", len(writes(d, t, "PITCH")), 101)
    t = d.sim.tick
    d.cmd(0x22, h, 486, 200, 4)                 # 2 * 200 / 1024 is no tick
    d.check("at once", [x for _, _, x in writes(d, t, "VOLL")][-1:], [level(486, 127, 127)])


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def a_pan_ramp_with_an_oscillator(d):
    """Each step is from the pan with the oscillator's part in it, which comes on top again each time, so that this one goes round and does not end."""
    d.start()
    b, h = begin(d, sound([tone(), lfo(0, 2, 2, 256, 1000), wait()]), pan=10)
    d.ticks(3)
    t = d.sim.tick
    d.cmd(0x23, h, 100, 1, 90, 0)
    d.ticks(100)
    d.check("steps", len(writes(d, t, "VOLL")), 90 if d.version > "3.1.4" else 100)


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def a_pan_ramp_from_a_pan_outside_the_circle(d):
    d.start()
    b, h = begin(d, sound(HOLD), pan=-350)
    d.ticks(2)
    t = d.sim.tick
    d.cmd(0x23, h, 40, 0, 10, 0)
    d.ticks(20)
    d.check("writes", writes(d, t, "VOLL", "VOLR"))
    t = d.sim.tick
    d.cmd(0x23, h, 40, 0, 0, 0)
    d.check("where it is already", len(writes(d, t, "VOLL")), 0)


# ---- stopping ----

@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def a_stopped_sound(d):
    """In 3.1.3 its handle is stale at once; from 3.1.4 on it lasts until the last voice has died away, and it can be changed."""
    mono(d)
    new = d.version >= "3.1.4"
    b, h = begin(d, sound([tone(adsr2=LONG_RELEASE), tone(volume=60), wait()]))
    d.ticks(3)
    d.cmd(0x15, h)
    d.check("at once", states(d, [h]), [int(new)])
    d.ticks(3)
    d.check("later", states(d, [h]), [int(new)])
    t = d.sim.tick
    d.cmd(0x1B, h, 700, -2)
    d.cmd(0x20, h, 1536)
    d.check("changes", writes(d, t, "VOLL", "PITCH"), [(0, 0, level(700, 127, 127)), (0, 0, 8192)] if new else [])
    d.cmd(0x13, h)
    d.ticks(2)
    d.check("paused", d.sim.voice(0).pitch, 0 if new else 4096)
    d.cmd(0x14, h)
    d.ticks(400)
    d.check("in the end", (states(d, [h]), d.playing()), ([0], []))


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def a_second_stop(d):
    """From 3.1.4 on it takes the handle away; the release goes on."""
    d.start()
    b, h = begin(d, sound([tone(adsr2=LONG_RELEASE), wait()]))
    d.ticks(3)
    for expected in int(d.version >= "3.1.4"), 0:
        d.cmd(0x15, h)
        d.check("handle", states(d, [h]), [expected])
        d.ticks(2)
        d.check("voices", d.playing(), [0])


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def a_paused_sound_is_stopped(d):
    """3.1.3 silences it; from 3.1.4 on it stays with its voices, which are silent, until their envelopes have ended."""
    d.start()
    b, h = begin(d, sound([tone(adsr2=LONG_RELEASE), wait()]))
    d.ticks(3)
    d.cmd(0x13, h)
    d.cmd(0x15, h)
    d.check("handle", states(d, [h]), [int(d.version >= "3.1.4")])
    d.ticks(400)
    d.check("in the end", states(d, [h]), [0])


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def stop_by_channel(d):
    """0x61 stops the sounds of the channels in a mask, with release."""
    d.start()
    b = d.bank(bank(*(sound([tone(volume=10 * n + 10), child(4) if n == 3 else wait(0), wait()], channel=n) for n in range(5))))
    hs = [start(d, b, i) for i in range(5)]
    d.ticks(2)
    d.cmd(0x61, 1 << 1 | 1 << 3)
    d.ticks(4)
    d.check("left", states(d, hs), [1, 0, 1, 0, 1])
    d.check("voices", len(d.playing()), 3)
    d.cmd(0x61, 0xFFFF)
    d.ticks(4)
    d.check("none left", states(d, hs), [0] * 5)


@scenario()
def ending_the_grains(d):
    """Export 128 keys off a sound's voices and ends its grains; children go on, and with them the sound. Without children it
    ends in the next tick, and only then its release part comes."""
    d.start()
    b = d.bank(bank(sound(RELEASE), sound([tone(), child(2), wait()]), sound([tone(SHORT), wait(20)])))
    t = d.sim.tick
    for i in 0, 1:
        h = start(d, b, i)
        d.ticks(3)
        d.sim.call("snd989", 128, h)
        d.check("at once", states(d, [h]), [1])
        d.ticks(4)
        d.check("soon", (states(d, [h]), len(key_ons(d, t))), ([1], 2 if i == 0 else 3))
        d.ticks(40)
        d.check("later", states(d, [h]), [0])
    d.check("key ons", [len(v) for _, v in key_ons(d, t)], [1, 1, 2])


@scenario(versions=FROM_13, music=False)
def handles_of_other_kinds(d):
    """Only 4, streams, where there are any, and 5, block sounds, are looked at; all others are stale without an error."""
    d.start()
    errors(d)
    for h in (0x80000001, 1, 0x81200001, 0x82040001, 0x83000001, 0x86000001, 0x9F000001):
        d.check(f"{h:#x}", (d.cmd(0x19, h), d.cmd(0x1D, h), d.sim.call("snd989", 37, h), d.cmd(0x21, h, 31, 0, 0, 0, 0)), (0, 0, 0, 0))
        for number, *words in (0x13,), (0x14,), (0x15,), (0x1B, 0, 0), (0x1E, 0), (0x1F, 0), (0x20, 0), (0x22, 0, 9, 0), (0x23, 0, 0, 9, 0), (0x5E, 0, 0):
            d.cmd(number, h, *words)
    d.check("no errors", errors_so_far(d), [])
    d.cmd(0x19, 0x85400001)
    d.cmd(0x15, 0x84000001)
    d.cmd(0x15, 0xFFFFFFFF)
    d.check("errors", errors_so_far(d), [(101, 0x85400001)] + [(101, 0x84000001)] * d.version.streams + [(100, 0)])


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def a_full_pool(d):
    """64 sounds; from 3.1.4 on those that die away take places as well."""
    d.start()
    b = d.bank(bank(sound([tone(adsr2=LONG_RELEASE), wait()]), sound([wait()])))
    hs = [start(d, b) for _ in range(20)] + [start(d, b, 1) for _ in range(44)]
    d.check("full", start(d, b, 1), 0)
    d.ticks(3)
    d.cmd(0x15, hs[0])
    d.check("one was stopped", start(d, b, 1) != 0, d.version < "3.1.4")


@scenario()
def several_at_once(d):
    """Command 0x21 and export 126: volume, pan, pan by a ramp, pitch modifier and bend by flags, for a sound and those below
    it."""
    d.start()
    kids = sound([tone(down=12, up=12), child(1, volume=100), wait()]), sound([tone(down=12, up=12), wait()])
    seen = []
    for call in "command", "export":
        b, h = begin(d, *kids)
        d.ticks()
        for flags in 1, 2, 3, 4, 6, 8, 16, 31, 32, 0:
            words = h, flags, 40 * flags + 100, 10 * flags, 60 * flags, 1000 * flags
            result = d.cmd(0x21, *words) if call == "command" else d.sim.call("snd989", 126, *(w & 0xFFFFFFFF for w in words))
            d.check(f"{call} {flags}: the handle", result & 0xFFFFFFFF, h & 0xFFFFFFFF)
            d.ticks(35)
            seen.append((call, flags, [(v.volume_left, v.volume_right, v.pitch) for v in d.sim.voices()]))
        d.cmd(0x18)
        d.ticks()
        d.check(f"{call}: stale", d.cmd(0x21, h, 1, 0, 0, 0, 0) if call == "command" else d.sim.call("snd989", 126, h & 0xFFFFFFFF, 1, 0, 0, 0, 0), 0)
    d.check("both do the same", [x[1:] for x in seen[:10]], [x[1:] for x in seen[10:]])


# ---- more ----

@scenario()
def a_new_pan_ends_volume_ramps_below(d):
    """"Keep" with another pan: the sound's own ramp goes on, but each child gets its volume anew, which ends the child's."""
    mono(d)
    b, h = begin(d, sound([child(1), wait()], volume=100), sound(HOLD))
    kid = h + 0x10000
    d.cmd(0x22, kid, 0, 300, 0)
    d.ticks(10)
    d.cmd(0x1B, h, KEEP_VOLUME, 90)
    d.check("set anew", levels(d), [(0, level(1024 * 100 // 127, 127, 127))])
    d.ticks(20)
    d.check("and no ramp", levels(d), [(0, level(1024 * 100 // 127, 127, 127))])
    d.cmd(0x22, kid, 0, 300, 0)
    d.ticks(10)
    before = levels(d)
    d.cmd(0x1B, h, KEEP_VOLUME, 90)
    d.check("the same pan changes nothing", levels(d), before)
    d.ticks(5)
    d.check("the ramp goes on", levels(d) != before, True)


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def a_limit_counts_paused_sounds(d):
    d.start()
    b = d.bank(limited(bank(sound(HOLD, flags=LIMITED)), [1]))
    h = start(d, b)
    d.cmd(0x13, h)
    d.ticks(3)
    d.check("refused", start(d, b), 0)


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def one_at_a_time_comes_before_the_limit(d):
    """Flag 2 with a limit of 1 that refuses: the old one is gone, so the new one starts. In 3.1.4 it counts as long as it is heard."""
    d.start()
    b = d.bank(limited(bank(sound(HOLD, flags=LIMITED | 2)), [1]))
    first = start(d, b)
    d.ticks(3)
    d.check("starts", start(d, b) != 0, d.version not in MID)
    d.ticks(4)
    d.check("the old one", states(d, [first]), [0])


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def a_limit_makes_room_in_a_full_pool(d):
    d.start()
    b = d.bank(limited(bank(sound([wait()], flags=LIMITED | OLDEST), sound([wait()])), [1, 0]))
    old = start(d, b)
    d.check("full", [start(d, b, 1) != 0 for _ in range(64)], [True] * 63 + [False])
    d.check("the new one has the old one's place", start(d, b) & 0xFFFFFF, 3)
    d.check("the old one", states(d, [old]), [0])


@scenario()
def long_ramps(d):
    """A period of more than 65535 ticks."""
    d.start()
    b, h = begin(d, sound(HOLD), volume=500, pan=100)
    d.ticks()
    d.cmd(0x23, h, 101, 0, 66000, 0)
    t = d.sim.tick
    d.run(65900 / 240)
    d.check("not yet", writes(d, t + 5, "VOLL"), [])
    d.run(200 / 240)
    d.check("one step", len(writes(d, t + 5, "VOLL")), 1)


@scenario(NEW)
def what_keeps_a_stopped_sound(d):
    """Every way to stop with release: the handle lasts until the voice has died away. Silence takes it at once."""
    d.start()
    ways = {"0x61": lambda b, h: d.cmd(0x61, 1), "0x22, no ticks": lambda b, h: d.cmd(0x22, h, -4, 0, 0),
            "exclusive": lambda b, h: start(d, b), "export 30": lambda b, h: d.sim.call("snd989", 30, b, 0),
            "0x22": lambda b, h: d.cmd(0x22, h, -4, 1, 0)}
    for name, stop in ways.items():
        b, h = begin(d, sound([tone(adsr2=LONG_RELEASE), wait()], flags=2))
        d.ticks(3)
        stop(b, h)
        d.ticks(3)
        d.check(name, states(d, [h]), [1])
        d.ticks(400)
        d.check(name + ": later", states(d, [h]), [0])
        d.cmd(0x18)
        d.check(name + ": stop all", states(d, [h]), [0])


@scenario(BY_SPEED)
def a_fade_out_by_speed(d):
    """Mode 4 to -4 from half the range takes half the ticks."""
    d.start()
    b, h = begin(d, sound(HOLD), volume=512)
    d.ticks()
    d.cmd(0x22, h, -4, 100, 4)                  # 50 ticks, so S is -327, 11 a tick: 47 ticks
    d.ticks(44)
    d.check("before", states(d, [h]), [1])
    d.ticks(10)
    d.check("after", states(d, [h]), [0])


@scenario(streams=True, versions=("2.9.13", "3.0.0", "3.1.3", "3.1.4", "3.1.4p24"), iso=sc_streams.disc)
def stop_by_channel_stops_streams(d):
    sc_streams.setup(d, 1)
    h = sc_streams.play(d, "middle")
    d.ticks(40)
    d.check("plays", d.cmd(0x4F, h), 1)
    d.cmd(0x61, 0xFFFF)
    d.ticks(60)
    d.check("stopped", (states(d, [h]), d.playing()), ([0], []))


@scenario(streams=True, versions=("2.9.13", "3.0.0", "3.1.3", "3.1.4", "3.1.4p24"), iso=sc_streams.disc)
def volume_ramps_of_streams_by_speed(d):
    """Mode 4 is only for the pan: a volume ramp takes the ticks as they are."""
    sc_streams.setup(d, 1)
    h = sc_streams.play(d, "middle")
    d.ticks(40)
    t = d.sim.tick
    d.cmd(0x22, h, 512, 200, 4)                 # 127 to 63
    d.ticks(220)
    steps = [x for x, _, _ in writes(d, t, "VOLL")]
    d.check("steps", (len(steps), steps[-1]), (64, 192))


@scenario()
def a_ramp_from_or_to_below_zero(d):
    """A step to 0 or below sets the volume without the sign and ends the ramp, whether or not it is the target."""
    mono(d)
    for game, target, ticks, volumes in ((-768, 128, 20, [724]), (100, -100, 10, [80, 60, 40, 20, 0]), (100, -90, 6, [68, 36, 4, 28]), (-50, -4, 10, [45])):
        b, h = begin(d, sound(HOLD), volume=game)
        d.ticks()
        t = d.sim.tick
        d.cmd(0x22, h, target, ticks, 0)
        d.ticks(ticks + 10)
        d.check(f"{game} to {target}", [x for _, _, x in writes(d, t, "VOLL")], [level(v, 127, 127) for v in volumes])
        d.check("plays on", states(d, [h]), [1])
        d.cmd(0x18)
        d.ticks(2)


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def a_stop_by_fade_ends_the_ramp(d):
    """-4 with no ticks ends the volume ramp; after 0x15 it goes on in the release part."""
    mono(d)
    for stop, moves in ((0x22, -4, 0, 0), False), ((0x15,), True):
        b, h = begin(d, sound([wait(), release_part(), tone(), wait(30000)]), volume=1000)
        d.ticks(2)
        d.cmd(0x22, h, 0, 200, 0)
        d.ticks(5)
        d.cmd(stop[0], h, *stop[1:])
        t = d.sim.tick
        d.ticks(5)
        d.check(f"{stop[0]:#x}", len(writes(d, t + 1, "VOLL")) > 0, moves)
        d.cmd(0x15, h)
        d.cmd(0x18)
        d.ticks(2)


@scenario(BY_SPEED)
def fades_by_speed_that_take_no_time(d):
    """-4 in mode 4 stops the sound at once if no tick comes out, also from volume 0, where the other modes leave it."""
    d.start()
    for volume, ticks, mode, stays in ((0, 100, 4, 0), (0, 100, 0, 1), (5, 200, 4, 0), (6, 200, 4, 1)):
        b, h = begin(d, sound([wait()]), volume=volume)
        d.cmd(0x22, h, -4, ticks, mode)
        d.check(f"{volume} {ticks} {mode}", states(d, [h]), [stays])
        d.cmd(0x18)


def counts(d):
    """Global registers 1 and 3."""
    return [(d.cmd(0x66, n) & 0xFF ^ 0x80) - 0x80 for n in (1, 3)]


@scenario()
def a_sound_is_stopping_while_those_below_are_stopped(d):
    """The child's release part goes over to the record its parent plays, whose limit is reached. 3.1.4 counts it and leaves it alone. 3.1.3 counts it, and chooses it as the oldest: stopped a second time, it plays no
    release part. If the other family is the oldest, 3.1.4 stops it as well; 3.1.3 is left out, as it loses a place then."""
    d.start()
    new = d.version >= "3.1.4"
    for flags, which, played, stay in ((LIMITED | QUIETEST, 0, 1, 1), (LIMITED | QUIETEST, 1, 1, 1), (LIMITED | OLDEST, 0, int(new), 1),
                                       *([(LIMITED | OLDEST, 1, 2, 0)] if new else [])):
        d.cmd(0x67, 1, 0)
        d.cmd(0x67, 3, 0)
        b = d.bank(limited(bank(sound([child(1, delay=2), branch_to(2, delay=5), wait()]), sound([wait(), release_part(), increment(-1), branch_to(2)]),
                                sound([release_part(), increment(-3), wait()], flags=flags)), [0, 0, 2]))
        families = []
        for _ in range(2):
            families.append(start(d, b))
            d.ticks(20)
        d.cmd(0x15, families[which])
        d.check(f"{flags:#x} {which}: release parts", counts(d), [max(played, 1), played])
        d.check("handles", states(d, families), [stay, 0] if which else [0, stay])
        d.cmd(0x18)
        d.ticks(2)


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def a_sibling_is_not_stopping_before_its_turn(d):
    """The first child's release part goes over to the second child's record, of which one may play: refused in all versions."""
    d.start()
    b = d.bank(limited(bank(sound([child(1), child(2), wait()]), sound([wait(), release_part(), increment(-1), branch_to(2)]),
                            sound([increment(-3), wait()], flags=LIMITED)), [0, 0, 1]))
    h = start(d, b)
    d.ticks(3)
    d.cmd(0x15, h)
    d.check("the first grain of the record ran once", counts(d), [1, 1])
    d.check("handle", states(d, [h]), [0])


@scenario()
def silence_cuts_a_release_part(d):
    """A second stop with silence, by export 30, an unload or a shutdown, silences the voices of the part; one without keys them
    off, or silences them if the sound is paused."""
    d.start()
    for how in "stop", "export 30", "unload", "shutdown":
        for paused in False, True:
            b, h = begin(d, sound([tone(), wait(), release_part(), tone(), wait()]))
            d.ticks(3)
            d.cmd(0x15, h)
            d.ticks(3)
            if paused:
                d.cmd(0x13, h)
                d.ticks(1)
            voice = d.playing()[-1]
            begin_of_trace = len(d.sim.trace())
            if how == "stop":
                d.cmd(0x15, h)
            elif how == "export 30":
                d.sim.call("snd989", 30, b, 1)
            else:
                d.cmd(6 if how == "unload" else 1, *([b] if how == "unload" else []))
            silenced = [r.value for r in d.sim.trace()[begin_of_trace:] if r.register == "VOLL" and r.where == voice][:1] == [0]
            d.check(f"{how}, paused {paused}", silenced, how != "stop" or paused)
            if how == "shutdown":
                d.start()
            else:
                d.ticks(3)


# ---- 3.1.4 ----

def key_offs(d, tick):
    """The voices of core 0 that are keyed off after a tick."""
    out = 0
    for r in d.sim.trace():
        if r.tick > tick and r.kind == "set_switch" and r.register == "KOFF" and r.where == 0:
            out |= r.value
    return out


@scenario(NEW)
def stops_with_silence(d):
    """Export 30 and an unload. 3.1.4 only keys off what plays, paused or not, and silences what is stopping already."""
    d.start()
    only_key_off = d.version == "3.1.4"
    for paused in False, True:
        for stopping in False, True:
            for unload in False, True:
                b, h = begin(d, sound([tone(adsr2=LONG_RELEASE), wait(), release_part(), increment(-1)]))
                d.ticks(3)
                if stopping:
                    d.cmd(0x15, h)
                    d.ticks(2)
                if paused:
                    d.cmd(0x13, h)
                    d.ticks(1)
                d.cmd(0x67, 1, 0)
                t = d.sim.tick
                d.cmd(6, b) if unload else d.sim.call("snd989", 30, b, 1)
                name = f"{paused} {stopping} {unload}: "
                keeps = only_key_off and not stopping
                d.check(name + "handle", states(d, [h]), [int(keeps)])
                d.check(name + "silenced", len(writes(d, t, "VOLL")), int(not keeps))
                d.ticks(2)
                d.check(name + "keyed off", key_offs(d, t), 1)
                d.check(name + "no release part", counts(d)[0], 0)
                d.ticks(600)
                d.check(name + "later", (states(d, [h]), d.playing()), ([0], []))


@scenario(NEW)
def sounds_that_die_away_and_a_limit(d):
    """The first is stopped before the others start. In 3.1.4 it counts, and if it is the choice nobody is stopped and the new one
    starts all the same."""
    d.start()
    for flags, limit, volumes, started, stopped in (
            (LIMITED, 2, (500, 1000, 1024), [1, 1, 0], 1), (LIMITED, 1, (500, 1000), [1, 0], 1),
            (LIMITED | QUIETEST, 1, (500, 1000, 1024, 300), [1, 1, 1, 0], 1), (LIMITED | QUIETEST, 1, (900, 1000, 800), [1, 1, 0], 1),
            (LIMITED | OLDEST, 1, (500, 1000, 1024, 300), [1, 1, 1, 1], 1), (LIMITED | OLDEST, 2, (500, 1000, 1024, 300), [1, 1, 1, 1], 1)):
        b = d.bank(limited(bank(sound([tone(adsr2=LONG_RELEASE), wait()], flags=flags)), [limit]))
        t, handles = d.sim.tick, []
        for volume in volumes:
            handles.append(start(d, b, volume=volume))
            d.ticks(2)
            if len(handles) == 1:
                d.cmd(0x15, handles[0])
                d.ticks(2)
        name = f"{flags:#x} {limit} {volumes}: "
        d.check(name + "started", [int(h != 0) for h in handles], started)
        d.check(name + "all are still heard", states(d, [h for h in handles if h]), [1] * sum(started))
        d.check(name + "keyed off", key_offs(d, t), stopped)
        d.cmd(0x18)
        d.ticks(2)
