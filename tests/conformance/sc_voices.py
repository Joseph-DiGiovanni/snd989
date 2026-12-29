# SPDX-License-Identifier: MIT
"""Voices: which one is taken, what is written for it and when, how it ends; volume, pan and pitch.

Values that docs/spec/20-voices.md gives by a rule are also compared with that rule here (expect), so that a failure
tells whether the page or a module is wrong."""
import functools
import math
import struct

import harness
import makebank
import sc_streams as streams

FREE = 0x1FC0           # ADSR2: sustain for ever, release at once
SLOW = 0x1FCD           # the same with a release of some tenths of a second
FAST = 0x000F           # ADSR1: attack at once, sustain at full
KEEP = 0x7FFFFFFF       # a volume that leaves the volume as it is


RETAIL = {"2.8.2": 38210, "2.9.3": 771966, "2.9.8": 417181}       # sectors of a bank of effects


FACTOR, WHOLE = 258, 0x7FFE         # of a full volume, and what a square is divided by


def rules(version):
    """The numbers of the version whose values are to be computed."""
    global FACTOR, WHOLE
    FACTOR, WHOLE = (256, 0x7F00) if version < "2.9.3" else (258, 0x7FFE)


def scenario(**options):
    """The harness's; the arithmetic below then goes by the version."""
    def add(function):
        @functools.wraps(function)
        def run(d):
            rules(d.version)
            function(d)
        harness.scenario(**options)(run)
        return function
    return add


def expect(d, name, value, wanted):
    """A value the page gives a rule for."""
    d.check(name, value, wanted)


# ---- banks ----

LOOP, SHOT = 0, 1       # makebank's samples: one sounds until it is stopped, the other runs out


def tone(priority=50, volume=127, adsr1=FAST, adsr2=FREE, **options):
    return makebank.tone(vol=volume, prio=priority, adsr1=adsr1, adsr2=adsr2, **options)


def effect_bank(*sounds):
    """A block bank; a sound is (tones, volume, channel, pan), one grain for each tone, all without delay."""
    return makebank.block_bank([makebank.sound([makebank.play(t) for t in tones], volume, channel, pan)
                                for tones, volume, channel, pan in sounds])


def tone_bank(records, program):
    """A music bank with one program, (volume, pan, tones); a record is (kind, note, fine, volume, channel, pan)."""
    volume, pan, tones = program
    return makebank.music_bank([makebank.program(tones, volume, pan)], records=[
        makebank.tone_record(0, note, fine, v, channel, p, kind) for kind, note, fine, v, channel, p in records])


def plain(channel=0, volume=127, pan=0, **options):
    return [tone(**options)], volume, channel, pan


def play(d, bank, sound=0, volume=0x400, pan=0, modifier=0, bend=0):
    return d.cmd(0x11, bank, sound, volume, pan, modifier, bend)


# ---- the specification's arithmetic ----

def trunc(a, b):
    return abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)


CURVE = [(math.floor(16383 * math.cos(math.radians(i / 2))), math.floor(16383 * math.sin(math.radians(i / 2))))
         for i in range(180)]
NEW_CURVE = list(CURVE)                 # from 2.9.13 on
CURVE[1] = (16382, 182)
LINES = [(16383 if i <= 90 else 182 * (180 - i), 16383 if i >= 90 else 182 * i) for i in range(180)]


def pan_pair(a, pan, table=CURVE, mode=0, before=(0, 0)):
    if a == 0:
        return 0, 0
    if mode == 1:
        return a, a
    i, (l0, r0) = (pan + 90) % 360, before
    if i < 180:
        left, right = (trunc(a * x, 16383) for x in table[i])
        if l0 < 0 and r0 < 0 or (l0 < 0 or r0 < 0) and (l0 if abs(l0) > abs(r0) else r0) < 0:
            return -left, -right
        return left, right
    right, left = (trunc(a * x, 16383) for x in table[i - 180])
    if mode == 2:
        return left, right
    if (l0 < 0) == (r0 < 0):
        invert_right = right > left if l0 < 0 else right < left
    else:
        invert_right = r0 < 0
    return (left, -right) if invert_right else (-left, right)


def register(value, channel_volume=1024):
    x = trunc(min(value, WHOLE) * channel_volume, 1024)
    return ((-1 if x < 0 else 1) * trunc(x * x, WHOLE) & 0xFFFF) >> 1


def middle_pair():
    """Half of the pair of a full sound in the middle."""
    return trunc(FACTOR * 127 * CURVE[90][0], 16383)


def level(tone_volume, volume):
    return trunc(trunc(FACTOR * 127 * tone_volume, 127) * volume, 127)


# ---- looking ----

def registers(d, voice):
    v = d.sim.voice(voice)
    return v.volume_left, v.volume_right, v.pitch


def writes(d, since):
    """(tick, register, value) of the chip writes since a point of the trace."""
    out = []
    for r in d.sim.trace("set_param", "set_switch", "set_addr", "core_attr", "effect", "clear_effect")[since:]:
        if r.kind in ("effect", "clear_effect"):
            text, value = r.kind, tuple(r.args.values())
        else:
            text, value = f"{r.register}[{r.where}]", r.value
        out.append((r.tick, text, value))
    return out


def mark(d):
    return len(d.sim.trace("set_param", "set_switch", "set_addr", "core_attr", "effect", "clear_effect"))


def busy(d):
    return d.cmd(0x42, 0) | d.cmd(0x42, 1) << 24


def voices_of(mask):
    return [i for i in range(48) if mask >> i & 1]


# ---- which voice ----

@scenario()
def reserve_all(d):
    """Command 0x44 hands out the free voices in order, 0x42 shows them, 0x45 gives one back."""
    d.start()
    expect(d, "none taken", busy(d), 0)
    expect(d, "taken", [d.cmd(0x44, 0, 126) for _ in range(48)], list(range(48)))
    expect(d, "all taken", busy(d), (1 << 48) - 1)
    expect(d, "one more", d.cmd(0x44, 0, 127), -1)
    for v in (40, 7, 23, 24):
        d.cmd(0x45, v)
    expect(d, "masks", (d.cmd(0x42, 0), d.cmd(0x42, 1)), (0x7FFF7F, 0xFEFFFE))
    expect(d, "given back", [d.cmd(0x44, 0, 126) for _ in range(5)], [7, 23, 24, 40, -1])


