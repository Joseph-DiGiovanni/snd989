# SPDX-License-Identifier: MIT
"""Block sounds: volume, pan and priority of tones, children, the ways to end, exported functions, whole programs at
random, and the disc's own sounds (60-blocks.md, 2, 3, 5 to 7, 10, 11 and PAL)."""

import random

from grains import *  # noqa: F403
from harness import SINCE_282, scenario

FOLLOWER = sound([tone(volume=80, down=4, up=4), wait()], volume=100, pan=33)


def stop(d, h, ticks=3):
    d.cmd(0x15, h)
    d.ticks(ticks)


# ---- volume, pan, priority ----


@scenario()
def start_volumes_and_pans(d):
    """Above, at and below the bank's volume, below 0, the word for "keep", and pans to bring into the circle."""
    d.start()
    b = d.bank(bank(sound([tone(), wait()], volume=99, pan=45), sound([tone(pan=200), wait()], volume=99, pan=-30)))
    for i in 0, 1:
        for volume, pan in (
            (0x400, 0),
            (0x400, -1),
            (0x400, -2),
            (0x400, -3),
            (0x700, 90),
            (0x3FF, 179),
            (1, 180),
            (0, 181),
            (-1, 270),
            (-0x400, 0),
            (KEEP_VOLUME, 359),
            (0x200, 360),
            (0x200, 719),
            (0x200, -361),
            (0x200, 30000),
        ):
            stop(d, play(d, b, i, volume, pan, pitch=pan, bend=volume), 2)


@scenario()
def set_volume_and_pan(d):
    """Command 0x1B: volumes from 0 up, below 0 (of 127), and "keep"; pans, -1 for the record's and -2 for "keep"."""
    d.start()
    b = d.bank(bank(sound([tone(), tone(volume=50, pan=100), wait()], volume=110, pan=60)))
    h = play(d, b, 0, 0x300, 20)
    for volume, pan in (
        (0x400, -2),
        (0x400, -2),
        (0x401, -2),
        (KEEP_VOLUME, -1),
        (-127, 200),
        (-64, -2),
        (-1, -2),
        (0, 0),
        (0x900, 361),
        (KEEP_VOLUME, -90),
        (-200, -2),
        (0x200, KEEP_PAN),
    ):
        d.ticks(2)
        d.cmd(0x1B, h, volume, pan)


@scenario()
def volume_of_later_tones(d):
    """A tone takes the volume, pan, note, bend and pitch the sound has when it starts."""
    d.start()
    b = d.bank(bank(sound([tone(volume=40), tone(delay=5), tone(delay=5), tone(delay=5), wait()], volume=120)))
    h = play(d, b, 0)
    for number, *words in (0x1B, 0x200, 100), (0x1F, -20000), (0x1E, 64 * 128 + 17), (0x20, 333):
        d.ticks(4)
        d.cmd(number, h, *words)
    d.check("note", d.cmd(0x1D, h), 64 * 128 + 17)
    d.ticks(5)


@scenario()
def tone_values_from_registers(d):
    """Volume and pan of -1 to -4: volumes below 0 turn the phase, pans below 0 go round the circle."""
    d.start()
    for values in (100, 64, 1, 127), (-100, -64, -1, -128), (0, 45, -45, 90):
        if d.version < "2.9.3":     # where the pan may not come below -90 in all
            values = [max(v, -40) for v in values]
        grains = [set_register(n, v) for n, v in enumerate(values)]
        b = d.bank(bank(sound(grains + [tone(volume=-1 - n, pan=-1 - (n + 1) % 4) for n in range(4)] + [wait()])))
        h = play(d, b, 0, pan=30)
        d.ticks(2)
        d.cmd(0x1B, h, 0x300, 200)
        stop(d, h)


@scenario()
def random_tones(d):
    """Volume draws before pan."""
    d.start()
    both = tone(volume=-128, pan=-30000) if d.version < "2.9.13" else tone(volume=-5, pan=-5)      # any below -4, later only -5
    if d.version < "2.8.2":
        both = tone(volume=-128, pan=-90)   # plain numbers there, and a pan below -90 reads outside the table
    b = d.bank(bank(sound([tone(volume=-5), tone(pan=-5), both, wait()])))
    for _ in range(12):
        stop(d, play(d, b, 0), 1)


@scenario()
def a_refused_tone_draws_nothing(d):
    """With all voices taken by higher priorities the grain does nothing; the next random number is not used up."""
    d.start()
    b = d.bank(
        bank(
            sound([tone(priority=100)] * 24 + [wait()]),
            sound([tone(volume=-5, pan=-5, priority=99), tone(volume=-5, priority=100), wait()]),
            sound([tone(priority=20)]),
            sound([tone(priority=20), wait(4), tone(priority=20)]),
        )
    )
    play(d, b, 0)
    play(d, b, 0)
    d.ticks(2)
    play(d, b, 1)
    d.ticks(2)
    d.check("nothing to play", d.cmd(0x11, b, 2, 0x400, 0, 0, 0), 0)
    h = play(d, b, 3)
    d.ticks(8)
    alive(d, "alive", h, False)


@scenario()
def narrow_pan(d):
    """Flag 4 of the record: the tone's pan closes with the game volume, at the start and when it changes."""
    d.start()
    pans = 0, 1, 90, 180, 181, 270, 359
    b = d.bank(bank(sound([tone(pan=p, volume=100) for p in pans] + [wait()], flags=4, pan=20)))
    for volume in 0, 100, 170, 171, 300, 512, 853, 854, 1024, 2000, -100:
        h = play(d, b, 0, volume, -1)
        d.ticks(1)
        d.cmd(0x1B, h, 1111 - volume, 0)
        d.ticks(1)
        stop(d, h)


