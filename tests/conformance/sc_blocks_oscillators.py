# SPDX-License-Identifier: MIT
"""Block sounds: the oscillators of grain 0x04 (60-blocks.md, 8)."""

from grains import *  # noqa: F403
from harness import SINCE_282, scenario

PERIOD = 1 << 27  # divided by the step, the period in ticks
VOLUME, PAN, PITCH, BEND, STEP, DEPTH = range(1, 7)
OFF, SINE, SQUARE, TRIANGLE, SAW, RANDOM = range(6)


def step(ticks):
    return PERIOD // ticks


def hear(d, *oscillators, ticks=130):
    """A tone started after the oscillators are set up, heard for a while."""
    b = d.bank(bank(sound([*oscillators, tone(down=12, up=12), wait()], volume=100)))
    h = play(d, b, 0)
    d.ticks(ticks)
    d.cmd(0x15, h)
    d.ticks(2)


def shape_scenario(name, shape):
    @scenario(name=name)
    def one(d):
        d.start()
        for target, depth in (VOLUME, 1000), (PAN, 1024), (PITCH, 300), (BEND, 1024):
            for ticks in 97, 1000:
                hear(d, lfo(0, target, shape, depth, step(ticks)), ticks=220)

    one.__doc__ = f"Shape {shape} on volume, pan, pitch and bend, a quick and a slow period."
    return one


for _name, _shape in ("off", OFF), ("sine", SINE), ("square", SQUARE), ("triangle", TRIANGLE), ("saw", SAW), ("random", RANDOM):
    shape_scenario("shape_" + _name, _shape)


@scenario()
def each_point_of_each_shape(d):
    """One point of the 2048 at a time, on a wide bend range, from four starting points at once."""
    d.start()
    for shape in SINE, TRIANGLE, SAW:
        for start in 0, 512, 1024, 1536:
            b = d.bank(bank(sound([lfo(0, BEND, shape, 1024, 1 << 15, start=start), tone(down=60, up=60), wait()])))
            play(d, b, 0)
    d.ticks(1030)


@scenario()
def widths(d):
    """Square waves from never to always high."""
    d.start()
    for width in 0, 1, 100, 1024, 2047, 2048, 65535:
        hear(d, lfo(0, BEND, SQUARE, 1024, step(60), width=width), ticks=70)


@scenario()
def upside_down(d):
    d.start()
    for target, depth in (VOLUME, 1024), (PAN, 512), (PITCH, 100), (BEND, 800):
        for shape in SINE, SAW, RANDOM:
            hear(d, lfo(0, target, shape, depth, step(80), flags=1), ticks=90)


@scenario()
def starting_points(d):
    """Given, and random with flag 2, also for the random shape in either half."""
    d.start()
    for shape in SINE, SQUARE, RANDOM:
        for start in 0, 700, 1024, 2047:
            hear(d, lfo(0, BEND, shape, 1024, step(60), start=start), ticks=65)
        for _ in range(4):
            hear(d, lfo(0, BEND, shape, 1024, step(60), start=5, flags=2), ticks=65)


@scenario()
def order_of_random_numbers(d):
    """Starting point, then the shape's; a register drawn after them shows how many there were."""
    d.start()
    for start, flags in (0, 0), (1500, 0), (0, 2), (0, 2), (0, 2):
        hear(d, lfo(0, PAN, RANDOM, 1024, step(500), start=start, flags=flags), random_register(0, 1, 127), tone(volume=-1), ticks=5)


@scenario()
def depths(d):
    """From 0 to above 1024."""
    d.start()
    for target, values in (VOLUME, (0, 1, 1023, 1024, 3000)), (PAN, (3, 1024, 5000)), (PITCH, (1, 20, 1024, 4000)), (BEND, (1, 77, 2000)):
        for depth in values:
            hear(d, lfo(0, target, SINE, depth, step(80), start=300), ticks=90)


@scenario()
def volume_depth_goes_by_the_record(d):
    """The range comes from the record's volume, also with another game volume and for a child with its own."""
    d.start()
    family = d.version >= "2.8.2"
    b = d.bank(bank(sound([lfo(0, VOLUME, TRIANGLE, 700, step(100)), tone(), wait()], volume=60), sound([child(0, 120), wait()] if family else [wait()])))
    h = play(d, b, 0, volume=0x200)
    d.ticks(110)
    d.cmd(0x15, h)
    if family:
        play(d, b, 1)
        d.ticks(110)


