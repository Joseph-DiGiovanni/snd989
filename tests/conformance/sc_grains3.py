# SPDX-License-Identifier: MIT
"""Block sounds from 3.1.3 on: levels, noise, global registers, new grains, loops, children, release parts
(60-blocks.md, "3.1.3", "3.1.4" and "3.1.7"). What the page gives by a rule is compared with that rule."""
import math
import struct

import makebank
import sc_streams
from grains import *  # noqa: F403
from harness import scenario as any_scenario

BOTH, OLD, NEW, LAST = ("3.1.3", "3.1.4", "3.1.4p24", "3.1.7"), ("3.1.3",), ("3.1.4", "3.1.4p24", "3.1.7"), ("3.1.7",)
FROM_13 = ("2.9.13", *BOTH)
MONO = 1                                # output mode in which both sides have the level of a tone
RANDOM = (1173, 53403, 52352, 35341, 27497, 54011, 64279, 36646)
NOISE, DRY_OFF, KEPT = 8, 0x10, 0x20    # flags of a tone


def scenario(versions=BOTH, **more):
    return any_scenario(versions=versions, **more)


# ---- rules ----

def squared(v):
    return v * v // 127


def level(game, base, tone, lfo=0, version="3.1.3"):
    """What is written for both sides in mono: game volume of 1024, base volume and tone's volume of 127, and the
    LFO volume, 0 or less. Before 3.1.3 the volumes were multiplied first and the product squared."""
    if makebank.driver < "3.1.3":
        out = 258 * tone * max(0, min(127, (game * base >> 10) + lfo)) // 127
        return min(out, 0x7FFE) ** 2 // 0x7FFE >> 1
    out = 258 * squared(base) * squared(tone) // 127
    out = out * squared(max(0, min(127, 127 + lfo))) // 127 * squared(game * 127 >> 10)
    out = int(((out & 0xFFFFFFFF ^ 0x80000000) - 0x80000000) / 127)
    if version >= "3.1.4":
        out = min(out, 0x7FFE)
    out = (out & 0xFFFF ^ 0x8000) - 0x8000
    return min(out, 0x7FFE) >> 1 & 0x7FFF


# ---- helpers ----

def branch(index, delay=0, name=""):
    return grain(8, delay=delay, data=struct.pack("<iiii", 0, 0, 0, index) + name.encode())


def copy_register(source, target, delay=0):
    return grain(0x2C, source, target, delay=delay)


def errors(d):
    d.sim.call("snd989", 100, d.sim.callback(100))


def errors_so_far(d):
    """The error codes with their first number since the last call."""
    seen = d.__dict__.setdefault("errors_seen", 0)
    all_of_them = [(c.a0, c.a1) for c in d.sim.trace("callback") if c.id == 100]
    d.errors_seen = len(all_of_them)
    return all_of_them[seen:]


def levels(d):
    """Voice number and left volume of each voice that sounds."""
    return [(v.number, v.volume_left) for v in d.sim.voices()]


def writes(d, since, *names):
    """Ticks after `since`, voice or core, and values written to these registers."""
    return [(r.tick - since, r.where, r.value) for r in d.sim.trace("set_param", "set_switch", "core_attr")
            if r.tick >= since and r.register in names]


def key_ons(d, since):
    """Ticks after `since` and the voices keyed on in each."""
    return [(t, [core * 24 + v for v in range(24) if value >> v & 1])
            for t, core, value in writes(d, since, "KON") if value]


def mono(d):
    d.start()
    d.cmd(0x0B, MONO)


def begin(d, *sounds, index=0, **more):
    b = d.bank(bank(*sounds))
    return b, play(d, b, index, **more)


def globals_of(d, *numbers):
    """Global registers, by command 0x66, whose result is the low 8 bits of the reply alone."""
    return [(d.cmd(0x66, n) & 0xFF ^ 0x80) - 0x80 for n in numbers]


# ---- volume ----

