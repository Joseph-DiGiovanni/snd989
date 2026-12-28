# SPDX-License-Identifier: MIT
"""Block sounds from 2.9.13 on: levels, global registers, new grains, loops, children, release parts
(60-blocks.md, "2.9.13"). What the page gives by a rule is compared with that rule."""
import math

import makebank
from grains import *  # noqa: F403
from harness import scenario as any_scenario
FROM_13 = ("2.9.13",)
MONO = 1                                # output mode in which both sides have the level of a tone
RANDOM = (1173, 53403, 52352, 35341, 27497, 54011, 64279, 36646)
NOISE, DRY_OFF, KEPT = 8, 0x10, 0x20    # flags of a tone


def scenario(versions=FROM_13, **more):
    return any_scenario(versions=versions, **more)


# ---- rules ----

def squared(v):
    return v * v // 127


def level(game, base, tone, lfo=0, version="2.9.13"):
    """What is written for both sides in mono: game volume of 1024, base volume and tone's volume of 127, and the
    LFO volume, 0 or less. The volumes are multiplied first and the product is squared."""
    out = 258 * tone * max(0, min(127, (game * base >> 10) + lfo)) // 127
    return min(out, 0x7FFE) ** 2 // 0x7FFE >> 1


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

@scenario(versions=FROM_13)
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


@scenario(versions=FROM_13)
def louder_than_the_bank(d):
    """The game's volume has no upper limit; the product has one."""
    mono(d)
    for game, base, volume in (1300, 127, 127), (2048, 127, 127), (5000, 30, 127), (1100, 127, 127), (3000, 127, 100), (-512, 127, 127):
        b, h = begin(d, sound([tone(volume=volume), wait()], volume=base), volume=game)
        d.ticks()
        d.check(f"{game} {base} {volume}", levels(d)[-1][1], level(game, base, volume, version=d.version))
        d.cmd(0x18)
        d.ticks(2)


@scenario(versions=FROM_13)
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


# ---- noise and the other tone flags ----

def noise(clock, delay=0, kind=9, **more):
    return kind, delay, tone(center=clock, **{"flags": NOISE, **more})[2]


# ---- registers ----

@scenario(versions=FROM_13)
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


@scenario(versions=FROM_13)
def global_registers_at_their_ends(d):
    d.start()
    d.cmd(0x67, 9, 126)
    d.cmd(0x67, 10, -127)
    begin(d, sound([increment(-9), increment(-9), decrement(-10), decrement(-10), add_register(-11, -100), add_register(-11, -100), wait()]))
    d.check("ends", globals_of(d, 9, 10, 11), [127, -128, -128])


@scenario(versions=FROM_13)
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


@scenario(versions=FROM_13)
def copying_registers(d):
    d.start()
    b, h = begin(d, sound([set_register(2, -9), copy_register(2, 0), copy_register(2, 3), copy_register(1, 2), wait()]))
    d.check("registers", [d.cmd(0x5D, h, n) for n in range(4)], [-9, 0, 0, -9])


@scenario(versions=FROM_13)
def children_have_their_parents_registers(d):
    """As they are when the child starts; later changes stay apart."""
    d.start()
    b, h = begin(d, sound([set_register(0, 5), set_register(3, 77), child(1), set_register(0, 6), wait()]),
                 sound([add_register(0, 10), copy_register(0, -1), copy_register(3, -2), wait()]))
    d.check("child", globals_of(d, 1, 2), [15, 77])
    d.check("parent", [d.cmd(0x5D, h, n) for n in range(4)], [6, 0, 0, 77])


@scenario(versions=FROM_13)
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


@scenario(versions=FROM_13)
def arguments_are_signed_bytes(d):
    d.start()
    b, h = begin(d, sound([set_register(0, -128), random_register(1, -3, -3), add_register(2, -128), goto(-9), set_register(3, 1), mark(-9),
                           random_register(3, 100, 100), wait()]))
    d.check("registers", [d.cmd(0x5D, h, n) for n in range(4)], [-128, -3, -128, 100])


@scenario(versions=("2.9.13",))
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


@scenario(versions=FROM_13)
def register_arithmetic(d):
    """The sound's own registers at both ends, and an amount with a sign."""
    d.start()
    b, h = begin(d, sound([set_register(0, 126), increment(0), increment(0), set_register(1, -127), decrement(1), decrement(1), set_register(2, 100),
                           add_register(2, 27), add_register(2, 1), add_register(2, -128), add_register(3, -5), decrement(3), wait()]))
    d.check("registers", [d.cmd(0x5D, h, n) for n in range(4)], [127, -128, -1, -6])


