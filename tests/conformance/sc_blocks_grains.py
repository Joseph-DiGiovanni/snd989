# SPDX-License-Identifier: MIT
"""Block sounds: what each grain does, the order grains run in, random numbers and errors (60-blocks.md, 1 to 5 and 9).

Registers are made heard by tones that take their volume from one (volume -1 to -4)."""
from grains import *    # noqa: F403
from harness import scenario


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
def loops_flag(d):
    """Command 0x1A gives flag 1."""
    d.start()
    b = d.bank(bank(*(sound([tone()], flags=f) for f in (0, 1, 2, 3, 0x100))))
    for i in range(5):
        d.check(f"loops {i}", d.cmd(0x1A, b, i), i % 2 if i < 4 else 0)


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
