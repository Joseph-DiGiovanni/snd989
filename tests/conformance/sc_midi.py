# SPDX-License-Identifier: MIT
"""Music: sequences, their time and events, groups of parts and their scripts (docs/spec/50-midi.md). The versions
from 3.1.3 on have none."""

import functools
import random

import harness
import makebank

scenario = functools.partial(harness.scenario, music=True)

TEMPO, PPQ = 342857, 480  # a delta time of 240 is about 41 ticks
LONG = 4000  # pulses: longer than any scenario here waits
KEY = 60

# ---- data: events with the pulses before them ----


def event(delta, *data):
    return makebank.pulses(delta) + bytes(data)


def on(delta=0, key=KEY, velocity=100, channel=0):
    return makebank.pulses(delta) + makebank.note_on(channel, key, velocity)


def off(delta=0, key=KEY, channel=0):
    return makebank.pulses(delta) + makebank.note_off(channel, key)


def control(delta, number, value, channel=0):
    return makebank.pulses(delta) + makebank.control(channel, number, value)


def program(number, channel=0, delta=0):
    return makebank.pulses(delta) + makebank.program_change(channel, number)


def bend(delta, value, channel=0):
    return makebank.pulses(delta) + makebank.bend(channel, value)


def tempo(delta, value):
    return makebank.pulses(delta) + makebank.tempo(value)


def script(*operations, delta=0):
    return makebank.pulses(delta) + makebank.script(*operations)


def end(delta=LONG):
    """The end of the track."""
    return makebank.pulses(delta) + makebank.end()


def tone(low=0, high=127, volume=100, pan=0, fine=0, up=12, center=-60, adsr2=0x1FC0):
    return makebank.tone(
        vol=volume, pan=pan, prio=50, center=center, fine=fine, bend_down=2, bend_up=up, adsr2=adsr2, low=low, high=high
    )


SLOW = 0x1FCD  # an ADSR2 whose release takes about 80 ticks
PROGRAMS = [
    makebank.program([tone()]),
    makebank.program([tone(0, 59, 90, 300), tone(48, 72, 70, 30, up=2), tone(60, 127, 50, 180, fine=40)]),
    makebank.program([tone(volume=60, pan=300, adsr2=SLOW)], 80, 90),
    makebank.program([]),
    makebank.program([tone(i, i) for i in range(40)]),
    makebank.program([tone(adsr2=SLOW)]),
]


def bank(
    parts,
    kind=5,
    records=None,
    programs=PROGRAMS,
    ident="BANK",
    number=0,
    uses=None,
    times=0,
    volume=127,
    pan=0,
    time=(TEMPO, PPQ),
    alone=False,
    begin=None,
):
    """A music bank. parts: event streams, or (event stream, kind in the handle word); records: (kind, times, part)
    of each sound instead of one; uses: the id of the bank with the instruments of each part; alone: the first part by itself
    instead of a group, and its events from `begin` on."""
    blocks = []
    for i, stream in enumerate(parts):
        stream, handle = stream if isinstance(stream, tuple) else (stream, 3)
        blocks.append(makebank.sequence(stream, uses[i] if uses else ident, ident if alone else 0, *time, handle << 24, begin))
    music = blocks[0] if alone else makebank.group(blocks, ident)
    records = [
        makebank.music_record(what, ident, volume, 1, pan, count, part)
        for what, count, part in records or [(kind, times, 0)]
    ]
    return makebank.music_bank(programs, records=records, id=ident, number=number, music=music)


# ---- playing ----


def play(d, data, index=0, volume=0x400, pan=-1, modifier=0, start=True):
    """Starts the driver, or unloads the bank of the last call, loads the bank and plays its sound."""
    if start:
        d.start()
    elif getattr(d, "at", 0):  # two banks of one name would share the music of the first
        d.cmd(0x15, d.h)
        d.ticks(100)  # so that no voice is still in its release when the bank goes
        d.cmd(6, d.at)
        d.ticks(2)
    d.at = d.bank(data)
    d.check("bank", d.at != 0, True)
    d.since = d.sim.tick
    d.h = d.cmd(0x11, d.at, index, volume, pan, modifier, 0)
    d.check("sound", d.handle(d.h))
    return d.h


def playing(d, expected=None, handle=None):
    d.check("playing", d.cmd(0x19, handle or d.h) != 0, expected)


def key_ons(d):
    """The tick, from the start of the sound, and the number of voices of each key-on."""
    return [
        (r.tick - d.since, r.value.bit_count())
        for r in d.sim.trace("set_switch")
        if r.register == "KON" and r.value and r.tick >= d.since
    ]


def ticks_of(d):
    return [tick for tick, _ in key_ons(d)]


def registers(d, count=6, expected=None):
    return d.check("registers", [d.cmd(0x28, d.h, i) for i in range(count)], expected)


def run_script(d, *operations, level=0, count=6, expected=None):
    """Runs operations in a new group whose registers are 0, and checks the registers."""
    d.start()
    d.cmd(0x27, level)
    clear = [x for i in range(16) for x in (0x13, i, 0)]
    play(d, bank([script(*clear) + script(*operations) + end()]), start=False)
    d.ticks(2)
    registers(d, count, expected)


# ---- time ----


@scenario()
def delta_times(d):
    """The example of the page: rounding up, the carry, and events that are pulled into the same tick."""
    deltas = [0, 240, 240, 240, 240, 1, 1, 1, 1, 1, 1]
    play(d, bank([b"".join(on(x, KEY + i) for i, x in enumerate(deltas)) + end()]))
    d.ticks(200)
    d.check("key ons", key_ons(d), [(1, 1), (43, 1), (84, 1), (125, 1), (166, 5), (167, 2)])


@scenario()
def first_delta_time(d):
    """A single sequence waits for its first delta time, whose rounding is forgotten."""
    play(d, bank([on(240) + on(240) + on(240) + end()], kind=4))
    d.ticks(140)
    d.check("key ons", ticks_of(d), [43, 85, 126])


@scenario()
def first_delta_time_of_a_part(d):
    """In a group the first byte of the events counts as 0."""
    play(d, bank([on(100) + on(240) + end()]))
    d.ticks(60)
    d.check("key ons", ticks_of(d), [1, 43])


