# SPDX-License-Identifier: MIT
"""The volume of block sounds, their priorities and pitch, 0x21, and how they end (30-sounds.md and 60-blocks.md). All values come
from the pages' rules."""
from grains import (KEEP_VOLUME, ONE_SHOT, SHORT, bank, lfo, play, random_register, release_part, sound, tone, wait)
from harness import scenario
from sc_blocks_sounds import stop_ways
from sc_sounds import left_volumes


def levels(d):
    """The volume from 0 to 127 of each sound that plays, told from its one full tone in the middle; 1 is as silent as 0."""
    return [heard(VOLUMES.index(v.volume_left)) for v in d.sim.voices()]


def heard(volume):
    return VOLUMES.index(VOLUMES[volume])


def begin(d):
    """Learns which register value each volume gives, from a sound of full volume."""
    d.start()
    VOLUMES[:] = left_volumes(d, d.bank(bank(sound([tone(), wait()]))), 0)


VOLUMES = []


@scenario()
def volumes_are_absolute(d):
    """A volume below 0 is the volume itself, whatever the record's; one from 0 up goes by the record's."""
    begin(d)
    for base in 127, 100, 0:
        b = d.bank(bank(sound([tone(), wait()], volume=base)))
        h = play(d, b, 0)
        d.ticks()
        d.check(f"start, {base}", levels(d), [base])
        for volume in 512, -64, KEEP_VOLUME, -127, -200, 1, 1000, -1, 5000:
            d.cmd(0x1B, h, volume, 0)
            want = base if volume == KEEP_VOLUME else min(127, -volume if volume < 0 else volume * base >> 10)
            if volume == KEEP_VOLUME:
                want = 64
            d.check(f"{volume} with {base}", levels(d), [heard(want)])
        d.cmd(0x15, h)
        d.ticks(3)


@scenario()
def a_start_below_zero_is_silent(d):
    """A start takes a negative volume by the record's, a command as the volume itself."""
    begin(d)
    b = d.bank(bank(sound([tone(), wait()], volume=100)))
    h = play(d, b, 0, -1024)
    d.ticks()
    d.check("start", levels(d), [0])
    d.cmd(0x1B, h, KEEP_VOLUME, 0)
    d.check("keep", levels(d), [0])
    d.cmd(0x1B, h, -50, 0)
    d.check("-50", levels(d), [50])