@scenario()
def the_first_bend_waits(d):
    """A bend or pitch set at setup is not heard until its next change; volume and pan are."""
    d.start()
    for target, depth in (VOLUME, 700), (PAN, 512), (PITCH, 300), (BEND, 1024):
        for flags in 0, 1:
            hear(d, lfo(0, target, SQUARE, depth, step(40), flags=flags), ticks=50)


@scenario()
def values_wider_than_16_bits(d):
    """A bend or pitch offset that does not fit counts as new at each evaluation, though the oscillator stands still."""
    d.start()
    for target, depth, wide in (BEND, 1024, False), (BEND, 1100, True), (BEND, 1500, True), (PITCH, 5400, False), (PITCH, 5600, True), (PAN, 65535, False):
        b = d.bank(bank(sound([tone(down=1, up=1), lfo(0, target, SQUARE, depth, 0, width=2048), wait(30), tone(down=1, up=1), wait()])))
        play(d, b, 0)
        d.ticks(4)
        since = d.sim.tick
        d.ticks(20)
        written = [r for r in d.sim.trace("set_param") if r.tick > since and r.register in ("PITCH", "VOLL")]
        d.check(f"{target} {depth}: writes", len(written), 10 if wide else 0)
        d.ticks(16)
        first, later = (v.pitch for v in d.sim.voices())
        d.check(f"{target} {depth}: both tones", first == later, True)
        d.check(f"{target} {depth}: heard", first != 0x1000, wide)
        d.cmd(0x18)
        d.ticks(2)


@scenario()
def a_command_brings_the_first_bend(d):
    """Any pitch command makes the oscillators' part heard."""
    d.start()
    b = d.bank(bank(sound([lfo(0, BEND, SQUARE, 1024, step(400)), lfo(1, PITCH, SQUARE, 100, step(400)), tone(down=5, up=5), wait()])))
    for number, *words in (0x1F, 0), (0x20, 0), (0x1E, 60 * 128):
        h = play(d, b, 0)
        d.ticks(5)
        d.cmd(number, h, *words)
        d.ticks(5)
        d.cmd(0x15, h)


@scenario()
def set_up_while_a_tone_plays(d):
    """The voice hears an oscillator only at its next change of value."""
    d.start()
    b = d.bank(
        bank(
            *(
                sound([tone(down=12, up=12), lfo(0, target, SQUARE, 500, step(30), delay=delay), wait()])
                for target in (VOLUME, PAN, PITCH, BEND)
                for delay in (1, 2)
            )
        )
    )
    for i in range(8):
        h = play(d, b, i)
        d.ticks(40)
        d.cmd(0x15, h)


@scenario()
def stepping_the_step(d):
    """Target 5, with each shape, on a sine set up before it and after it."""
    d.start()
    for shape in SINE, SQUARE, TRIANGLE, SAW, RANDOM:
        for depth in 1024, 300:
            carrier, other = lfo(0, BEND, SINE, 1024, step(90)), lfo(1, STEP, shape, depth, step(150), other=0)
            hear(d, carrier, other, ticks=200)
            hear(d, other, carrier, ticks=200)


@scenario()
def stepping_the_depth(d):
    """Target 6, on oscillators of volume, pan, pitch and bend."""
    d.start()
    for target in VOLUME, PAN, PITCH, BEND:
        for shape in SINE, TRIANGLE, RANDOM:
            hear(d, lfo(2, target, SINE, 600, step(50)), lfo(0, DEPTH, shape, 900, step(170), other=2, flags=shape == SINE), ticks=200)


@scenario()
def a_chain_of_three(d):
    """An oscillator changes the depth of one that changes the step of a third; and one that changes its own step."""
    d.start()
    hear(
        d,
        lfo(0, BEND, SINE, 1024, step(100)),
        lfo(1, STEP, TRIANGLE, 700, step(230), other=0),
        lfo(2, DEPTH, SAW, 1024, step(310), other=1),
        lfo(3, STEP, SINE, 800, step(120), other=3),
        ticks=400,
    )


@scenario()
def two_on_one_target(d):
    """They do not add up: the last one to change stays."""
    d.start()
    hear(d, lfo(0, BEND, SINE, 1024, step(100)), lfo(1, BEND, SQUARE, 512, step(30)), ticks=120)
    hear(d, lfo(0, VOLUME, SINE, 1024, step(100)), lfo(1, VOLUME, SQUARE, 512, step(30)), ticks=120)


