# SPDX-License-Identifier: MIT
"""What version 2.6.8 does otherwise than 2.8.2 with block sounds and handles: sections 2.6.8 of 30-sounds.md and 60-blocks.md."""
from grains import ONE_SHOT, SHORT, bank, lfo, play, random_register, release_part, sound, tone, wait
from harness import scenario
from sc_blocks_sounds import stop_ways

ONLY = ("2.6.8",)


def pitches(d):
    return [v.pitch for v in d.sim.voices()]


@scenario(versions=ONLY)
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


@scenario(versions=ONLY)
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


@scenario(versions=ONLY)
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


@scenario(versions=ONLY)
def what_is_set_in_a_pause(d):
    """The voices are written at once; the grains and ramps stand still, as in later versions."""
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


@scenario(versions=ONLY)
def stops_without_families(d):
    """All ways to stop lone sounds, with release parts and without."""
    d.start()
    leaf = sound([tone(volume=20), wait()])
    late = sound([tone(volume=30), wait(), release_part(), tone(SHORT, volume=50), tone(ONE_SHOT, volume=10)])
    stop_ways(d, [leaf, late, leaf], [(1, 3), (0, 1), (2, 0), (1, 4)])


@scenario(versions=ONLY)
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