@scenario(versions=harness.SINCE_293)
def first_delta_time_of_a_part_long(d):
    """Of a first delta time of two bytes the second is then an event without a status."""
    play(d, bank([on(240) + end()]))
    d.ticks(3)
    playing(d, False)


@scenario()
def many_delta_times(d):
    """Random delta times and tempos: the carry must be right over a long time."""
    r = random.Random(989)
    d.start()
    for number, (start, ppq) in enumerate(
        [(500000, 480), (342857, 480), (1000000, 96), (123457, 960), (600000, 25), (2000001, 48)]
    ):
        events = b""
        for i in range(150):
            if r.random() < 0.1:
                events += tempo(r.randrange(20), r.randrange(100000, 1500000))
            events += on(r.choice([0, 1, 1, 2, 3, r.randrange(ppq // 2), r.randrange(ppq)]), 30 + i % 60, 80)
            events += off(r.choice([0, 1, 5, ppq // 8]), 30 + i % 60)
        play(d, bank([events + end()], time=(start, ppq)), start=False)
        d.ticks(700)
        d.check(f"key ons {number}", key_ons(d))
        d.cmd(0x15, d.h)
        d.ticks(5)


@scenario()
def tempo_event(d):
    """The delta time right after a tempo event uses the new tempo."""
    play(d, bank([on() + tempo(48, 2 * TEMPO) + on(48, 61) + on(48, 62) + tempo(0, TEMPO // 2) + on(48, 63) + end()]))
    d.ticks(80)
    d.check("key ons", ticks_of(d))


@scenario()
def slow_tempo(d):
    """The slowest tempo a sequence can hold."""
    play(d, bank([on() + on(1, 61) + on(3, 62) + end()], time=(0xFFFFFF, 480)))
    d.ticks(60)
    d.check("key ons", ticks_of(d))


@scenario()
def wrapped_wait(d):
    """A wait of 2^32 microseconds times pulses or more wraps around."""
    play(d, bank([on() + on(9000, 61) + end()], time=(500000, 480)))
    d.ticks(150)
    d.check("key ons", ticks_of(d), [1, 104])


@scenario()
def long_delta_time(d):
    """A delta time of five bytes, the first ones empty."""
    play(d, bank([on() + b"\x80\x80\x80\x80\x30" + bytes([0x90, 61, 90]) + end()]))
    d.ticks(20)
    d.check("key ons", ticks_of(d), [1, 10])


# ---- the end of the track ----


@scenario()
def repeats(d):
    """The number of times a single sequence plays."""
    d.start()
    for times, plays in ((1, 1), (2, 2), (3, 3), (5, 5)):
        play(d, bank([on(24) + off(24) + end(0)], kind=4, times=times), start=False)
        d.ticks(100)
        d.check(f"played for {times}", len(key_ons(d)), plays)
        playing(d, False)


@scenario()
def repeats_as_a_byte(d):
    """128 is a number of times; 0 and 129 to 255 are without end."""
    d.start()
    for times, ends in ((128, True), (129, False), (255, False), (0, False)):
        play(d, bank([on(12) + off(0) + end(0)], kind=4, times=times), start=False)
        d.ticks(300)
        d.check(f"plays of {times}", len(key_ons(d)))
        playing(d, not ends)
        d.cmd(0x15, d.h)
        d.ticks(2)


@scenario()
def repeat_keeps_state(d):
    """At the rewind programs, volumes, pans, bends, tempo and sounding notes stay."""
    track = (
        on(24)
        + on(24, 72)
        + program(1)
        + control(0, 7, 50)
        + control(0, 10, 0)
        + bend(0, 0)
        + tempo(0, TEMPO // 2)
        + off(24, 72)
        + end(24)
    )
    play(d, bank([track], kind=4, times=3))
    d.ticks(60)
    d.check("key ons", key_ons(d))
    playing(d, False)


@scenario()
def part_repeats(d):
    """A part goes on without end, whatever the record says."""
    play(d, bank([on() + off(24) + end(24)], times=1))
    d.ticks(100)
    d.check("key ons", ticks_of(d))
    playing(d, True)


# ---- events ----


@scenario()
def note_off_forms(d):
    """Status 0x80, 0x90 with velocity 0 and 0xD0 with one data byte; with a running status."""
    events = on() + off(24) + on(24) + event(24, 0x80, KEY, 64) + on(24) + event(24, 0x90, KEY, 0)
    events += (
        on(24)
        + makebank.pulses(24)
        + bytes([62, 90])
        + makebank.pulses(24)
        + bytes([KEY, 0])
        + off(24, 62)
        + on(0, 65)
        + on(0, 67)
        + off(24, 65)
        + makebank.pulses(24)
        + bytes([67])
    )
    play(d, bank([events + end()]))
    for _ in range(14):
        d.ticks(4)
        d.check("voices", d.playing())


@scenario()
def note_off_takes_all_of_a_key(d):
    """One note off for two notes of the same key and channel, not for other channels or keys."""
    play(d, bank([on() + on(12) + on(12, channel=1) + on(12, 61) + off(24) + end()]))
    d.ticks(9)
    d.check("before", len(d.playing()), 4)
    d.ticks(10)
    d.check("after", len(d.playing()), 2)


@scenario()
def ignored_controllers(d):
    """Controllers without an effect: modulation, expression, parameters, all notes off and so on."""
    play(
        d, bank([on() + b"".join(control(1, n, 5) for n in range(1, 128) if n not in (7, 10, 64)) + on(1, 61) + end()])
    )
    d.ticks(40)
    d.check("voices", len(d.playing()), 2)
    playing(d, True)


@scenario(versions=harness.SINCE_293)
def unknown_events(d):
    """What ends the sequence, and the system-exclusive event that is only passed over."""
    d.start()
    for name, data, goes_on in (
        ("A0", [0xA0, 60, 1], False),
        ("F1", [0xF1, 1], False),
        ("FE", [0xFE], False),
        ("text", [0xFF, 1, 1, 65], False),
        ("key", [0xFF, 0x59, 2, 0, 0], False),
        ("exclusive", [0xF0, 1, 2, 3, 0xF7], True),
        ("empty exclusive", [0xF0, 0xF7], True),
    ):
        play(d, bank([on() + event(12, *data) + on(12, 61) + end()]), start=False)
        d.ticks(12)
        d.check(name, len(key_ons(d)), 2 if goes_on else 1)
        playing(d, goes_on)
        d.cmd(0x15, d.h)
        d.ticks(3)


@scenario()
def instruments(d):
    """Key ranges, several tones for a key, programs without tones and programs that do not exist."""
    events = b"".join(
        program(p) + on(0, k) + off(24, k)
        for p, k in (
            (0, 0),
            (0, 127),
            (1, 47),
            (1, 48),
            (1, 59),
            (1, 60),
            (1, 72),
            (1, 73),
            (2, 60),
            (3, 60),
            (6, 60),
            (120, 60),
            (0, 60),
        )
    )
    play(d, bank([events + end()]))
    d.ticks(70)
    d.check("voices", [n for _, n in key_ons(d)], [1, 1, 1, 2, 2, 2, 2, 1, 1, 1])


@scenario()
def tones_looked_at(d):
    """Only the first 32 tones of a program are looked at."""
    play(d, bank([program(4) + b"".join(on(12, k) for k in (0, 31, 32, 39)) + end()]))
    d.ticks(30)
    d.check("key ons", len(key_ons(d)), 2)


@scenario()
def program_change(d):
    """A program change counts for later notes only, and for its channel."""
    play(d, bank([on() + program(2) + on(12) + on(12, channel=1) + program(0, 1) + program(1, 0) + on(12) + end()]))
    d.ticks(20)
    d.check("voices", [d.voice(n) for n in d.playing()])


@scenario()
def bank_select(d):
    """Controller 0 takes the instruments of the loaded bank with that number."""
    d.start()
    other = d.bank(
        bank([end()], ident="MORE", number=7, programs=[makebank.program([tone(volume=30, center=-72)], 100)])
    )
    d.check("other bank", other != 0, True)
    play(d, bank([on() + control(12, 0, 7) + on(12) + control(12, 0, 0) + on(12) + end()]), start=False)
    d.ticks(30)
    d.check("voices", [d.voice(n) for n in d.playing()])


@scenario()
def bank_select_missing(d):
    """No bank with that number: the sequence ends."""
    play(d, bank([on() + control(12, 0, 9) + on(12) + end()]))
    d.ticks(20)
    playing(d, False)


# ---- volume, pan, pitch ----


@scenario()
def velocities(d):
    """Every seventh velocity with several channel volumes."""
    d.start()
    d.cmd(0xB, 1)
    events = b""
    for level in (127, 100, 64, 1):
        events += control(0, 7, level) + b"".join(on(2, KEY, v) + off(2) for v in range(1, 128, 7))
    play(d, bank([program(2) + events + end()], volume=113), start=False, volume=900)
    d.ticks(80)


@scenario()
def level_in_mono(d):
    """The order of the divisions."""
    d.start()
    d.cmd(0xB, 1)
    play(d, bank([program(2) + control(0, 7, 90) + on(velocity=77) + end()], volume=113), start=False, volume=700)
    d.ticks(3)
    if d.version < "3.1.3":
        factor, full = (256, 0x7F00) if d.version < "2.9.3" else (258, 0x7FFE)
        level = 77 * 90 // 127 * factor * 60 // 127 * 80 // 127 * (700 * 113 >> 10) // 127
        level = level * level // full >> 1
    else:                       # each volume is squared by itself
        a, b, c, e = (x * x // 127 for x in (77 * 90 // 127, 60, 80, 700 * 113 >> 10))
        level = 258 * a * b // 127 * c // 127 * e // 127 >> 1
    v = d.voice(d.playing()[0])
    d.check("volume", (v["volume_left"], v["volume_right"]), (level, level))


@scenario()
def silent_note(d):
    """Volume 0 still takes a voice."""
    play(d, bank([control(0, 7, 0) + on() + end()]))
    d.ticks(3)
    d.check("voices", [d.voice(n) for n in d.playing()])
    d.check("key ons", ticks_of(d), [1])


@scenario()
def channel_pans(d):
    """Controller 10 at all values."""
    play(d, bank([b"".join(control(2, 10, v) + on(0) + off(2) for v in range(128)) + end()]))
    d.ticks(110)


@scenario()
def pans_add_up(d):
    """Sound, channel, program and tone, past the full circle."""
    d.start()
    for angle in (0, 45, 90, 179, 180, 270, 359, 400, 720, -1, -2, -90):
        play(
            d,
            bank(
                [program(2) + control(0, 10, 0) + on() + control(12, 10, 127) + program(1) + on(0, 65) + end()], pan=200
            ),
            start=False,
            pan=angle,
        )
        d.ticks(8)
        d.check(f"voices at {angle}", [d.voice(n) for n in d.playing()])
        d.cmd(0x15, d.h)
        d.ticks(60)


@scenario()
def controllers_wait_for_notes(d):
    """Volume and pan do not touch notes that sound, until the volume of the sound is set."""
    play(d, bank([on() + control(24, 7, 40) + control(0, 10, 100) + on(0, 62) + end()]))
    d.ticks(4)
    before = d.voice(0)
    d.ticks(6)
    d.check("unchanged", d.voice(0) == before, True)
    d.cmd(0x1B, d.h, 0x7FFFFFFF, -2)
    d.ticks(1)
    d.check("changed", d.voice(0) == before, False)
    d.check("voices", [d.voice(n) for n in d.playing()])


@scenario()
def bends(d):
    """Bends of sounding and later notes, with different ranges down and up."""
    values = [0, 1, 4096, 8191, 8192, 8193, 12288, 16382, 16383]
    play(
        d,
        bank(
            [
                on()
                + b"".join(bend(6, v) for v in values)
                + on(6, 62)
                + bend(6, 3000, 1)
                + on(0, 64, channel=1)
                + program(1)
                + on(6, 48)
                + bend(6, 9999)
                + end()
            ],
        ),
        modifier=37,
    )
    d.ticks(60)
    d.check("voices", [d.voice(n) for n in d.playing()])


@scenario()
def bend_reaches_released_notes(d):
    """A note in its release still follows bends and volumes."""
    play(d, bank([program(5) + on() + off(24) + bend(6, 0) + bend(6, 16383) + end()]))
    d.ticks(9)
    d.check("phase", d.voice(0)["phase"])
    d.cmd(0x1B, d.h, 0x200, 90)
    d.cmd(0x20, d.h, 300)
    d.ticks(2)
    d.check("voice", d.voice(0))
    d.ticks(100)


# ---- sustain ----


@scenario()
def sustain(d):
    """Held notes, notes whose key is still down, and the other channels."""
    play(
        d,
        bank(
            [
                control(0, 64, 64)
                + on()
                + on(0, 62)
                + on(0, 64, channel=1)
                + off(24)
                + off(0, 64, 1)
                + control(24, 64, 63)
                + off(24, 62)
                + end()
            ]
        ),
    )
    for expected in (3, 2, 1, 0):
        d.ticks(5 if expected < 3 else 2)
        d.check("voices", len(d.playing()), expected)


@scenario()
def sustain_same_key(d):
    """A key played again while the pedal holds it gets a second voice; both go with the pedal."""
    play(
        d,
        bank(
            [
                control(0, 64, 127)
                + on()
                + off(12)
                + on(12)
                + control(12, 64, 100)
                + off(12)
                + control(12, 64, 0)
                + end()
            ]
        ),
    )
    d.ticks(10)
    d.check("held", len(d.playing()), 2)
    d.ticks(8)
    d.check("released", len(d.playing()), 0)


# ---- starting ----


@scenario()
def start_values(d):
    """Volume, pan and pitch modifier of the play command, for a group and a single sequence."""
    d.start()
    for kind in (4, 5):
        for volume, pan, modifier in (
            (0x400, -1, 0),
            (0x7FFFFFFF, -2, 0),
            (0x200, 90, 100),
            (0x800, 0, -1000),
            (0, 0, 0),
            (5000, 359, 32767),
        ):
            play(
                d,
                bank([on() + end()], kind=kind, volume=100, pan=45),
                start=False,
                volume=volume,
                pan=pan,
                modifier=modifier,
            )
            d.ticks(2)
            d.check("voice", [d.voice(n) for n in d.playing()])
            d.cmd(0x15, d.h)
            d.ticks(3)


@scenario()
def part_as_sequence(d):
    """A sound of kind 4 can name a part of a group; a part that is not there gives 0."""
    parts = [on() + end(), on() + on(0, 64) + end()]
    play(d, bank(parts, records=[(5, 0, 0), (4, 1, 0), (4, 1, 1), (4, 1, 2)]), index=2)
    d.ticks(3)
    d.check("voices", len(d.playing()), 2)
    d.check("no such part", d.cmd(0x11, d.at, 3, 0x400, 0, 0, 0), 0)
    d.check("part 0", d.handle(d.cmd(0x11, d.at, 1, 0x400, 0, 0, 0)))
    d.check("the group", d.handle(d.cmd(0x11, d.at, 0, 0x400, 0, 0, 0)))
    d.ticks(3)
    d.check("voices", len(d.playing()), 4)


@scenario()
def single_block(d):
    """Music that is one sequence block and no group."""
    play(d, bank([on(24) + end(24)], kind=4, times=1, alone=True))
    d.ticks(20)
    d.check("key ons", ticks_of(d), [6])
    playing(d, False)


@scenario()
def single_block_without_room(d):
    """The events of a sequence without a group may begin at 0x28, where a part has its handle word."""
    play(d, bank([b"".join(program(1, channel) for channel in range(8)) + on(24) + end(24)], kind=4, times=1, alone=True, begin=0x28))
    d.ticks(20)
    d.check("key ons", ticks_of(d), [6])
    playing(d, False)


@scenario()
def many_sequences(d):
    """32 single sequences play at once; the next gives -1."""
    d.start()
    at = d.bank(bank([end()], kind=4))
    got = [d.cmd(0x11, at, 0, 0x400, 0, 0, 0) for _ in range(34)]
    d.check("sounds", [d.handle(h) for h in got])
    d.check("the last", got[32:], [-1, -1])
    d.cmd(0x15, got[5])
    d.check("a free place", d.cmd(0x11, at, 0, 0x400, 0, 0, 0) not in (0, -1), True)


@scenario()
def many_groups(d):
    """4 groups play at once, each bank's only once; the next gives 0."""
    d.start()
    banks = [d.bank(bank([on(0, 50 + i) + end()], ident=f"BNK{i}")) for i in range(5)]
    got = [d.cmd(0x11, at, 0, 0x400, 0, 0, 0) for at in banks]
    d.check("sounds", [d.handle(h) for h in got])
    d.check("the fifth", got[4], 0)
    d.check("again", d.cmd(0x11, banks[1], 0, 0x400, 0, 0, 0), 0)
    d.ticks(3)
    d.cmd(0x15, got[1])
    d.check("in the free place", d.handle(d.cmd(0x11, banks[4], 0, 0x400, 0, 0, 0)))
    d.ticks(3)
    d.check("voices", len(d.playing()), 4)


@scenario()
def missing_instruments(d):
    """The bank with the instruments is not loaded: a single sequence gives 0, a group a handle and an early end."""
    play(d, bank([on() + end()], records=[(5, 0, 0), (4, 1, 0)], uses=["NONE"]))
    d.check("single", d.cmd(0x11, d.at, 1, 0x400, 0, 0, 0), 0)
    playing(d, True)
    d.ticks(2)
    playing(d, False)


@scenario()
def missing_instruments_of_a_part(d):
    """A part without instruments does not start, and the part that goes to it ends all the same."""
    play(
        d,
        bank(
            [on() + script(0x12, 1) + on(24, 62) + script(0x11, 1, delta=24) + end(), on() + end()],
            uses=["BANK", "NONE"],
        ),
    )
    d.ticks(8)
    playing(d, True)
    d.ticks(6)
    playing(d, False)
    d.check("key ons", len(key_ons(d)), 2)


# ---- control ----


@scenario()
def set_volume_and_pan(d):
    """Command 0x1B on a group and a single sequence."""
    d.start()
    for kind in (5, 4):
        play(
            d,
            bank(
                [program(1) + on() + control(0, 7, 90) + program(2) + on(0, 65) + end()], kind=kind, volume=110, pan=20
            ),
            start=False,
        )
        d.ticks(2)
        for volume, pan in (
            (0x200, 90),
            (0x7FFFFFFF, 180),
            (-50, -2),
            (-300, -1),
            (0x400, 359),
            (0x2000, 10),
            (0, 0),
            (0x400, 0),
        ):
            d.cmd(0x1B, d.h, volume, pan)
            d.ticks(1)
            d.check(f"voices at {volume}, {pan}", [d.voice(n) for n in d.playing()])
        d.cmd(0x15, d.h)
        d.ticks(80)


@scenario()
def set_pitch_modifier(d):
    """Command 0x20 on sounding and later notes."""
    d.start()
    for kind in (5, 4):
        play(d, bank([bend(0, 2000) + on() + on(48, 65) + end()], kind=kind), start=False)
        d.ticks(2)
        for modifier in (128, -300, 0, 1524):
            d.cmd(0x20, d.h, modifier)
            d.ticks(1)
        d.ticks(12)
        d.check("voices", [d.voice(n) for n in d.playing()])
        d.cmd(0x15, d.h)
        d.ticks(3)


@scenario()
def note_and_bend_commands(d):
    """Commands 0x1D to 0x1F do nothing to music."""
    play(d, bank([on() + end()]))
    d.ticks(2)
    d.check("note", d.cmd(0x1D, d.h), 0)
    d.cmd(0x1E, d.h, 70 << 7)
    d.cmd(0x1F, d.h, 20000)
    d.ticks(2)
    d.check("voice", d.voice(0))


@scenario()
def volume_stays_with_the_group(d):
    """Parts started later have the volume, pan and pitch modifier set before."""
    play(
        d,
        bank(
            [on() + script(0x11, 1, delta=48) + end(), on(0, 64) + script(0x12, 2, delta=48) + end(), on(0, 67) + end()]
        ),
        volume=0x300,
        pan=30,
    )
    d.ticks(4)
    d.cmd(0x1B, d.h, 0x180, 270)
    d.cmd(0x20, d.h, -200)
    d.ticks(30)
    d.check("voices", [d.voice(n) for n in d.playing()])


@scenario()
def pause(d):
    """The clock stands still, the envelopes do not, and changes during the pause count afterwards."""
    play(d, bank([program(5) + on() + on(48, 62) + off(48, 60) + end(), end()]))
    d.ticks(4)
    d.cmd(0x13, d.h)
    d.check("paused", [d.voice(n) for n in d.playing()])
    d.ticks(50)
    d.cmd(0x1B, d.h, 0x200, 90)
    d.cmd(0x20, d.h, 256)
    d.check("still paused", [d.voice(n) for n in d.playing()])
    playing(d, True)
    d.cmd(0x14, d.h)
    d.check("again", [d.voice(n) for n in d.playing()])
    d.ticks(30)
    d.check("key ons", ticks_of(d), [1, 60])


@scenario()
def pause_before_the_first_tick(d):
    """Nothing of the music happens before it goes on."""
    d.start()
    at = d.bank(bank([on() + end()]))
    d.since = d.sim.tick
    h, _ = d.batch((0x11, at, 0, 0x400, 0, 0, 0), (0x16, 2))
    d.ticks(20)
    d.check("key ons", key_ons(d), [])
    d.cmd(0x14, h)
    d.ticks(3)
    d.check("key ons", ticks_of(d))


@scenario()
def stop(d):
    """Notes go into their release; those of a paused sound are cut."""
    d.start()
    for paused in (False, True):
        play(d, bank([program(5) + script(0x12, 1) + on() + end(), program(5) + on(0, 64) + end()]), start=False)
        d.ticks(3)
        if paused:
            d.cmd(0x13, d.h)
            d.ticks(2)
        d.cmd(0x15, d.h)
        playing(d, False)
        d.ticks(2)
        d.check("voices", [d.voice(n)["phase"] for n in d.playing()])
        d.ticks(100)


@scenario()
def volume_ramp(d):
    """A ramp of a single sequence reaches its goal; of a group it goes to 0 whatever the goal."""
    d.start()
    for kind in (4, 5):
        play(d, bank([on() + on(480, 64) + end()], kind=kind), start=False)
        d.ticks(2)
        d.cmd(0x22, d.h, 0x200, 24, 0)
        d.ticks(120)
        v = d.check(f"kind {kind}", d.voice(0))
        d.check("silent", v["volume_left"] == 0, kind == 5)
        d.cmd(0x15, d.h)
        d.ticks(3)


@scenario()
def pan_ramp(d):
    """A pan ramp of a group moves its parts."""
    play(d, bank([on() + end()]), pan=0)
    d.ticks(2)
    d.cmd(0x23, d.h, 90, 1, 30, 0)
    d.ticks(40)
    d.check("voice", d.voice(0))


# ---- the level and the registers ----


@scenario()
def level_command(d):
    """Commands 0x26 and 0x27, and that the level outlives the sounds."""
    d.start()
    d.check("at the start", d.cmd(0x26), 0)
    for value, kept in ((5, 5), (127, 127), (128, 127), (500, 127), (-1, 0), (0x7FFFFFFF, 127), (77, 77)):
        d.cmd(0x27, value)
        d.check(f"level {value}", d.cmd(0x26), kept)
    play(d, bank([on() + end()]), start=False)
    d.cmd(0x15, d.h)
    d.check("later", d.cmd(0x26), 77)


@scenario()
def register_commands(d):
    """Commands 0x28 and 0x29 with their limits, and handles that are not of a group."""
    play(d, bank([script(*[x for i in range(16) for x in (0x13, i, 0)]) + end()], records=[(5, 0, 0), (4, 0, 0)]))
    d.ticks(2)
    for index, value, kept in ((0, 1, 1), (15, 127, 127), (3, 200, 127), (4, -1, 0), (5, 0x10005, 5), (6, 0x18000, 0)):
        d.cmd(0x29, d.h, index, value)
        d.check(f"register {index}", d.cmd(0x28, d.h, index), kept)
    registers(d, 16, [1, 0, 0, 127, 0, 5] + [0] * 9 + [127])
    single = d.cmd(0x11, d.at, 1, 0x400, 0, 0, 0)
    d.cmd(0x29, single, 0, 9)
    d.check("of a single sequence", d.cmd(0x28, single, 0), 0)
    d.cmd(0x29, 0, 0, 9)
    d.check("of nothing", d.cmd(0x28, 0, 0), 0)
    d.cmd(0x15, d.h)
    d.cmd(0x29, d.h, 0, 9)
    d.check("of a stopped group", d.cmd(0x28, d.h, 0), 0)


@scenario()
def registers_stay(d):
    """A new group in the same place finds the registers of the last."""
    play(d, bank([end()]))
    d.check("at first", d.cmd(0x28, d.h, 2), 0)
    d.cmd(0x29, d.h, 2, 33)
    d.cmd(0x15, d.h)
    d.ticks(2)
    d.h = d.cmd(0x11, d.at, 0, 0x400, 0, 0, 0)
    d.check("afterwards", d.cmd(0x28, d.h, 2), 33)


@scenario(versions=("2.9.8", "3.0.0", "3.0.1", "3.1.7m"))
def register_out_of_range(d):
    """PAL's command 0x29 leaves everything alone above register 15."""
    play(
        d,
        bank(
            [
                script(*[x for i in range(16) for x in (0x13, i, 0)])
                + script(0x0B, 0, 0x13, 0, 7, 0xF7)
                + script(0x0C, 0, delta=48)
                + end()
            ]
        ),
    )
    d.ticks(2)
    for index in (16, 17, 18, 19, 100, -1):
        d.cmd(0x29, d.h, index, 5)
    d.ticks(12)
    registers(d, 16, [7] + [0] * 15)


@scenario(versions=("2.9.8", "3.0.0", "3.0.1", "3.1.7m"))
def newer_register_commands(d):
    """PAL's commands 0x5D to 0x5F on a group."""
    play(d, bank([end()]))
    d.cmd(0x5F, d.h, bytes(range(16)))
    registers(d, 16, list(range(16)))
    d.cmd(0x5E, d.h, 7, 99)
    d.check("register 7", (d.cmd(0x5D, d.h, 7), d.cmd(0x28, d.h, 7)), (99, 99))


# ---- scripts ----


@scenario()
def level_tests(d):
    """Operations 0x00 to 0x02 around the level; 0x01 is true one below it."""
    d.start()
    d.cmd(0x27, 5)
    ops = []
    for r, (code, v) in enumerate([(0, 4), (0, 5), (0, 6), (1, 4), (1, 5), (1, 6), (2, 4), (2, 5), (2, 6)]):
        ops += [0x13, r, 0, code, v, 0x13, r, 1]
    play(d, bank([script(*ops) + end()]), start=False)
    d.ticks(2)
    registers(d, 9, [1, 0, 0, 1, 0, 0, 0, 0, 1])


@scenario()
def register_tests(d):
    """Operations 0x06, 0x07 and 0x16 around the value."""
    d.start()
    ops = [0x13, 15, 5]
    for r, (code, v) in enumerate([(6, 4), (6, 5), (6, 6), (7, 4), (7, 5), (7, 6), (0x16, 4), (0x16, 5), (0x16, 6)]):
        ops += [0x13, r, 0, code, 15, v, 0x13, r, 1]
    play(d, bank([script(*ops) + end()]), start=False)
    d.ticks(2)
    registers(d, 9, [0, 0, 1, 1, 0, 0, 0, 1, 0])


@scenario()
def register_arithmetic(d):
    """Operations 0x13 to 0x15 stop at 0 and 127."""
    run_script(
        d,
        0x13,
        0,
        126,
        0x14,
        0,
        0x14,
        0,
        0x14,
        0,
        0x15,
        1,
        0x13,
        2,
        1,
        0x15,
        2,
        0x15,
        2,
        0x14,
        3,
        0x14,
        3,
        0x13,
        15,
        9,
        0x15,
        15,
        count=16,
        expected=[127, 0, 0, 2] + [0] * 11 + [8],
    )


@scenario()
def blocks(d):
    """Operations 0x04 and 0x05 after tests that hold and fail."""
    run_script(
        d,
        0,
        9,
        4,
        0x14,
        0,
        0x14,
        0,
        5,
        0x14,
        1,
        2,
        9,
        4,
        0x14,
        2,
        0x14,
        2,
        5,
        0x14,
        3,
        level=5,
        expected=[0, 1, 2, 1, 0, 0],
    )


@scenario()
def blocks_do_not_nest(d):
    """The first end of a block ends the skipping; an end without a block does nothing, not even use up a skip."""
    run_script(
        d,
        0,
        9,
        4,
        0x14,
        0,
        4,
        0x14,
        1,
        5,
        0x14,
        2,
        5,
        0x14,
        3,
        0,
        9,
        5,
        0x14,
        4,
        0x14,
        5,
        level=5,
        expected=[0, 0, 1, 1, 0, 1],
    )


@scenario()
def test_after_a_failed_test(d):
    """A failed test skips a test that follows it, so the operation after both is done."""
    run_script(d, 0, 9, 0, 9, 0x14, 0, 2, 9, 0, 9, 0x14, 1, 0, 9, 2, 9, 0x14, 2, level=5, expected=[1, 0, 1, 0, 0, 0])


@scenario()
def skipped_operations(d):
    """Each operation is passed over with its arguments, whose values are also those of operations."""
    d.start()
    d.cmd(0x27, 5)
    d.h = 0
    skipped = [
        [0, 0x14],
        [1, 0x14],
        [2, 0x14],
        [3, 0],
        [6, 0x14, 0],
        [7, 0x14, 0],
        [0x0C, 0x14],
        [0x0D, 0x14],
        [0x0E, 0x14],
        [0x0F, 1, 0x14, 0x14, 0x14, 0x14, 0xF7],
        [0x10, 0x14],
        [0x11, 0x14],
        [0x12, 0x14],
        [0x13, 0, 0x14],
        [0x14, 0],
        [0x15, 0],
        [0x16, 0x14, 0x14],
    ]
    ops = [0x13, 0, 50]
    for operation in skipped:
        ops += [0, 9, *operation, 0x14, 1]
    clear = [x for i in range(16) for x in (0x13, i, 0)]
    play(d, bank([script(*clear) + script(*ops) + end()]), start=False)
    d.ticks(2)
    registers(d, 6, [50, len(skipped), 0, 0, 0, 0])
    playing(d, True)


@scenario()
def unknown_operations(d):
    """They take one byte and do not use up a skip."""
    run_script(
        d,
        8,
        0x14,
        0,
        9,
        0x0A,
        0x17,
        0x80,
        0x14,
        0,
        0,
        9,
        8,
        0x42,
        0x14,
        1,
        0x14,
        2,
        level=5,
        expected=[2, 0, 1, 0, 0, 0],
    )


@scenario()
def macros(d):
    """Macros run where they are called, call others, are replaced, and keep their skipping to themselves."""
    run_script(
        d,
        0x0B,
        0,
        0x14,
        0,
        0xF7,
        0x0B,
        1,
        0x0C,
        0,
        0x0C,
        0,
        0,
        9,
        0xF7,
        0x14,
        1,
        0x0C,
        1,
        0x14,
        2,
        0x0C,
        1,
        0x0B,
        0,
        0x14,
        3,
        0x14,
        3,
        0xF7,
        0x0C,
        1,
        level=5,
        expected=[4, 1, 1, 4, 0, 0],
    )


@scenario()
def macro_defined_while_skipping(d):
    """A definition is never skipped, and the operation after it still is."""
    run_script(
        d,
        0,
        9,
        0x0B,
        15,
        0x14,
        0,
        0xF7,
        0x14,
        1,
        0x0C,
        15,
        0,
        9,
        4,
        0x0B,
        14,
        0x14,
        2,
        0xF7,
        5,
        0x0C,
        14,
        level=5,
        expected=[1, 0, 1, 0, 0, 0],
    )


@scenario()
def macro_of_another_part(d):
    """Macros and filters belong to the group."""
    play(
        d,
        bank(
            [
                script(0x0B, 3, 0x12, 2, 0xF7, 0x0F, 2, 0, 1, 1, 2, 0xF7, 0x11, 1) + end(),
                script(0x0C, 3) + script(0x10, 2) + on() + on(channel=1) + end(),
                on(12, 70) + end(),
            ]
        ),
    )
    d.ticks(6)
    d.check("key ons", key_ons(d))


@scenario()
def macro_ends_the_part(d):
    """What follows a macro that leaves the part is dropped."""
    play(
        d,
        bank(
            [
                script(0x13, 0, 0, 0x0B, 0, 0x11, 1, 0x14, 0, 0xF7, 0x0B, 1, 0x0C, 0, 0x14, 0, 0xF7, 0x0C, 1, 0x14, 0)
                + on()
                + end(),
                on(0, 72) + end(),
            ]
        ),
    )
    d.ticks(4)
    registers(d, 1, [0])
    d.check("key ons", key_ons(d), [(1, 1)])


@scenario()
def go_to_a_part(d):
    """0x11: the old part's notes are released and the new part begins in the same tick."""
    play(d, bank([program(5) + on() + script(0x11, 1, delta=24) + on() + end(), on(0, 64) + on(24, 67) + end()]))
    d.ticks(6)
    d.check("phases", [d.voice(n)["phase"] for n in d.playing()])
    d.ticks(10)
    d.check("key ons", ticks_of(d), [1, 6, 11])


@scenario()
def go_by_register(d):
    """0x0D and 0x0E take the register's value less 1."""
    play(
        d,
        bank(
            [
                script(0x13, 1, 3, 0x0E, 1, 0x13, 1, 2, 0x0D, 1, 0x14, 1) + end(),
                on(0, 64) + end(),
                on(0, 67) + on(0, 72) + end(),
            ]
        ),
    )
    d.ticks(3)
    d.check("key ons", key_ons(d), [(1, 3)])
    d.check("register", d.cmd(0x28, d.h, 1), 2)


@scenario()
def start_a_playing_part(d):
    """0x12 on a part that plays leaves it alone; after it has ended it starts anew, with a fresh state."""
    child = on(0, 64) + control(0, 7, 30) + program(1) + bend(0, 0) + on(12, 65) + script(0x03, 1, delta=60)
    play(
        d, bank([script(0x12, 1) + on() + b"".join(script(0x12, 1, delta=24) for _ in range(8)) + end(), child + end()])
    )
    d.ticks(60)
    d.check("key ons", key_ons(d))


@scenario()
def stop_a_part(d):
    """0x03 on another part, on one that does not play, and followed by a new start in the same script."""
    play(
        d,
        bank(
            [
                script(0x12, 1)
                + script(0x03, 2)
                + script(0x03, 1, 0x12, 1, delta=24)
                + script(0x03, 1, delta=60)
                + end(),
                on(0, 64) + on(48, 65) + end(),
                end(),
            ]
        ),
    )
    d.ticks(30)
    d.check("key ons", ticks_of(d), [1, 6, 15])
    d.check("voices", d.playing(), [])
    playing(d, True)


@scenario()
def a_part_does_not_restart_itself(d):
    """0x11 and 0x0D to the running part end it."""
    d.start()
    for operations in ((0x11, 0), (0x13, 0, 1, 0x0D, 0)):
        play(d, bank([on() + script(*operations, delta=24) + on(24) + end()]), start=False)
        d.ticks(20)
        d.check("key ons", ticks_of(d), [1])
        playing(d, False)


@scenario()
def parts_from_beginning(d):
    """Parts that go around in a circle, as music with a variable order does."""
    d.start()
    d.cmd(0x27, 1)
    play(
        d,
        bank(
            [
                script(0x11, 1) + end(),
                on(0, 60) + off(12) + script(2, 1, 0x11, 3, 0x11, 2, delta=12) + end(),
                on(0, 64) + off(12, 64) + script(0x11, 1, delta=12) + end(),
                on(0, 72) + off(12, 72) + script(0x11, 2, delta=12) + end(),
            ]
        ),
        start=False,
    )
    d.ticks(40)
    d.cmd(0x27, 0)
    d.ticks(40)
    d.check("key ons", ticks_of(d))


@scenario()
def end_of_a_group(d):
    """The group ends with its last part: in the same tick if this is part 0 from its first start, else a tick later."""
    d.start()
    for parts, last in (
        ([on() + script(0x03, 0, delta=24) + end()], 6),
        ([script(0x11, 1) + end(), on() + script(0x03, 1, delta=24) + end()], 7),
    ):
        play(d, bank(parts), start=False)
        d.ticks(last - 1)
        playing(d, True)
        d.ticks(1)
        playing(d, False)
        d.ticks(5)


@scenario()
def silent_part(d):
    """A part of kind 0 is not played, and keeps the group from ending."""
    play(d, bank([on() + script(0x11, 1, delta=12) + end(), (bytes([0, 0xFF, 0x2F, 0]), 0)]))
    d.ticks(200)
    playing(d, True)
    d.cmd(0x13, d.h)
    d.cmd(0x14, d.h)
    d.cmd(0x1B, d.h, 0x100, 5)
    playing(d, True)
    d.cmd(0x15, d.h)
    playing(d, False)


@scenario()
def silent_part_left(d):
    """Another part can stop a silent one."""
    play(d, bank([script(0x12, 1) + script(0x03, 1, 0x03, 0, delta=48) + end(), (bytes([0, 0xFF, 0x2F, 0]), 0)]))
    d.ticks(5)
    playing(d, True)
    d.ticks(10)
    playing(d, False)


# ---- filters ----

NOTES = b"".join(on(0, 60 + c, channel=c) for c in range(4))


@scenario()
def filter_by_level(d):
    """The level against ranges, at their borders; channels that are not named stay on."""
    d.start()
    for level, voices in ((9, 1), (10, 2), (20, 3), (21, 2), (30, 2), (31, 1)):
        d.cmd(0x27, level)
        play(d, bank([script(0x0F, 0, 0, 0, 10, 20, 1, 20, 30, 2, 40, 30, 0xF7, 0x10, 0) + NOTES + end()]), start=False)
        d.ticks(3)
        d.check(f"voices at {level}", len(d.playing()), voices)
        d.cmd(0x15, d.h)
        d.ticks(3)


@scenario()
def filter_by_register(d):
    """Source s is register s - 1; a filter acts when it is applied, and mutes only new notes."""
    again = b"".join(off(0, 60 + c, c) for c in range(4)) + NOTES
    play(
        d,
        bank(
            [
                script(0x13, 0, 0, 0x13, 1, 5, 0x0F, 15, 2, 0, 0, 5, 1, 6, 127, 15, 5, 5, 0xF7)
                + NOTES
                + script(0x10, 15, delta=24)
                + again
                + script(0x13, 1, 6, delta=24)
                + again
                + script(0x10, 15, delta=24)
                + again
                + script(0x0F, 15, 2, 0xF7, 0x10, 15, delta=24)
                + again
                + end()
            ]
        ),
    )
    d.ticks(30)
    d.check("key ons", [n for _, n in key_ons(d)], [4, 3, 3, 3, 3])


@scenario()
def filter_channel_twice(d):
    """The last range of a channel counts, and 16 ranges fit."""
    d.start()
    d.cmd(0x27, 5)
    many = [x for c in range(16) for x in (c, 5 if c % 2 else 6, 127)]
    play(
        d,
        bank(
            [
                script(0x0F, 0, 0, 0, 5, 5, 0, 6, 6, 1, 6, 6, 1, 5, 5, 0xF7, 0x10, 0)
                + NOTES
                + script(0x0F, 1, 0, *many, 0xF7, 0x10, 1, delta=24)
                + b"".join(on(0, 40 + c, channel=c) for c in range(16))
                + end()
            ]
        ),
        start=False,
    )
    d.ticks(10)
    d.check("key ons", key_ons(d), [(1, 3), (6, 8)])


@scenario()
def muted_channels(d):
    """All events but note ons count on a muted channel, and a new start of the part forgets the mutes."""
    d.start()
    d.cmd(0x27, 0)
    muted = (
        on()
        + on(0, 62)
        + script(0x0F, 0, 0, 0, 1, 127, 0xF7, 0x10, 0)
        + off(12)
        + event(12, 0x90, 62, 0)
        + on(0, 64)
        + program(2)
        + control(0, 7, 50)
        + bend(0, 0)
    )
    muted += script(0x0F, 0, 0, 0, 0, 0, 0xF7, 0x10, 0) + on(12, 65)
    play(d, bank([muted + script(0x12, 1) + script(0x11, 1) + end(), script(0x10, 1) + on(0, 72) + end()]), start=False)
    d.ticks(20)
    d.check("key ons", ticks_of(d))


# ---- the games' music ----

DISC = {
    "2.6.8": (126459, 126734, 127007, 127287),
    "2.8.2": (6445, 6863, 37689, 38625),
    "2.9.3": (771764, 774816, 776369, 779103),
    "2.9.8": (391672, 392302, 395273, 397636),
    "3.0.0": (694514, 694801, 694888, 695092),
    "3.0.1": (694514, 694801, 694888, 695092),
}  # the first sectors of music banks


def disc_music(d, which):
    d.start()
    d.at = d.load(3, DISC[d.version][which], 0)
    d.cmd(8)
    d.since = d.sim.tick
    d.cmd(0x27, 100)
    d.h = d.cmd(0x11, d.at, 0, 0x400, -1, 0, 0)
    d.check("sound", d.handle(d.h))
    d.run(8)
    for level, register, value in ((112, 0, 1), (120, 1, 2), (127, 2, 3), (20, 0, 0)):
        d.cmd(0x27, level)
        d.cmd(0x29, d.h, register, value)
        d.run(6)
        registers(d)
        playing(d)
    d.cmd(0x13, d.h)
    d.run(0.5)
    d.cmd(0x14, d.h)
    d.run(2)
    d.cmd(0x15, d.h)
    d.run(1)
    d.check("key ons", len(key_ons(d)))


for _i in range(4):

    def _music(d, which=_i):
        """A piece of the game's music while the level and the registers change."""
        disc_music(d, which)

    scenario(f"game_music_{_i}", iso=True)(_music)