@scenario()
def priorities_by_volume(d):
    """Flags 2, 4 and 6 of a tone lower its priority with the game volume: it takes a voice only from as low ones."""
    d.start()
    for flags, part in (0, 0), (2, 20), (4, 50), (6, 100):
        for volume in 0, 1, 300, 950, 951, 2000:
            want = 100 if volume > 950 else 100 - (part - part * volume // 950)
            for wall in want, want + 1:
                if wall > 100:
                    continue
                b = d.bank(
                    bank(sound([tone(priority=wall, volume=9)] * 24 + [wait()]), sound([tone(priority=100, flags=flags), wait(1), tone(), wait()]))
                )
                hs = [play(d, b, 0), play(d, b, 0)]
                d.ticks(1)
                hs.append(play(d, b, 1, volume))
                d.ticks(1)
                for h in hs:
                    d.cmd(0x15, h)
                d.ticks(3)
                d.cmd(6, b)
                d.ticks(2)


@scenario()
def priorities_follow_the_volume(d):
    """A volume change gives the voices new priorities."""
    d.start()
    b = d.bank(bank(sound([tone(priority=100, flags=6, volume=9)] * 24 + [wait()]), sound([tone(priority=50, volume=70), wait()])))
    hs = [play(d, b, 0), play(d, b, 0)]
    d.ticks(2)
    d.check("above", d.cmd(0x11, b, 1, 0x400, 0, 0, 0) != 0)
    d.cmd(0x1B, hs[1], 0x100, KEEP_PAN)
    d.ticks(2)
    play(d, b, 1)
    d.ticks(2)


@scenario()
def bend_ranges_and_centers(d):
    """Tones with their own center, tuning and bend range in one sound."""
    d.start()
    b = d.bank(
        bank(
            sound(
                [
                    tone(center=c, fine=f, down=lo, up=hi)
                    for c, f, lo, hi in ((-60, 0, 0, 0), (-60, 64, 1, 12), (-48, 0, 24, 3), (60, 0, 12, 12), (-72, 127, 2, 2))
                ]
                + [wait()]
            )
        )
    )
    h = play(d, b, 0, pitch=50, bend=-7000)
    for bend in 32767, -32768, 12345, 0:
        d.ticks(2)
        d.cmd(0x1F, h, bend)
    for note in 72 * 128, 36 * 128 + 100, -5, 200:
        d.ticks(2)
        d.cmd(0x1E, h, note)


@scenario(versions=SINCE_282)
def pause_and_continue(d):
    """Delays stand still; what is set meanwhile comes with the continuing."""
    d.start()
    b = d.bank(
        bank(sound([tone(), child(1), tone(volume=60, delay=10), tone(volume=30, delay=10), wait()]), sound([wait(12), tone(volume=99), wait()]))
    )
    h = play(d, b, 0)
    d.ticks(4)
    d.cmd(0x13, h)
    d.ticks(20)
    d.cmd(0x1B, h, 0x200, 90)
    d.cmd(0x1F, h, 9999)
    d.ticks(5)
    d.cmd(0x14, h)
    d.ticks(25)
    d.cmd(0x13, h)
    stop(d, h, 5)
    alive(d, "alive", h, False)


# ---- children ----


@scenario(versions=SINCE_282)
def child_volumes_and_pans(d):
    """Given, from a register and random; a random pan only with a random volume."""
    d.start()
    b = d.bank(
        bank(
            sound(
                [
                    set_register(0, -60),
                    set_register(1, -128),
                    set_register(2, 50),
                    child(1, 90, 200),
                    child(1, -1, -3),
                    child(1, -2, 20),
                    child(1, -5, -5),
                    child(1, -9, 0),
                    child(1, 0, 0),
                    child(1, 300, 0),
                    random_register(3, 1, 127),
                    tone(volume=-4),
                    wait(),
                ],
                volume=80,
            ),
            FOLLOWER,
        )
    )
    for volume, pan in (0x400, 0), (0x300, 45), (0x700, -1):
        stop(d, play(d, b, 0, volume, pan, 64, 1000), 4)


@scenario(versions=SINCE_282)
def a_silent_parent_starts_no_child(d):
    """Nor is a random number drawn. The game volume does not matter."""
    d.start()
    grains = [child(1, -5, -5), random_register(0, 1, 127), tone(volume=-1), wait()]
    b = d.bank(bank(sound(grains, volume=0), FOLLOWER, sound(grains)))
    for i, volume in (0, 0x400), (2, 0), (0, 0x400), (2, 0x400):
        h = play(d, b, i, volume)
        d.ticks(2)
        d.cmd(0x1B, h, 0x400, 90)
        stop(d, h)


@scenario(versions=SINCE_282)
def commands_go_down_the_chain(d):
    """Volume, pan, bend and pitch, not the note; and a volume and pan that change nothing are not passed on."""
    d.start()
    b = d.bank(
        bank(
            sound([tone(down=4, up=4), child(1, 90), child(1, 45), child(2), wait()], volume=100),
            FOLLOWER,
            sound([tone(volume=20), child(1, 30), wait()], volume=50),
        )
    )
    h = play(d, b, 0, 0x380, 10)
    for number, *words in (
        (0x1B, 0x200, 100),
        (0x1B, 0x200, -2),
        (0x1B, 0x1FF, -1),
        (0x1B, -100, -2),
        (0x1B, KEEP_VOLUME, 300),
        (0x1F, 5000),
        (0x20, 200),
        (0x1E, 50 * 128 + 3),
        (0x1B, 0x100, 60),
        (0x1B, 0x101, 60),
    ):
        d.ticks(2)
        d.cmd(number, h, *words)


@scenario(versions=SINCE_282)
def bends_of_grains_go_down_the_chain(d):
    """From the first sound to all; from a child to nobody."""
    d.start()
    b = d.bank(
        bank(
            sound([tone(), child(1), child(2), random_bend(100, delay=4), add_bend(9, delay=4), wait()]),
            FOLLOWER,
            sound([tone(volume=30), child(1), set_bend(100, delay=2), wait()]),
        )
    )
    play(d, b, 0)
    d.ticks(12)


@scenario(versions=SINCE_282)
def a_child_has_its_turn_in_the_same_tick(d):
    """Started in a tick it loses one tick of its delay there; started with its parent it does not."""
    d.start()
    b = d.bank(
        bank(
            sound([child(1), wait(6), child(1), tone(volume=20), child(1, delay=1), wait()]),
            sound([tone(SHORT, volume=70, delay=1), tone(SHORT, volume=60, delay=2), wait()]),
        )
    )
    play(d, b, 0)
    d.ticks(15)


@scenario(versions=SINCE_282)
def order_of_starts_and_grandchildren(d):
    """A child's first grains run before the parent goes on."""
    d.start()
    b = d.bank(
        bank(
            sound([tone(volume=10), child(1), tone(volume=20), child(2), tone(volume=30), wait()]),
            sound([tone(volume=40), child(2), tone(volume=50), wait()]),
            sound([tone(volume=60), wait()]),
        )
    )
    h = play(d, b, 0)
    d.ticks(2)
    d.cmd(0x1B, h, 0x300, 77)
    d.ticks(1)
    stop(d, h)


@scenario(versions=SINCE_282)
def stopping_children_by_grain(d):
    """All of one record that come later in the chain; those behind them go on."""
    d.start()
    b = d.bank(
        bank(
            sound(
                [
                    tone(volume=5),
                    child(1),
                    child(2),
                    child(1),
                    child(3),
                    stop_child(1, delay=4),
                    stop_child(1, delay=2),
                    stop_child(0, delay=1),
                    wait(),
                ]
            ),
            sound([tone(volume=50), wait()]),
            sound([tone(volume=60), stop_child(3, delay=9), wait()]),
            sound([tone(volume=70), wait()]),
        )
    )
    h = play(d, b, 0)
    d.ticks(15)
    d.cmd(0x1B, h, 0x200, 50)
    d.ticks(2)
    stop(d, h)


@scenario(versions=SINCE_282)
def a_parent_waits_for_its_children(d):
    """It is over with the last voice of its last child, or its own."""
    d.start()
    b = d.bank(
        bank(
            sound([child(2), child(1)]),
            sound([tone(SHORT)]),
            sound([tone(SHORT, delay=8)]),
            sound([tone(ONE_SHOT), child(1)]),
            sound([tone(SHORT), child(3)]),
        )
    )
    for i in 0, 3, 4:
        h = play(d, b, i)
        for _ in range(40):
            d.ticks(4)
            if d.cmd(0x19, h) != h:
                break
        d.check("lasted", d.sim.tick)
        alive(d, "alive", h, False)


@scenario(versions=("2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def a_parent_with_a_voice_on_core_1(d):
    """The end of its child leaves it alone. The US original forgets it, which is a fault not to be copied."""
    d.start()
    b = d.bank(bank(sound([tone(volume=9)] * 24 + [wait()]), sound([tone(), child(2)]), sound([tone(SHORT)])))
    play(d, b, 0)
    h = play(d, b, 1)
    d.ticks(40)
    alive(d, "alive", h, True)
    stop(d, h)
    alive(d, "alive", h, False)


@scenario(versions=("2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def a_parent_can_wait_for_ever(d):
    """When the last child ends without a voice, by running out of grains, by the stop grain or stopped by a grain. From
    2.9.13 on it ends in its next turn."""
    d.start()
    b = d.bank(
        bank(
            sound([child(1)]),
            sound([wait(2), wait(3)]),
            sound([child(3)]),
            sound([tone(), end(delay=3)]),
            sound([child(5), stop_child(5, delay=3)]),
            sound([wait()]),
        )
    )
    for i in 0, 2, 4:
        h = play(d, b, i)
        d.ticks(200)
        alive(d, "still there", h, i != 4 and d.version < "2.9.13")
        d.cmd(0x15, h)
        alive(d, "stopped", h, False)


@scenario(versions=("2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def a_waiting_parent_and_a_stopped_child(d):
    """Stopped alone, by flag 2 or by export 30, a child that only waits for its voice takes the waiting parent with
    it; one that has grains left does not."""
    d.start()
    waiting, busy = sound([tone(volume=60)], flags=2), sound([tone(volume=60), wait()], flags=2)
    b = d.bank(bank(sound([child(1)]), waiting, sound([child(3)]), busy, sound([child(1), child(3)])))
    for parent, index, want in (0, 1, False), (2, 3, True), (4, 1, True), (4, 3, True):
        h = play(d, b, parent)
        d.ticks(5)
        other = play(d, b, index)
        alive(d, f"parent {parent} after {index}", h, want)
        d.cmd(0x1B, h, 0x200, 90)
        d.ticks(2)
        d.cmd(0x15, h)
        stop(d, other)


@scenario(versions=SINCE_282)
def a_child_that_stops_its_starter(d):
    """A child of flag 2 that stops the sound that starts it has its first turn a tick later than others, unless
    another sound has begun to play after its starter. It ends by itself: the original hangs in a "stop all" with
    it."""
    d.start()
    stops = sound([tone(volume=60), tone(volume=70, delay=2), tone(volume=80, delay=3), end(delay=4)], flags=2)
    starter = sound([tone(volume=50), child(0, delay=6), wait()])
    parent = sound([tone(volume=30), child(0, delay=1), child(1, delay=1), wait()])
    b = d.bank(bank(stops, starter, parent, sound([tone(volume=40), wait()])))
    for other in False, True:
        h = play(d, b, 2)
        d.ticks(4)
        if other:
            play(d, b, 3)
        d.ticks(16)
        alive(d, f"other {other}: the parent", h, True)
        d.cmd(0x18)
        d.ticks(5)


@scenario()
def fades_before_the_first_tone(d):
    """The volume and pan of a sound without a tone yet are as given: above, below and around the circle."""
    d.start()
    b = d.bank(bank(sound([wait(4), tone(), wait()], volume=100), sound([tone(), wait()], volume=100)))
    for index in 0, 1:
        for volume, pan in (0x400, 747), (0x400, -500), (-0x300, 10), (0x7000, 359):
            for number, target in (0x22, 0x80), (0x23, 200):
                h = play(d, b, index, volume, pan)
                d.cmd(number, h, target, 20, 0)
                d.ticks(60)
                stop(d, h)


@scenario(versions=SINCE_282)
def a_silent_sound_in_the_middle(d):
    """A child without voices between two others: US keeps it and all before it, PAL does not."""
    d.start()
    b = d.bank(
        bank(
            sound([child(1), child(2)]),
            sound([wait(1), wait(3)]),
            sound([tone(SHORT)]),
            sound([child(4), child(2)]),
            sound([tone(SHORT, volume=40), wait(5)]),
        )
    )
    for i in 0, 3:
        h = play(d, b, i)
        d.ticks(100)
        alive(d, "still there", h)
        stop(d, h)


@scenario(versions=SINCE_282)
def children_end_by_themselves(d):
    """The chain closes over the gap, and commands still reach the rest."""
    d.start()
    b = d.bank(bank(sound([child(1), child(2), child(1), child(2), wait()]), sound([tone(SHORT)]), sound([tone(volume=60), wait()])))
    h = play(d, b, 0)
    d.ticks(30)
    d.cmd(0x1B, h, 0x155, 111)
    d.ticks(2)
    d.cmd(0x13, h)
    d.ticks(2)
    d.cmd(0x14, h)
    d.ticks(2)
    stop(d, h)


@scenario(versions=SINCE_282)
def children_and_the_pool(d):
    """With 64 sounds playing a child does not start, and its parent goes on."""
    d.start()
    b = d.bank(bank(sound([wait()]), sound([child(2), child(2), child(2), tone(volume=10), wait()]), sound([tone(volume=50), wait()])))
    for _ in range(61):
        d.cmd(0x11, b, 0, 0x400, 0, 0, 0)
    h = play(d, b, 1)
    d.ticks(3)
    d.check("full", d.cmd(0x11, b, 0, 0x400, 0, 0, 0), 0)
    d.cmd(0x18)
    d.ticks(3)
    alive(d, "alive", h, False)


# ---- ends ----


@scenario()
def release_part_at_a_stop(d):
    """Run at once at a stop, without its delays; the sound lasts as long as its voices."""
    d.start()
    b = d.bank(
        bank(
            sound(
                [
                    tone(volume=50),
                    wait(5),
                    tone(volume=60),
                    wait(),
                    release_part(delay=9),
                    add_register(0, 40, delay=50),
                    tone(SHORT, volume=-1, delay=60),
                    random_delay(9, delay=3),
                    tone(SHORT, volume=100),
                ]
            )
        )
    )
    for ticks in 2, 8:
        h = play(d, b, 0)
        d.ticks(ticks)
        d.cmd(0x15, h)
        alive(d, "in its release", h, True)
        d.ticks(2)
        d.cmd(0x1B, h, 0x200, 120)
        d.ticks(30)
        alive(d, "over", h, False)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def stopped_again_in_the_release_part(d):
    """The voices of the first are let go, and it runs again; stopping all ends it."""
    d.start()
    b = d.bank(bank(sound([tone(volume=50), wait(), release_part(), add_register(0, 30), tone(volume=-1)])))
    h = play(d, b, 0)
    for _ in range(3):
        d.ticks(3)
        d.cmd(0x15, h)
        alive(d, "alive", h, True)
    d.ticks(3)
    d.cmd(0x18)
    alive(d, "alive", h, False)
    d.ticks(3)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def release_part_without_a_voice(d):
    """The sound is gone with the command. A marker as the last grain is no release part."""
    d.start()
    b = d.bank(
        bank(
            sound([tone(), wait(), release_part(), random_register(0, 1, 9)]),
            sound([tone(), wait(), release_part()]),
            sound([random_register(1, 1, 127), tone(volume=-2), wait()]),
        )
    )
    for i in 0, 1, 2, 1, 2:
        h = play(d, b, i)
        d.ticks(2)
        d.cmd(0x15, h)
        alive(d, "alive", h, False)
        d.ticks(2)


@scenario()
def release_part_at_the_natural_end(d):
    """Only when the grains run out without a voice; not when the last voice ends."""
    d.start()
    tail = [release_part(), tone(SHORT, volume=99)]
    b = d.bank(
        bank(
            sound([wait(3), wait(2), *tail]), sound([tone(SHORT), *tail]), sound([tone(SHORT), wait(30), *tail]), sound([tone(), end(delay=4), *tail])
        )
    )
    for i in range(4):
        h = play(d, b, i)
        d.ticks(20)
        alive(d, "alive", h)
        d.ticks(40)
        alive(d, "over", h, False)


@scenario()
def release_part_with_jumps(d):
    """Loops, choices and jumps work in it, and a jump leads out of it."""
    d.start()
    b = d.bank(
        bank(
            sound(
                [
                    mark(1),
                    tone(volume=40),
                    wait(),
                    release_part(),
                    loop_start(),
                    increment(0),
                    test(0, 1, 5),
                    loop_exit(),
                    loop_end(delay=4),
                    random_play(2),
                    tone(SHORT, volume=70),
                    tone(SHORT, volume=80),
                    test(0, 0, 5),
                    goto(1),
                    tone(SHORT, volume=20),
                ]
            )
        )
    )
    for _ in range(4):
        h = play(d, b, 0)
        d.ticks(3)
        d.cmd(0x15, h)
        d.ticks(20)
        alive(d, "over", h, False)


@scenario(versions=("2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def release_part_and_children(d):
    """A stop goes to the children after the release part has run, also to one it started; each runs its own."""
    d.start()
    b = d.bank(
        bank(
            sound([tone(volume=20), child(1), wait(), release_part(), child(2), tone(SHORT, volume=30)]),
            sound([tone(volume=40), wait(), release_part(), tone(SHORT, volume=50)]),
            sound([tone(volume=60), wait()]),
        )
    )
    h = play(d, b, 0)
    d.ticks(4)
    d.cmd(0x15, h)
    alive(d, "alive", h, True)
    d.ticks(30)
    alive(d, "alive", h, False)


@scenario()
def release_part_while_paused(d):
    """Its voices sound."""
    d.start()
    b = d.bank(bank(sound([tone(), wait(), release_part(), tone(SHORT, volume=77)])))
    h = play(d, b, 0)
    d.ticks(3)
    d.cmd(0x13, h)
    d.ticks(3)
    d.cmd(0x15, h)
    alive(d, "alive", h, True)
    d.ticks(30)
    alive(d, "alive", h, False)


@scenario(versions=SINCE_282)
def stop_all(d):
    """Voices are silenced, release parts included, and the command comes back."""
    d.start()
    b = d.bank(bank(sound([tone(), child(1), wait(), release_part(), tone(volume=70)]), FOLLOWER))
    hs = [play(d, b, 0), play(d, b, 1), play(d, b, 0)]
    d.ticks(4)
    d.cmd(0x18)
    for h in hs:
        alive(d, "alive", h, False)
    d.ticks(4)
    d.check("playing", d.playing(), [])


@scenario(versions=SINCE_282)
def stolen_voices(d):
    """A sound whose grains are over ends with the theft of its last voice, and its parent with it."""
    d.start()
    b = d.bank(
        bank(
            sound([child(1)]),
            sound([tone(priority=10)]),
            sound([tone(priority=50, volume=20)] * 24 + [wait()]),
            sound([tone(priority=10), wait(20), tone(volume=99), wait()]),
        )
    )
    a, c = play(d, b, 0), play(d, b, 3)
    d.ticks(2)
    play(d, b, 2)
    alive(d, "still", a)
    play(d, b, 2)
    alive(d, "over", a, False)
    alive(d, "goes on", c, True)
    d.ticks(25)


# ---- the order of stops, and places ----


def stop_ways(d, sounds, starts, ways=(0x18, 1, 0, 0x15)):
    """Starts sounds, given as (index, ticks after), and stops them: by 0x18, by export 30 with silence (1) or release
    (0), and by stopping the first."""
    b = d.bank(bank(*sounds))
    for way in ways:
        hs = []
        for index, ticks in starts:
            hs.append(play(d, b, index))
            d.ticks(ticks)
        if way == 0x18:
            d.cmd(way)
        elif way == 0x15:
            d.cmd(way, hs[0])
        else:
            d.sim.call("snd989", 30, b, way)
        d.check("alive", [d.cmd(0x19, h) == h for h in hs])
        d.ticks(2)
        d.cmd(0x18)
        d.ticks(3)
        d.check("none left", [d.cmd(0x19, h) == h for h in hs], [False] * len(hs))


@scenario(versions=SINCE_282)
def order_of_stops(d):
    """Two families and two lone sounds, the child of a lower index than its parent, or a higher one."""
    d.start()
    leaf, lone = sound([tone(volume=10), wait()]), sound([tone(volume=20), wait()])
    starts = (2, 1), (1, 3), (2, 0), (1, 4)
    stop_ways(d, [leaf, sound([tone(volume=30), child(0, delay=2), tone(volume=40), wait()]), lone], starts)
    stop_ways(d, [lone, sound([tone(volume=30), child(3), tone(volume=40), wait()]), lone, leaf], starts)


@scenario(versions=SINCE_282)
def children_stopped_twice(d):
    """A child in its release part is stopped again when the walk comes to it later; random volumes show it."""
    d.start()
    releasing = sound([tone(volume=10), wait(), release_part(), tone(volume=-5)])
    for delay in 0, 2:
        stop_ways(d, [releasing, sound([tone(volume=30), child(0, delay=delay), wait()])], [(1, 5), (1, 5)])
        stop_ways(d, [sound([tone(volume=30), child(1, delay=delay), wait()]), releasing], [(0, 5), (0, 5)])
    b = d.bank(bank(sound([random_register(0, 1, 127), tone(volume=-1), wait()])))
    play(d, b, 0)
    d.ticks(1)


@scenario(versions=SINCE_282)
def first_sounds_with_release_parts(d):
    """The first of a chain in its release part, with children before and after it in the list."""
    d.start()
    leaf = sound([tone(volume=20), wait()])
    for delay in 0, 2:
        stop_ways(
            d,
            [leaf, sound([tone(volume=30), child(0, delay=delay), wait(), release_part(), tone(volume=-5), tone(SHORT, volume=-5)])],
            [(1, 5), (0, 2)],
        )


@scenario(versions=("2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def a_release_part_starts_a_child(d):
    """In a sound without any before it: the child is stopped in the same go."""
    d.start()
    stop_ways(
        d, [sound([tone(volume=20), wait()]), sound([tone(volume=30), wait(), release_part(), child(0), tone(SHORT, volume=50)])], [(1, 3), (0, 3)]
    )


@scenario()
def a_start_that_ends_in_its_release_part(d):
    """It gives 0 and its voices are heard to their end, by failing and by running out of grains; another sound that
    is started and stopped meanwhile does not touch them. Places are not compared: the original's fault there is not
    to be copied."""
    d.start()
    b = d.bank(
        bank(
            sound([tone(volume=20), end(), release_part(), tone(SHORT, volume=30), tone(ONE_SHOT, volume=40)]),
            sound([set_register(0, 70), release_part(), tone(ONE_SHOT, volume=-1)]),
            sound([tone(volume=50), wait()]),
        )
    )
    for index in 0, 1:
        d.check("start", d.cmd(0x11, b, index, 0x400, 0, 0, 0), 0)
        d.ticks(3)
        h = play(d, b, 2)
        d.ticks(2)
        d.cmd(0x1B, h, 0x200, 50)
        d.ticks(2)
        d.cmd(9, 0, 0x300)
        stop(d, h)
        d.check("voices left", len(d.playing()), 1)
        d.ticks(160)
        d.check("voices left", len(d.playing()), 0)


@scenario(versions=SINCE_282)
def places(d):
    """Which place the next sound gets, after each way to end."""
    d.start()
    b = d.bank(
        bank(
            sound([wait()]),
            sound([tone(SHORT)]),
            sound([tone(), wait(), release_part(), tone(SHORT)]),
            sound([wait(2), end()]),
            sound([end()]),
            sound([child(0), wait()]),
            sound([tone(priority=9)]),
        )
    )
    kept = [play(d, b, 0)]

    def place(name):
        h = d.cmd(0x11, b, 0, 0x400, 0, 0, 0)
        d.check(name, h >> 16 & 0xFF)
        d.cmd(0x15, h)

    for index in 1, 2, 3, 5:
        h = play(d, b, index)
        place(f"during {index}")
        d.cmd(0x15, h) if index in (2, 5) else None
        place(f"stopped {index}")
        for _ in range(12):
            d.ticks(1)
            place(f"after {index}")
    d.cmd(0x11, b, 4, 0x400, 0, 0, 0)
    place("after a failed start")
    d.cmd(0x15, kept[0])
    place("the lowest free one")


@scenario(versions=SINCE_282)
def a_full_house_and_a_release_part(d):
    """With 64 sounds a release part can start no child, because its own sound still has its place."""
    d.start()
    b = d.bank(bank(sound([wait()]), sound([tone(volume=20), wait(), release_part(), child(0), random_register(0, 1, 127), tone(SHORT, volume=-1)])))
    h = play(d, b, 1)
    for _ in range(63):
        d.cmd(0x11, b, 0, 0x400, 0, 0, 0)
    d.cmd(0x15, h)
    d.check("still full", d.cmd(0x11, b, 0, 0x400, 0, 0, 0), 0)
    d.ticks(20)
    alive(d, "over", h, False)
    d.check("one place", [d.cmd(0x11, b, 0, 0x400, 0, 0, 0) != 0 for _ in range(2)], [True, False])


@scenario(versions=SINCE_282)
def a_waiting_parent_and_a_release_voice(d):
    """The only child fails and fades away with its release voice; its parent ends with it. From 2.9.13 to 3.0.1 the parent does not wait for
    it, because the child is stopped."""
    d.start()
    b = d.bank(bank(sound([child(1)]), sound([tone(volume=30), end(delay=5), release_part(), tone(ONE_SHOT, volume=60)])))
    h = play(d, b, 0)
    d.ticks(20)
    alive(d, "waits", h, d.version < "2.9.13" or d.version >= "3.1.3")
    d.ticks(160)
    alive(d, "over", h, False)


# ---- exported functions, reverb ----


@scenario()
def one_grain(d):
    """Export 87 plays one grain by itself."""
    d.start()
    b = d.bank(bank(sound([tone(SHORT), tone(volume=60, pan=90), set_register(0, 3), set_register(0, 4, delay=9)], volume=90, pan=45), sound([])))
    if "3.0.0" <= d.version < "3.1.3":      # these play from the bank of the last sound in the same place
        stop(d, play(d, b, 0))
    for index, grain_number, want in (0, 0, True), (0, 1, True), (0, 3, False), (1, 0, False):
        h = d.sim.call("snd989", 87, b, index, grain_number)
        d.check(f"grain {grain_number} of {index}", h != 0, want)
        d.ticks(10)
        if h:
            alive(d, "alive", h)
            d.cmd(0x1B, h, 0x300, 33)
            d.ticks(2)
            d.cmd(0x15, h)
        d.ticks(5)


@scenario(versions=("2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def a_changed_record(d):
    """Export 109 gives a changed record's volume and pan to the sounds that play it and their children."""
    d.start()
    b = d.bank(bank(sound([lfo(0, 1, 3, 1024, 1 << 21), tone(), child(1), wait()], volume=100, pan=20), FOLLOWER))
    h = play(d, b, 0, 0x300, 10)
    play(d, b, 1)
    d.ticks(3)
    record = d.sim.words(b + 0x1C, 1)[0]
    d.sim.write(record, bytes([50, 0, 90, 0]))
    d.sim.call("snd989", 109, record)
    d.ticks(40)
    d.cmd(0x1B, h, 0x400, -1)
    d.ticks(4)


@scenario()
def reverb_fades(d):
    """Command 0x10: by whole steps, by one, at once, back, one side, the other and both, on either core."""
    d.start()
    for cores, target, ticks, side in (
        (1, 45, 10, 1),
        (1, 10, 50, 0),
        (3, 1000, 7, 3),
        (2, -500, 9, 2),
        (3, 0, 0, 3),
        (1, 0, 5, 1),
        (1, 300, -4, 1),
        (2, 30000, 33, 3),
        (2, -30000, 60, 1),
        (0, 5, 5, 3),
    ):
        d.cmd(0x10, cores, target, ticks, side)
        d.ticks(65)


@scenario()
def reverb_fades_cut_short(d):
    """By another fade of that side, a depth, and a new type of reverb."""
    d.start()
    for number, *words in (0x10, 1, 77, 5, 1), (0x0F, 1, 40, 50), (0x0E, 1, 3):
        d.cmd(0x10, 3, 2000, 40, 3)
        d.ticks(6)
        d.cmd(number, *words)
        d.ticks(50)
    d.cmd(0x10, 1, 0, 10, 3)
    d.ticks(20)


# ---- PAL ----


@scenario(versions=("2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def registers_from_outside(d):
    """Commands 0x5C to 0x5F: registers given at the start, read and set; bad numbers and handles."""
    d.start()
    b = d.bank(bank(sound([tone(volume=-1), loop_start(delay=4), tone(volume=-1), tone(volume=-4), loop_end()]), sound([wait(3), end()])))

    def play_with(flags, index=0, registers=0x7F402010):
        return d.cmd(0x5C, b, 0, 0x300, 45, index, 0, 0, 0, 9000 << 16 | 64, registers, flags)

    for flags in 0x7F, 0x43, 0x03, 0x3F, 0x47, 0x4B, 0x53, 0x63:
        h = play_with(flags)
        d.check(f"flags {flags:#x}", h != 0)
        d.check("registers", [d.cmd(0x5D, h, n) for n in (0, 1, 2, 3, 4, -1)])
        d.ticks(6)
        d.cmd(0x5E, h, 0, 300)
        d.cmd(0x5E, h, 3, -20)
        d.cmd(0x5E, h, 4, 1)
        d.ticks(4)
        d.cmd(0x5F, h, 0x32640A50)
        d.check("registers", [d.cmd(0x5D, h, n) for n in range(4)], [0x50, 0x0A, 0x64, 0x32])
        d.ticks(5)
        stop(d, h)
        d.check("stale", d.cmd(0x5D, h, 0), 0)
        d.cmd(0x5E, h, 0, 5)
    d.check("stopped", d.reply[1], 0)


@scenario(versions=("2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def children_by_name(d):
    """In any bank, also stopped by name; an unknown name starts nothing after its random numbers are drawn."""
    d.start()
    a = d.bank(
        bank(
            sound(
                [
                    child(-1, name="OTHER"),
                    child(-1, name="MINE"),
                    child(-1, -5, -5, name="NOBODY"),
                    random_register(0, 1, 127),
                    tone(volume=-1),
                    stop_child(-1, delay=5, name="NOBODY"),
                    stop_child(-1, delay=2, name="OTHER"),
                    stop_child(1, delay=2),
                    wait(),
                ]
            ),
            sound([tone(volume=30), wait()]),
            names=[("MINE", 1)],
        )
    )
    d.bank(bank(sound([]), sound([tone(volume=60), wait()]), names=[("OTHER", 1)]))
    play(d, a, 0)
    d.ticks(15)


@scenario(versions=("2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"), skip=("callback",))
def a_grain_calls_a_plug_in(d):
    """Grain 0x07: the function's result is more delay, or below 0 the end; without a plug-in it is 0.

    The calls are checked here and not compared, because two of their arguments are the driver's own addresses."""
    d.start()
    plug, functions = d.sim.alloc(0x40), [d.sim.callback(1, 5), d.sim.callback(2, 0), d.sim.callback(3, -1 & 0xFFFFFFFF)]
    d.sim.write(plug, [77, len(functions), 0, 0, *functions])

    def call(plug_in, function, delay=0):
        return grain(7, delay=delay, data=struct.pack("<ii6I", plug_in, function, *range(6)))

    d.check("registered", d.sim.call("snd989", 93, plug) != 0)
    b = d.bank(
        bank(*(sound([tone(volume=20), call(p, n, 3), tone(volume=50, delay=1), wait()]) for p, n in ((77, 0), (77, 1), (77, 2), (77, 3), (78, 0))))
    )
    seen = 0
    for i in range(5):
        h = play(d, b, i)
        d.ticks(15)
        alive(d, "alive", h, i != 2)
        calls = d.sim.trace("callback")
        want = [i + 1] if i < 3 else []
        d.check("function called", [c.id for c in calls[seen:]], want)
        for c in calls[seen:]:
            d.check("handle", c.a0 & 0x7FFFFFFF == h & 0x7FFFFFFF, True)
            d.check("bytes", d.sim.words(c.a1, 6), list(range(6)))
            d.check("last word", c.a3, 0)
        seen = len(calls)
        d.cmd(0x15, h)
        d.ticks(2)


# ---- programs at random, and the disc ----


def random_sound(rng, count, children, drawn=True):
    """A program that cannot hang: jumps have a delay before them, and choices are complete and not nested.
    drawn: whether the volume and pan of a tone may come from registers and random numbers, which 2.6.8 does not know."""
    out = []

    def simple():
        n = rng.randrange(17)
        delay = rng.choice((0, 0, 0, 1, 2, 5, 9))
        register = rng.randrange(4)
        if n < 5:
            return tone(
                rng.randrange(3),
                rng.choice((127, 90, 40, *(-1, -2, -5) * drawn)),
                rng.choice((0, 0, 90, 300, *(-3, -5) * drawn)),
                rng.randrange(40, 90),
                down=rng.randrange(13),
                up=rng.randrange(13),
                flags=rng.randrange(8),
                delay=delay,
            )
        if n == 5:
            return lfo(
                register,
                rng.randrange(7),
                rng.randrange(6),
                rng.randrange(1500),
                (1 << 27) // rng.randrange(20, 400),
                rng.randrange(2049),
                rng.randrange(4),
                rng.randrange(4),
                rng.randrange(2048),
                delay=delay,
            )
        if n == 6 and children:
            return child(rng.choice(children), rng.choice((127, 60, -1, -5)), rng.choice((0, 90, -5)), delay=delay)
        if n == 7 and children:
            return stop_child(rng.choice(children), delay=delay)
        return rng.choice(
            (
                random_delay(rng.randrange(8), delay),
                random_bend(rng.randrange(101), delay),
                set_bend(rng.randrange(-127, 128), delay),
                add_bend(rng.randrange(-40, 41), delay),
                random_register(register, -40, 90, delay),
                add_register(register, rng.randrange(-50, 51), delay),
                set_register(register, rng.randrange(128), delay),
                test(register, rng.randrange(3), rng.randrange(60), delay),
                key_off(delay),
                silence(delay),
                wait_for_voices(delay + 1),
                wait(delay),
            )
        )

    for _ in range(count):
        n = rng.randrange(8)
        if n == 0:
            choices, size = rng.randrange(1, 5), rng.randrange(1, 4)
            plain = [random_register(0, 1, 100), tone(ONE_SHOT, -1 if drawn else 50), tone(SHORT, 80, delay=2), set_bend(50), random_delay(5)]
            out += [rng.choice((random_play, play_in_turn))(choices, size), *(rng.choice(plain) for _ in range(choices * size))]
        elif n == 1:
            out += [loop_start(delay=3), simple(), random_register(3, 0, 9), test(3, 2, 7), loop_exit(), loop_end(delay=2)]
        else:
            out.append(simple())
    return out[:120]


def random_programs(seed):
    @scenario(name=f"random_programs_{seed}")
    def one(d):
        rng = random.Random(seed)
        d.start()
        if d.version < "2.9.8":  # stay on core 0: see a_parent_with_a_voice_on_core_1
            for channel in range(3):
                d.cmd(0x4E, channel, 0, 23)
        sounds = [sound([tone(SHORT, volume=60)]), sound([tone(ONE_SHOT, volume=30, pan=90), wait(20)])]
        for i in range(10):
            sounds.append(
                sound(
                    random_sound(rng, rng.randrange(3, 14), list(range(len(sounds)))[-4:] if d.version >= "2.8.2" else [], d.version >= "2.8.2"),
                    rng.randrange(30, 128),
                    rng.randrange(3),
                    rng.randrange(360),
                    rng.choice((0, 0, 0, 2, 4)),
                )
            )
        b = d.bank(bank(*sounds))
        hs = []
        for _ in range(120):
            n = rng.randrange(10)
            if n < 5 or not hs:
                h = d.cmd(
                    0x11,
                    b,
                    rng.randrange(len(sounds)),
                    rng.choice((0x400, 0x400, 0x250, 0x90)),
                    rng.choice((-1, 0, 200)),
                    rng.randrange(-200, 200),
                    rng.randrange(-20000, 20000),
                )
                d.check("start", h != 0)
                if h:
                    hs.append(h)
            else:
                h = rng.choice(hs)
                number, *words = rng.choice(
                    (
                        (0x15,),
                        (0x1B, rng.randrange(0x500), rng.randrange(-2, 360)),
                        (0x1F, rng.randrange(-32768, 32768)),
                        (0x20, rng.randrange(-500, 500)),
                        (0x13,),
                        (0x14,),
                        (0x1E, rng.randrange(40 * 128, 80 * 128)),
                    )
                )
                d.cmd(number, h, *words)
            d.ticks(rng.randrange(1, 12))
        d.check("alive", [d.cmd(0x19, h) == h for h in hs])

    one.__doc__ = "Ten sounds made of random grains, and 120 commands to them."
    return one


for _seed in range(12):
    random_programs(_seed)


# The sectors of the block banks on the discs of Sly Cooper (the prototype and US) and Sly Raccoon (PAL), and how many sounds they have.
BLOCK_BANKS = {
    "2.6.8": ((123171, 40), (123974, 49), (124213, 56)),
    "2.8.2": ((6679, 42), (38210, 142), (109736, 105), (44790, 96)),
    "2.9.3": ((771966, 80), (776611, 169), (782334, 136), (785151, 121), (802213, 102), (805926, 98), (871394, 65)),
    "2.9.8": ((417181, 80), (436530, 169), (451929, 136), (465346, 121), (526807, 102), (546447, 98), (846450, 65)),
    "3.0.0": ((683717, 257), (684730, 50), (685000, 47)),
    "3.0.1": ((683717, 257), (684730, 50), (685000, 47)),
}


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "3.0.0", "3.0.1"), iso=True)
def the_games_own_sounds(d):
    """Every sound of the first block banks of the disc, one started each 5 ticks, 8 at a time."""
    d.start()
    for sector, count in BLOCK_BANKS[d.version][:3]:
        b = d.load(3, sector, 0)
        d.check("loaded", b != 0, True)
        d.cmd(8)
        playing = []
        for i in range(count):
            h = d.cmd(0x11, b, i, 0x400, i * 37 % 360, 0, 0)
            d.check(f"sound {i}", h != 0)
            playing.append(h)
            d.ticks(5)
            if len(playing) > 8 and (old := playing.pop(0)):
                d.cmd(0x15, old)
        d.ticks(200)
        d.cmd(0x18)
        d.cmd(6, b)
        d.ticks(2)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "3.0.0", "3.0.1"), iso=True)
def the_games_children_and_oscillators(d):
    """A long run of the sounds of the disc that start others, with volume, pan and bend moving."""
    d.start()
    of_count = {42: 12, 142: 35, 105: 91, 96: 59} if d.version < "2.9.3" else {169: 160, 136: 88, 102: 18, 98: 63, 65: 12}
    for sector, index in [(sector, of_count[n]) for sector, n in BLOCK_BANKS[d.version] if n in of_count]:
        b = d.load(3, sector, 0)
        d.check("loaded", b != 0, True)
        d.cmd(8)
        h = play(d, b, index)
        for i in range(60):
            d.ticks(10)
            d.cmd(0x1B, h, 0x400 - 12 * i, 6 * i)
            d.cmd(0x1F, h, 500 * i)
        d.cmd(0x18)
        d.cmd(6, b)
        d.ticks(2)