@scenario()
def ranges(d):
    """Command 0x4E: the range of one channel, both ends included, brought into 0 to 47."""
    d.start()
    d.cmd(0x4E, 2, 10, 12)
    d.cmd(0x4E, 3, -5, 1)
    d.cmd(0x4E, 4, 46, 100)
    d.cmd(0x4E, 5, 5, 5)
    expect(d, "channel 2", [d.cmd(0x44, 2, 126) for _ in range(4)], [10, 11, 12, -1])
    expect(d, "channel 3", [d.cmd(0x44, 3, 126) for _ in range(3)], [0, 1, -1])
    expect(d, "channel 4", [d.cmd(0x44, 4, 126) for _ in range(3)], [46, 47, -1])
    expect(d, "channel 5", [d.cmd(0x44, 5, 126) for _ in range(2)], [5, -1])
    expect(d, "channel 0", [d.cmd(0x44, 0, 126) for _ in range(4)], [2, 3, 4, 6])


@scenario(versions=("2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13"))
def split(d):
    """Command 0x0D: channel 1 on the first core and the rest on the second, or all everywhere; the second word is
    the way of the first core into the second's reverb."""
    d.start()
    d.cmd(0x4E, 0, 3, 3)
    m = mark(d)
    d.cmd(0x0D, 1, 1)
    expect(d, "mixer on", [w[2] for w in writes(d, m)], [0xF0F])
    last = 7 if d.version < "2.9.8" else 15
    expect(d, "split", [d.cmd(0x44, c, 126) for c in (0, 1, 2, last, 1)], [24, 0, 25, 26, 1])
    expect(d, "channel 1 full", [d.cmd(0x44, 1, 126) for _ in range(23)], [*range(2, 24), -1])
    d.cmd(0x0D, 0, 0)
    expect(d, "mixer off", [w[2] for w in writes(d, m)], [0xF0F, 0xF0C])
    expect(d, "whole", [d.cmd(0x44, c, 126) for c in (1, 0)], [27, 28])
    d.cmd(0x0D, 2, 5)
    expect(d, "another number", (d.cmd(0x44, 1, 126), writes(d, m)[-1][2]), (29, 0xF0F))


@scenario()
def channel_beyond(d):
    """A channel above the last counts as the last for the choice of a voice."""
    d.start()
    d.cmd(0x4E, 7 if d.version < "2.9.8" else 15, 30, 31)
    expect(d, "voices", [d.cmd(0x44, c, 126) for c in (40, 16, 99)], [30, 31, -1])


def fill(d, bank, priorities, gap=0):
    """Plays one sound for each priority; sound n has the priority n."""
    out = []
    for p in priorities:
        out.append(play(d, bank, p))
        if gap:
            d.ticks(gap)
    return out


@scenario()
def theft_priority(d):
    """With all voices of a range taken, the lowest priority goes first; equal ones by age, then by number."""
    d.start()
    bank = d.bank(effect_bank(*[plain(priority=p) for p in range(8)]))
    d.cmd(0x4E, 0, 8, 15)
    sounds = fill(d, bank, [5, 3, 6, 3, 7, 2, 3, 5])        # voices 8 to 15, all in one tick
    d.ticks(3)
    taken = []
    for _ in range(4):
        before = [d.cmd(0x19, h) != 0 for h in sounds]
        d.check("new sound", play(d, bank, 3) != 0)
        after = [d.cmd(0x19, h) != 0 for h in sounds]
        taken.append([i for i in range(8) if before[i] != after[i]])
    # 2 is the lowest; then the threes: 1, 3 and 6 are as old as each other and older than the new ones
    expect(d, "lost, by order", taken, [[5], [1], [3], [6]])
    d.ticks(1)
    before = [d.cmd(0x19, h) != 0 for h in sounds]
    expect(d, "a lower priority gets none", play(d, bank, 2), 0)
    expect(d, "nobody lost", [d.cmd(0x19, h) != 0 for h in sounds], before)


@scenario()
def theft_age(d):
    """Among equal priorities the voice that was started first goes first, wherever it is."""
    d.start()
    bank = d.bank(effect_bank(plain(priority=40), plain(priority=40, adsr2=SLOW)))
    d.cmd(0x4E, 0, 20, 27)
    first = fill(d, bank, [0] * 8, gap=2)
    for v in (3, 6):                            # 23 and 26 are given back and taken anew: now the youngest
        d.cmd(0x15, first[v])
        d.ticks(4)
    expect(d, "two are free", voices_of(busy(d)), [20, 21, 22, 24, 25, 27])
    again = fill(d, bank, [0, 0], gap=2)
    expect(d, "the free ones first", voices_of(busy(d)), list(range(20, 28)))
    everyone = dict(zip([20, 21, 22, 24, 25, 27], (h for i, h in enumerate(first) if i not in (3, 6))))
    everyone.update({23: again[0], 26: again[1]})
    order = []
    for _ in range(8):
        alive = {v for v, h in everyone.items() if d.cmd(0x19, h)}
        play(d, bank, 0)
        d.ticks(1)
        order += sorted(alive - {v for v, h in everyone.items() if d.cmd(0x19, h)})
    expect(d, "order", order, [20, 21, 22, 24, 25, 27, 23, 26])


@scenario()
def theft_limits(d):
    """Priorities 126 and more are never stolen; 125 is, by an equal one."""
    d.start()
    d.cmd(0x4E, 0, 0, 1)
    bank = d.bank(effect_bank(plain(priority=126), plain(priority=125), plain(priority=124)))
    a, b = play(d, bank, 0), play(d, bank, 1)
    d.ticks(2)
    expect(d, "124 gets none", play(d, bank, 2), 0)
    c = play(d, bank, 1)
    expect(d, "125 for 125", (c != 0, d.cmd(0x19, a) != 0, d.cmd(0x19, b)), (True, True, 0))
    d.ticks(2)
    e = play(d, bank, 0)
    expect(d, "126 for 125", (e != 0, d.cmd(0x19, c)), (True, 0))
    expect(d, "none for 126", (play(d, bank, 0), d.cmd(0x44, 0, 127)), (0, -1))


@scenario()
def theft_while_releasing(d):
    """A voice in its release is stolen by the same rule as others: it gets no preference."""
    d.start()
    bank = d.bank(effect_bank(plain(priority=30, adsr2=SLOW), plain(priority=60, adsr2=SLOW)))
    d.cmd(0x4E, 0, 0, 1)
    low, high = play(d, bank, 0), play(d, bank, 1)
    d.ticks(5)
    d.cmd(0x15, high)
    d.ticks(2)
    expect(d, "still releasing", voices_of(busy(d)), [0, 1])
    new = play(d, bank, 1)
    d.ticks(1)
    expect(d, "the lower priority went", (new != 0, d.cmd(0x19, low)), (True, 0))
    expect(d, "the released one goes on", d.sim.voice(1).phase, "release")


