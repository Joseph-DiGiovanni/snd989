# SPDX-License-Identifier: MIT
"""Block sounds: what each grain does, the order grains run in, random numbers and errors (60-blocks.md, 1 to 5 and 9).

Registers are made heard by tones that take their volume from one (volume -1 to -4)."""
from grains import *    # noqa: F403
from harness import SINCE_282, scenario

R0, R1, R2, R3 = (tone(volume=-n) for n in (1, 2, 3, 4))


def show_all(d, *sounds, ticks=8, times=1):
    """Plays each sound `times` times, for some ticks each, and stops it."""
    b = d.bank(bank(*sounds))
    for i in range(len(sounds)):
        for _ in range(times):
            h = play(d, b, i)
            d.ticks(ticks)
            alive(d, "alive", h)
            d.cmd(0x15, h)
            d.ticks(2)
    return b


def errors(d):
    """The driver's errors go into the trace."""
    d.sim.call("snd989", 100, d.sim.callback(100))


@scenario()
def random_numbers(d):
    """The first 320 random numbers, 4 to a sound, so past the generator's 250 values."""
    d.start()
    b = d.bank(bank(sound([random_register(n, 1, 127) for n in range(4)] + [R0, R1, R2, R3])))
    for _ in range(80):
        h = play(d, b, 0)
        d.ticks(2)
        d.cmd(0x15, h)


@scenario()
def random_registers_with_signs(d):
    """Ranges below and across 0, of one number, and wider than a register holds."""
    d.start()
    show_all(d, sound([random_register(0, -100, -1), random_register(1, -20, 20), random_register(2, 77, 77),
                       random_register(3, 0, 1000), R0, R1, R2, R3, wait()]), times=12, ticks=2)


@scenario()
def random_bends(d):
    """Percentages from 0 to 125, where the bend wraps, and below 0."""
    d.start()
    show_all(d, *(sound([tone(down=12, up=24), random_bend(p), wait()]) for p in (100, 0, 7, 125, -100)), times=10, ticks=2)


@scenario()
def set_bends(d):
    """Bends set before and after a tone starts."""
    d.start()
    show_all(d, *(sound([set_bend(a), tone(down=12, up=12), set_bend(-a, delay=2), wait()])
                  for a in (0, 1, 2, 63, 64, 126, 127, -1, -64, -127, 128, -128)), ticks=4)