@scenario(versions=FROM_13)
def set_bends(d):
    """Amounts below 0 are times 256 now, and those from 0 up still go by 127."""
    d.start()
    for a in 0, 1, 2, 63, 64, 126, 127, -1, -64, -127, -128:
        b, h = begin(d, sound([set_bend(a), wait()]))
        d.check(f"{a}", (d.sim.call("snd989", 37, h) & 0xFFFF ^ 0x8000) - 0x8000, a * 32767 // 127 if a >= 0 else a * 256)
        d.cmd(0x18)


@scenario(versions=FROM_13)
def volumes_of_children_from_registers_below_zero(d):
    """Made positive, and at most 127, unlike those of tones."""
    mono(d)
    b, h = begin(d, sound([set_register(0, -70), set_register(1, -128), child(1, volume=-1), child(1, volume=-2), wait()]), sound([tone(), wait()]))
    d.ticks()
    d.check("levels", [x for _, x in levels(d)], [level(1024, 70, 127), level(1024, 127, 127)])


@scenario(versions=FROM_13)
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


@scenario(versions=FROM_13)
def stopping_children(d):
    """0x06 stops the sound's own children of that record with all that is below them, not the children's children of it."""
    d.start()
    b, h = begin(d, sound([child(1), child(2), stop_child(2, delay=4), wait()]), sound([tone(volume=30), child(2), wait()]),
                 sound([tone(volume=40), child(3), wait()]), sound([tone(volume=50), wait()]))
    d.ticks(3)
    d.check("before", len(d.playing()), 5)
    d.ticks(3)
    d.check("after", len(d.playing()), 3)


@scenario(versions=FROM_13)
def waiting_for_voices_that_were_let_go(d):
    """After 0x29, 0x26 waits: the voice belongs to the sound until its release is over."""
    d.start()
    for letting in key_off, silence:
        t = d.sim.tick
        b, h = begin(d, sound([tone(adsr2=0x1FCC), letting(delay=2), wait_for_voices(), tone(volume=40), wait()]))
        d.ticks(80)
        d.check("second tone", key_ons(d, t + 1)[-1][0] > 3, False)
        d.cmd(0x18)
        d.ticks(2)


@scenario(versions=FROM_13)
def volume_of_voices_that_were_let_go(d):
    """A new volume and pitch still reach them."""
    mono(d)
    b, h = begin(d, sound([tone(adsr2=0x1FD0), key_off(delay=2), wait()]))
    d.ticks(6)
    t = d.sim.tick
    d.cmd(0x1B, h, 512, -2)
    d.cmd(0x20, h, 1536)
    d.check("written", writes(d, t, "VOLL", "PITCH"), [])
    d.cmd(0x18)


# ---- ends and failures ----

@scenario(versions=FROM_13)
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


@scenario(versions=FROM_13)
def release_parts_without_a_tone(d):
    """The sound ends with the part, at once if none of its voices is left."""
    d.start()
    b = d.bank(bank(sound([wait(), release_part(), set_register(-1, 5)]), sound([tone(), wait(), release_part(), add_register(-1, 5)])))
    for i in 0, 1:
        h = play(d, b, i)
        d.ticks(3)
        d.cmd(0x15, h)
        alive(d, f"at once {i}", h, False)
        d.ticks(8)
        alive(d, f"later {i}", h, False)
        d.check("ran", globals_of(d, 1), [5 * i + 5])


@scenario(versions=FROM_13)
def running_out_after_a_key_off(d):
    """0x29 as the last grain: the sound ends when the release is over."""
    d.start()
    b, h = begin(d, sound([tone(adsr2=0x1FCC), key_off(delay=3)]))
    d.ticks(5)
    alive(d, "soon", h, False)
    d.ticks(400)
    alive(d, "later", h, False)


@scenario(versions=FROM_13)
def an_oscillator_below_the_scale(d):
    """The clamped factor is compared, so nothing is written while a deep oscillator is below -127."""
    mono(d)
    b, h = begin(d, sound([lfo(0, 1, 3, 4096, 2**27 // 200), tone(), wait()]))
    d.ticks(260)
    out = [when for when, _, _ in writes(d, 2, "VOLL")]
    d.check("nothing for most of a period", max(b - a for a, b in zip(out, out[1:])) > 120, True)


@scenario(versions=FROM_13)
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


@scenario(versions=FROM_13)
def oscillators_in_a_release(d):
    """With a voice that dies away the oscillators go on, and they are heard."""
    mono(d)
    b, h = begin(d, sound([lfo(0, 1, 2, 500, 2**27 // 10), tone(adsr2=0x1FD0), wait()]))
    d.ticks(5)
    d.cmd(0x15, h)
    t = d.sim.tick
    d.ticks(40)
    d.check("volume moves", len(writes(d, t + 1, "VOLL")) > 4, False)


def trunc(a, b):
    return abs(a) // b * (1 if a >= 0 else -1)


def great_steps(d, *chosen):
    """Twice the step is more than a period, or passes 32 bits and is below 0. One period is taken off and no more, and the point
    goes round through all 16 bits."""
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


@any_scenario(versions=FROM_13)
def oscillators_with_great_steps(d):
    great_steps(d, 2, 3, 4, 5)


@any_scenario(versions=FROM_13, skip=("set_param",))
def a_sine_with_great_steps(d):
    """Only looked at where its point is in the period: the original reads other memory elsewhere, which nobody can follow. So
    what is written to the voices is not compared."""
    great_steps(d, 1)


@scenario(versions=FROM_13)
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


@any_scenario(versions=("2.9.5", "2.9.8", "2.9.13"))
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