@scenario()
def range_backwards(d):
    """With the first voice above the last only the first can be had, by stealing it, free or not."""
    d.start()
    d.cmd(0x4E, 0, 9, 4)
    expect(d, "a free voice", d.cmd(0x44, 0, 126), 9)
    expect(d, "again", d.cmd(0x44, 0, 126), -1)


@scenario()
def reserved_stealing(d):
    """Reserved voices with a low priority: US steals them, PAL passes them over."""
    d.start()
    d.cmd(0x4E, 0, 0, 2)
    expect(d, "reserved", [d.cmd(0x44, 0, p) for p in (50, 10, 30)], [0, 1, 2])
    d.ticks(1)
    us = d.version < "2.9.8"
    expect(d, "taken again", [d.cmd(0x44, 0, 40) for _ in range(3)], [1, 2, 1] if us else [-1, -1, -1])


@scenario(versions=("2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def reserved_first(d):
    """PAL: a reserved voice at the start of the range stands in the way of voices that are not weaker than it."""
    d.start()
    bank = d.bank(effect_bank(plain(priority=20), plain(priority=5)))
    d.cmd(0x4E, 0, 0, 2)
    expect(d, "reserved", d.cmd(0x44, 0, 10), 0)
    a, b = play(d, bank, 0), play(d, bank, 0)
    d.ticks(1)
    expect(d, "a stronger one gets none", play(d, bank, 0), 0)
    d.cmd(0x45, 0)
    c = play(d, bank, 0)
    d.ticks(1)
    e = play(d, bank, 0)
    expect(d, "without it the oldest goes", (c != 0, e != 0, d.cmd(0x19, a), d.cmd(0x19, b) != 0), (True, True, 0, True))


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13"))
def stolen_sounds_on(d):
    """A stolen voice is not silenced: it sounds until its new owner starts it."""
    d.start()
    bank = d.bank(effect_bank(plain(priority=20)))
    d.cmd(0x4E, 0, 5, 5)
    h = play(d, bank)
    d.ticks(3)
    m = mark(d)
    expect(d, "stolen", (d.cmd(0x44, 0, 126), d.cmd(0x19, h)), (5, 0))
    d.ticks(5)
    expect(d, "no writes", writes(d, m), [])
    expect(d, "sounds", d.sim.voice(5).phase, "sustain")


@scenario()
def give_back_twice(d):
    """Command 0x45 on a free voice does nothing, and the reserved ones around it stay."""
    d.start()
    expect(d, "reserved", [d.cmd(0x44, 0, 126) for _ in range(3)], [0, 1, 2])
    m = mark(d)
    for _ in range(2):
        d.cmd(0x45, 1)
    d.cmd(0x45, 30)
    expect(d, "left", voices_of(busy(d)), [0, 2])
    d.ticks(2)
    expect(d, "no writes", writes(d, m), [])
    expect(d, "again", [d.cmd(0x44, 0, 126) for _ in range(2)], [1, 3])


@scenario()
def stop_all_takes_reserved(d):
    """Command 0x18 silences and frees reserved voices, except those of priority 127."""
    d.start()
    expect(d, "reserved", [d.cmd(0x44, 0, p) for p in (127, 126, 50)], [0, 1, 2])
    m = mark(d)
    d.cmd(0x18)
    d.ticks(2)
    expect(d, "left", voices_of(busy(d)), [0])
    w = writes(d, m)
    expect(d, "volumes", [x[2] for x in w[:96]], [0] * 96)
    expect(d, "key off", [x[2] for x in w[96:]], [0xFFFFFF, 0xFFFFFF])


# ---- keys ----

@scenario()
def start_order(d):
    """What a start writes, in which order and in which tick; the reverb marks and the key on follow in the next."""
    d.start()
    bank = d.bank(effect_bank(plain(flags=1, adsr2=SLOW), plain(pan=30), plain(flags=1, sample=SHOT)))
    d.cmd(0x4E, 0, 23, 24)
    m = mark(d)
    a = play(d, bank, 0)
    b = play(d, bank, 1)
    d.check("before the tick", len(writes(d, m)))
    d.ticks(1)
    w = writes(d, m)
    first = w[0][0]
    d.check("writes", [(t - first, n, v) for t, n, v in w])
    expect(d, "marks and keys", [v for t, n, v in w if t > first], [1 << 23, 1 << 23, 0, 0, 1 << 23, 1])
    m = mark(d)
    d.cmd(0x15, a)
    d.cmd(0x15, b)
    d.ticks(1)
    expect(d, "key off", [v for _, _, v in writes(d, m)], [1 << 23, 1])
    d.ticks(100)
    m = mark(d)
    play(d, bank, 1)                            # on voice 23: its mark goes, only now
    d.ticks(1)
    expect(d, "marks replaced", [v for _, _, v in writes(d, m)][-6:], [0, 0, 0, 0, 1 << 23, 0])


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def start_and_stop_in_one_tick(d):
    """Stopped before its key on went out, a sound is never heard; the voice is free after the key off."""
    d.start()
    bank = d.bank(effect_bank(plain()))
    m = mark(d)
    h = play(d, bank)
    d.cmd(0x15, h)
    expect(d, "ended at once", d.cmd(0x19, h), 0)
    expect(d, "voice kept", voices_of(busy(d)), [0])
    d.ticks(1)
    expect(d, "key off only", [v for _, _, v in writes(d, m)][-2:], [1, 0])
    d.ticks(1)
    expect(d, "free", (busy(d), d.sim.voice(0).starts), (0, 0))


@scenario()
def stopped_with_an_old_key_off(d):
    """The same for voices whose last key was a key off without a use since: they are free at the next check, before
    the new key off is written. A voice that ended by itself in between has no such mark."""
    d.start()
    bank = d.bank(effect_bank(plain(), plain(sample=SHOT)))
    d.cmd(0x18)                             # a key off for all
    d.ticks(3)
    for sound, voices in ((0, (0, 0)), (1, None), (0, (1, 0))):
        h = play(d, bank, sound)
        if voices is None:
            d.ticks(40)                     # the voice is keyed on, ends and is freed
            expect(d, "ended", busy(d), 0)
            continue
        d.cmd(0x15, h)
        m, taken = mark(d), []
        for _ in range(2):
            d.ticks(1)
            taken.append(busy(d))
        expect(d, "voices", tuple(taken), voices)
        expect(d, "key off", [v for _, _, v in writes(d, m)], [1, 0])


@scenario()
def freed_early_and_taken(d):
    """A voice that an old key off frees early goes to the next sound of the same tick: here the second of two
    grains, one tick after the first."""
    d.start()
    late = makebank.block_bank([makebank.sound([makebank.play(tone(volume=100), 1)]), makebank.sound([makebank.play(tone())])])
    bank = d.bank(late)
    d.cmd(0x18)
    d.ticks(3)
    waiting = play(d, bank, 0)
    h = play(d, bank, 1)
    d.cmd(0x15, h)
    d.ticks(4)
    expect(d, "sounds", d.cmd(0x19, waiting) != 0, True)
    expect(d, "voices", voices_of(busy(d)), [0])


@scenario()
def stop_and_reuse_in_one_tick(d):
    """A voice stopped and stolen in one tick gets its key off first and then the new key on, in the same tick."""
    d.start()
    bank = d.bank(effect_bank(plain(adsr2=SLOW)))
    d.cmd(0x4E, 0, 2, 2)
    a = play(d, bank)
    d.ticks(4)
    m = mark(d)
    d.cmd(0x15, a)
    b = play(d, bank)
    d.ticks(1)
    w = writes(d, m)
    keys = [(n, v) for t, n, v in w][-8:]
    d.check("keys", keys)
    expect(d, "key values", [v for _, v in keys], [4, 0, 0, 0, 0, 0, 4, 0])
    expect(d, "one tick", len({t for t, _, _ in w[-8:]}), 1)
    d.ticks(4)
    expect(d, "the new one sounds", (d.sim.voice(2).phase, d.sim.voice(2).starts, d.cmd(0x19, b) != 0),
           ("sustain", 2, True))


@scenario()
def end_of_sample(d):
    """A sample that runs out ends its sound at the fourth check in a row that finds the envelope at 0; the key off
    goes out in that tick and the voice is free one tick later."""
    d.start()
    bank = d.bank(effect_bank(plain(sample=SHOT)))
    h = play(d, bank)
    m = mark(d)
    d.ticks(1)
    started = writes(d, m)[-1][0]
    seen = []
    for _ in range(12):
        d.ticks(1)
        seen.append((d.cmd(0x19, h) != 0, busy(d)))
    d.check("states", seen)
    off = [t - started for t, _, v in writes(d, m) if v == 1][-1]
    ended = d.sim.trace("voice_end")[0].tick - started
    expect(d, "key off after the end", off - ended, 4)
    expect(d, "sound", [s for s, _ in seen].index(False) + 1, off)
    expect(d, "voice", [b for _, b in seen].index(0) + 1, off + 1)


@scenario()
def slow_attack(d):
    """An attack that has not left 0 by the fourth check is taken for the end."""
    d.start()
    bank = d.bank(effect_bank(plain(adsr1=0x580F), plain(adsr1=0x500F)))
    a, b = play(d, bank, 0), play(d, bank, 1)
    d.ticks(8)
    expect(d, "sounds", (d.cmd(0x19, a) != 0, d.cmd(0x19, b) != 0), (False, True))
    expect(d, "voices", voices_of(busy(d)), [1])


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def release(d):
    """After a stop the sound has ended, but the voice is taken until the release is over. Channel volume still
    reaches it, the sound's own does not."""
    d.start()
    bank = d.bank(effect_bank(plain(adsr2=SLOW)))
    h = play(d, bank)
    d.ticks(5)
    d.cmd(0x15, h)
    expect(d, "sound", d.cmd(0x19, h), 0)
    d.ticks(2)
    m = mark(d)
    d.cmd(0x1B, h, 0x100, 90)
    expect(d, "no write", writes(d, m), [])
    d.cmd(0x09, 0, 0x200)
    volume = register(middle_pair(), 0x200)
    expect(d, "channel volume", [v for _, _, v in writes(d, m)], [volume, volume])
    ticks = 0
    while busy(d) and ticks < 2000:
        d.ticks(1)
        ticks += 1
    d.check("release", ticks)
    d.check("released", 10 < ticks < 2000)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def lock(d):
    """Commands 0x43 and 0x46: no tick while the lock is held, all of them after it."""
    d.start()
    bank = d.bank(effect_bank(plain()))
    h = play(d, bank)
    d.ticks(2)
    before = d.cmd(0x41)
    expect(d, "taken", (d.cmd(0x43), d.cmd(0x43)), (1, 0))
    expect(d, "reserve", d.cmd(0x44, 0, 100), 1)
    d.ticks(10)
    expect(d, "no ticks", d.cmd(0x41), before)
    d.cmd(0x46)
    expect(d, "not yet", d.cmd(0x41), before)
    d.ticks(1)
    expect(d, "made up", d.cmd(0x41) - before, 11)
    expect(d, "free again", d.cmd(0x43), 1)
    d.cmd(0x46)
    d.check("sounds on", d.cmd(0x19, h) != 0)


@scenario(versions=("2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def exports(d):
    """The library's own calls: a voice's state, the lock, keys, the pan of MIDI."""
    d.start()
    bank = d.bank(effect_bank(plain(flags=1)))
    call = lambda n, *a: d.sim.call("snd989", n, *a)
    expect(d, "reserve", call(72, 0, 126), 0)
    h = play(d, bank)
    expect(d, "states", [call(69, v) for v in range(3)], [3, 1, 0])
    m = mark(d)
    call(90, 0, 5, 0)
    call(90, 1, 6, 1)
    call(91, 0, 7)
    call(90, 0, 8, 0)
    call(91, 0, 8)
    d.ticks(1)
    w = [v for _, _, v in writes(d, m)]
    expect(d, "keys", w, [0x180, 0, 2, 2] + [0 if d.version < "2.9.8" else 0x40] * 2 + [0x22, 0x40])
    expect(d, "lock", (call(71, 0), call(71, 0)), (1, 0))
    call(74)
    expect(d, "lock again", call(71, 1), 1)
    call(74)
    expect(d, "pan", [call(84, p) for p in range(128)],
           [p * 90 // 64 + 270 if p < 64 else (p - 64) * 90 // 63 for p in range(128)])
    call(73, 0)
    expect(d, "free", call(69, 0), 0)
    d.cmd(0x15, h)


# ---- pause ----

@scenario(versions=("2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def pause(d):
    """A pause writes 0 to volumes and pitch; what is set meanwhile is there after it, except the note."""
    d.start()
    bank = d.bank(effect_bank(plain()))
    h = play(d, bank)
    d.ticks(3)
    d.check("playing", registers(d, 0))
    m = mark(d)
    d.cmd(0x13, h)
    expect(d, "paused", [v for _, _, v in writes(d, m)], [0, 0, 0])
    d.cmd(0x1B, h, 0x200, 90)
    d.cmd(0x1F, h, 0x4000)
    d.cmd(0x20, h, 100)
    expect(d, "nothing written", len(writes(d, m)), 3)
    d.cmd(0x09, 0, 0x300)
    d.check("the channel's volume is written", [v for _, _, v in writes(d, m)][3:])
    d.ticks(20)
    m = mark(d)
    d.cmd(0x14, h)
    d.check("continued", [(n, v) for _, n, v in writes(d, m)])
    d.cmd(0x1E, h, 72 << 7)
    note = registers(d, 0)[2]
    d.cmd(0x13, h)
    d.cmd(0x14, h)
    d.check("note, and after a pause", (note, registers(d, 0)[2]))
    d.check("the first note is back", note != registers(d, 0)[2])
    d.cmd(0x20, h, 0)
    d.check("after a new modifier", registers(d, 0)[2])


@scenario()
def end_in_a_pause(d):
    """The end is looked for in a pause too: a voice whose envelope falls to 0 in its sustain ends."""
    d.start()
    bank = d.bank(effect_bank(plain(), plain(adsr2=0x4D00)))
    a, b = play(d, bank, 0), play(d, bank, 1)
    d.ticks(3)
    d.cmd(0x13, a)
    d.cmd(0x13, b)
    log = []
    for _ in range(40):
        d.ticks(10)
        log.append((d.cmd(0x19, a) != 0, d.cmd(0x19, b) != 0, voices_of(busy(d))))
    d.check("states", log)
    expect(d, "first and last", (log[0], log[-1]), ((True, True, [0, 1]), (True, False, [0])))


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def pause_reaches_an_old_voice(d):
    """A releasing voice belongs to the entry of its sound: when a new sound gets the entry, its pause and going on
    take the old voice along."""
    d.start()
    bank = d.bank(effect_bank(plain(adsr2=SLOW)))
    old = play(d, bank)
    d.ticks(3)
    d.cmd(0x15, old)
    d.ticks(1)
    new = play(d, bank)
    d.ticks(2)
    m = mark(d)
    d.cmd(0x13, new)
    expect(d, "both paused", [(n, v) for _, n, v in writes(d, m)],
           [(f"{r}[{v}]", 0) for v in (0, 1) for r in ("VOLL", "VOLR", "PITCH")])
    d.cmd(0x14, new)
    middle = register(middle_pair())
    expect(d, "both go on", [registers(d, v) for v in (0, 1)], [(middle, middle, 4096)] * 2)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def paused_stop_leaves_an_old_voice(d):
    """A paused sound is stopped at once, but only its own voices: the old voice that its pause took along keeps
    volume and pitch 0 and goes on with its release."""
    d.start()
    bank = d.bank(effect_bank(plain(adsr2=SLOW)))
    old = play(d, bank)
    d.ticks(3)
    d.cmd(0x15, old)
    d.ticks(1)
    new = play(d, bank)
    d.ticks(2)
    d.cmd(0x13, new)
    m = mark(d)
    d.cmd(0x15, new)
    expect(d, "silenced", [(n, v) for _, n, v in writes(d, m)], [("VOLL[1]", 0), ("VOLR[1]", 0)])
    expect(d, "voices", voices_of(busy(d)), [0])
    d.ticks(1)
    expect(d, "key off", [v for _, _, v in writes(d, m)][2:], [2, 0])
    expect(d, "the old one", d.sim.voice(0).phase, "release")


# ---- volume and pan ----

def sweep(d, handle, voice, steps, mode, table, volume_of, before):
    got, wanted = [], []
    for volume, pan in steps:
        d.cmd(0x1B, handle, volume, pan)
        before = pan_pair(level(127, volume_of(volume)), pan, table, mode, before)
        got.append(registers(d, voice)[:2])
        wanted.append(tuple(map(register, before)))
    return got, wanted, before


@scenario(versions=("2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def pan_circle(d):
    """All angles around the listener, both ways, in all modes and with both tables: the values, and which side is
    inverted behind the listener."""
    d.start()
    bank = d.bank(effect_bank(plain()))
    curve = NEW_CURVE if d.version >= "2.9.13" else CURVE
    for table, number in ((curve, 0), (LINES, 1), (curve, 7)):
        d.cmd(0x53, number)
        for mode in (0, 1, 2, 3):
            d.cmd(0x0B, mode)
            expect(d, "mode", d.cmd(0x0C), mode)
            h = play(d, bank)
            before = pan_pair(FACTOR * 127, 0, table, mode)
            angles = [*range(0, 360, 1 if mode == 0 else 7), *range(359, -1, -5), 180, 90, 270, 185, 175, 180]
            got, wanted, _ = sweep(d, h, 0, [(0x400, a) for a in angles], mode, table, lambda v: 127, before)
            expect(d, f"table {number}, mode {mode}", got, wanted)
            d.cmd(0x15, h)
            d.ticks(3)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def pan_jumps(d):
    """Jumps between front and rear in every order keep the signs by the rule; volume 0 forgets them."""
    d.start()
    bank = d.bank(effect_bank(plain()))
    h = play(d, bank)
    jumps = [(0x400, a) for a in (135, 225, 300, 45, 225, 10, 179, 181, 300, 180, 0, 180, 90, 0, 270, 0)]
    jumps += [(0, 0), (0x400, 300), (0x400, 225), (0x80, 60), (3, 135), (0x400, 60), (1, 200), (0x400, 330)]
    got, wanted, _ = sweep(d, h, 0, jumps, 0, CURVE, lambda v: v * 127 >> 10, pan_pair(FACTOR * 127, 0))
    expect(d, "pairs", got, wanted)
    d.cmd(0x0B, 2)
    d.cmd(0x1B, h, KEEP, 20)
    d.check("front in mode 2", registers(d, 0)[:2])


@scenario(versions=("2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def own_pan_table(d):
    """Export 92: a table of the caller's, used where it lies; command 0x53 goes back to the driver's."""
    d.start()
    bank = d.bank(effect_bank(plain()))
    table = [(16383 - 50 * i, 91 * i) for i in range(180)]
    at = d.sim.alloc(720)
    d.sim.write(at, b"".join(struct.pack("<hh", *x) for x in table))
    h = play(d, bank)
    d.sim.call("snd989", 92, at)
    before = registers(d, 0)
    steps = [(0x400, a) for a in range(11, 360, 11)]
    got, wanted, pair = sweep(d, h, 0, steps, 0, table, lambda v: 127, pan_pair(FACTOR * 127, 0))
    expect(d, "pairs", got, wanted)
    table = [(8000, 4000)] * 180
    d.sim.write(at, b"".join(struct.pack("<hh", *x) for x in table))
    got, wanted, pair = sweep(d, h, 0, steps[:3], 0, table, lambda v: 127, pair)
    expect(d, "changed in place", got, wanted)
    d.cmd(0x53, 0)
    got, wanted, pair = sweep(d, h, 0, steps, 0, CURVE, lambda v: 127, pair)
    expect(d, "the driver's again", got, wanted)
    d.check("the choice alone writes nothing", before, (register(middle_pair()), register(middle_pair()), 4096))


@scenario(versions=("2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"), skip=("callback",))     # the check has its two arguments; the other registers mean nothing
def volume_hook(d):
    """The game's function for volume channels: called with the limited value, before the writes, not for the refused
    channel."""
    d.start()
    table = d.sim.alloc(8)
    d.sim.write(table, [0, d.sim.callback(7)])
    d.sim.call("snd989", 107, table)
    for channel, volume in ((0, 0x500), (3, -4), (7 if d.version < "2.9.8" else 15, 5), (8, 0x123), (16, 0x80)):
        d.cmd(0x09, channel, volume)
    d.check("calls", [(r.a0, r.a1) for r in d.sim.trace("callback")],
            [(0, 0x400), (3, 0), (8, 0x123), (16, 0x80)][d.version == "2.9.13":])       # which leaves out what is no change
    master = 0x123 if d.version < "2.9.8" else 0x80
    order = [r.kind if r.kind == "callback" else r.value for r in d.sim.trace("callback", "set_param")][-5 if d.version == "2.9.13" else -6:]
    pair = [master * 16383 // 1024] * 2
    d.check("before the writes", order,
            ["callback"] * 3 + pair + ["callback"] if d.version < "2.9.8" else ["callback"] * (3 if d.version == "2.9.13" else 4) + pair)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def volume_product(d):
    """Tone, sound and channel volumes: one product with a fraction dropped at every step, then squared."""
    d.start()
    volumes = [(127, 127), (100, 90), (64, 33), (1, 1), (5, 127), (127, 3), (77, 101)]
    bank = d.bank(effect_bank(*[([tone(volume=t)], v, 0, 0) for t, v in volumes]))
    for channel in (0x400, 0x3FF, 0x200, 0x155, 1, 0):
        d.cmd(0x09, 0, channel)
        for i, (t, v) in enumerate(volumes):
            for volume, pan in ((0x400, 0), (0x2AA, 200)):
                h = play(d, bank, i, volume, pan)
                a = level(t, min(127, volume * v >> 10))
                expect(d, f"{channel} {t} {v} {volume}", registers(d, 0)[:2],
                       tuple(register(x, channel) for x in pan_pair(a, pan)))
                d.cmd(0x15, h)
                d.ticks(2)


@scenario(streams=True, versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def channel_volume(d):
    """Command 0x09: the limits, the master, the channel that is refused, and whom a change reaches."""
    d.start()
    us = d.version < "2.9.8"
    none, master = (7, 8) if us else (15, 16)
    expect(d, "at the start", [d.cmd(0x0A, c) for c in (0, 6, master)], [0x400] * 3)
    m = mark(d)
    for v in (0x500, 0x200, 1, 0, -1, 0x3FF, 0x400):
        d.cmd(0x09, master, v)
    limits = [0x400, 0x200, 1, 0, 0, 0x3FF, 0x400]
    if d.version == "2.9.13":       # nothing for a volume that the channel has
        limits = [0x200, 1, 0, 0x3FF, 0x400]
    expect(d, "master", [v for _, _, v in writes(d, m)], [v * 16383 // 1024 for v in limits for _ in (0, 1)])
    d.check("master's registers", [n for _, n, _ in writes(d, m)][:2])
    bank = d.bank(effect_bank(plain(0), plain(2), plain(none)))
    for i in (0, 1, 0, 2, 1):
        play(d, bank, i)
    d.ticks(2)
    m = mark(d)
    full = middle_pair()
    d.cmd(0x09, 2, 0x123)
    expect(d, "channel 2", [v for _, _, v in writes(d, m)], [register(full, 0x123)] * 4)
    d.check("its voices", [n for _, n, _ in writes(d, m)])
    d.cmd(0x09, none, 0x100)
    d.cmd(0x09, 3, 0x100)
    expect(d, "nobody", len(writes(d, m)), 4)
    expect(d, "kept", [d.cmd(0x0A, c) for c in (2, 3, none)], [0x123, 0x100, 0 if d.version == "2.9.13" else 0x400])
    expect(d, "no channel: not squared", registers(d, 3)[:2], (full >> 1, full >> 1))
    expect(d, "tone's own start", (play(d, bank, 1) != 0, registers(d, 5)[0]), (True, register(full, 0x123)))


@streams.stream_scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0"))
def stream_with_an_old_pair(d):
    """A stream's voice that is not keyed on yet has the volumes of the sound before it: a change of the channel's
    volume writes them."""
    rules(d.version)
    d.start()
    bank = d.bank(effect_bank(plain(2, 100, 60)))
    before = pan_pair(level(127, 100), 60)
    play(d, bank, 0, 0x400, 60)
    d.ticks(3)
    d.cmd(0x18)
    d.ticks(3)
    d.cmd(0x2A, 1, 0x2000, 1, 1)
    streams.play(d, "middle")
    expect(d, "one voice", busy(d), 1)
    d.cmd(0x09, 2, 0x300)
    expect(d, "old volumes", registers(d, 0)[:2], tuple(register(x, 0x300) for x in before))
    d.ticks(100)
    d.check("plays", registers(d, 0)[:2])


@streams.stream_scenario(versions=("2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def stream_of_channels(d):
    """A file of several channels: the first voice is taken by the command, the others when the header has been
    read, by the usual choice. Stopped, or at their end, they are the first to be stolen or free again."""
    d.start()
    d.cmd(0x2A, 3, 0x2000, 1, 1)
    bank = d.bank(effect_bank(plain(2), plain(2, priority=1)))
    d.cmd(0x4E, 2, 8, 11)
    for name, count in (("vpk three", 3), ("vpk short", 2)):
        handle, first = streams.play(d, name), None
        expect(d, "at once", voices_of(busy(d)), [8])
        log = []
        for i in range(500):
            d.ticks(1)
            now = voices_of(busy(d))
            if now != first:
                log.append((i, now))
                first = now
            if name == "vpk three" and i == 150:
                break
        d.check("taken", log)
        expect(d, "all", log[0][1] if log[0][1] != [8] else log[1][1], list(range(8, 8 + count)))
        if name == "vpk short":
            expect(d, "all free after the end", busy(d), 0)
            continue
        other = play(d, bank)
        expect(d, "the fourth", voices_of(busy(d)), [8, 9, 10, 11])
        expect(d, "no more", play(d, bank, 1), 0)
        d.cmd(0x15, handle)
        d.ticks(2)
        d.check("stopped", (voices_of(busy(d)), d.cmd(0x19, other) != 0))
        for _ in range(3):
            d.check("again", (play(d, bank, 1) != 0, voices_of(busy(d))))
        d.cmd(0x18)
        d.ticks(5)


@scenario()
def tone_pans(d):
    """The pans of sound and tone add up and may go around more than once."""
    d.start()
    tones = [tone(pan=p) for p in (0, 90, 359, 180, 350, 720)]
    bank = d.bank(effect_bank((tones, 127, 0, 45)))
    d.check("sound", play(d, bank, 0, 0x400, -1) != 0)
    d.ticks(1)
    d.check("record's pan", [registers(d, v)[:2] for v in range(6)])
    h = play(d, bank, 0, 0x400, 300)
    d.ticks(1)
    d.check("own pan", [registers(d, v)[:2] for v in range(6, 12)])
    for pan in (-1, -2, -90, 1000, 359):
        d.cmd(0x1B, h, KEEP, pan)
        d.check(f"pan {pan}", [registers(d, v)[:2] for v in range(6, 12)])


# ---- pitch ----

@scenario()
def pitch(d):
    """Note, fine, bend and modifier; the sign of the center note is the sample's rate."""
    d.start()
    tones = [(-60, 0, 2, 2), (60, 0, 2, 2), (-48, 64, 12, 1), (72, 5, 0, 24), (-60, 127, 5, 7), (0, 0, 2, 2)]
    bank = d.bank(effect_bank(*[([tone(center=c, fine=f, bend_down=lo, bend_up=hi)], 127, 0, 0) for c, f, lo, hi in tones]))
    for i, (c, f, lo, hi) in enumerate(tones):
        h = play(d, bank, i)
        d.check("at the start", registers(d, 0)[2])
        for note, modifier, bend in ((60 << 7, 0, 0), ((60 << 7) + 63, 0, 0), (72 << 7, -1536, 0), (60 << 7, 1524, 0),
                                     (60 << 7, 0, 0x7FFF), (60 << 7, 0, -0x8000), (60 << 7, 0, 1), (60 << 7, 0, -1),
                                     (60 << 7, 100, 0x1234), (60 << 7, -100, -0x1234), (40 << 7, -999, 0x4000),
                                     (90 << 7, 3000, 0x7000)):
            d.cmd(0x1E, h, note)
            d.cmd(0x1F, h, bend)
            d.cmd(0x20, h, modifier)
            total = note + modifier + (trunc(bend * hi * 128, 32767) if bend >= 0 else trunc(bend * lo * 128, 32768))
            n = trunc(total, 128)
            p = d.sim.call("libsd", 13, abs(c), f, n, total - n * 128) & 0xFFFF
            stored = p if c < 0 else p * 44100 // 48000
            expect(d, f"{i} {note} {modifier} {bend}", registers(d, 0)[2], stored & 0x3FFF)
        d.cmd(0x15, h)
        d.ticks(3)


# ---- tone sounds ----

TONES = [tone(volume=127, pan=0, low=0, high=60, flags=1), tone(volume=100, pan=90, low=60, high=60, center=60),
         tone(volume=50, pan=0, low=61, high=127), tone(volume=80, pan=270, low=59, high=61, priority=70)]
RECORDS = [(1, 60, 0, 127, 0, 0), (1, 61, 20, 90, 2, 30), (2, 60, 0, 100, 0, 0), (3, 62, -5, 127, 0, 180),
           (1, 60, 0, 40, 7, 0)]


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "3.0.1"))
def tone_sounds(d):
    """A plain tone sound starts every tone of its program that covers the note, both ends included."""
    d.start()
    bank = d.bank(tone_bank(RECORDS, (110, 10, TONES)))
    for i, (kind, note, fine, volume, channel, pan) in enumerate(RECORDS):
        for v, p in ((0x400, -1), (0x155, 77), (KEEP, -2)):
            h = play(d, bank, i, v, p, 50, -3000)
            expect(d, "started", h != 0, True)
            v, p = 0x400 if v == KEEP else v, pan if p in (-1, -2) else p
            wanted = []
            for t in TONES:
                _, tv, _, _, tp, low, high = struct.unpack("<BbbbhBB", t[:8])
                if low <= note <= high:
                    a = trunc(trunc(FACTOR * (v * volume >> 10) * tv, 127) * 110, 127)
                    pair = pan_pair(a, p + 10 + tp)
                    wanted.append(tuple(map(register, pair)) if channel < (7 if d.version < "2.9.8" else 15) else
                                  tuple((x & 0xFFFF) >> 1 for x in pair))
            taken = voices_of(busy(d))
            expect(d, f"volumes {i}", [registers(d, x)[:2] for x in taken], wanted)
            d.check(f"pitches {i}", [registers(d, x)[2] for x in taken])
            d.ticks(2)
            d.cmd(0x1B, h, -60, 200)
            d.cmd(0x1E, h, 64 * 128 + 3)
            d.cmd(0x1F, h, 0x4000)
            d.cmd(0x20, h, -77)
            d.check(f"changed {i}", [registers(d, x) for x in taken])
            d.cmd(0x13, h)
            d.cmd(0x1B, h, KEEP, -1)
            d.cmd(0x14, h)
            d.check(f"after a pause {i}", [registers(d, x) for x in taken])
            d.cmd(0x15, h)
            d.ticks(3)
            expect(d, "all free", busy(d), 0)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "3.0.1"))
def tone_sounds_once(d):
    """Kind 2 stops the sounds of its own record first, kinds 1 and 3 do not."""
    d.start()
    bank = d.bank(tone_bank(RECORDS, (127, 0, TONES)))
    for i in (0, 2, 3):
        a = play(d, bank, i)
        d.ticks(2)
        b = play(d, bank, i)
        expect(d, f"record {i}", (d.cmd(0x19, a) != 0, d.cmd(0x19, b) != 0), (i != 2, True))
        d.cmd(0x18)
        d.ticks(2)


@scenario(versions=("2.8.2", "2.9.3", "3.0.1"))
def tone_sounds_few_voices(d):
    """With fewer voices than tones, later tones take those of earlier ones if their priority allows; the sound
    exists as long as one voice is left."""
    d.start()
    bank = d.bank(tone_bank(RECORDS, (127, 0, TONES)))
    d.cmd(0x4E, 0, 3, 3)
    h = play(d, bank, 0)
    expect(d, "started", h != 0, True)
    d.check("the last tone", registers(d, 3))
    d.cmd(0x4E, 0, 3, 4)
    other = play(d, bank, 0)
    d.ticks(1)
    d.check("both", (d.cmd(0x19, h) != 0, d.cmd(0x19, other) != 0, [registers(d, v) for v in (3, 4)]))
    d.cmd(0x44, 0, 126)
    d.cmd(0x44, 0, 126)
    expect(d, "no voice", play(d, bank, 0), 0)


@scenario(versions=("2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.1.3", "3.1.4", "3.1.4p24"))
def tone_sounds_gone(d):
    """PAL starts no plain tone sounds."""
    d.start()
    bank = d.bank(tone_bank(RECORDS, (127, 0, TONES)))
    expect(d, "handles", [play(d, bank, i) for i in range(4)], [0, 0, 0, 0])
    expect(d, "voices", busy(d), 0)


# ---- ducking ----

@scenario(versions=("2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def duck(d):
    """PAL's ducker: channels go down while another has a voice, and come back."""
    d.start()
    bank = d.bank(effect_bank(plain(1), plain(2), plain(3)))
    a, b = play(d, bank, 0), play(d, bank, 2)
    d.ticks(4)
    d.cmd(0x60, 0, 2, 0b1010, 0x4000, 0x4000, 0x8000, 0)     # 7 steps down, 15 up
    d.ticks(12)
    expect(d, "nothing yet", registers(d, 0)[0], register(23168))
    while d.cmd(0x41) % 4 != 3:
        d.ticks(1)
    h = play(d, bank, 1)
    factor, down, up = 0x10000, trunc(0xC000, 0x4000 * 30 >> 16), trunc(0xC000, 0x8000 * 30 >> 16)
    for i in range(10):
        factor = max(0x4000, factor - down)
        while True:
            d.ticks(1)
            if d.cmd(0x41) % 4 == 0:
                break
        expect(d, f"down {i}", [registers(d, v)[0] for v in (0, 1, 2)],
               [register(23168, 1024 * factor >> 16)] * 2 + [register(23168)])
    d.cmd(0x15, h)
    d.ticks(2)
    for i in range(18):
        factor = min(0x10000, factor + up)
        while True:
            d.ticks(1)
            if d.cmd(0x41) % 4 == 0:
                break
        expect(d, f"up {i}", registers(d, 0)[0], register(23168, 1024 * factor >> 16))
    d.check("sounds", (d.cmd(0x19, a) != 0, d.cmd(0x19, b) != 0))


@scenario(versions=("2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def duck_channel_volume(d):
    """The ducker's factor and the channel's volume multiply, for new sounds too; two duckers take the lower."""
    d.start()
    bank = d.bank(effect_bank(plain(1), plain(2)))
    d.cmd(0x09, 1, 0x2FF)
    d.cmd(0x60, 1, 2, 0b10, 0x8000, 0, 0, 0)               # one step
    d.cmd(0x60, 3, 2, 0b10, 0x3000, 0, 0, 0)
    d.cmd(0x60, 4, 2, 0b10, 0, 0, 0, 0)                    # there is no fifth
    h = play(d, bank, 1)
    d.ticks(9)
    play(d, bank, 0)
    expect(d, "lowered", registers(d, 1)[0], register(23168, 0x2FF * 0x3000 >> 16))
    d.cmd(0x09, 1, 0x400)
    expect(d, "new volume", registers(d, 1)[0], register(23168, 0x400 * 0x3000 >> 16))
    d.cmd(0x15, h)
    d.ticks(10)
    expect(d, "back", registers(d, 1)[0], register(23168))
    d.cmd(0x60, 1, -1, 0, 0, 0, 0, 0)
    d.cmd(0x60, 3, -1, 0, 0, 0, 0, 0)
    play(d, bank, 1)
    d.ticks(9)
    expect(d, "switched off", registers(d, 1)[0], register(23168))


# ---- many together ----

@scenario()
def crowd(d):
    """More sounds than voices, of mixed priorities and channels, with stops and volume changes between."""
    d.start()
    sounds = [plain(c, 60 + 9 * i, 40 * i, priority=10 * (i % 5) + 20, adsr2=SLOW if i & 1 else FREE,
                    sample=SHOT if i % 4 == 3 else LOOP, flags=i & 1) for i, c in enumerate((0, 1, 2, 3, 0, 1, 2, 0))]
    bank = d.bank(effect_bank(*sounds))
    d.cmd(0x4E, 1, 24, 47)
    d.cmd(0x4E, 2, 0, 11)
    seed, handles, log = 12345, [], []
    for step in range(160):
        seed = seed * 1103515245 + 12345 & 0x7FFFFFFF
        pick = seed >> 16
        handles.append(play(d, bank, pick % 8, 0x100 + pick % 0x300, pick % 360, pick % 500 - 250, 0))
        if pick % 5 == 0:
            d.cmd(0x15, handles[pick % len(handles)])
        if pick % 7 == 0:
            d.cmd(0x09, pick % 4, pick % 0x401)
        if pick % 3 == 0:
            d.ticks(pick % 4 + 1)
        log.append((handles[-1] != 0, busy(d)))
    d.check("log", log)
    d.check("alive", [d.cmd(0x19, h) != 0 for h in handles])


@scenario(versions=("2.8.2", "2.9.3", "2.9.8"), iso=True)
def retail_bank(d):
    """Sounds of a bank of the disc, moved around the listener, with a reverb and a crowd."""
    d.start()
    bank = d.load(3, RETAIL[d.version], 0)
    d.cmd(0x08)
    d.cmd(0x0D, 0, 1)
    d.cmd(0x0E, 2, 2)
    d.cmd(0x0F, 2, 3000, 3000)
    handles = []
    for i in range(40):
        handles.append(play(d, bank, i, 0x400, i * 31 % 360, i * 40 - 800, 0))
        d.ticks(3)
        d.cmd(0x1B, handles[i // 2], 0x300, i * 17 % 360)
        d.cmd(0x20, handles[i // 3], i * 20)
    d.ticks(200)
    d.check("started", [h != 0 for h in handles])
    d.check("alive", [d.cmd(0x19, h) != 0 if h else None for h in handles])