@scenario()
def add_bends(d):
    """Steps that add up, reach both ends and turn back."""
    d.start()
    show_all(d, sound([tone(down=12, up=12)] + [add_bend(a, delay=1) for a in (10, 60, 70, 1, -1, -127, -127, -127, 5)]),
             sound([lfo(0, 4, 3, 512, 2**27 // 30), tone(down=12, up=12)] + [add_bend(5, delay=3)] * 5), ticks=20)


@scenario()
def register_arithmetic(d):
    """Setting, counting and adding, up to and past both ends."""
    d.start()
    show_all(d, sound([set_register(0, 126), increment(0), R0, increment(0), R0, set_register(1, -127), decrement(1), R1, decrement(1),
                       R1, wait()]),
             sound([set_register(2, 100), add_register(2, 27), R2, add_register(2, 1), R2, add_register(2, -300), R2,
                    add_register(3, -5), R3, add_register(3, 1000), R3, wait()]),
             sound([set_register(0, 200), R0, set_register(1, -200), R1, wait()]))


@scenario()
def tests_skip_one_grain(d):
    """Below, equal, above and an unknown test, each with a register below, at and above the value."""
    d.start()
    for how in 0, 1, 2, 3, -1:
        d.note(f"test {how}")
        show_all(d, *(sound([set_register(0, value), set_register(1, 20), test(0, how, 5), set_register(1, 80), R1, wait()])
                      for value in (4, 5, 6, -5)), ticks=2)


@scenario()
def a_skipped_grains_delay_is_not_waited(d):
    d.start()
    show_all(d, sound([test(0, 1, 9), tone(delay=7), tone(volume=50, delay=2), wait()]), ticks=12)


@scenario()
def registers_start_at_zero(d):
    """A sound does not see what the one before it left."""
    d.start()
    show_all(d, sound([add_register(0, 40), add_register(1, 50), add_register(2, 60), add_register(3, 70), R0, R1, R2, R3, wait()]),
             times=3, ticks=2)


@scenario()
def delays(d):
    """0, a few ticks, and below 0, which is the same tick."""
    d.start()
    show_all(d, sound([tone(volume=10), tone(volume=20, delay=1), tone(volume=30, delay=3), tone(volume=40), tone(volume=50, delay=-5),
                       tone(volume=60, delay=1), wait()]),
             sound([tone(volume=80, delay=4), wait()]), ticks=15)


@scenario()
def a_first_delay_below_zero_waits_for_a_tick(d):
    d.start()
    b = d.bank(bank(sound([tone(delay=-1), wait()]), sound([tone(), tone(volume=60, delay=-3), wait()])))
    for i in 0, 1:
        play(d, b, i)
        d.ticks(4)


@scenario()
def loops(d):
    """The delays of all grains of a loop count each time, also those of its start and end."""
    d.start()
    show_all(d, sound([loop_start(delay=1), increment(0, delay=2), R0, loop_end(delay=3), wait()]),
             sound([tone(volume=99), loop_start(), add_register(0, 9), R0, loop_end(delay=5)]), ticks=40)


@scenario()
def an_outer_loop_end_finds_the_inner_start(d):
    d.start()
    show_all(d, sound([loop_start(delay=1), add_register(0, 5), loop_start(delay=1), add_register(1, 7), R1, test(1, 0, 60), loop_exit(),
                       loop_end(delay=1), R0, set_register(1, 1), loop_end(delay=2)]), ticks=80)


@scenario()
def leaving_a_loop(d):
    """The grain after the loop's end comes next, with its own delay."""
    d.start()
    show_all(d, sound([loop_start(delay=2), add_register(0, 10), R0, test(0, 2, 45), loop_exit(), loop_end(), tone(volume=77, delay=3),
                       wait()]), ticks=30)


@scenario()
def jumps(d):
    """Forward and back, to the first of two equal markers."""
    d.start()
    show_all(d, sound([goto(7), tone(volume=1), mark(5, delay=2), add_register(0, 11), R0, mark(7, delay=1), tone(volume=30),
                       mark(5), tone(volume=60), goto(5, delay=1)]), ticks=30)


@scenario()
def random_jumps(d):
    d.start()
    show_all(d, sound([mark(9, delay=1), goto_random(-1, 2), mark(-1), tone(volume=10), goto(9), mark(0), tone(volume=20), goto(9), mark(1),
                       tone(volume=30), goto(9), mark(2), tone(volume=40), goto(9)]), ticks=40)


@scenario()
def random_plays_do_not_repeat(d):
    """Runs of one grain; the last choice is kept over sounds."""
    d.start()
    for n in 1, 2, 3, 5:
        show_all(d, sound([random_play(n)] + [tone(volume=20 * i + 20) for i in range(n)] + [tone(volume=5), wait()]), times=16, ticks=2)


@scenario()
def random_play_in_a_loop(d):
    """Runs of two grains with delays; two sounds of one record share the last choice."""
    d.start()
    b = d.bank(bank(sound([loop_start(delay=1), random_play(3, 2), tone(volume=20, delay=1), wait(2), tone(volume=50, delay=2), wait(1),
                           tone(volume=80), wait(3), random_delay(3), loop_end()])))
    play(d, b, 0)
    d.ticks(5)
    play(d, b, 0, pan=90)
    d.ticks(120)


@scenario()
def play_in_turns(d):
    """Over sounds, and with runs of three grains."""
    d.start()
    show_all(d, sound([play_in_turn(3)] + [tone(volume=v) for v in (30, 60, 90)] + [tone(volume=5), wait()]),
             sound([loop_start(delay=2), play_in_turn(2, 3), add_register(0, 1), tone(volume=30, delay=1), R0, add_register(0, 5), R0,
                    tone(volume=60, delay=2), loop_end(delay=1)]), times=5, ticks=25)


@scenario()
def runs_of_no_grains(d):
    d.start()
    show_all(d, sound([random_play(4, 0), tone(volume=30), play_in_turn(3, 0), tone(volume=40), wait()]), times=3)


@scenario()
def jumping_out_of_a_choice(d):
    """The count of the choice goes on at the target, and its skip comes there."""
    d.start()
    show_all(d, sound([play_in_turn(2, 3), tone(volume=10), goto(1), tone(volume=20), tone(volume=30), goto(1), tone(volume=40),
                       tone(volume=50), wait(), mark(1), tone(volume=60), tone(volume=70), tone(volume=80), tone(volume=90),
                       tone(volume=100), tone(volume=110), wait()]), times=3)


@scenario()
def choices_inside_choices_fail(d):
    d.start()
    errors(d)
    for inner in random_play(2), play_in_turn(2):
        b = d.bank(bank(sound([wait()]), sound([tone(), play_in_turn(2, 2, delay=2), inner, tone(volume=9), inner, tone(volume=10), wait()]),
                        number=5))
        h = play(d, b, 1)
        d.ticks(5)
        alive(d, "alive", h, False)


@scenario()
def failing_grains(d):
    """With their errors: at the start, where the sound does not come to be, and later, where it is keyed off."""
    d.start()
    errors(d)
    bad = [end(), loop_end(), loop_exit(), goto(3), goto_random(4, 4)]
    if d.version >= "2.8.2":                # 2.6.8 jumps to address 0
        bad += [grain(n) for n in range(8, 0x14)]
    b = d.bank(bank(*(sound([tone(), g, tone(volume=9), wait()]) for g in bad), *(sound([tone(), (kind, 3, data), wait()]) for kind, _, data in bad)))
    for i in range(2 * len(bad)):
        h = d.cmd(0x11, b, i, 0x400, 0, 0, 0)
        d.check("starts", h != 0, i >= len(bad))
        d.ticks(5)
        if h:
            alive(d, "alive", h, False)


@scenario(versions=("2.8.2", "2.9.3"))
def type_7_fails(d):
    d.start()
    errors(d)
    b = d.bank(bank(sound([tone(), grain(7), wait()])))
    d.check("start", d.cmd(0x11, b, 0, 0x400, 0, 0, 0), 0)
    d.ticks(3)


@scenario()
def grains_that_do_nothing(d):
    d.start()
    show_all(d, sound([grain(n, 5, 5, 5, delay=1) for n in (0, 2, 3, 0x14, 0x15, 0x23)] + [tone(delay=1), wait()]), ticks=10)


@scenario()
def random_delays(d):
    """Added to the next grain's delay; a delay after the last grain is lost."""
    d.start()
    show_all(d, sound([loop_start(delay=1), random_delay(6), tone(volume=40, delay=2), random_delay(0), tone(volume=50), loop_end()]),
             sound([tone(ONE_SHOT), random_delay(5)]), ticks=60)


@scenario()
def waiting_for_voices(d):
    """With delay 0 each tick, with delay 6 each seventh; the sound without voices goes on at once."""
    d.start()
    for delay in 0, 6:
        h = play(d, d.bank(bank(sound([tone(SHORT), wait_for_voices(delay=delay), tone(volume=30), wait()]))), 0)
        d.ticks(40)
        d.cmd(0x15, h)
        d.ticks(5)
    show_all(d, sound([wait_for_voices(delay=2), tone(volume=30), wait()]))


@scenario(versions=SINCE_282)
def waiting_does_not_count_children(d):
    d.start()
    show_all(d, sound([child(1), wait_for_voices(), tone(volume=30), wait()]), sound([tone(), wait()]))


@scenario()
def letting_go_of_voices(d):
    """Key-off and silence: later volumes and pitches do not reach the voices, and the sound can end."""
    d.start()
    for letting in key_off, silence:
        b = d.bank(bank(sound([tone(), tone(volume=60), letting(delay=3), tone(volume=30, delay=1), wait()]),
                        sound([tone(), letting(delay=3)])))
        h = play(d, b, 0)
        d.ticks(6)
        d.cmd(0x1B, h, 0x200, 90)
        d.cmd(0x1F, h, 9000)
        d.ticks(20)
        d.cmd(0x15, h)
        h = play(d, b, 1)
        d.ticks(6)
        alive(d, "alive", h, False)
        d.ticks(10)


@scenario()
def starts_that_give_nothing(d):
    """Bad indexes, no grains, and grains that leave nothing behind."""
    d.start()
    errors(d)
    b = d.bank(bank(sound([]), sound([set_register(0, 1)]), sound([wait(0), end()]), sound([wait(5)]), sound([tone(SHORT)])))
    for i, want in (-1, 0), (0, 0), (1, 0), (2, 0), (5, 0), (6, 0), (1000, 0), (3, 1), (4, 1):
        h = d.cmd(0x11, b, i, 0x400, 0, 0, 0)
        d.check(f"start {i}", h != 0, want == 1)
        d.ticks(8)
        if h:
            alive(d, "later", h)
    d.ticks(30)


@scenario()
def loops_flag(d):
    """Command 0x1A gives flag 1."""
    d.start()
    b = d.bank(bank(*(sound([tone()], flags=f) for f in (0, 1, 2, 3, 0x100))))
    for i in range(5):
        d.check(f"loops {i}", d.cmd(0x1A, b, i), i % 2 if i < 4 else 0)


@scenario(versions=("2.8.2", "2.9.3"))
def one_at_a_time(d):
    """Flag 2 stops the others of the record, with their children, also when the new one does not come to be."""
    d.start()
    b = d.bank(bank(sound([tone(), child(1), wait()], flags=2), sound([tone(volume=50), wait()]), sound([wait()])))
    first, other = play(d, b, 0), play(d, b, 1)
    d.ticks(3)
    second = play(d, b, 0, pan=90)
    d.ticks(3)
    alive(d, "first", first, False)
    alive(d, "second", second, True)
    alive(d, "other", other, True)
    while d.cmd(0x11, b, 2, 0x400, 0, 0, 0):
        pass
    third = d.cmd(0x11, b, 0, 0x400, 0, 0, 0)
    d.check("third", third != 0)
    alive(d, "second", second, False)
    d.ticks(5)


@scenario()
def sixty_four_sounds(d):
    """The next start gives 0 and stops nothing; a place that is free again is used."""
    d.start()
    b = d.bank(bank(sound([wait()])))
    hs = [d.cmd(0x11, b, 0, 0x400, 0, 0, 0) for _ in range(66)]
    d.check("started", [h != 0 for h in hs], [True] * 64 + [False] * 2)
    d.cmd(0x15, hs[20])
    d.check("again", d.cmd(0x11, b, 0, 0x400, 0, 0, 0) != 0, True)
    d.check("full", d.cmd(0x11, b, 0, 0x400, 0, 0, 0), 0)


@scenario()
def running_out_of_grains(d):
    """With a voice the sound lasts until the voice ends; without, it ends in that tick."""
    d.start()
    b = d.bank(bank(sound([tone(SHORT)]), sound([tone(SHORT), wait(40)]), sound([tone(), wait(3), release_part()])))
    for i in 0, 1:
        h = play(d, b, i)
        for _ in range(12):
            alive(d, "alive", h)
            d.ticks(5)
    h = play(d, b, 2)
    d.ticks(10)
    alive(d, "at the end of the grains", h, True)


@scenario()
def random_registers_with_high_below_low(d):
    """The count of numbers is then below 0, and its sign has no effect. The same holds for grain 0x1A
    with a number below -1."""
    d.start()
    ranges = ((12, 10), (12, 9), (100, 0), (3, -3))
    show_all(d, sound([random_register(n, *r) for n, r in enumerate(ranges)]
                      + [tone(volume=-n) for n in (1, 2, 3, 4)] + [wait()]), times=60, ticks=2)
    show_all(d, sound([goto_random(12, 9), wait(), mark(12), tone(volume=30), wait(), mark(13), tone(volume=90), wait()]),
             sound([goto_random(5, 3), wait(), mark(5), tone(volume=60), wait()]), times=12, ticks=2)
    show_all(d, sound([grain(0x1A, -5), tone(), wait()]), times=12, ticks=6)
