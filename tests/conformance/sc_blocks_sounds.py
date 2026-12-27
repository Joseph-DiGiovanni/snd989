# SPDX-License-Identifier: MIT
"""Block sounds: volume, pan and priority of tones, the ways to end, exported functions, whole programs at
random, and the disc's own sounds (60-blocks.md, 2, 3, 6, 10 and 11)."""

from grains import *  # noqa: F403
from harness import scenario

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