@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def volume_is_squared(d):
    """Record's volume, tone's volume and the game's volume are squared each, then multiplied."""
    mono(d)
    for game, base, volume in ((1024, 127, 127), (1024, 100, 127), (1024, 127, 100), (512, 127, 127), (300, 90, 77), (8, 127, 127),
                               (9, 127, 127), (1023, 126, 1), (0, 127, 127), (KEEP_VOLUME, 64, 64)):
        b, h = begin(d, sound([tone(volume=volume), wait()], volume=base), volume=game)
        d.ticks()
        d.check(f"{game} {base} {volume}", levels(d)[-1][1], level(1024 if game == KEEP_VOLUME else game, base, volume))
        d.cmd(0x18)
        d.ticks(2)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def louder_than_the_bank(d):
    """The game's volume has no upper limit; 3.1.4 and 3.1.7 limit the product, in 3.1.3 its low 16 bits are used."""
    mono(d)
    for game, base, volume in (1300, 127, 127), (2048, 127, 127), (5000, 30, 127), (1100, 127, 127), (3000, 127, 100), (-512, 127, 127):
        b, h = begin(d, sound([tone(volume=volume), wait()], volume=base), volume=game)
        d.ticks()
        d.check(f"{game} {base} {volume}", levels(d)[-1][1], level(game, base, volume, version=d.version))
        d.cmd(0x18)
        d.ticks(2)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def an_oscillator_takes_a_part_of_the_volume(d):
    """The LFO volume lowers a factor of its own that is 127 at rest, whatever the game's volume."""
    mono(d)
    for game, base, depth in (1024, 127, 1024), (512, 100, 512), (1024, 60, 1024), (2000, 50, 300), (1024, 127, 4096):
        b, h = begin(d, sound([lfo(0, 1, 2, depth, 2**27 // 16), tone(volume=110), wait()], volume=base), volume=game)
        d.ticks()
        reach = base * depth >> 10
        d.check(f"{game} {base} {depth}: top", levels(d)[0][1], level(game, base, 110, version=d.version))
        d.ticks(10)
        d.check(f"{game} {base} {depth}: bottom", levels(d)[0][1], level(game, base, 110, reach * -65534 >> 16, d.version))
        d.cmd(0x18)
        d.ticks(2)


@scenario()
def set_volume_writes_always(d):
    """A volume in 0x1B is written even if it changes nothing; "keep" with the pan it has is not."""
    mono(d)
    b, h = begin(d, sound([tone(), wait()], volume=100, pan=30), pan=30)
    d.ticks()
    for volume, pan, wanted in ((1024, -2, 1), (1024, 30, 1), (KEEP_VOLUME, 30, 0), (KEEP_VOLUME, -1, 0), (KEEP_VOLUME, -2, 0),
                                (KEEP_VOLUME, 31, 1), (-300, -2, 1), (-300, -2, 1)):
        t = d.sim.tick
        before = len(writes(d, t, "VOLL"))
        d.cmd(0x1B, h, volume, pan)
        d.check(f"{volume} {pan}", len(writes(d, t, "VOLL")) - before, wanted)
    d.check("volume below 0", levels(d), [(0, level(300, 100, 127))])


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def register_values_as_volume_and_pan(d):
    """A volume below 0 from a register is 0; a pan below 0 goes round the circle, also for the narrow pan."""
    d.start()
    for flags in 0, 4:
        b, h = begin(d, sound([set_register(0, -100), set_register(1, -45), set_register(2, 127), set_register(-1, -91), tone(volume=-1), tone(pan=-2), tone(pan=-3),
                               tone(pan=-6), tone(pan=700), wait()], flags=flags), volume=600)
        d.ticks(2)
        d.check("silent", levels(d)[0], (0, 0))
        d.cmd(0x1B, h, 1024, -2)
        d.ticks(2)
        d.cmd(0x18)


# ---- noise and the other tone flags ----

def noise(clock, delay=0, kind=9, **more):
    return kind, delay, tone(center=clock, **{"flags": NOISE, **more})[2]


@scenario(("3.0.0", "3.0.1", *BOTH))
def noise_tones(d):
    """The center note is the noise clock; the bend moves it, 32 steps at most, within 0 to 63; pitch does not."""
    d.start()
    for kind in 9, 1:
        b, h = begin(d, sound([noise(40, kind=kind), wait()]), pitch=500)
        d.ticks()
        t = d.sim.tick
        d.check("clock", d.sim.trace("core_attr")[-1].value, 40)
        d.check("noise", [v.noise for v in d.sim.voices()], [1])
        for value, clock in (16384, 56), (32767, 63), (-32768, 8), (-1, 40), (1024, 41), (0, 40):
            d.cmd(0x1F, h, value)
            d.check(f"bend {value}", d.sim.trace("core_attr")[-1].value, clock)
        d.cmd(0x1E, h, 72 * 128)
        d.cmd(0x20, h, 1000)
        d.check("no pitch", writes(d, t, "PITCH"), [])
        d.check("clocks written", len(writes(d, t, "NOISE_CLOCK")), 8)
        d.cmd(0x13, h)
        d.ticks(2)
        d.cmd(0x14, h)
        d.ticks(2)
        d.cmd(0x18)
        d.ticks(2)
    b, h = begin(d, sound([set_bend(-127), noise(10), set_bend(127, delay=2), wait()]))
    d.ticks()
    d.check("low", d.sim.trace("core_attr")[-1].value, 0)
    d.ticks(3)
    d.check("high", d.sim.trace("core_attr")[-1].value, 42)


@scenario(("3.0.0", "3.0.1", *BOTH))
def one_noise_tone_for_each_core(d):
    """Core 0 first, then core 1, then none, unless the priority is higher than that of the core's last one."""
    d.start()
    errors(d)
    b = d.bank(bank(*(sound([noise(20 + p, priority=p), wait(40), end()]) for p in range(8))))
    seen = []
    for p in 0, 0, 0, 3, 3, 3, 2, 4:
        t = d.sim.tick
        h = d.cmd(0x11, b, p, 1024, 0, 0, 0)
        d.ticks()
        seen.append((p, key_ons(d, t + 1), d.sim.trace("core_attr")[-1].where))
    d.check("voices", seen, [(0, [(0, [0])], 0), (0, [(0, [24])], 1), (0, [], 1), (3, [(0, [1])], 0), (3, [(0, [25])], 1), (3, [], 1),
                             (2, [], 1), (4, [(0, [2])], 0)])
    d.check("noise", [v.number for v in d.sim.voices() if v.noise], [0, 1, 2, 24, 25])
    d.ticks(60)
    t = d.sim.tick
    play(d, b, 0)
    d.ticks()
    d.check("free again", key_ons(d, t + 1), [(0, [0])])


@scenario(versions=("3.0.0", "3.0.1", *BOTH))
def a_noise_of_a_priority_below_0(d):
    """It gets no voice, though both cores are free; a plain tone does. Started with -60, a priority p with flags 2 and 4 becomes -60 p / 950."""
    d.start()
    rule = 6
    for name, tones, want in (("-3", [noise(20, priority=50, flags=NOISE | rule)], []),
                              ("-1", [noise(20, priority=16, flags=NOISE | rule)], []),
                              ("0", [noise(20, priority=15, flags=NOISE | rule)], [(0, 1)]),
                              ("-3 and 0", [noise(20, priority=50, flags=NOISE | rule), noise(21, priority=1, flags=NOISE | rule)], [(0, 1)]),
                              ("-3 and a noise without the rule", [noise(20, priority=50, flags=NOISE | rule), noise(21, priority=0)], [(0, 1)]),
                              ("-1 in the bank", [noise(20, priority=0xFF)], []),
                              ("-1 in the bank, no noise", [tone(priority=0xFF)], [(0, 0)]),
                              ("-3, no noise", [tone(priority=50, flags=rule)], [(0, 0)])):
        b = d.bank(bank(sound([*tones, wait()])))
        d.check(f"{name}: starts", d.cmd(0x11, b, 0, -60, 0, 0, 0) != 0, True)
        d.ticks(2)
        d.check(name, [(v.number, v.noise) for v in d.sim.voices()], want)
        d.cmd(0x18)
        d.ticks(2)


@scenario(versions=("3.0.0", "3.0.1", *BOTH))
def a_noise_counts_with_the_priority_it_started_with(d):
    """The volume changes the priority of its voice by the rule, but not the one that a new noise is compared with."""
    d.start()
    b = d.bank(bank(sound([noise(20, priority=126, flags=NOISE | 4), wait()]), sound([noise(21, priority=110), wait()])))
    for first, then, want in ((1024, 661, [0, 24]),        # started with 126, its voice has 106 now
                              (500, 1000, [0, 1, 24]),     # started with 96, its voice has 126 now
                              (1024, 1000, [0, 24]), (500, 501, [0, 1, 24])):
        h = play(d, b, 0, volume=first)
        d.ticks(2)
        d.cmd(0x1B, h, then, 0)
        for _ in range(3):
            d.cmd(0x11, b, 1, 1024, 0, 0, 0)
        d.ticks(2)
        d.check(f"{first}, then {then}", [v.number for v in d.sim.voices() if v.noise], want)
        d.cmd(0x18)
        d.ticks(2)


@scenario(versions=BOTH)
def families_of_more_than_two_end(d):
    """All their sounds only wait in the end. From 2.9.8 to 3.0.1 the first one never ends in the original, a defect."""
    d.start()
    one = tone(SHORT)
    b = d.bank(bank(*(sound(grains) for grains in ([one], [child(0)], [child(1)], [child(2)], [child(1), child(0)], [child(0), child(1)],
                                                   [one, child(1)], [child(6)]))))
    for index in range(8):
        h = play(d, b, index)
        d.ticks(30)
        d.check(f"{index} is over", d.cmd(0x19, h), 0)


@scenario(("3.0.0", "3.0.1", *BOTH))
def noise_within_the_voices_of_a_channel(d):
    """A channel limited to one core has its noise there; a voice used for a tone afterwards is no noise."""
    d.start()
    d.cmd(0x4E, 2, 30, 40)
    d.cmd(0x4E, 3, 5, 5)
    b = d.bank(bank(sound([noise(20), wait()], channel=2), sound([noise(21), wait()], channel=3), sound([tone(), wait()], channel=3)))
    for i, wanted in (0, 30), (1, 5):
        t = d.sim.tick
        play(d, b, i)
        d.ticks()
        d.check("voice", key_ons(d, t + 1), [(0, [wanted])])
    play(d, b, 2)
    d.ticks()
    d.check("noise", [(v.number, v.noise) for v in d.sim.voices()], [(5, 0), (30, 1)])


@scenario()
def dry_off(d):
    """Flag 0x10 takes the voice out of the dry mix; the next tone puts it back."""
    d.start()
    d.cmd(0x4E, 0, 3, 3)
    b = d.bank(bank(sound([tone(flags=DRY_OFF), wait()]), sound([tone(flags=DRY_OFF | 1), wait()]), sound([tone(), wait()])))
    for i, want in (0, (0, 0, 0)), (1, (0, 0, 1)), (2, (1, 1, 0)):
        h = play(d, b, i)
        d.ticks(2)
        v = d.sim.voice(3)
        d.check(f"mix {i}", (v.dry_left, v.dry_right, v.wet_left), want)
        d.cmd(0x18)
        d.ticks(2)


@scenario()
def voices_that_are_not_stolen(d):
    """Flag 0x20. The first voice of the channel shields the others while no other one has a lower priority."""
    d.start()
    d.cmd(0x4E, 0, 0, 2)
    b = d.bank(bank(sound([tone(priority=20, flags=KEPT), wait()]), sound([tone(priority=20), wait()]), sound([tone(priority=19), wait()]),
                    sound([tone(priority=100), wait()])))

    def try_with(name, sounds, expected):
        for i in sounds:
            play(d, b, i)
        d.ticks()
        t = d.sim.tick
        h = d.cmd(0x11, b, 3, 1024, 0, 0, 0)
        d.ticks()
        d.check(name, key_ons(d, t + 1), expected)
        d.cmd(0x18)
        d.ticks(2)
    try_with("all kept", (0, 0, 0), [])
    try_with("the last can go", (0, 0, 2), [(0, [2])])
    try_with("not one that is as high as the first", (0, 1, 1), [])
    try_with("a first one that is free to go", (1, 0, 0), [(0, [0])])


# ---- registers ----

@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def global_registers(d):
    """1 to 32, set by the game and by grains with numbers below 0; signed bytes; they outlive a sound and stay at 0 or what
    they are for other numbers."""
    d.start()
    d.check("at the start", globals_of(d, *range(0, 34)), [0] * 34)
    for n, v in (1, 100), (32, -5), (2, 300), (0, 9), (33, 9), (-1, 9):
        d.cmd(0x67, n, v)
    d.check("set", globals_of(d, 1, 32, 2, 0, 33, -1), [100, -5, 44, 0, 0, 0])
    b, h = begin(d, sound([set_register(-3, 60), add_register(-3, 60), copy_register(-3, 0), copy_register(0, -4), increment(-32), decrement(-1),
                           copy_register(-1, -5), test(-32, 1, -4), set_register(-6, 1), set_register(-7, 1), random_register(-8, 5, 5),
                           add_register(-3, 60), wait()]))
    d.check("by grains", globals_of(d, 1, 3, 4, 5, 6, 7, 8, 32), [99, 127, 120, 99, 1, 1, 5, -4])
    d.check("the sound's own", [d.cmd(0x5D, h, n) for n in range(4)], [120, 0, 0, 0])
    d.cmd(0x18)
    d.check("afterwards", globals_of(d, 1, 3), [99, 127])
    d.check("exports", [d.sim.call("snd989", 124, 1), d.sim.call("snd989", 125, 1, 7), d.sim.call("snd989", 124, 1)][::2], [99, 7])


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def global_registers_outlast_the_driver(d):
    d.start()
    d.cmd(0x67, 1, 11)
    d.cmd(0x67, 32, 12)
    d.cmd(1)
    d.start()
    d.check("after a shutdown", globals_of(d, 1, 32), [11, 12])


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def global_registers_at_their_ends(d):
    d.start()
    d.cmd(0x67, 9, 126)
    d.cmd(0x67, 10, -127)
    begin(d, sound([increment(-9), increment(-9), decrement(-10), decrement(-10), add_register(-11, -100), add_register(-11, -100), wait()]))
    d.check("ends", globals_of(d, 9, 10, 11), [127, -128, -128])


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def tones_and_children_from_global_registers(d):
    """Volumes and pans of -6 and below are global registers from 1 on."""
    mono(d)
    d.cmd(0x67, 1, 90)
    d.cmd(0x67, 32, 50)
    d.cmd(0x67, 2, -70)
    b, h = begin(d, sound([tone(volume=-6), tone(volume=-37), tone(volume=-7), child(1, volume=-6), child(1, volume=-7), child(1, volume=-37), wait()]),
                 sound([tone(), wait()]))
    d.ticks()
    d.check("levels", [x for _, x in levels(d)], [level(1024, 127, 90), level(1024, 127, 50), 0, level(1024, 90, 127), level(1024, 70, 127),
                                                  level(1024, 50, 127)])
    d.cmd(0x18)
    d.cmd(0x0B, 0)
    d.ticks(2)
    d.cmd(0x67, 1, 32)
    b, h = begin(d, sound([tone(pan=-6), tone(pan=32 * 360 // 127), wait()]))
    d.ticks()
    a, c = d.sim.voices()
    d.check("pan", (a.volume_left, a.volume_right), (c.volume_left, c.volume_right))


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def copying_registers(d):
    d.start()
    b, h = begin(d, sound([set_register(2, -9), copy_register(2, 0), copy_register(2, 3), copy_register(1, 2), wait()]))
    d.check("registers", [d.cmd(0x5D, h, n) for n in range(4)], [-9, 0, 0, -9])


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def children_have_their_parents_registers(d):
    """As they are when the child starts; later changes stay apart."""
    d.start()
    b, h = begin(d, sound([set_register(0, 5), set_register(3, 77), child(1), set_register(0, 6), wait()]),
                 sound([add_register(0, 10), copy_register(0, -1), copy_register(3, -2), wait()]))
    d.check("child", globals_of(d, 1, 2), [15, 77])
    d.check("parent", [d.cmd(0x5D, h, n) for n in range(4)], [6, 0, 0, 77])


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def pans_of_children(d):
    """The pan argument has its own test for "random" now, so it draws a number only for -5."""
    d.start()
    b = d.bank(bank(*(sound([set_register(0, 9), child(2, volume, pan), random_register(0, 0, 126), wait()]) for volume, pan in ((-1, -5), (-5, -1))),
                    sound([tone(), wait()])))
    for i in 0, 1:
        d.check("one drawn before", d.cmd(0x5D, play(d, b, i), 0), RANDOM[2 * i + 1] % 127)
    b = d.bank(bank(sound([child(1, -5, -5), child(1, -6, -6), random_register(0, 0, 126), wait()]), sound([wait()])))
    d.cmd(0x67, 1, 5)
    d.check("two drawn before", d.cmd(0x5D, play(d, b, 0), 0), RANDOM[6] % 127)


# ---- the order of grains ----

@scenario()
def loops_without_a_delay(d):
    """A second jump back in a turn waits a tick: two rounds come in each turn, and nothing hangs."""
    d.start()
    t = d.sim.tick
    b, h = begin(d, sound([loop_start(), add_register(-1, 1), loop_end()]))
    d.check("at the start", globals_of(d, 1), [2])
    for n in 4, 6, 8:
        d.ticks()
        d.check("a tick later", globals_of(d, 1), [n])
    d.cmd(0x18)
    d.cmd(0x67, 1, 0)
    begin(d, sound([loop_start(), add_register(-1, 1), loop_end(delay=1)]))
    for n in 2, 3, 4:
        d.ticks()
        d.check("one round a tick with a delay", globals_of(d, 1), [n])
    d.cmd(0x18)
    d.cmd(0x67, 1, 0)
    begin(d, sound([loop_start(delay=3), add_register(-1, 1), loop_end()]))
    d.ticks(9)
    d.check("one in three", globals_of(d, 1), [3])


@scenario()
def loops_one_after_another(d):
    """The first jump back of the turn counts, whichever loop it is of."""
    d.start()
    begin(d, sound([loop_start(), add_register(-1, 1), test(-1, 2, 1), loop_exit(), loop_end(), loop_start(), add_register(-2, 1),
                    test(-2, 2, 4), loop_exit(), loop_end(), wait()]))
    seen = [globals_of(d, 1, 2)]
    for _ in range(4):
        d.ticks()
        seen.append(globals_of(d, 1, 2))
    d.check("rounds", seen, [[2, 1], [2, 3], [2, 5], [2, 5], [2, 5]])


@scenario(("3.0.0", "3.0.1", *BOTH))
def a_random_delay_of_any_length(d):
    """The most of 0x1A has 24 bits and no sign; the delay it adds is cut to 16 bits with a sign."""
    d.start()
    t = d.sim.tick
    begin(d, sound([random_delay(-1), tone(), random_delay(-1), tone(volume=50), wait()]))
    d.ticks(RANDOM[0] + 3)
    d.check("a negative delay is none", key_ons(d, t), [(RANDOM[0], [0, 1])])


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def arguments_are_signed_bytes(d):
    d.start()
    b, h = begin(d, sound([set_register(0, -128), random_register(1, -3, -3), add_register(2, -128), goto(-9), set_register(3, 1), mark(-9),
                           random_register(3, 100, 100), wait()]))
    d.check("registers", [d.cmd(0x5D, h, n) for n in range(4)], [-128, -3, -128, 100])


@scenario(NEW)
def unknown_grains(d):
    """Error 95 with the type; the sound ends."""
    d.start()
    errors(d)
    for kind in (*range(0x0C, 0x14), 0x2D, 0x80, 0xFF):
        b = d.bank(bank(sound([wait(1), (kind, 1, b""), tone(), wait()])))
        h = play(d, b, 0)
        d.ticks(4)
        d.check(f"errors of {kind:#x}", errors_so_far(d), [(95, kind)])
        alive(d, "alive", h, False)
    d.check("voices", d.playing(), [])


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", *OLD))
def unknown_grains_in_3_1_3(d):
    """Error 95 without the type, for 0x0A to 0x13."""
    d.start()
    errors(d)
    for kind in range(0x0A, 0x14):
        b = d.bank(bank(sound([wait(1), (kind, 1, b""), tone(), wait()])))
        h = play(d, b, 0)
        d.ticks(4)
        d.check(f"errors of {kind:#x}", errors_so_far(d), [(95, 0)])
        alive(d, "alive", h, False)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def register_arithmetic(d):
    """The sound's own registers at both ends, and an amount with a sign."""
    d.start()
    b, h = begin(d, sound([set_register(0, 126), increment(0), increment(0), set_register(1, -127), decrement(1), decrement(1), set_register(2, 100),
                           add_register(2, 27), add_register(2, 1), add_register(2, -128), add_register(3, -5), decrement(3), wait()]))
    d.check("registers", [d.cmd(0x5D, h, n) for n in range(4)], [127, -128, -1, -6])


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def set_bends(d):
    """Amounts below 0 are times 256 now, and those from 0 up still go by 127."""
    d.start()
    for a in 0, 1, 2, 63, 64, 126, 127, -1, -64, -127, -128:
        b, h = begin(d, sound([set_bend(a), wait()]))
        d.check(f"{a}", (d.sim.call("snd989", 37, h) & 0xFFFF ^ 0x8000) - 0x8000, a * 32767 // 127 if a >= 0 else a * 256)
        d.cmd(0x18)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def volumes_of_children_from_registers_below_zero(d):
    """Made positive, and at most 127, unlike those of tones."""
    mono(d)
    b, h = begin(d, sound([set_register(0, -70), set_register(1, -128), child(1, volume=-1), child(1, volume=-2), wait()]), sound([tone(), wait()]))
    d.ticks()
    d.check("levels", [x for _, x in levels(d)], [level(1024, 70, 127), level(1024, 127, 127)])


# ---- grain 8: another sound of the bank from here on ----

@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def branches(d):
    """The voices are silenced and the grains go on with the other sound's; what the game has set, registers, oscillators and
    the handle stay; the volume and the channel are the other record's."""
    mono(d)
    b, h = begin(d, sound([set_register(1, 80), tone(), branch(1, delay=3), tone(volume=1), wait()], volume=127),
                 sound([tone(volume=-2), wait()], volume=60, channel=2), volume=700)
    d.ticks(2)
    t = d.sim.tick
    d.ticks(4)
    d.check("levels", levels(d), [(0, level(700, 60, 80))])
    d.check("silenced", [v for _, _, v in writes(d, t, "VOLL")][0], 0)
    d.check("key offs", [v for _, core, v in writes(d, t, "KOFF") if v], [1])
    alive(d, "alive", h, True)
    d.check("register", d.cmd(0x5D, h, 1), 80)
    d.cmd(0x16, 1)
    d.ticks()
    d.check("not in channel 0", d.sim.voice(0).pitch != 0, True)
    d.cmd(0x16, 4)
    d.check("in channel 2", d.sim.voice(0).pitch, 0)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def a_branch_waits_as_the_old_sound_did(d):
    """The first grain after it has the delay of the first grain of the sound that branched, not its own."""
    d.start()
    for first, own in (4, 9), (0, 9), (6, 0):
        t = d.sim.tick
        b, h = begin(d, sound([wait(first), branch(1), wait()]), sound([tone(delay=own), tone(volume=50, delay=2), wait()]))
        d.ticks(16)
        d.check(f"{first} {own}", [x for x, _ in key_ons(d, t)], sorted({max(1, 2 * first), max(1, 2 * first + 2)}))
        d.cmd(0x18)
        d.ticks(2)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def branches_by_name(d):
    """An index below 0 stands for a name in any bank; one that is not found, or a sound without grains, ends the sound."""
    mono(d)
    d.bank(bank(sound([]), sound([tone(), wait()], volume=77), names=[("FAR", 1)]))
    b = d.bank(bank(sound([tone(), branch(-1, delay=2, name="FAR"), wait()]), sound([tone(), branch(-1, delay=2, name="NONE"), wait()]),
                    sound([tone(), branch(3, delay=2), wait()]), sound([])))
    for i in range(3):
        h = play(d, b, i)
        d.ticks(5)
        alive(d, f"alive {i}", h, i == 0)
        if i == 0:
            d.check("level", levels(d), [(0, level(1024, 77, 127))])
        d.cmd(0x18)
        d.ticks(2)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def a_branch_keeps_children_and_oscillators(d):
    """Children go on; a choice that was running does not; the pitch and the pan stay what the game set."""
    mono(d)
    b, h = begin(d, sound([lfo(0, 3, 2, 100, 2**27 // 20), child(2), tone(), random_play(1, 3), branch(1, delay=2), wait(), wait(), wait()]),
                 sound([tone(), tone(volume=20), tone(volume=30), tone(volume=40), wait()], volume=90),
                 sound([tone(), wait()], volume=33), pitch=100, volume=800)
    d.ticks(8)
    game = 800 * 127 // 127
    d.check("levels", sorted(x for _, x in levels(d)), sorted([level(game, 127, 127)] + [level(800, 90, v) for v in (127, 20, 30, 40)]))
    d.ticks(40)
    d.cmd(0x1B, h, 400, -2)
    d.cmd(0x15, h)
    d.ticks(2)
    d.check("all gone", d.playing(), [])


# ---- children ----

@scenario()
def volumes_go_down_the_tree(d):
    """Each sound passes its own volume to its own children, at the start and when the game sets it."""
    mono(d)
    b, h = begin(d, sound([tone(), child(1, volume=80), wait()], volume=100), sound([tone(), child(2, volume=60), wait()]), sound([tone(), wait()]),
                 volume=900)

    def wanted(game):
        first = game * 100 // 127
        return sorted([level(game, 100, 127), level(first, 80, 127), level(first * 80 // 127, 60, 127)])
    d.ticks()
    d.check("at the start", sorted(x for _, x in levels(d)), wanted(900))
    d.cmd(0x1B, h, 500, -2)
    d.check("set", sorted(x for _, x in levels(d)), wanted(500))
    d.cmd(0x1B, h, -1000, -2)
    d.check("set with a minus", sorted(x for _, x in levels(d)), wanted(1000))


@scenario()
def a_child_passes_bends_to_its_own_children(d):
    """A bend grain in the middle of the tree reaches what is below it, not what is above."""
    d.start()
    b, h = begin(d, sound([tone(down=12, up=12), child(1), wait()]),
                 sound([tone(down=12, up=12), child(2), child(2), set_bend(127, delay=2), wait()]),
                 sound([tone(down=12, up=12), wait()]))
    d.ticks(4)
    d.check("pitches", sorted(v.pitch for v in d.sim.voices()), [4096, 8192, 8192, 8192])
    d.cmd(0x1F, h, -32768)
    d.check("from the game", sorted(v.pitch for v in d.sim.voices()), [2048] * 4)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def children_of_a_sound_that_ends(d):
    """When its last voice ends, its own parent takes them over."""
    mono(d)
    b, h = begin(d, sound([child(1), wait()], volume=100), sound([tone(SHORT), child(2, volume=70)]), sound([tone(), wait()]))
    d.ticks(30)
    d.check("voices", len(d.playing()), 1)
    d.cmd(0x1B, h, 512, -2)
    d.check("the first one's volume", levels(d)[0][1], level(512 * 100 // 127, 70, 127))
    d.cmd(0x15, h)
    d.ticks(2)
    d.check("stopped", d.playing(), [])


@scenario()
def an_ending_sound_stops_its_children(d):
    """0x18, a failing grain, and the last grain without a voice."""
    d.start()
    for last in end(delay=3), goto(5, delay=3):
        b, h = begin(d, sound([child(1), tone(), last, wait()]), sound([tone(), wait()]))
        d.ticks(2)
        d.check("voices", len(d.playing()), 2)
        d.ticks(5)
        d.check("stopped", d.playing(), [])
        alive(d, "alive", h, False)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def a_parent_ends_with_its_last_child(d):
    """However the child ends: by itself without a voice, by 0x18, by its last voice."""
    d.start()
    for tail in [wait(4)], [wait(4), end()], [tone(SHORT)], [tone(SHORT), wait(30)]:
        b, h = begin(d, sound([child(1)]), sound([wait(1), *tail]))
        alive(d, "waits", h, True)
        d.ticks(60)
        alive(d, "over", h, False)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def stopping_children(d):
    """0x06 stops the sound's own children of that record with all that is below them, not the children's children of it."""
    d.start()
    b, h = begin(d, sound([child(1), child(2), stop_child(2, delay=4), wait()]), sound([tone(volume=30), child(2), wait()]),
                 sound([tone(volume=40), child(3), wait()]), sound([tone(volume=50), wait()]))
    d.ticks(3)
    d.check("before", len(d.playing()), 5)
    d.ticks(3)
    d.check("after", len(d.playing()), 3)


# ---- release parts ----

RELEASE = [tone(volume=90), wait(), release_part(), tone(SHORT, volume=60)]


@scenario()
def release_part_of_a_stopped_child(d):
    """In 3.1.3 0x06 stops the child again as long as it is there, so its release part is not heard."""
    d.start()
    t = d.sim.tick
    begin(d, sound([child(1), stop_child(1, delay=3), wait()]), sound(RELEASE))
    d.ticks(10)
    d.check("key ons", key_ons(d, t), [(1, [0]), (3, [1])] if d.version >= "3.1.4" else [(1, [0])])


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def silence_leaves_the_release_part_out(d):
    """"Stop all" and an unload; a stop runs it, and a second stop cuts it, but runs it again in 2.9.13. In 3.1.4 silence only keys off."""
    d.start()
    b = d.bank(bank(sound(RELEASE)))
    for how in "stop all", "unload", "stop", "stop twice", "export 30, silence", "export 30":
        t = d.sim.tick
        h = play(d, b, 0)
        d.ticks(3)
        if how == "stop all":
            d.cmd(0x18)
        elif how == "unload":
            d.cmd(6, b)
            b = d.bank(bank(sound(RELEASE)))
        elif how == "stop":
            d.cmd(0x15, h)
        elif how == "stop twice":
            d.cmd(0x15, h)
            d.ticks(2)
            d.cmd(0x15, h)
        else:
            d.sim.call("snd989", 30, b, int(how != "export 30"))
        again = how == "stop twice" and d.version < "3.1.3"
        alive(d, how, h, again or how in ("stop", "export 30") or d.version == "3.1.4" and how in ("unload", "export 30, silence"))
        d.ticks(3)
        d.check(how + ": key ons", len(key_ons(d, t)), 3 if again else 2 if how in ("stop", "stop twice", "export 30") else 1)
        d.ticks(60)
        alive(d, how + ": later", h, False)


@scenario()
def a_restart_plays_no_release_part(d):
    """Flag 2: the old one's release part runs without its tones and children."""
    d.start()
    t = d.sim.tick
    b, h = begin(d, sound([tone(), wait(), release_part(), set_register(-1, 9), tone(volume=60), child(1), wait(5), tone(SHORT)], flags=2),
                 sound([tone(volume=20), wait()]))
    d.ticks(3)
    second = play(d, b, 0)
    d.check("ran", globals_of(d, 1), [9])
    d.ticks(5)
    d.check("key ons", [v for _, v in key_ons(d, t)], [[0], [1]])
    alive(d, "second", second, True)


@scenario()
def a_child_in_its_release_part_holds_its_parent(d):
    d.start()
    b, h = begin(d, sound([child(1), tone(volume=10), wait()]), sound(RELEASE))
    d.ticks(3)
    d.cmd(0x15, h)
    alive(d, "at once", h, True)
    d.ticks(4)
    alive(d, "while the child's sounds", h, True)
    d.ticks(60)
    alive(d, "later", h, False)


# ---- grains of 3.1.7 ----

def set_ducking(ducker, trigger, mask, target, down, up, delay=0):
    return 0x0A, delay, struct.pack("<hh4i", ducker, trigger, mask, target, down, up)


def set_reverb(cores, kind=-1, depth=-1, delay_time=-1, feedback=-1, delay=0):
    return 0x0B, delay, struct.pack("<5i", cores, kind, depth, delay_time, feedback)


@scenario(("3.0.0", "3.0.1", *BOTH))
def noise_and_registers_from_the_game(d):
    """The first volume of a tone from a register that the game gave at the start, 0x5C."""
    mono(d)
    b = d.bank(bank(sound([tone(volume=-3), noise(33, volume=-4), wait()])))
    h = d.cmd(0x5C, b, 0, 1024, 0, 0, 0, 0, 0, 0, bytes([1, 2, 70, 40]), 0x47)
    d.ticks()
    d.check("levels", sorted(x for _, x in levels(d)), sorted([level(1024, 127, 70), level(1024, 127, 40)]))


@scenario(LAST)
def ducking_by_grain(d):
    """Grain 0x0A sets a ducker as command 0x60 does, and it stays when the sound is over."""
    mono(d)
    b = d.bank(bank(sound([set_ducking(2, 1, 1 << 5, 0x4000, 0x4000, 0x8000), set_ducking(7, 5, 1, 0, 0, 0), wait(1), end()]), sound([tone(), wait()], channel=5),
                    sound([tone(), wait()], channel=1), sound([set_ducking(2, -1, 0, 0, 0, 0), wait(1), end()])))

    def loudness():
        play(d, b, 1)
        d.ticks(4)
        out = [levels(d)[0][1]]
        h = play(d, b, 2)
        d.ticks(60)
        out.append(levels(d)[0][1])
        d.cmd(0x15, h)
        d.ticks(80)
        out.append(levels(d)[0][1])
        d.cmd(0x18)
        d.ticks(2)
        return out
    d.check("before", loudness())
    play(d, b, 0)
    d.ticks(3)
    set_by_grain = d.check("set", loudness())
    play(d, b, 3)
    d.ticks(3)
    d.check("off", loudness())
    d.cmd(0x60, 2, 1, 1 << 5, 0x4000, 0x4000, 0x8000, 0)
    d.check("by command", loudness(), set_by_grain)


@scenario(LAST)
def reverb_by_grain(d):
    """Grain 0x0B sets type, depth, delay and feedback as command 0x50 does; -1 keeps what the core has, core 0 for both."""
    d.start()
    b = d.bank(bank(*(sound([g, wait(1), end()]) for g in (
        set_reverb(1, 3, 512, 10, 20), set_reverb(1), set_reverb(2, 4, 100), set_reverb(2, -1, 200, -1, 7), set_reverb(3, -1, 1024),
        set_reverb(1, 5, -1), set_reverb(2, 0, 0)))))
    names = "effect_mode effect_left effect_right effect_delay effect_feedback".split()
    first, second, both = (3, 16383, 16383, 10, 20), (4, 6399, 6399, 0, 7), (3, 32767, 32767, 10, 20)
    for i, wanted in enumerate(((first, (0, 0, 0, 0, 0)), (first, (0, 0, 0, 0, 0)), (first, (4, 3199, 3199, 0, 0)), (first, second), (both, both),
                                ((5, 32767, 32767, 10, 20), both), ((5, 32767, 32767, 10, 20), (0, 0, 0, 10, 20)))):
        play(d, b, i)
        d.ticks(20)
        for core in 0, 1:
            d.check(f"core {core} after {i}", tuple(d.core(core)[n] for n in names), wanted[core])
    d.cmd(0x0F, 1, 3000, 4000)
    play(d, b, 1)
    d.ticks(20)
    d.check("the left depth for both", [d.core(0)["effect_" + n] for n in ("left", "right")], [3000, 3000])


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def waiting_for_voices_that_were_let_go(d):
    """After 0x29, 0x26 goes on at once in 3.1.3; from 3.1.4 on the voice belongs to the sound until its release is over."""
    d.start()
    for letting in key_off, silence:
        t = d.sim.tick
        b, h = begin(d, sound([tone(adsr2=0x1FCC), letting(delay=2), wait_for_voices(), tone(volume=40), wait()]))
        d.ticks(80)
        d.check("second tone", key_ons(d, t + 1)[-1][0] > 3, d.version >= "3.1.4" and letting is key_off)
        d.cmd(0x18)
        d.ticks(2)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def volume_of_voices_that_were_let_go(d):
    """From 3.1.4 on a new volume and pitch still reach them."""
    mono(d)
    b, h = begin(d, sound([tone(adsr2=0x1FD0), key_off(delay=2), wait()]))
    d.ticks(6)
    t = d.sim.tick
    d.cmd(0x1B, h, 512, -2)
    d.cmd(0x20, h, 1536)
    d.check("written", writes(d, t, "VOLL", "PITCH"), [(0, 0, level(512, 127, 127)), (0, 0, 8192)] if d.version >= "3.1.4" else [])
    d.cmd(0x18)


# ---- ends and failures ----

@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def failing_grains(d):
    """Loop ends and jumps without their other half report as before; at the start the result is 0, later the sound ends."""
    d.start()
    errors(d)
    for g, code, first in ((end(), None, 0), (loop_end(), 8, 0), (loop_exit(), 9, 0), (goto(3), 11, 0), (goto_random(-4, -4), 12, 0xFFFFFFFC),
                           (play_in_turn(1, 1), 13, 0), (random_play(1, 2), 10, 7)):
        before = [play_in_turn(1, 2)] if code in (10, 13) else []
        b = d.bank(bank(sound([tone(), *before, g, tone(volume=9), wait()]), sound([tone(), *before, (g[0], 3, g[2]), tone(volume=9), wait()]), number=0))
        if code == 10:
            b = d.bank(makebank.block_bank([sound([tone(), *before, g, tone(volume=9), wait()]), sound([tone(), *before, (g[0], 3, g[2]), tone(), wait()])],
                                           SAMPLES, id=7))
        want = [(code, first)] if code else []
        d.check(f"start {code}", (d.cmd(0x11, b, 0, 1024, 0, 0, 0), errors_so_far(d)), (0, want))
        h = play(d, b, 1)
        d.ticks(12)
        d.check(f"later {code}", (d.cmd(0x19, h), errors_so_far(d)), (0, want))
    d.check("voices", d.playing(), [])


@scenario()
def a_release_part_that_fails(d):
    """The sound is stopped once more in its next turn, so what the part has started is not heard."""
    d.start()
    t = d.sim.tick
    b, h = begin(d, sound([tone(), wait(), release_part(), tone(ONE_SHOT, volume=30), end(), tone()]))
    d.ticks(3)
    d.cmd(0x15, h)
    alive(d, "at once", h, True)
    d.ticks(5)
    alive(d, "soon", h, False)
    d.check("key ons", key_ons(d, t), [(1, [0])])


@scenario()
def a_sound_that_ends_in_its_start(d):
    """With a voice from its release part it is there until the voice ends, though the start gives 0."""
    d.start()
    b = d.bank(bank(sound([wait(0), release_part(), tone(SHORT, volume=30)]), sound([wait()])))
    d.check("start", d.cmd(0x11, b, 0, 1024, 0, 0, 0), 0)
    h = play(d, b, 1)
    d.check("the first place is taken", h & 0xFF0000, 0x10000)
    d.ticks(3)
    d.check("voices", d.playing(), [0])
    d.ticks(60)
    d.check("free again", play(d, b, 1) & 0xFF0000, 0)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def release_parts_without_a_tone(d):
    """The sound ends with the part, at once if none of its voices is left: from 3.1.4 on those it had before count until they
    have died away."""
    d.start()
    b = d.bank(bank(sound([wait(), release_part(), set_register(-1, 5)]), sound([tone(), wait(), release_part(), add_register(-1, 5)])))
    for i in 0, 1:
        h = play(d, b, i)
        d.ticks(3)
        d.cmd(0x15, h)
        alive(d, f"at once {i}", h, i == 1 and d.version >= "3.1.4")
        d.ticks(8)
        alive(d, f"later {i}", h, False)
        d.check("ran", globals_of(d, 1), [5 * i + 5])


@scenario()
def a_release_part_with_a_child(d):
    """The child plays, and the stopped sound waits for it. A second stop takes both."""
    d.start()
    t = d.sim.tick
    b, h = begin(d, sound([tone(), wait(), release_part(), child(1)]), sound([wait(2), tone(volume=40), wait()]))
    d.ticks(3)
    d.cmd(0x15, h)
    d.ticks(10)
    alive(d, "waits", h, True)
    d.check("key ons", len(key_ons(d, t)), 2)
    d.cmd(0x15, h)
    d.ticks(6)
    d.check("both gone", (d.cmd(0x19, h), d.playing()), (0, []))


@scenario(LAST)
def a_sound_that_starts_itself_again(d):
    """Flag 2 and a child of its own record: in 3.1.7 each new one is the child of the one it has stopped."""
    d.start()
    t = d.sim.tick
    b, h = begin(d, sound([tone(), child(0, delay=5), tone(volume=30, delay=4), wait()], flags=2))
    d.ticks(30)
    d.check("key ons", [x for x, _ in key_ons(d, t)], [1, 5, 9, 13, 17, 21, 25, 29])
    alive(d, "the first", h, True)
    d.cmd(0x15, h)
    d.ticks(6)
    d.check("stopped", (d.cmd(0x19, h), d.playing()), (0, []))


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def a_branch_takes_the_place_of_another(d):
    """The limit of the other record holds for a branch; the one that gives way is stopped like for a start."""
    d.start()
    b = d.bank(limited(bank(sound([tone(volume=99), branch(1, delay=4), wait()]), sound([tone(), wait()], flags=0x28)), [0, 1]))
    old = play(d, b, 1)
    d.ticks(2)
    new = play(d, b, 0)
    d.ticks(9)
    d.check("handles", [d.cmd(0x19, x) == x for x in (old, new)], [False, True])
    d.check("voices", len(d.playing()), 1)


# ---- the order in the tree ----

@scenario()
def children_are_visited_from_the_oldest_on(d):
    """A stop: each child with all below it, the one started first at first, and then the sound itself. Seen by the random
    numbers their release parts draw."""
    d.start()

    def drawing(register, *grains):
        return sound([*grains, wait(), release_part(), random_register(-register, 0, 126)])
    b = d.bank(bank(drawing(1, child(1), child(3)), drawing(2, child(2)), drawing(3), drawing(4)))
    h = play(d, b, 0)
    d.ticks(2)
    d.cmd(0x15, h)
    d.check("grandchild, first child, second child, first sound", globals_of(d, 3, 2, 4, 1), [n % 127 for n in RANDOM[:4]])


@scenario()
def children_taken_over_come_last(d):
    """The children of a sound that has ended go behind those that the sound above it has."""
    d.start()

    def drawing(register, *grains):
        return sound([*grains, wait(), release_part(), random_register(-register, 0, 126)])
    b = d.bank(bank(drawing(1, child(1), child(4)), sound([child(2), child(3), tone(SHORT)]), drawing(2), drawing(3), drawing(4)))
    h = play(d, b, 0)
    d.ticks(40)
    d.cmd(0x15, h)
    d.check("own child, the two taken over, the sound", globals_of(d, 4, 2, 3, 1), [n % 127 for n in RANDOM[:4]])


@scenario()
def order_of_changes_in_the_tree(d):
    """Volume, pan, bend, pitch, pause and continuing go the same way as stops, the sound itself last."""
    d.start()
    b, h = begin(d, sound([tone(), child(1), child(3), wait()]), sound([tone(), child(2), wait()]), sound([tone(), wait()]), sound([tone(), wait()]))
    d.ticks(2)
    for name, register, *words in (("volume", "VOLL", 0x1B, h, 700, -2), ("pan", "VOLL", 0x1B, h, KEEP_VOLUME, 40), ("bend", "PITCH", 0x1F, h, 900),
                                   ("pitch", "PITCH", 0x20, h, 70), ("pause", "PITCH", 0x13, h), ("continue", "PITCH", 0x14, h)):
        before = len(d.sim.trace())
        d.cmd(*words)
        d.check(name, [r.where for r in d.sim.trace()[before:] if r.register == register], [2, 1, 3, 0])
    before = len(d.sim.trace())
    d.cmd(0x18)
    d.check("silence", [r.where for r in d.sim.trace()[before:] if r.register == "VOLL"][:4],
            [2, 1, 3, 0] if d.version != "3.1.4" else [0, 1, 2, 3])


# ---- more of 0x08, of ends and of what belongs to a sound ----

@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def a_branch_does_not_look_at_flag_2(d):
    """Going over to a record that plays one at a time stops nobody; the next start of it stops both."""
    d.start()
    b = d.bank(bank(sound([branch(1, delay=3), wait()]), sound([tone(), wait()], flags=2)))
    old, new = play(d, b, 1), play(d, b, 0)
    d.ticks(8)
    d.check("both", [d.cmd(0x19, x) == x for x in (old, new)], [True, True])
    d.check("voices", len(d.playing()), 2)
    play(d, b, 1)
    d.ticks(8)
    d.check("after a start", [d.cmd(0x19, x) == x for x in (old, new)], [False, False])


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def a_branch_to_the_same_record(d):
    """With a limit of 1 and "the oldest": the sound is itself the choice, and is not stopped."""
    d.start()
    t = d.sim.tick
    b = d.bank(limited(bank(sound([tone(), branch(0, delay=4), wait()], flags=0x28)), [1]))
    h = play(d, b, 0)
    d.ticks(14)
    alive(d, "alive", h, True)
    d.check("key ons", [x for x, _ in key_ons(d, t)], [1, 4, 8, 12])


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def the_record_after_a_branch(d):
    """A pan of -1 means the new record's; its flag 4 counts."""
    d.start()
    b, h = begin(d, sound([branch(1, delay=1), wait()], pan=10), sound([tone(pan=90), wait()], pan=70, flags=4), pan=20)
    d.ticks(4)
    d.cmd(0x1B, h, 100, -1)
    b2, h2 = begin(d, sound([tone(pan=90), wait()], pan=70, flags=4), pan=70, volume=100)
    d.ticks()
    x, y = d.sim.voices()
    d.check("as one of the new record", (x.volume_left, x.volume_right), (y.volume_left, y.volume_right))


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def a_parent_that_ends_in_its_turn_plays_its_release_part(d):
    """The child ends by 0x18 and has no voice; so the parent finds itself alone in its next turn."""
    d.start()
    b, h = begin(d, sound([child(1), release_part(), set_register(-1, 7)]), sound([wait(3), end()]))
    d.ticks(2)
    d.check("before", globals_of(d, 1), [0])
    d.ticks(6)
    d.check("after", (d.cmd(0x19, h), globals_of(d, 1)), (0, [7]))


@scenario()
def ending_the_grains_lets_go(d):
    """Export 128 takes the voices off the sound, in all versions: a volume does not reach them, and the sound ends."""
    mono(d)
    b, h = begin(d, sound([tone(adsr2=0x1FD0), wait()]))
    d.ticks(3)
    d.sim.call("snd989", 128, h)
    t = d.sim.tick
    d.cmd(0x1B, h, 500, -2)
    d.check("written", writes(d, t, "VOLL"), [])
    d.ticks(2)
    d.check("ended", (d.cmd(0x19, h), d.playing()), (0, [0]))


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def running_out_after_a_key_off(d):
    """0x29 as the last grain: 3.1.3 ends the sound at once, the others when the release is over."""
    d.start()
    b, h = begin(d, sound([tone(adsr2=0x1FCC), key_off(delay=3)]))
    d.ticks(5)
    alive(d, "soon", h, d.version >= "3.1.4")
    d.ticks(400)
    alive(d, "later", h, False)


@scenario(NEW)
def a_child_stopped_by_grain_is_on_its_own(d):
    """0x06: the parent's stop and volume do not reach the child in its release part any more."""
    mono(d)
    b, h = begin(d, sound([child(1), stop_child(1, delay=3), wait()]), sound([wait(), release_part(), tone(ONE_SHOT, volume=60)]))
    d.ticks(5)
    before = levels(d)
    d.cmd(0x1B, h, 100, -2)
    d.cmd(0x15, h)
    d.ticks(3)
    d.check("goes on", (levels(d), d.cmd(0x19, h)), (before, 0))


@scenario()
def a_second_stop_over_a_release_part(d):
    """The sound is gone; its release part had started a child, whose own release part is heard to its end."""
    d.start()
    t = d.sim.tick
    b, h = begin(d, sound([wait(), release_part(), child(1)]), sound([tone(volume=30), wait(), release_part(), tone(SHORT, volume=40)]))
    d.ticks(3)
    d.cmd(0x15, h)
    d.ticks(3)
    d.cmd(0x15, h)
    alive(d, "handle", h, False)
    d.ticks(3)
    d.check("key ons", key_ons(d, t), [(4, [0]), (7, [1])])
    d.ticks(60)
    d.check("over", d.playing(), [])


@scenario()
def a_starter_that_stops_itself(d):
    """Flag 2, a child of the same record that gets the starter's own place: the rest of the turn is done on the child. It loses
    a grain, and the sounds behind the starter lose their turn. From 3.1.4 on only a starter without a voice is gone at once."""
    d.start()
    errors(d)
    t = d.sim.tick
    b, h = begin(d, sound([wait(0), child(0, delay=5), increment(-1), tone(volume=30, delay=4), wait()], flags=2),
                 sound([wait(1), loop_start(), increment(-2), loop_end(delay=1)]))
    play(d, b, 1)
    seen = []
    for _ in range(9):
        d.ticks()
        seen.append(globals_of(d, 1, 2))
    d.check("counts", seen, [[0, 1], [0, 2], [0, 3], [0, 4], [1, 4], [1, 5], [1, 6], [1, 7], [1, 8]])
    d.check("the child's tone", key_ons(d, t), [(9, [0])])
    d.check("errors", errors_so_far(d), [(0x75, 0)])
    alive(d, "the starter", h, False)
    d.cmd(0x18)


@scenario(("3.0.0", "3.0.1", *BOTH))
def a_changed_record(d):
    """Export 109: the new volume and pan are heard at once, in the children too."""
    mono(d)
    b, h = begin(d, sound([tone(), child(1, volume=80), wait()], volume=100), sound([tone(), wait()]), volume=900)
    d.ticks()
    record = b + 0x40
    d.sim.write(record, bytes([60]))
    d.sim.call("snd989", 109, record)
    d.check("levels", sorted(x for _, x in levels(d)), sorted([level(900, 60, 127), level(900 * 60 // 127, 80, 127)]))


# ---- in detail ----

@scenario(("3.0.0", "3.0.1", *BOTH))
def a_noise_is_set_up_in_three_steps(d):
    """The voice is cleared as for any tone, cleared once more with its NON bit, and then started with it."""
    mono(d)
    t = d.sim.tick
    begin(d, sound([noise(30), wait()]))
    loud = level(1024, 127, 127)
    d.check("writes", [(r.register, r.value) for r in d.sim.trace("set_param", "set_switch") if r.tick >= t and r.register in ("VOLL", "VOLR", "NON")],
            [("VOLL", 0), ("VOLR", 0), ("NON", 0), ("VOLL", 0), ("VOLR", 0), ("NON", 1), ("VOLL", loud), ("VOLR", loud), ("NON", 1)])


@scenario()
def a_second_stop_while_paused(d):
    """It silences the voices of the release part, in all versions."""
    mono(d)
    b, h = begin(d, sound([wait(), release_part(), tone()]))
    d.ticks(2)
    d.cmd(0x15, h)
    d.ticks(2)
    d.cmd(0x13, h)
    t = len(d.sim.trace())
    d.cmd(0x15, h)
    d.check("writes", [(r.register, r.value) for r in d.sim.trace()[t:] if r.register in ("VOLL", "VOLR")], [("VOLL", 0), ("VOLR", 0)])
    alive(d, "handle", h, False)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def an_oscillator_below_the_scale(d):
    """The clamped factor is compared, so nothing is written while a deep oscillator is below -127."""
    mono(d)
    b, h = begin(d, sound([lfo(0, 1, 3, 4096, 2**27 // 200), tone(), wait()]))
    d.ticks(260)
    out = [when for when, _, _ in writes(d, 2, "VOLL")]
    d.check("nothing for most of a period", max(b - a for a, b in zip(out, out[1:])) > 120, True)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def stopping_the_child_a_parent_waits_for(d):
    """Both only wait, the child for its voice: the parent goes with it, in the same call in 3.1.3, at the end of the
    child's release in the others. With grains left in the child, the parent's next turn ends it."""
    d.start()
    for grains, at_once in ([tone(adsr2=0x1FCC)], True), ([tone(adsr2=0x1FCC), wait()], False):
        b, h = begin(d, sound([child(1)]), sound(grains))
        d.ticks(3)
        d.cmd(0x15, h + 0x10000)
        alive(d, "at once", h, not at_once or d.version >= "3.1.4")
        d.ticks(2)
        alive(d, "soon", h, d.version >= "3.1.4")
        d.ticks(400)
        alive(d, "later", h, False)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def a_delay_below_zero_at_the_start(d):
    """The first grains go on only over delays of exactly 0; in a later turn one below 0 is no delay."""
    d.start()
    t = d.sim.tick
    begin(d, sound([set_register(-1, 1), set_register(-1, 2, delay=-1), wait(2), set_register(-1, 3), set_register(-1, 4, delay=-5), wait()]))
    d.check("in the start", globals_of(d, 1), [1])
    d.ticks()
    d.check("first tick", globals_of(d, 1), [2])
    d.ticks(2)
    d.check("a later turn", globals_of(d, 1), [4])


@scenario(NEW)
def giving_way_twice_leaves_the_children(d):
    """The one that is stopping is passed over with all below it, also with a child that is not stopping."""
    d.start()
    b = d.bank(bank(sound([tone(adsr2=0x1FD0), wait(), release_part(), child(1)], flags=2), sound([tone(volume=50), wait()])))
    first = play(d, b, 0)
    kid = first + 0x10000
    d.ticks(3)
    d.cmd(0x15, first)
    d.ticks(3)
    voices = d.playing()
    d.check("the child plays", (d.cmd(0x19, kid) == kid, len(voices)), (True, 2))
    t = d.sim.tick
    second = play(d, b, 0)
    d.ticks(3)
    d.check("left alone", [d.cmd(0x19, x) == x for x in (first, kid)], [True, True])
    d.check("no key off", [v for _, _, v in writes(d, t, "KOFF") if v], [])
    d.cmd(0x15, second)
    d.cmd(0x15, first)
    d.cmd(0x15, second)
    d.ticks(6)
    d.check("a second stop does take the child", d.cmd(0x19, kid), 0)


@scenario()
def oscillators_of_a_sound_that_waits(d):
    """A stopped sound without a release part that waits for its child: 3.1.3 ends its oscillators at once, so this one of
    the random shape draws no more. So do the others if no voice of the sound is left."""
    d.start()
    b = d.bank(bank(sound([lfo(0, 4, 5, 100, 2**27 // 40), child(1), wait()]), sound([wait(), release_part(), tone(ONE_SHOT)]),
                    sound([random_register(-1, 0, 126)])))
    h = play(d, b, 0)
    d.ticks(3)
    d.cmd(0x15, h)
    d.ticks(60)
    alive(d, "waits", h, True)
    d.cmd(0x11, b, 2, 1024, 0, 0, 0)
    d.check("draws so far", globals_of(d, 1), [RANDOM[2] % 127])


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def oscillators_in_a_release(d):
    """With a voice that dies away 3.1.4 and 3.1.7 leave the oscillators on, and they are heard."""
    mono(d)
    b, h = begin(d, sound([lfo(0, 1, 2, 500, 2**27 // 10), tone(adsr2=0x1FD0), wait()]))
    d.ticks(5)
    d.cmd(0x15, h)
    t = d.sim.tick
    d.ticks(40)
    d.check("volume moves", len(writes(d, t + 1, "VOLL")) > 4, d.version >= "3.1.4")


@scenario()
def a_parent_takes_over_after_a_second_stop(d):
    """The middle one is freed while its child plays its release part: the child then belongs to the first sound."""
    mono(d)
    errors(d)
    b, h = begin(d, sound([child(1), wait()], volume=100), sound([wait(), release_part(), child(2)]),
                 sound([tone(), wait(), release_part(), tone(ONE_SHOT)]))
    middle = h + 0x10000
    d.ticks(2)
    d.cmd(0x15, middle)
    d.ticks(3)
    d.cmd(0x15, middle)
    alive(d, "the middle one", middle, False)
    d.check("no error", errors_so_far(d), [])
    d.ticks(20)
    d.cmd(0x1B, h, 500, -2)
    d.check("reached", levels(d)[-1][1], level(500 * 100 // 127, 127, 127))
    d.cmd(0x18)


@scenario()
def ending_grains_that_have_run(d):
    """Export 128 on a sound that only waits for its voices: gone in the call, without its release part, and a parent that
    only waits for it too."""
    d.start()
    b = d.bank(bank(sound([child(1)]), sound([tone(), release_part(), set_register(-1, 3)])))
    h = play(d, b, 0)
    d.ticks(3)
    d.sim.call("snd989", 128, h + 0x10000)
    d.check("both gone", [d.cmd(0x19, x) for x in (h, h + 0x10000)], [0, 0])
    d.ticks(3)
    d.check("no release part", globals_of(d, 1), [0])


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def waiting_in_a_choice_of_a_release_part(d):
    """0x26 counts for the choice each time it runs. Its end moves the position on by the skip, from where 0x26 has put it."""
    d.start()
    runs = [wait_for_voices(), set_register(-1, 1), set_register(-2, 2), set_register(-3, 3)]
    b, h = begin(d, sound([wait(), release_part(), tone(SHORT), play_in_turn(2, 2), *runs, set_register(-4, 4)]))
    d.ticks(2)
    d.cmd(0x15, h)
    d.check("ran", globals_of(d, 1, 2, 3, 4), [0, 2, 3, 4])


def trunc(a, b):
    return abs(a) // b * (1 if a >= 0 else -1)


def great_steps(d, *chosen):
    """Twice the step is more than a period, or passes 32 bits and is below 0. One period is taken off and no more, and the point
    goes round through all 16 bits. The demo on the European disc of Sly 2 has the last two steps."""
    d.start()
    shapes = {1: lambda x: int(32767 * math.cos(math.pi * x / 1024)) if 0 <= x < 2048 else None, 2: lambda x: 32767 if x < 900 else -32767,
              3: lambda x: trunc(x * 32767, 512) if x < 512 else 32767 - trunc((x - 512) * 65534, 1024) if x < 1536
              else trunc((x - 1536) * 32767, 512) - 32767,
              4: lambda x: trunc(x * 32767, 1023) if x < 1024 else trunc((x - 1024) * 32767, 1024) - 32767}
    for step in 0x05000000, 0x1E00001A, 0x42AAAAE5:
        for shape in chosen:
            if d.sim.tick % 2 == 0:
                d.ticks()
            b, h = begin(d, sound([lfo(0, 3, shape, 50, step, width=900), tone(), wait()]))
            at, points, pitches = 0, [], []
            for _ in range(40):
                at = (at + 2 * step + 2**31) % 2**32 - 2**31
                at -= 0x8000000 if at >= 0x8000000 else 0
                points.append(at >> 16)
                d.ticks(1 if len(points) == 1 else 2)
                pitches.append(d.sim.voices()[-1].pitch)
            d.cmd(0x18)
            d.ticks(2)
            if shape == 5:
                d.check(f"{step:#x} random", pitches)
                continue
            b, h = begin(d, sound([tone(), wait()]))
            d.ticks()
            values = [shapes[shape](x) for x in points]
            first = next(i for i, v in enumerate(values) if v != shapes[shape](0))      # the one at the start is not written
            for x, value, pitch in list(zip(points, values, pitches))[first:]:
                if value is not None:
                    d.cmd(0x20, h, 297 * value >> 15)
                    d.check(f"{step:#x} shape {shape} at {x}", pitch, d.sim.voices()[-1].pitch)
            d.cmd(0x18)
            d.ticks(2)


@any_scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def oscillators_with_great_steps(d):
    great_steps(d, 2, 3, 4, 5)


@any_scenario(versions=("3.0.0", "3.0.1", *FROM_13), skip=("set_param",))
def a_sine_with_great_steps(d):
    """Only looked at where its point is in the period: the original reads other memory elsewhere, which nobody can follow. So
    what is written to the voices is not compared."""
    great_steps(d, 1)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def oscillators_that_run_backwards(d):
    """A step made negative by target 5: the point goes below 0 and is not brought back, and the straight lines of triangle
    and saw go on from there; the square wave is high."""
    d.start()
    shapes = {3: lambda x: trunc(x * 32767, 512) if x < 512 else 32767 - trunc((x - 512) * 65534, 1024) if x < 1536
              else trunc((x - 1536) * 32767, 512) - 32767,
              4: lambda x: trunc(x * 32767, 1023) if x < 1024 else trunc((x - 1024) * 32767, 1024) - 32767,
              2: lambda x: 32767 if x < 900 else -32767}
    step, depth, start = 1 << 21, 2600, 1100
    slowed = step + 256 * ((step // 256 * depth >> 10) * -32767 >> 15)
    for shape, value in shapes.items():
        at, wanted = (start << 16) + 2 * step, []
        last = first = 595 * value(start) >> 15
        for _ in range(40):
            now = 595 * value(at >> 16) >> 15
            at += 2 * slowed
            if now != last:
                wanted.append(now)
            last = now
        if d.sim.tick % 2 == 0:
            d.ticks()
        b, h = begin(d, sound([lfo(0, 3, shape, 100, step, width=900, start=start), lfo(1, 5, 2, depth, 0, width=0, other=0), tone(), wait()]))
        t = d.sim.tick
        d.ticks(80)
        seen = [v for _, _, v in writes(d, t + 1, "PITCH")]
        d.cmd(0x18)
        d.ticks(2)
        b, h = begin(d, sound([tone(), wait()]))
        d.ticks()
        pitches = []
        for offset in wanted:
            d.cmd(0x20, h, offset)
            pitches.append(d.sim.voices()[-1].pitch)
        d.check(f"shape {shape}", seen, pitches)
        d.cmd(0x18)
        d.ticks(2)


@any_scenario(versions=("2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", *BOTH))
def the_lowest_center_note(d):
    """-128 has no positive number in 8 bits; its pitch is not near that of -127."""
    d.start()
    for center in -128, -127:
        b, h = begin(d, sound([tone(center=center), wait()]))
        d.ticks()
        for offset in 0, -300, 3000:
            d.cmd(0x20, h, offset)
            d.check(f"{center} {offset}", (pitch := d.sim.voices()[-1].pitch) > 1000, center == -128)
            d.check("pitch", pitch)
        d.cmd(0x18)
        d.ticks(2)


@scenario()
def keep_after_a_branch(d):
    """0x08 leaves the new record's volume as the factor l that "keep" compares with, up to the next tone."""
    mono(d)
    for old, new, again, wanted in ((100, 127, False, False), (100, 100, False, True), (127, 90, False, True), (127, 90, True, False)):
        after = [tone(), wait()] if again else [wait()]
        b, h = begin(d, sound([child(2, volume=80), branch(1, delay=2), wait()], volume=old), sound(after, volume=new), sound([tone(), wait()]))
        d.ticks(6)
        for expected in wanted, False:
            t = len(d.sim.trace())
            d.cmd(0x1B, h, KEEP_VOLUME, 0)
            d.check(f"{old} {new} {again}", any(r.register == "VOLL" for r in d.sim.trace()[t:]), expected)
        d.cmd(0x18)
        d.ticks(2)


@scenario(NEW)
def a_second_stop_ends_the_grains(d):
    """A release part that failed has a place left; its sound still takes a parent that only waits along."""
    d.start()
    b, h = begin(d, sound([child(1)]), sound([wait(), release_part(), tone(adsr2=0x1FD0), wait(2), goto(9)]))
    kid = h + 0x10000
    d.ticks(3)
    d.cmd(0x15, kid)
    d.check("before", [d.cmd(0x19, x) == x for x in (h, kid)], [True, True])
    d.cmd(0x15, kid)
    d.check("both gone", [d.cmd(0x19, x) for x in (h, kid)], [0, 0])


@scenario()
def oscillators_after_a_release_part(d):
    """The part has left a child and no voice: 3.1.3 leaves the sound's oscillators on, the others end them."""
    d.start()
    b = d.bank(bank(sound([lfo(0, 4, 5, 100, 2**27 // 40), wait(), release_part(), child(1)]), sound([wait()]), sound([random_register(-1, 0, 126)])))
    h = play(d, b, 0)
    d.ticks(3)
    d.cmd(0x15, h)
    d.ticks(22)
    alive(d, "waits", h, True)
    d.cmd(0x11, b, 2, 1024, 0, 0, 0)
    d.check("draws so far", globals_of(d, 1), [RANDOM[2 if d.version >= "3.1.4" else 3] % 127])


@scenario(NEW)
def a_starter_that_stays_begins_again(d):
    """Flag 2 and a voice: the starter's place is "none" when the grain 0x05 is done, and moves on by one, so that its grain 0
    comes next, with its own delay."""
    d.start()
    for delay, wanted in (0, [1, 1, 1, 1, 1, 3, 3]), (3, [0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 2, 3, 3]):
        d.cmd(0x67, 1, 0)
        b, h = begin(d, sound([increment(-1, delay=delay), tone(), child(0, delay=5), increment(-2), wait()], flags=2))
        seen = globals_of(d, 1)
        for _ in wanted[1:]:
            d.ticks()
            seen += globals_of(d, 1)
        d.check(f"delay {delay}", seen, wanted)
        d.cmd(0x15, h)
        d.ticks(3)
        d.cmd(0x18)
    d.cmd(0x67, 2, 0)


@scenario(NEW)
def a_starter_that_stays_in_a_choice(d):
    """The grain ends the first run, so the skip of 1 comes on top: the choice itself is next, not grain 0."""
    d.start()
    b, h = begin(d, sound([increment(-1), tone(), play_in_turn(2, 1), child(0, delay=5), increment(-2), increment(-3), wait()], flags=2))
    seen = []
    for _ in range(6):
        d.ticks()
        seen.append(globals_of(d, 1, 2, 3))
    d.check("counts", seen, [[1, 0, 0]] * 4 + [[2, 1, 1]] * 2)
    d.cmd(0x15, h)


@scenario(("3.1.4", "3.1.4p24"))
def a_starter_without_a_release_part_is_heard_again(d):
    """Flag 2 and its own record in 3.1.4: only a sound with a release part gives way. One without plays its grains again from grain 0
    with all tones and children."""
    d.start()
    for part, wanted, count in ([], [1, 5, 9, 10, 14, 18, 22, 23, 27], 0), ([release_part(), increment(-1)], [1, 5, 9, 13, 17, 21, 25, 29], 7):
        d.cmd(0x67, 1, 0)
        t = d.sim.tick
        b, h = begin(d, sound([tone(), child(0, delay=5), tone(volume=30, delay=4), wait(), *part], flags=2))
        d.ticks(30)
        d.check("key ons", [x for x, _ in key_ons(d, t)], wanted)
        d.check("release parts", globals_of(d, 1), [count])
        alive(d, "the first", h, True)
        d.cmd(0x15, h)
        d.ticks(6)
        d.check("stopped", d.cmd(0x19, h), 0)
        d.cmd(0x18)
        d.ticks(2)


def random_numbers(count):
    """The driver's, from the first on (60-blocks.md, section 9)."""
    state, x = 12345, []

    def draw():
        nonlocal state
        state = (state * 22695477 + 1) % 2**32
        return state >> 16 & 0x7FFF
    x = [draw() for _ in range(250)]
    x = [v | 0x8000 if draw() > 16384 else v for v in x]
    for k in range(16):
        x[11 * k + 3] = x[11 * k + 3] & 0xFFFF >> k | 0x8000 >> k
    out = []
    for i in range(count):
        x[i % 250] ^= x[(i + 103) % 250]
        out.append(x[i % 250])
    return out


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def oscillators_after_a_shutdown(d):
    """Those of sounds that play then run on in 3.1.4 until the places of the sounds are used again: they draw random numbers and
    count among the 10."""
    d.start()
    left = d.version == "3.1.4"

    def leave(count, shape, stop=False):
        d.cmd(0x18)
        b = d.bank(bank(sound([lfo(0, 3, shape, 300, 40000000), tone(adsr2=0x1FD8), wait()])))
        handles = [play(d, b, 0) for _ in range(count)]
        d.ticks(6)
        if stop:
            for h in handles:
                d.cmd(0x15, h)
        d.cmd(1)
        d.start()

    row = [x % 256 - 128 for x in random_numbers(2000)]
    drawn = 0

    def draws(name, ticks, expected=None):
        """How many random numbers since the last call, found by the next four."""
        nonlocal drawn
        d.ticks(ticks)
        b = d.bank(bank(sound([*(random_register(-n, -128, 127) for n in (1, 2, 3, 4)), wait()])))
        play(d, b, 0)
        now = globals_of(d, 1, 2, 3, 4)
        at = next(i for i in range(drawn, len(row)) if row[i:i + 4] == now)
        out, drawn = at - drawn, at + 4
        d.check(name, out, expected)
        return out
    for stop in True, False:
        leave(1, 5, stop)
        least = draws(f"at once, stopped {stop}", 0)
        for ticks in 2, 10, 40, 100:
            leave(1, 5, stop)
            more = draws(f"after {ticks} ticks, stopped {stop}", ticks)
            d.check("the sound left something", more > least, left and not stop)
    leave(1, 5)
    d.cmd(0x18)
    d.cmd(1)
    d.start()
    d.check("after another shutdown", draws("numbers", 100) > least, left)
    draws("the place was used", 100, 0)
    leave(10, 1)
    b = d.bank(bank(sound([lfo(0, 3, 1, 300, 4000000), lfo(1, 2, 1, 300, 4000000), tone(), wait()])))
    play(d, b, 0)
    t = d.sim.tick
    d.ticks(10)
    d.check("the first of the new ones runs", len(writes(d, t + 2, "PITCH")) > 0, True)
    d.check("the second does if there is room", len(writes(d, t + 2, "VOLL")) > 0, not left)
    d.cmd(0x18)
    d.ticks(2)
    for _ in range(3):
        play(d, b, 0)
    t = d.sim.tick
    d.ticks(10)
    d.check("each sound makes room for one", len({v for _, v, _ in writes(d, t + 2, "PITCH")}), 3)
    d.check("and no more", len({v for _, v, _ in writes(d, t + 2, "VOLL")}), 0 if left else 3)


def before_export_87(d, b):
    """In 3.0.0 and 3.0.1 export 87 takes the tone from the bank of the last sound in the same place, a defect: make it this bank."""
    if "3.0.0" <= d.version < "3.1.3":
        play(d, b, 0)
        d.cmd(0x18)
        d.ticks(2)


@scenario(versions=("3.0.0", "3.0.1", *FROM_13))
def what_oscillators_do_after_a_shutdown(d):
    """Those left in 3.1.4 write nothing, but one that changes another's step goes on with it; a sound that export 87 makes in their
    place is changed by them, until it ends."""
    d.start()
    left = d.version == "3.1.4"
    row, draws = [x % 256 - 128 for x in random_numbers(1000)], []

    def leave(*oscillators):
        d.cmd(0x18)
        b = d.bank(bank(sound([*oscillators, tone(adsr2=0x1FD8), wait()])))
        play(d, b, 0)
        d.ticks(6)
        d.cmd(1)
        d.start()
    for target in 1, 2, 3, 4:
        leave(lfo(0, target, 1, 800, 4000000), lfo(1, target, 2, 900, 3000000), lfo(2, 6, 1, 900, 3000000, other=0))
        t = d.sim.tick
        d.ticks(60)
        d.check(f"target {target}: written", writes(d, t + 1, "VOLL", "VOLR", "PITCH"), [])
    at = 0
    for changes in [], [lfo(1, 5, 2, 600, 3000000, width=900, other=0)]:
        leave(lfo(0, 3, 5, 300, 40000000), *changes)
        d.ticks(100)
        b = d.bank(bank(sound([*(random_register(-n, -128, 127) for n in (1, 2, 3, 4)), wait()])))
        play(d, b, 0)
        now = globals_of(d, 1, 2, 3, 4)
        seen = next(i for i in range(at, len(row)) if row[i:i + 4] == now)
        draws.append(seen - at)
        at = seen + 4
    d.check("random numbers with and without a changed step", draws)
    d.check("drawn after the start as well", [x > 20 for x in draws], [left] * 2)
    for target, register in (1, "VOLL"), (3, "PITCH"):
        leave(lfo(0, target, 1, 800, 4000000))
        b = d.bank(bank(sound([tone(adsr2=0x1FC5), wait()]), sound([increment(-1)]), sound([wait()])))
        before_export_87(d, b)
        d.check("without a voice there is no sound", d.sim.call("snd989", 87, b, 1, 0), 0)
        h = d.sim.call("snd989", 87, b, 0, 0)
        t = d.sim.tick
        d.ticks(20)
        d.check(f"target {target}: changes the new sound", len(writes(d, t + 1, register)) > 4, left)
        d.cmd(0x15, h)
        d.ticks(100)
        d.check("over", d.playing(), [])
        h = d.sim.call("snd989", 87, b, 0, 0)
        t = d.sim.tick
        d.ticks(20)
        d.check("the next one is not changed", len(writes(d, t + 1, register)), 0)


@scenario(versions=("3.0.1", *BOTH), iso=sc_streams.disc)         # in 3.0.0 a stream holds the shutdown up for 10 s
def a_short_release_in_a_shutdown(d):
    """A stream makes the shutdown take some ticks more, in which the release ends: 3.1.4 leaves no oscillator then."""
    sc_streams.setup(d, 1)
    for release in 0x1FC5, 0x1FD8:
        sc_streams.play(d, "middle")
        d.ticks(60)
        b = d.bank(bank(sound([lfo(0, 3, 1, 300, 4000000), tone(adsr2=release), wait()]), sound([tone(), wait()])))
        play(d, b, 0)
        d.ticks(6)
        d.cmd(1)
        sc_streams.setup(d, 1)
        b = d.bank(bank(sound([tone(), wait()])))
        before_export_87(d, b)
        d.sim.call("snd989", 87, b, 0, 0)
        t = d.sim.tick
        d.ticks(20)
        d.check(f"release {release:#x}: one is left", len(writes(d, t + 1, "PITCH")) > 4, d.version == "3.1.4" and release == 0x1FD8)
        d.cmd(0x18)
        d.ticks(2)


# ---- the discs ----

# Sector of a bank and sounds in it that have, all together, every grain type, tone flag, record flag and pair of
# oscillator target and shape of the disc.
DISC_SOUNDS = {
    "3.1.3": ((433152, (7, 15, 69, 132, 170, 185, 200, 245, 246, 251, 276, 292, 300, 322, 327, 335, 358)),
              (411744, (241, 260)),
              (420064, (263,)),
              (526912, (364,)),
              (676224, (353,)),
              (751680, (266,))),
    "3.1.4": ((2181308, (0, 24, 25, 27, 42, 139, 170, 189, 204, 224, 231, 244)), (2178838, (1,)), (2178078, (4,)), (2178343, (0,)),
              (2197253, (74,)), (2210097, (27,))),        # the demo on the European disc of Sly 2
    "3.1.4p24": ((826445, (0, 1, 13, 14, 20, 21, 27, 38, 40, 102)), (826845, (7, 206)), (825926, (4,)), (834483, (35,))),
    "3.1.7": ((1186048, (7, 67, 132, 171, 173, 185, 188, 217, 324, 326, 340, 346, 348, 375, 380, 409, 436, 442)),
              (1041280, (313, 353, 485)),
              (804032, (420,))),
}


@scenario(iso=True)
def sounds_of_the_disc(d):
    """Each of the chosen sounds three times: as the bank has it; quieter, to one side and lower; louder than the bank. One
    starts every 20 ticks and is stopped after 200."""
    d.start()
    d.leave(0x110000)
    for sector, indexes in DISC_SOUNDS[d.version]:
        b = d.load(3, sector, 0)
        d.check("loaded", b != 0, True)
        for volume, pan, pitch in (1024, -1, 0), (600, 80, -300), (1500, 200, 0):
            playing = []
            for i in indexes:
                h = d.cmd(0x11, b, i, volume, pan, pitch, 0)
                d.check(f"sound {i}", h != 0)
                playing.append(h)
                d.ticks(20)
                if len(playing) > 10:
                    d.cmd(0x15, playing.pop(0))
            d.ticks(60)
            d.check("voices", d.playing())
            d.cmd(0x18)
            d.ticks(2)
        d.cmd(6, b)
        d.ticks(2)
