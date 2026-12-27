# SPDX-License-Identifier: MIT
"""Music: sequences, their time and events, groups of parts and their scripts (docs/spec/50-midi.md)."""

import harness
import makebank

scenario = harness.scenario

TEMPO, PPQ = 342857, 480  # a delta time of 240 is about 41 ticks
LONG = 4000  # pulses: longer than any scenario here waits
KEY = 60


def on(delta=0, key=KEY, velocity=100, channel=0):
    return makebank.pulses(delta) + makebank.note_on(channel, key, velocity)


def off(delta=0, key=KEY, channel=0):
    return makebank.pulses(delta) + makebank.note_off(channel, key)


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


# ---- filters ----

NOTES = b"".join(on(0, 60 + c, channel=c) for c in range(4))


# ---- the games' music ----

DISC = (126459, 126734, 127007, 127287)  # the first sectors of music banks
