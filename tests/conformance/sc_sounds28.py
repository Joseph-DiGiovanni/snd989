# SPDX-License-Identifier: MIT
"""What version 2.8.2 does otherwise with the volume of block sounds and their families, with priorities, and with 0x21:
sections 2.8.2 of 30-sounds.md and 60-blocks.md. All values come from the pages' rules."""
from grains import KEEP_PAN, KEEP_VOLUME, bank, child, lfo, play, release_part, set_register, sound, tone, wait
from harness import scenario
from sc_sounds import left_volumes

OLD = ("2.8.2",)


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


@scenario(versions=("2.6.8", "2.8.2"))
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


FAMILY = [sound([tone(), child(1, 100), child(2, 50), wait()], volume=80), sound([tone(), child(2, 90), wait()], volume=20),
          sound([tone(), wait()], volume=5)]
BASES = 80, 100 * 80 // 127, 90 * (100 * 80 // 127) // 127, 50 * 80 // 127


def relative(volume, base):
    return min(127, volume * base >> 10)


@scenario(versions=OLD)
def children_have_part_of_the_parents_volume(d):
    """A child's base volume is its grain's times the parent's; the game's volume reaches each as it came."""
    begin(d)
    b = d.bank(bank(*FAMILY))
    for first in 1024, 700, 100:
        h = play(d, b, 0, first)
        d.ticks()

        def started(volume, base, of):
            """What a child gets at its start from a parent with that volume and base volume."""
            return relative(volume * 1024 // base, of)
        head = relative(first, BASES[0])
        one = started(head, BASES[0], BASES[1])
        d.check(f"start with {first}", levels(d), [head, one, started(one, BASES[1], BASES[2]), started(head, BASES[0], BASES[3])])
        for volume in 1024, 512, 1700, 3000, 0, 90:
            d.cmd(0x1B, h, volume, 0)
            d.check(f"{volume}", levels(d), [relative(volume, x) for x in BASES])
        d.cmd(0x1B, h, -77, 0)
        d.check("-77", levels(d), [77] * 4)
        d.cmd(0x15, h)
        d.ticks(3)


@scenario(versions=OLD)
def children_hear_what_changes_nothing_for_the_first(d):
    """The volume goes to the children also if the first sound has it already."""
    begin(d)
    b = d.bank(bank(sound([tone(), child(1), wait()], volume=100), sound([tone(), wait()])))
    h = play(d, b, 0, 1000)
    d.ticks()
    d.check("start", levels(d), [97, 97 * 1024 // 100 * 100 >> 10])
    d.cmd(0x1B, h, 1010, KEEP_PAN)
    d.check("1010", levels(d), [98, 98])
    d.cmd(0x15, h)
    d.ticks(3)
    b = d.bank(bank(sound([set_register(0, 127), tone(), child(1, -1), wait()], volume=90), sound([tone(), wait()])))
    h = play(d, b, 0, 1000)
    d.ticks()
    first = 1000 * 90 >> 10
    d.check("start again", levels(d), [first, (first * 1024 // 90) * 90 >> 10])
    d.cmd(0x1B, h, 1000, KEEP_PAN)
    d.check("the same volume", levels(d), [first, first])


@scenario(versions=OLD)
def a_louder_parent(d):
    """A parent set above its record's volume starts louder children."""
    begin(d)
    b = d.bank(bank(sound([tone(), child(1, 100, delay=5), wait()], volume=50), sound([tone(), wait()])))
    h = play(d, b, 0)
    d.ticks(2)
    d.cmd(0x1B, h, -90, KEEP_PAN)
    d.ticks(5)
    d.check("volumes", levels(d), [90, (90 * 1024 // 50) * (100 * 50 // 127) >> 10])
    d.cmd(0x15, h)
    d.ticks(3)
    for base in 3, 1:       # the child's game volume is above 32767
        b = d.bank(bank(sound([tone(), child(1, 127, delay=5), wait()], volume=base), sound([tone(), wait()])))
        h = play(d, b, 0)
        d.ticks(2)
        d.cmd(0x1B, h, -127, KEEP_PAN)
        d.ticks(5)
        d.check(f"volumes, {base}", levels(d), [127, min(127, (127 * 1024 // base) * base >> 10)])
        d.cmd(0x15, h)
        d.ticks(3)


@scenario(versions=("2.6.8", "2.8.2"))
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


@scenario(versions=OLD)
def fades_of_a_family(d):
    """A ramp gives every member the volume of the first, at the asked speed."""
    begin(d)
    b = d.bank(bank(*FAMILY))
    h = play(d, b, 0)
    d.ticks()
    d.cmd(0x22, h, 0, 160, 2)
    seen = []
    for _ in range(162):
        d.ticks()
        seen.append(levels(d))
    d.check("fade", seen[1:], [[heard(max(0, 80 - t // 2))] * 4 for t in range(2, 163)])


@scenario(versions=("2.6.8", "2.8.2"))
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


@scenario(versions=("2.6.8", "2.8.2"))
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


@scenario(versions=OLD)
def narrow_pan_by_the_record(d):
    """Flag 4 of the record: the bounds are a sixth and five sixths of the record's volume."""
    d.start()
    for base in 127, 60, 7, 1:
        low = base // 6
        high = base - low
        for pan in 100, 300:
            b = d.bank(bank(sound([tone(pan=pan), wait()], volume=base, flags=4)))
            h = play(d, b, 0)
            d.ticks()
            for volume in sorted({1, low, low + 1, (low + high) // 2, high - 1, high, base} - {0}):
                d.cmd(0x1B, h, -volume, 0)
                got = d.voice(d.playing()[0])
                if volume >= high:
                    narrow = pan
                elif volume <= low:
                    narrow = 0
                elif pan <= 180:
                    narrow = pan * (volume - low) // (high - low)
                else:
                    narrow = 360 - (360 - pan) * (volume - low) // (high - low)
                plain = d.bank(bank(sound([tone(pan=narrow), wait()])))
                other = play(d, plain, 0)
                d.ticks()
                d.cmd(0x1B, other, -volume, 0)
                want = d.voice(d.playing()[1])
                d.check(f"volume {volume} of {base}, pan {pan}", (got["volume_left"], got["volume_right"]),
                        (want["volume_left"], want["volume_right"]))
                d.cmd(0x15, other)
                d.ticks(3)
            d.cmd(0x18)
            d.ticks(2)


@scenario(versions=("2.6.8", "2.8.2"))
def an_oscillator_takes_from_the_absolute_volume(d):
    """The oscillator's part is added to the sound's own volume, before the limit of 0 and 127."""
    begin(d)
    b = d.bank(bank(sound([lfo(0, 1, 2, 1024, 0, width=0), tone(), wait()], volume=60)))      # always at its lowest
    h = play(d, b, 0)
    d.ticks()
    for volume in -127, -100, 1024, -30:
        d.cmd(0x1B, h, volume, 0)
        d.check(f"{volume}", levels(d), [max(0, (60 if volume > 0 else -volume) - 60)])


@scenario(versions=("2.6.8", "2.8.2"))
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


@scenario(versions=("2.6.8", "2.8.2"))
def one_grain_is_at_full_volume(d):
    """Function 87 plays a tone at volume 127, not at the record's."""
    begin(d)
    b = d.bank(bank(sound([tone(), wait()], volume=40)))
    h = d.sim.call("snd989", 87, b, 0, 0)
    d.ticks()
    d.check("volume", levels(d), [127])
    d.cmd(0x1B, h, 1024, 0)
    d.check("set", levels(d), [40])


@scenario(versions=("2.6.8", "2.8.2"))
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