@scenario()
def rises_arrive(d):
    begin(d)
    b = d.bank(bank(sound([tone(), wait()], volume=100)))
    h = play(d, b, 0, 0)
    d.ticks()
    d.cmd(0x22, h, 1024, 200, 2)
    seen = []
    for _ in range(204):
        d.ticks()
        seen += levels(d)
    d.check("rise", seen, [heard(min(100, t // 2)) for t in range(1, 205)])


@scenario()
def priorities_do_not_follow_the_volume(d):
    """The flags 2, 4 and 6 of a tone mean nothing: a silent sound takes voices like a loud one."""
    begin(d)
    wall = [tone(priority=50, volume=9)] * 24 + [wait()]
    for flags in 2, 4, 6:
        b = d.bank(bank(sound(wall), sound([tone(priority=100, flags=flags)]), sound([tone(priority=99)])))
        for _ in range(2):
            play(d, b, 0)
        d.ticks()
        quiet = [d.cmd(0x11, b, 1, 0, 0, 0, 0) for _ in range(48)]
        d.check(f"voices taken with flags {flags}", sum(h != 0 for h in quiet), 48)
        d.ticks()
        d.check("and kept from a lower one", d.cmd(0x11, b, 2, 1024, 0, 0, 0), 0)
        d.cmd(0x18)
        d.cmd(6, b)
        d.ticks(2)


@scenario()
def an_oscillator_takes_from_the_absolute_volume(d):
    """The oscillator's part is added to the sound's own volume, before the limit of 0 and 127."""
    begin(d)
    b = d.bank(bank(sound([lfo(0, 1, 2, 1024, 0, width=0), tone(), wait()], volume=60)))      # always at its lowest
    h = play(d, b, 0)
    d.ticks()
    for volume in -127, -100, 1024, -30:
        d.cmd(0x1B, h, volume, 0)
        d.check(f"{volume}", levels(d), [max(0, (60 if volume > 0 else -volume) - 60)])


@scenario()
def pan_flags_together(d):
    """With both pan flags of 0x21 the pan is set at once."""
    d.start()
    b = d.bank(bank(sound([tone(), wait()])))
    d.ticks()
    pairs = []
    for flags in 2, 6:
        h = play(d, b, 0)
        d.ticks()
        d.cmd(0x21, h, flags, 0, 100, 0, 0)
        v = d.voice(d.playing()[0])
        pairs.append((v["volume_left"], v["volume_right"]))
        d.cmd(0x15, h)
        d.ticks(3)
    d.check("the same", pairs[0] == pairs[1], True)
    d.check("registers", pairs)


@scenario()
def one_grain_is_at_full_volume(d):
    """Function 87 plays a tone at volume 127, not at the record's."""
    begin(d)
    b = d.bank(bank(sound([tone(), wait()], volume=40)))
    h = d.sim.call("snd989", 87, b, 0, 0)
    d.ticks()
    d.check("volume", levels(d), [127])
    d.cmd(0x1B, h, 1024, 0)
    d.check("set", levels(d), [40])


@scenario()
def fade_without_time_ends_the_ramp(d):
    """0x22 with -4 and 0 ticks ends a running ramp before it stops the sound: its release part keeps its volume. 0x15
    leaves the ramp alone."""
    begin(d)
    b = d.bank(bank(sound([tone(), wait(), release_part(), tone()])))
    for name, stop, wanted in (("-4", lambda h: d.cmd(0x22, h, -4, 0, 2), 0), ("0x15", lambda h: d.cmd(0x15, h), 20)):
        h = play(d, b, 0)
        d.ticks(2)
        d.cmd(0x22, h, 200, 100, 2)
        d.ticks(5)
        stop(h)
        d.ticks(2)
        since = len(d.sim.trace("set_param"))
        d.check(f"{name}: its release part plays", d.cmd(0x19, h) == h, True)
        d.ticks(20)
        values = [r.value for r in d.sim.trace("set_param")[since:] if r.register == "VOLL"]
        d.check(f"{name}: volumes after", len(values), wanted)
        d.cmd(0x18)
        d.ticks(3)


def pitches(d):
    return [v.pitch for v in d.sim.voices()]


@scenario()
def the_modifier_of_the_start_is_lost(d):
    """It holds until the bend, the modifier or the note is set, by whomever; then it is 0."""
    d.start()
    b = d.bank(bank(sound([tone(), wait()]), sound([tone(), lfo(0, 4, 2, 0, 559240, delay=6), wait()])))
    plain = 0x1000
    up = 5468               # by 5 semitones, 640/128
    for number, *words in (0x1F, 0), (0x1E, 60 * 128), (0x20, 0):
        h = play(d, b, 0, pitch=640)
        d.ticks(2)
        d.check("start", pitches(d), [up])
        d.cmd(0x1B, h, 500, 0)
        d.cmd(0x13, h)
        d.cmd(0x14, h)
        d.check("volume and pause", pitches(d), [up])
        d.cmd(number, h, *words)
        d.check(f"{number:#x}", pitches(d), [plain])
        d.cmd(0x18)
        d.ticks(2)
    h = play(d, b, 0, pitch=640)
    d.ticks(2)
    d.cmd(0x20, h, 640)
    d.cmd(0x1F, h, 0)
    d.check("one that is set stays", pitches(d), [up])


@scenario()
def tones_take_their_numbers_as_they_are(d):
    """A volume below 0 turns the phase, a pan below 0 goes round, neither looks at registers or draws a random number."""
    d.start()
    tones = [tone(volume=-60), tone(volume=60), tone(volume=100, pan=-5), tone(volume=100, pan=355), tone(volume=-5, pan=-5)]
    b = d.bank(bank(sound([random_register(0, 1, 127), *tones, wait()], flags=4)))
    play(d, b, 0)
    d.ticks(2)
    pairs = [(v.volume_left, v.volume_right) for v in d.sim.voices()]
    d.check("pairs", pairs)
    d.check("phase", [(x + y) & 0x7FFF for x, y in zip(pairs[0], pairs[1])], [0x7FFF, 0x7FFF])
    d.check("round", pairs[2] == pairs[3], True)


@scenario()
def nothing_narrows_or_gives_way(d):
    """Flag 4 of the record means nothing: the pan is the tone's at any volume."""
    d.start()
    b = d.bank(bank(sound([tone(pan=100), wait()], flags=4), sound([tone(pan=100), wait()])))
    for volume in 1024, 300, 100:
        for i in 0, 1:
            play(d, b, i, volume=volume)
        d.ticks(1)
        one, other = ((v.volume_left, v.volume_right) for v in d.sim.voices())
        d.check(f"volume {volume}", one == other, True)
        d.cmd(0x18)
        d.ticks(2)


@scenario()
def what_is_set_in_a_pause(d):
    """The voices are written at once; the grains and ramps stand still."""
    d.start()
    b = d.bank(bank(sound([tone(), wait(6), tone(), wait()])))
    h = play(d, b, 0)
    d.ticks(2)
    d.cmd(0x13, h)
    d.check("paused", [(v.volume_left, v.pitch) for v in d.sim.voices()], [(0, 0)])
    d.cmd(0x1F, h, 0)
    d.check("a bend", [(v.volume_left, v.pitch) for v in d.sim.voices()], [(0, 0x1000)])
    d.cmd(0x1B, h, 512, 0)
    left = d.voice(0)["volume_left"]
    d.check("a volume", left > 0, True)
    d.ticks(20)
    d.check("no more grains", d.playing(), [0])
    d.cmd(0x14, h)
    d.check("goes on", d.voice(0)["volume_left"], left)
    d.ticks(8)
    d.check("grains", d.playing(), [0, 1])


@scenario()
def stops_without_families(d):
    """All ways to stop lone sounds, with release parts and without."""
    d.start()
    leaf = sound([tone(volume=20), wait()])
    late = sound([tone(volume=30), wait(), release_part(), tone(SHORT, volume=50), tone(ONE_SHOT, volume=10)])
    stop_ways(d, [leaf, late, leaf], [(1, 3), (0, 1), (2, 0), (1, 4)])


@scenario()
def a_sound_ends_with_its_grains(d):
    """Without a voice at the end of the grains it is gone; with one it stays until the voice has ended or is stolen."""
    d.start()
    b = d.bank(bank(sound([tone(SHORT)]), sound([tone(priority=9)]), sound([tone(priority=50, volume=20)] * 24 + [wait()]), sound([wait(3), wait()])))
    a, c, e = play(d, b, 0), play(d, b, 1), play(d, b, 3)
    d.ticks(1)
    d.check("at first", [d.cmd(0x19, h) == h for h in (a, c, e)], [True] * 3)
    d.ticks(12)
    d.check("later", [d.cmd(0x19, h) == h for h in (a, c, e)], [False, True, True])
    play(d, b, 2)
    play(d, b, 2)
    d.check("stolen", d.cmd(0x19, c), 0)