@scenario()
def stopping_leaves_the_value(d):
    """Target 0 stops an oscillator where it is; another target leaves the old contribution."""
    d.start()
    for target, depth in (VOLUME, 700), (PAN, 512), (PITCH, 300), (BEND, 1024):
        b = d.bank(
            bank(
                sound(
                    [
                        lfo(0, target, SAW, depth, step(50)),
                        tone(down=12, up=12),
                        lfo(0, 0, 0, 0, 0, delay=11),
                        tone(volume=50, delay=4),
                        lfo(0, target, SAW, depth, step(50), delay=2),
                        lfo(0, BEND if target != BEND else PAN, SINE, 300, step(40), delay=9),
                        wait(),
                    ]
                )
            )
        )
        h = play(d, b, 0)
        d.ticks(70)
        d.cmd(0x1B, h, 0x300, 10)
        d.ticks(3)
        d.cmd(0x15, h)


@scenario()
def ten_run(d):
    """The eleventh and twelfth are set up and never run, also when others end; setting them up again then helps."""
    d.start()
    four = [lfo(n, BEND, SINE, 1024, step(60 + 10 * n)) for n in range(4)]
    late = [lfo(3, BEND, SQUARE, 1024, step(20)), tone(volume=60, down=9, up=9)]
    b = d.bank(bank(sound([*four, tone(volume=20, down=9, up=9), wait()]), sound([*late, wait(60), *late, wait()])))
    hs = [play(d, b, 0) for _ in range(2)] + [play(d, b, 1) for _ in range(4)]
    d.ticks(50)
    d.cmd(0x15, hs[0])
    d.ticks(60)
    for h in hs[1:]:
        d.cmd(0x15, h)
    d.ticks(5)


@scenario()
def the_ten_count_over_ends(d):
    """Oscillators of sounds that end in different ways are given back."""
    d.start()
    four = [lfo(n, VOLUME, SINE, 1024, step(60)) for n in range(4)]
    b = d.bank(
        bank(
            sound([*four, tone(SHORT)]),
            sound([*four, tone(), wait()]),
            sound([*four, tone(), end(delay=3)]),
            sound([*four, wait(5)]),
            sound([*four, end()]),
            sound([lfo(0, BEND, SQUARE, 1024, step(10)), tone(), wait()]),
        )
    )
    for _ in range(4):
        for i in range(4):
            h = play(d, b, i)
            d.ticks(20)
            d.cmd(0x15, h)
        d.check("fails", d.cmd(0x11, b, 4, 0x400, 0, 0, 0), 0)
    play(d, b, 5)
    d.ticks(30)


@scenario()
def oscillators_run_through_a_pause(d):
    """The registers stay 0, the position goes on."""
    d.start()
    b = d.bank(
        bank(sound([lfo(0, BEND, TRIANGLE, 1024, step(100)), lfo(1, VOLUME, SINE, 1024, step(70)), tone(down=12, up=12), tone(delay=30), wait()]))
    )
    h = play(d, b, 0)
    d.ticks(10)
    d.cmd(0x13, h)
    d.ticks(33)
    d.cmd(0x14, h)
    d.ticks(60)


@scenario()
def added_to_what_the_game_sets(d):
    """Volume, pan, bend and pitch of the game and of oscillators, to the clamps."""
    d.start()
    b = d.bank(
        bank(
            sound(
                [
                    lfo(0, VOLUME, SINE, 600, step(40)),
                    lfo(1, PAN, SAW, 700, step(50)),
                    lfo(2, PITCH, TRIANGLE, 400, step(60)),
                    lfo(3, BEND, SINE, 900, step(70)),
                    tone(down=3, up=3),
                    wait(),
                ],
                volume=90,
            )
        )
    )
    h = play(d, b, 0, 0x700, 350, 64, 20000)
    for volume, pan, pitch, bend in (0x400, 10, -300, -32768), (0x80, -90, 1000, 32767), (-127, 400, 0, -1):
        d.ticks(35)
        d.cmd(0x1B, h, volume, pan)
        d.cmd(0x20, h, pitch)
        d.cmd(0x1F, h, bend)
    d.ticks(35)


@scenario(versions=SINCE_282)
def the_children_do_not_hear_them(d):
    d.start()
    b = d.bank(
        bank(
            sound([lfo(0, VOLUME, SQUARE, 600, step(20)), lfo(1, BEND, SQUARE, 600, step(30)), child(1), tone(), wait()]),
            sound([tone(volume=70), wait()]),
        )
    )
    play(d, b, 0)
    d.ticks(50)
