# SPDX-License-Identifier: MIT
"""The plans of fuzz.py for the versions before 3.1.3: random banks and music, a disc with streams, and random commands.

A plan keeps away from what docs/spec asks a replacement to do differently, and only from that:

- 10-module.md: a shutdown is sent only after 0x34, without a reverb type set in the ten ticks before, with
  no transfer under way and no reverb memory reserved; sound chip memory at an address is only taken where it
  is free, and memory is freed once.
- 20-voices.md: volume channels, voices and reverb types that exist; no tones of priority 127; between 0x43
  and 0x46 only time passes, and no stream plays; exported 90 and 91 only for voices reserved with priority
  127; ten ticks pass after each change of a reverb type; and a voice is given back only if nobody can have
  taken it.
- 20-voices.md, 3.0.0: no tone dies away slowly, because a stream that takes its voice and is stopped before the key-on
  leaves it dying, and what the original does with it after 0x35 depends on memory that it has given back. The plans of
  3.0.1, which has no streams, keep to it too.
- 60-blocks.md: in 2.6.8 no grain starts or stops another sound.
- 20-voices.md, 2.8.2 and before: no sound is paused or continued once a bank has been unloaded, because a voice that a stream
  or 0x44 has taken gets its pitch from the memory of its old bank then; and no tone takes its pan from a register.
- 40-banks.md, 70-streams.md: the original holds its streams up while it waits for a transfer to the sound
  chip, or for a free channel for one. So either such transfers take no time (even seeds), or no bank is loaded
  after streaming is set up (odd seeds); and while the ring has one of the two channels, a reverb type is set for
  one core at a time, and for none if streaming is set up.
- 30-sounds.md: no handle of an ended sound without its highest bit.
- 30-sounds.md, 70-streams.md: 0x2D to 0x33 and 0x4F only with handles of streams.
- 30-sounds.md, 50-midi.md: at most 60 ramps between two starts of the driver, because the original loses
  one with each sound that ends during a ramp; no ramp to -4 for a group.
- 40-banks.md: all sounds are stopped before a bank is unloaded, and the
  header of the music in a bank does not cross the end of a sector.
- 50-midi.md: music that has time in it, scripts in groups only, with numbers that exist, and part 0 defines
  each macro first. In 2.8.2 no script stops a part, which cuts others off if the part does not play.
- 60-blocks.md, section 13: grains with arguments in range, loops and jumps with a delay, and in release
  parts nothing that jumps, waits or fails; a sound with a release part begins with a delay. In US and 2.9.5,
  sounds with children use voices of core 0 only (section 5). No bank has both children and release parts, whose
  chains the original cuts. In 2.9.13 no bank has both children and limits, because a limit can stop the sound that
  starts one of them; no record with flag 2 is the goal of both 0x05 and 0x08, because the first sound of a family can
  go over to it and be stopped when one below starts it; and 0x61 is not sent while a bank with children is loaded,
  because the original stops them twice. A sound that is a child itself starts none with flag 2: an older one before it
  in its chain would be stopped with it, and up to 2.9.13 no command to the family reaches the new one (section 13).
  From PAL on a child that starts others begins with a tone or a delay ("PAL", "families of more than two").
- 70-streams.md: no pairs of files shorter than half a buffer ("Short stereo files"), started or queued, no single
  file behind a pair, no VPK in a queue, no file of one block, no 0x37 while a stream plays, time after a stream with a queue is stopped and
  before 0x35, and no such stop while another stream has a queue. With 2.8.2 no data read is under way at 0x35.
  The ring is opened a tick after the last command,
  and files with a header offset over 1984 do not loop. In PAL no VPK from the disc is played after a file
  from the IOP's memory. No VPK is played once 0x4E has left a volume channel few voices.
  Files of ragged size are over four halves long, so that all buffers a voice can run through have been filled, have
  31 bytes or more in their last piece, do not loop, and are not in the IOP's memory, where what lies behind them
  would be played. Before 2.9.13 their position is not asked for. In PAL 0x20 makes no stream faster than 156 kHz, so
  that no half lasts less than 11 ticks. Before PAL 0x1B is sent to a stream only when it is loaded (0x4F): until then
  the volumes may be what the memory of its buffer holds.
- 60-blocks.md, "Great steps": nothing is done against a sine whose step target 5 lifts over a period. That can happen
  in one of a thousand or two of the banks, and then the original sounds from other memory.
- 30-sounds.md, 2.6.8: nothing is done against a tone sound that takes back all the voices it has got. About one plan in
  200 comes to it, and then the original has forgotten its record.
- 10-module.md, 30-sounds.md and 80-ring.md: with 2.8.2 no commands and exports that it does not have, and the ring in
  block mode only.
- 80-ring.md: one ring at a time, and neither another nor a shutdown after one in voice mode.
"""
import os
import random
import struct
import tempfile
import zlib

import grains as g
import harness
import makebank as mb
import sc_ring
import sc_streams as streams

RAMPS = 60
ERROR, VOLUME, BANK = 1, 2, 3       # numbers of the callbacks
CHILD_CHANNEL = 5                   # of block sounds with children: the generator keeps it on core 0
DISC_BANKS = 1500                   # the sector of the first bank on the generated disc
BANK_SECTORS = 64
POOL = 16                           # banks of a pool; a plan uses the pool of its seed
EE_STREAM, EE_READ = 0x1800000, 0x1D00000
UNCHANGED = 0x7FFFFFFF
NEAR = 100e-6                       # seconds: so much two threads can come before each other in one driver only
# The commands and the exported functions with a result
ANSWERS = {0x06, 0x0A, 0x0C, 0x11, 0x19, 0x1A, 0x1C, 0x1D, 0x21, 0x26, 0x28, 0x2A, 0x2C, 0x30, 0x31, 0x32,
           0x33, 0x36, 0x37, 0x41, 0x42, 0x43, 0x44, 0x47, 0x48, 0x4A, 0x4B, 0x4C, 0x4F, 0x52, 0x5B, 0x5D, 0x66}
RESULTS = {17, 19, 25, 26, 34, 35, 37, 39, 45, 47, 69, 70, 78, 79, 80, 84, 124}


# ---- random banks ----

def some_samples(r):
    out = [mb.square(), mb.square(frames=1030, loop=False), mb.square(frames=40, loop=False)]
    for _ in range(3):
        n = 28 * r.randint(4, 300)
        level, pcm = r.randint(500, 9000), []
        for i in range(n):
            pcm.append(max(-32768, min(32767, round(level * (1 if i // r.randint(5, 60) % 2 else -1)
                                                    + r.uniform(-800, 800)))))
        loop = r.random() < 0.5
        out.append(mb.adpcm(pcm, loop, r.randrange(n) if loop else 0))
    return out


def envelope(r):
    if r.random() < 0.6:
        return r.choice([0x00FF, 0x000F, 0x80FF, 0x2F8F]), r.choice([0x1FC0, 0x1FC6, 0x1FCD, 0x5FC8, 0x9FD0])
    return r.randrange(0x10000), r.randrange(0x10000) & ~0x1F | r.randint(0, 0x12)


def block_tone(r, delay=0):
    adsr1, adsr2 = envelope(r)
    if mb.block_version > 1:            # no slow release from 3.0.0 on, as in music_tone
        adsr2 = adsr2 & ~0x3F | min(adsr2 & 0x1F, 10)
    volume = r.choice([r.randint(0, 127), 127, -1, -2, -3, -4, -5, -9])
    pan = r.choice([r.randint(0, 359), 0, 0, -1, -2, -4, -5, -30])
    words = [r.randrange(6), volume, pan, r.choice([r.randint(0, 126), 64, 126]),
             r.choice([-60, -60, 60, r.randint(-90, -30), r.randint(30, 90)]), r.randint(0, 127),
             r.randint(0, 24), r.randint(0, 24), adsr1, adsr2, r.choice([0, 0, 1, 1, 2, 3, 4, 5, 6, 7])]
    if mb.block_version > 1 and r.random() < 0.15:          # noise, from 3.0.0 on
        words[-1] |= 8
    return g.tone(*words, delay=delay)


def oscillator(r, delay):
    return g.lfo(r.randrange(4), r.choice([0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 6]), r.randrange(6),
                 r.choice([r.randint(0, 1024), r.randint(0, 200), 1024]),
                 r.choice([r.randint(1000, 4000000), r.randint(1000000, 60000000)]),
                 r.randint(0, 2048), r.randrange(4), r.randrange(4), r.randrange(2048), delay=delay)


def amount(r):
    """What is added to a register; the grains of 8 bytes, from 3.0.0 on, have only a byte for it."""
    x = r.randint(-200, 200)
    return x if mb.block_version < 2 else max(-128, min(127, x))


def any_plain_grain(r, delay):
    """One that neither jumps nor fails."""
    return r.choice([
        lambda: block_tone(r, delay), lambda: block_tone(r, delay), lambda: block_tone(r, delay),
        lambda: oscillator(r, delay), lambda: oscillator(r, delay), lambda: g.wait(delay),
        lambda: g.random_delay(r.randint(0, 40), delay), lambda: g.random_bend(r.randint(0, 125), delay),
        lambda: g.set_bend(r.randint(-127, 127), delay), lambda: g.add_bend(r.randint(-127, 127), delay),
        lambda: g.set_register(r.randrange(4), r.randint(-128, 127), delay),
        lambda: g.random_register(r.randrange(4), *sorted((r.randint(-128, 127), r.randint(-128, 127))),
                                  delay=delay),
        lambda: g.increment(r.randrange(4), delay), lambda: g.decrement(r.randrange(4), delay),
        lambda: g.add_register(r.randrange(4), amount(r), delay),
        lambda: g.key_off(delay), lambda: g.silence(delay),
        lambda: g.test(r.randrange(4), r.randint(0, 3), r.randint(-128, 127), delay),
        lambda: g.grain(r.choice([0, 2, 3]), delay=delay),
    ])()


def global_grain(r, delay):
    """What 2.9.13 has beside the grains above, but for 0x08."""
    register = lambda: -r.choice([r.randint(1, 8), r.randint(1, 32)])
    either = lambda: r.choice([register(), r.randrange(4)])
    return r.choice([
        lambda: g.set_register(register(), r.randint(-128, 127), delay), lambda: g.grain(0x2C, either(), either(), delay=delay),
        lambda: g.random_register(register(), *sorted((r.randint(-128, 127), r.randint(-128, 127))), delay=delay),
        lambda: g.increment(register(), delay), lambda: g.decrement(register(), delay),
        lambda: g.add_register(either(), amount(r), delay),
        lambda: g.test(register(), r.randint(0, 3), r.randint(-128, 127), delay)])()


def block_grains(r, index, count, children, release, version):
    """The grains of a sound. Its children, and the sounds it goes over to, come later in the bank, so no sound contains
    itself."""
    out, new = [], version >= "2.9.13"
    plain_grain = lambda r, delay: (global_grain if new and r.random() < 0.2 else any_plain_grain)(r, delay)
    pause = lambda: r.choice([0, 0, 0, 1, 2, r.randint(1, 30), r.randint(20, 120)])
    if r.random() < 0.8:
        out.append(block_tone(r))
    for _ in range(r.randint(1, 5)):
        kind = r.random()
        if kind < 0.45:
            out += [plain_grain(r, pause()) for _ in range(r.randint(1, 4))]
        elif kind < 0.6:
            body = [plain_grain(r, pause()) for _ in range(r.randint(1, 3))]
            if r.random() < 0.3:
                body += [g.test(r.randrange(4), r.randint(0, 2), r.randint(-20, 100)), g.loop_exit()]
            out += [g.loop_start(pause()), *body, g.loop_end(r.randint(1, 40))]
        elif kind < 0.75:
            choices, size = r.randint(1, 4), r.randint(1, 2)
            runs = [plain_grain(r, pause()) for _ in range(choices * size)]
            out += [r.choice([g.random_play, g.play_in_turn])(choices, size, pause()), *runs]
        elif kind < 0.83:
            number = r.randrange(3)
            out += [g.mark(number, pause()), plain_grain(r, pause()),
                    g.test(r.randrange(4), r.randint(0, 2), r.randint(-60, 60)),
                    r.choice([lambda: g.goto(number, r.randint(1, 60)),
                              lambda: g.goto_random(number, number + r.randint(0, 1), r.randint(1, 60))])()]
        elif kind < 0.93 and children and index + 1 < count:
            volume = r.choice([r.randint(0, 127), 127, -1, -3, -5, -8])
            pan = r.randint(0, 359) if r.random() < 0.6 else r.randint(-4, -1) if volume >= -4 else -5
            out.append(g.child(r.randrange(index + 1, count), volume, pan, pause()))
            if r.random() < 0.3:
                out.append(g.stop_child(r.randrange(index + 1, count), pause()))
        elif kind < 0.95 and new and index + 1 < count:
            out.append(g.grain(8, delay=max(1, pause()), data=struct.pack("<iiii", 0, 0, 0, r.randrange(index + 1, count))))
        elif kind < 0.97:
            out.append(g.wait_for_voices(pause()))
        else:
            out.append(g.end(pause()))
    if release:
        out.append(g.release_part(pause()))
        out += [plain_grain(r, pause()) for _ in range(r.randint(1, 4))]
        kind, delay, data = out[0]
        out[0] = kind, max(delay, 1), data      # so that no start ends in its release part
    return out[:120]


def goals_of(sound, kind):
    """The sounds that the grains 0x05 or 0x08 of a sound name."""
    return {struct.unpack_from("<i", data, 12)[0] for k, _, data in sound["grains"] if k == kind}


def without_pan_of_register(grain):
    """2.8.2 reads outside its table for a pan of a register below 0: such a tone gets the pan 0."""
    kind, delay, data = grain
    if kind == 1 and -4 <= struct.unpack_from("<h", data, 4)[0] < 0:
        data = data[:4] + bytes(2) + data[6:]
    return kind, delay, data


def block_bank(seed, version):
    r = random.Random(f"block {seed}")
    count, children = r.randint(4, 12), r.random() < 0.5
    release = not children and r.random() < 0.6
    children = children and version >= "2.8.2"         # 2.6.8 has no grains that start others
    sounds, limits = [], None
    for i in range(count):
        channel = CHILD_CHANNEL if children and version < "2.9.8" else r.choice([0, 0, 0, 1, 2, 3, 4, 6])
        sounds.append(g.sound(block_grains(r, i, count, children, release and r.random() < 0.6, version),
                              r.choice([127, 127, 100, r.randint(0, 127)]), channel,
                              r.choice([0, 0, r.randint(0, 359)]), r.choice([0, 0, 1, 2, 3, 4, 6])))
    if version >= "2.9.13" and not children:
        limits = [r.randint(1, 4) for _ in sounds]
        for sound in sounds:
            sound["flags"] |= r.choice([0, 0, 8, 0x18, 0x28, 0x38])
    goals = {kind: {i for s in sounds for i in goals_of(s, kind)} for kind in (5, 8)}
    for i in goals[5] & goals[8]:
        sounds[i]["flags"] &= ~2
    below = set(goals[5])           # those that can have another before them in their chain
    while True:
        more = {i for n in below for i in goals_of(sounds[n], 8)} - below
        if not more:
            break
        below |= more
    for n in below:
        for i in goals_of(sounds[n], 5):
            sounds[i]["flags"] &= ~2
        kind, delay, data = sounds[n]["grains"][0]
        if version >= "2.9.8" and kind != 1 and goals_of(sounds[n], 5):
            sounds[n]["grains"][0] = kind, max(delay, 1), data      # it does not run out of grains in its start
    if version < "2.9.3":
        for sound in sounds:
            sound["grains"] = [without_pan_of_register(x) for x in sound["grains"]]
    names = [(f"S{i}", i) for i in range(count)] if r.random() < 0.4 else None
    user = [bytes([i] * 16) for i in range(count)] if r.random() < 0.4 else None
    data = mb.block_bank(sounds, some_samples(r), number=20 + seed % POOL, names=names, user=user,
                         name=f"B{seed % 100}")
    if limits:
        data = g.limited(data, limits)
    return data, dict(kind="block", sounds=count, named=bool(names), user=bool(user),
                      name=f"B{seed % 100}", careful=release, children=children)


def music_tone(r, low=0, high=127, fast=False):
    adsr1, adsr2 = envelope(r)
    if fast:        # no slow release: a stream that gets the voice would leave it dying after 0x35 (20-voices.md, 3.1.3),
                    # and in 2.8.2 music loaded later could key off a voice of music that is unloaded (50-midi.md)
        adsr2 = adsr2 & ~0x3F | min(adsr2 & 0x1F, 10)
    return mb.tone(r.randrange(6), r.randint(20, 127), r.choice([0, r.randint(0, 359)]), r.randint(0, 126),
                   r.choice([-60, 60, r.randint(-80, -40)]), r.randint(0, 127), r.randint(0, 24),
                   r.randint(0, 24), adsr1, adsr2, r.choice([0, 1]), low, high)


def instrument(r, fast):
    tones = []
    for _ in range(r.randint(0, 5)):
        low, high = sorted((r.randint(0, 127), r.randint(0, 127)))
        tones.append(music_tone(r, *r.choice([(0, 127), (low, high)]), fast))
    return mb.program(tones, r.randint(40, 127), r.choice([0, r.randint(0, 359)]))


def note_events(r, programs, number, length):
    """Notes and controls that take at least `length` pulses."""
    out, spent, down = [], 0, []
    while spent < length:
        delta = r.choice([0, 0, 1, 3, r.randint(5, 60), r.randint(60, 480)])
        channel, spent = r.choice([0, 0, 1, 2, r.randrange(16)]), spent + delta
        kind = r.random()
        if kind < 0.45:
            key = r.randint(30, 96)
            down.append((channel, key))
            out.append((delta, mb.note_on(channel, key, r.choice([127, r.randint(0, 127)]))))
        elif kind < 0.75 and down:
            channel, key = down.pop(r.randrange(len(down)))
            out.append((delta, r.choice([mb.note_off(channel, key), mb.midi_note_off(channel, key, 64)])))
        elif kind < 0.82:
            out.append((delta, mb.program_change(channel, r.randrange(programs + (r.random() < 0.05)))))
        elif kind < 0.9:
            out.append((delta, mb.bend(channel, r.choice([0, 8192, 16383, r.randrange(16384)]))))
        elif kind < 0.97:
            what = r.choice([(7, 127), (7, r.randrange(128)), (10, r.randrange(128)), (64, 127), (64, 0),
                             (1, 60), (11, 90), (0, number)])
            out.append((delta, mb.control(channel, *what)))
        else:
            out.append((delta, mb.tempo(r.randint(150000, 900000))))
    return out


def script_steps(r, parts, stop=0x03):
    """Operations with numbers that exist. A test is followed by one operation or by a block. stop: the operation that
    stops a part, or another one for it."""
    v = lambda: r.choice([r.randint(0, 127), r.randint(0, 6)])

    def step():
        return r.choice([lambda: [0x13, r.randrange(16), v()], lambda: [0x14, r.randrange(16)],
                         lambda: [0x15, r.randrange(16)], lambda: [0x10, r.randrange(2)],
                         lambda: [0x12, r.randrange(1, parts)], lambda: [stop, r.randrange(1, parts)],
                         lambda: [0x0C, r.randrange(3)],
                         lambda: [r.choice([0x09, 0x20, 0x77])]])()
    out = []
    for _ in range(r.randint(1, 4)):
        if r.random() < 0.6:
            out += r.choice([lambda: [r.choice([0, 1, 2]), v()],
                             lambda: [r.choice([6, 7, 0x16]), r.randrange(16), v()]])()
            if r.random() < 0.4:
                out += [0x04, *step(), *step(), 0x05]
                continue
        out += step()
    return out


def macro(r):
    out = []
    for _ in range(r.randint(1, 3)):
        out += r.choice([[0x13, r.randrange(16), r.randrange(128)], [0x14, r.randrange(16)],
                         [0x10, r.randrange(2)], [0x16, r.randrange(16), r.randrange(8), 0x15, 3]])
    return out


def filter_of(r, number):
    out = [0x0F, number, r.randrange(17)]
    for channel in r.sample(range(16), r.randint(1, 6)):
        out += [channel, *sorted((r.randrange(128), r.randrange(128)))]
    return out + [0xF7]


def music_bank(seed, version):
    """A music bank whose groups are of the version that mb.music_version has."""
    r = random.Random(f"music {seed}")
    ident, number, programs = f"M{seed % POOL:03}", 1 + seed % POOL, r.randint(2, 6)
    single = r.random() < 0.3
    channel = lambda: r.choice([1, 1, 1, 0, 2, 3, 4, 6])
    records = [mb.tone_record(r.randrange(programs), r.randint(40, 80), r.randint(0, 127),
                              r.randint(0, 127), channel(), r.choice([0, r.randint(0, 359)]), kind)
               for kind in (1, 2, 3, 2)]
    make = lambda events: mb.sequence(mb.track(*events), ident, tempo=r.randint(200000, 900000),
                                      ppq=r.choice([480, 480, 96, 120, 960]))
    if single:
        music = make(note_events(r, programs, number, r.randint(480, 9600)) + [(r.randint(1, 480), mb.end())])
        records = [mb.music_record(4, ident, r.choice([127, 90]), channel(), r.choice([0, 200]), repeat)
                   for repeat in (0, 1, r.randint(2, 5))] + records
    else:
        count, parts = r.randint(3, 7), []
        head = [op for i in range(16) for op in (0x13, i, r.choice([0, r.randint(0, 127)]))]
        for i in range(3):
            head += [0x0B, i, *macro(r), 0xF7]
        for i in range(2):
            head += filter_of(r, i)
        for i in range(2, count):
            if r.random() < 0.4:
                head += [0x12, i]
        parts.append(mb.sequence(mb.track((0, mb.script(*head, 0x11, 1)), (480, mb.end())), ident))
        for i in range(1, count):
            events = note_events(r, programs, number, r.randint(480, 4800))
            for _ in range(r.randint(1, 4)):
                ops = script_steps(r, count, 0x12 if version < "2.9.3" else 0x03)
                if r.random() < 0.15:
                    ops += [0x11, r.randrange(1, count)]
                elif r.random() < 0.15:
                    number = r.randrange(16)        # its value is a part of the group before it is used
                    ops += [0x04, 0x05]             # ends any skipping
                    ops += [0x13, number, r.randrange(2, count + 1), r.choice([0x0D, 0x0E]), number]
                at = r.randrange(1, len(events) + 1)
                events.insert(at, (r.randint(60, 240), mb.script(*ops)))
            parts.append(make(events + [(r.randint(60, 480), mb.end())]))
        music = mb.group(parts, ident)
        records = [mb.music_record(5, ident, r.choice([127, 100]), channel(), r.choice([0, 0, 90]))] + records
    programs = [instrument(r, version >= "3" or version < "2.9.3") for _ in range(programs)]
    data = mb.music_bank(programs, records=records, id=ident, number=number,
                         samples=some_samples(r), music=music)
    return data, dict(kind="music", sounds=len(records), group=not single, music=3 if single else 1,
                      careful=True)


_banks = {}


def bank_of(seed, version):
    if (seed, version) not in _banks:
        harness.set_formats(version)
        make = music_bank if random.Random(f"kind {seed}").random() < (0.1 if version == "2.9.13" else 0.4) else block_bank
        _banks[seed, version] = make(seed, version)
    return _banks[seed, version]


def offset_of(data, i):
    """Where a bank begins in its first sector: not so that the header of its music crosses the end of one."""
    music = struct.unpack_from("<I", data, 0x18)[0] if data[4] == 3 else 0
    return 16 * i if (16 * i + music) % 2048 <= 2032 else 16 * i + 16


def write_image(path, banks):
    """A disc with the files of sc_streams and the banks of a pool, which `banks` gives by their places in it."""
    handle, work = tempfile.mkstemp()
    with os.fdopen(handle, "wb") as f, open(streams.disc(), "rb") as base:
        f.write(base.read())
        f.truncate((DISC_BANKS + POOL * BANK_SECTORS) * 2048)
        for i in range(POOL):
            data = banks(i)
            assert len(data) + 512 <= BANK_SECTORS * 2048
            f.seek((DISC_BANKS + BANK_SECTORS * i) * 2048 + offset_of(data, i))
            f.write(data)
    os.replace(work, path)          # so that another process that wants the same one finds all of it or nothing
    return path


def image_of(plan):
    """The disc of a plan, made once in the folder for temporary files, which fuzz.py removes at its end."""
    pool, version = plan["pool"], plan["version"]
    path = os.path.join(tempfile.gettempdir(), f"fuzz-{version}-{pool}.iso")
    return path if os.path.exists(path) else write_image(path, lambda i: bank_of(POOL * pool + i, version)[0])


def options_of(plan):
    """Those of the simulator."""
    return {"spu_rate": 20000000000} if plan["fast"] else {}


def hangs_since(plan, run):
    return None


def ruled_out(plan, run):
    """The record of the first error in a run of the original that a replacement must not come to."""
    return None


def grains_of(plan):
    """What shrinking may take out of the banks of a plan: here nothing."""
    return []


def show_banks(plan):
    return []


# ---- plans ----

SINGLES = ["long", "long2", "middle", "short", "two", "tiny", "two blocks", "= H", "H + 16", "2H", "2H + 16",
           "2H + 48", "3H", "3H - 2032", "8 kHz", "22 kHz", "44 kHz", "96 kHz", "little", "offset 512",
           "offset 2000", "offset 16", "junk", "ragged", "ragged 2", "ragged 3",
           "ragged 4", "ragged marked"]
OFFSETS = {"offset 512": 512, "offset 2000": 2000, "offset 2016": 2016, "offset 16": 16}


class Planner:
    """Makes the operations of a plan. An operation is a list: its number, its kind and its arguments, in which
    ["r", n] stands for the result of operation n. What it knows of the driver's state is only what it needs to
    keep to the rules above."""

    def __init__(self, seed, version, length, shutdowns=True):
        self.r, self.version, self.pool = random.Random(f"plan {seed}"), version, seed % 64
        self.length, self.shutdowns, self.fast = length, shutdowns, seed % 2 == 0
        self.out, self.next, self.ragged = [], 0, set()     # the last: streams with a file of ragged size
        self.master, self.channels = (8, range(7)) if version < "2.9.8" else (16, range(15))
        self.no_pauses = False      # see "20-voices.md, 2.8.2" above
        self.started()

    def started(self):
        self.banks, self.sounds, self.groups, self.pieces, self.reserved = {}, [], [], [], []
        self.streams, self.queued, self.buffers, self.ring = [], set(), 0, None
        self.ring_over = self.few_voices = False
        self.ramps = self.held = 0
        self.op("cmd", 0x4E, CHILD_CHANNEL, 0, 23)

    def op(self, kind, *arguments):
        self.out.append([self.next, kind, *arguments])
        self.next += 1
        return ["r", self.next - 1]

    def all_stopped(self):
        """After 0x18: forgets what is over. The ticks until the last read of a stream is done."""
        ticks = 20 if self.queued else 3
        self.streams, self.queued = [], set()
        self.reserved = [x for x in self.reserved if x[1] == 127]
        return ticks

    def together(self, *operations):
        """Operations that --shrink must not take apart, because the rules want them one after another. The
        result is the first one's."""
        return self.op("together", [list(o) for o in operations])

    def plan(self):
        choices = [(self.play, 26), (self.change, 22), (self.stop, 8), (self.wait, 26), (self.ramp, 5),
                   (self.volumes, 6), (self.load, 7), (self.unload, 1.5), (self.stream, 6),
                   (self.stream_change, 6), (self.registers, 6), (self.reverb, 2.5), (self.memory, 2),
                   (self.voices, 3), (self.ranges, 1), (self.ask, 5), (self.batch, 4), (self.exports, 4),
                   (self.data_read, 2), (self.ring_work, 2), (self.set_up, 1), (self.lock, 0.7),
                   (self.stop_all, 0.6), (self.shutdown, 0.25 if self.shutdowns else 0)]
        for _ in range(3):
            self.load()
        self.set_up()
        while len(self.out) < self.length:
            self.r.choices([c for c, _ in choices], [w for _, w in choices])[0]()
        self.wait()
        self.op("cmd", 0x18)
        self.op("ticks", 30)
        return dict(version=self.version, pool=self.pool, fast=self.fast, operations=self.out)

    # what the words may be

    def volume(self):
        r = self.r
        return r.choice([1024, 1024, r.randint(0, 1024), r.randint(0, 3000), 0, -r.randint(1, 127), UNCHANGED])

    def pan(self):
        r = self.r
        return r.choice([0, r.randint(0, 359), r.randint(0, 359), -1, -2, r.randint(360, 1000)])

    def any(self):
        """A handle, mostly of a sound that was started lately."""
        r = self.r
        if not self.sounds or r.random() < 0.04:
            return r.choice([0, -1, 0x85000002, 0x81010003, 0x45000007, 0x86000001])
        return r.choice(self.sounds[-12:] if r.random() < 0.85 else self.sounds)

    def channel(self):
        return self.r.choice([0, 1, 2, 3, 4, 6])

    # operations

    def wait(self):
        r = self.r
        self.op("ticks", r.choice([1, 1, 2, 3, r.randint(1, 12), r.randint(5, 60), r.randint(60, 300)]))

    def load(self):
        r = self.r
        if self.buffers and not self.fast:
            if self.banks:
                return
            self.together(*self.close_streams())
            self.streams, self.queued, self.buffers = [], set(), 0
        if len(self.banks) >= 6:
            return self.unload()
        i = r.randrange(POOL)
        seed = POOL * self.pool + i
        if any(known["seed"] == seed for known in self.banks.values()):
            return
        handle = self.together(("bank", i, r.choice(["ee", "iop", "disc", "disc"])), ("cmd", 8))
        about = bank_of(seed, self.version)[1]
        self.banks[handle[1]] = dict(about, seed=seed)

    def unload(self):
        if not self.banks:
            return
        number = self.r.choice(list(self.banks))
        self.banks.pop(number)
        self.no_pauses = self.version < "2.9.3"
        self.together(("cmd", 0x18), ("ticks", self.all_stopped()), ("cmd", 6, ["r", number]), ("cmd", 8))

    def play_words(self):
        r = self.r
        number = r.choice(list(self.banks))
        bank = self.banks[number]
        index = r.randrange(bank["sounds"] + (r.random() < 0.02))
        if bank["kind"] == "music" and r.random() < 0.5:
            index = r.randrange(bank["music"])
        pitch = r.choice([0, 0, r.randint(-1524, 1524), r.randint(-6000, 6000)])
        bend = r.choice([0, 0, r.randint(-0x8000, 0x7FFF)])
        words = [["r", number], index, self.volume(), self.pan(), pitch, bend]
        return words, bank, index < bank["sounds"] and bank["kind"] == "music" and index < bank["music"]

    def play(self):
        r = self.r
        if not self.banks:
            return self.load()
        words, bank, music = self.play_words()
        if bank["kind"] == "block" and bank["named"] and self.version >= "2.9.3" and r.random() < 0.3:
            handle = self.op("named", r.choice([0, 1]) and words[0], bank["name"], f"S{words[1]}", *words[2:])
        elif self.version >= "2.9.5" and bank["kind"] == "block" and r.random() < 0.25:
            handle = self.op("play5c", words[0], words[1], r.randrange(64) << 2 & 0x7C | 3,
                             words[2], words[3], words[4], words[5], *(r.randint(-128, 127) for _ in range(4)))
        elif r.random() < 0.05:
            self.op("cmd", 0x12, *words)
            return
        else:
            handle = self.op("cmd", 0x11, *words)
        if music:
            self.groups.append(handle)
        self.sounds.append(handle)

    def change_words(self):
        r, h = self.r, self.any()
        signed16 = lambda: r.choice([0, r.randint(-0x8000, 0x7FFF), r.randint(-1600, 1600)])
        words = r.choice([
            lambda: [0x1B, h, self.volume(), self.pan()], lambda: [0x1B, h, self.volume(), self.pan()],
            lambda: [0x1E, h, r.randint(20 * 128, 100 * 128)], lambda: [0x1F, h, signed16()],
            lambda: [0x20, h, signed16()], lambda: [0x13, h], lambda: [0x14, h], lambda: [0x14, h],
            lambda: [0x21, h, r.randrange(32) & ~4, self.volume(), self.pan(), signed16(), signed16()],
            lambda: [r.choice([0x16, 0x17, 0x17]), r.randrange(1 << 8)]])()
        return [0x19, h] if self.no_pauses and words[0] in (0x13, 0x14, 0x16, 0x17) else words

    def change(self):
        self.op("cmd", *self.change_words())

    def stop(self):
        if self.sounds:
            handle = self.r.choice(self.sounds[-20:])
            if (self.version >= "2.9.13" and not self.streams and self.r.random() < 0.1
                    and not any(b.get("children") for b in self.banks.values())):
                self.op("cmd", 0x61, self.r.randrange(1 << 8))
            else:
                self.op("cmd", 0x15, handle)

    def ramp(self):
        r, h = self.r, self.any()
        if self.ramps >= RAMPS:
            return
        self.ramps += 1
        ticks, mode = r.choice([0, 1, r.randint(1, 60), r.randint(30, 900)]), r.choice([0, 1, 2, 2, 3, 3])
        target = r.choice([-4, -4, 0, 1024, r.randint(0, 1024)]) if h not in self.groups else r.randint(0, 1024)
        words = r.choice([
            lambda: [0x22, h, target, ticks, mode], lambda: [0x22, h, target, ticks, mode],
            lambda: [0x23, h, r.randint(0, 359), r.choice([-1, 0, 1]), ticks, r.choice([mode, 4])],
            lambda: [0x24, h, r.randint(20 * 128, 100 * 128), ticks, mode],
            lambda: [0x25, h, r.randint(-0x8000, 0x7FFF), ticks, mode]])()
        self.op("cmd", *words)

    def volumes(self):
        r = self.r
        channel = r.choice([*self.channels, self.master, self.master, 7 if self.version < "2.9.8" else 15])
        self.op("cmd", 9, channel, r.choice([1024, 1024, r.randint(0, 1024), r.randint(-50, 2000)]))
        if r.random() < 0.3:
            self.op("cmd", 0x0A, channel)
        if r.random() < 0.1:
            self.op("cmd", 0x0B, r.choice([0, 0, 1, 2]))
        if r.random() < 0.1:
            self.op("cmd", 0x53 if self.version >= "2.8.2" else 0x0B, r.randrange(3))

    def registers(self):
        r = self.r
        h = r.choice(self.groups[-4:]) if self.groups and r.random() < 0.7 else self.any()
        choices = [[0x26], [0x27, r.randint(-3, 130)], [0x27, r.randint(0, 127)], [0x28, h, r.randrange(16)],
                   [0x29, h, r.randrange(16), r.choice([r.randint(-3, 130), r.randint(0, 5)])]]
        if self.version >= "2.9.5":
            choices += [[0x5D, h, r.randrange(4)], [0x5E, h, r.randrange(4), r.randint(0, 127)]]
        if self.version >= "2.9.13":
            choices += [[0x66, r.randint(-1, 34)], [0x67, r.randint(1, 8), r.randint(-128, 127)], [0x67, r.randint(0, 33), r.randint(-300, 300)]]
        self.op("cmd", *r.choice(choices))

    def reverb(self):
        r = self.r
        cores = r.randint(1, 2 if self.ring else 3)
        kind = r.randrange(5)
        if kind == 0:
            self.op("cmd", 0x0F, cores, r.randint(-0x8000, 0x7FFF), r.randint(-0x8000, 0x7FFF))
        elif kind == 1:
            self.op("cmd", 0x10, cores, r.randint(-0x8000, 0x7FFF), r.randint(0, 600), r.randrange(4))
        elif not (self.ring and self.buffers):
            words = [[0x0E, cores, r.randrange(10)],
                     [0x50, cores, r.randrange(10), r.randint(0, 0x7FFF), r.randrange(128), r.randrange(128)],
                     [0x51, cores, r.randrange(7)]][kind - 2]
            self.together(("cmd", *words), ("ticks", 12))

    def memory(self):
        r = self.r
        kind = r.randrange(6)
        if kind == 0 and self.pieces:
            address, size = self.pieces.pop(r.randrange(len(self.pieces)))
            self.op("cmd", 0x49, address, size)
        elif kind == 1:
            size = 64 * r.randint(4, 400)
            self.pieces.append((self.op("place", size, 64 * r.randint(0, size // 128)), 64))
        elif kind == 2 and len(self.pieces) < 12:
            size = r.choice([r.randint(1, 5000), r.randint(1, 60000)])
            self.pieces.append((self.op("cmd", 0x47, size), size))
        elif kind == 3:
            self.op("iop", r.randint(1, 20000))
        elif kind == 4 and self.version >= "2.9.3" and any(b.get("user") for b in self.banks.values()):
            number = r.choice([n for n, b in self.banks.items() if b.get("user")])
            self.op("record", ["r", number], r.randrange(self.banks[number]["sounds"]))
        else:
            self.op("cmd", r.choice([0x4A, 0x4B]))

    def voices(self):
        r = self.r
        if self.reserved and r.random() < 0.5:
            kept = [x for x in self.reserved if x[1] >= 126]        # which nobody has taken since
            if kept:
                self.reserved.remove(kept[-1])
                self.op("give back", kept[-1][0])
        elif self.reserved and r.random() < 0.4:
            safe = [voice for voice, priority in self.reserved if priority == 127]
            if safe:
                self.op("key", r.choice(safe), r.choice([90, 91]), r.randrange(2))
        elif len(self.reserved) < 6 and r.random() < 0.5:
            priority = r.choice([r.randint(0, 125), 126, 127, 127])
            self.reserved.append((self.op("reserve", self.channel(), priority), priority))
        else:
            self.op("cmd", 0x42, r.randrange(2))

    def ranges(self):
        r = self.r
        if r.random() < 0.3:
            self.together(("cmd", 0x0D, r.randrange(3), r.randrange(2)), ("cmd", 0x4E, CHILD_CHANNEL, 0, 23))
        else:
            low = r.choice([0, 0, r.randint(-2, 40)])
            high = r.choice([47, 50, r.randint(max(low, 0), 47)])
            self.op("cmd", 0x4E, self.channel(), low, high)
            self.few_voices |= high - low < 36

    def ask(self):
        r, h = self.r, self.any()
        choices = [[0x19, h], [0x19, h], [0x1D, h], [0x41], [0x0C], [0x52],
                   [0x4C, 5, 0, 1, 2, 3, 4, 5]]
        if self.banks:
            number = r.choice(list(self.banks))
            index = r.randrange(self.banks[number]["sounds"])
            choices += [[0x1A, ["r", number], index], [0x1C, ["r", number], index]]
        self.op("cmd", *r.choice(choices))

    def batch(self):
        r, commands = self.r, []
        for _ in range(r.randint(2, 20)):
            if self.banks and r.random() < 0.3:
                words, _, music = self.play_words()
                if not music:
                    commands.append([0x11, *words])
            else:
                commands.append(self.change_words())
        self.op("batch", commands)

    def exports(self):
        r, h = self.r, self.any()
        choices = [[37, h], [39, h], [47], [19], [70], [78], [79], [80, r.randint(-2000, 2000)],
                   [84, r.randint(0, 127)], [67, r.randrange(256)], [68, r.randrange(256)],
                   [69, r.randrange(48)],
                   [32, h, self.volume(), self.pan()], [33, h, r.randint(2560, 12800)],
                   [29, h], [27, h], [28, h],
                   [110 if self.version >= "2.9.3" else 70],
                   [16, r.choice(self.channels), r.randint(0, 1024)]]
        if self.banks and r.random() < 0.2:
            number = r.choice([n for n, b in self.banks.items() if b["kind"] == "block"] or [None])
            if number is not None:
                choices = [[30, ["r", number], r.randrange(2)]]
        if self.version >= "2.9.13" and r.random() < 0.1:
            choices = [[124, r.randint(-1, 34)], [125, r.randint(0, 33), r.randint(-300, 300)]]
        words = r.choice(choices)
        self.op("call", *([37, h] if self.no_pauses and words[0] in (27, 28, 67, 68) else words))

    def close_streams(self):
        """0x36 waits for a data read, which 0x35 of 2.8.2 forgets."""
        return [("cmd", 0x34), ("ticks", 20)] + [("cmd", 0x36, 1)] * (self.version < "2.9.3") + [("cmd", 0x35)]

    def set_up(self):
        """Streaming on, or off and on again with other sizes."""
        r = self.r
        before = self.close_streams() if self.buffers else []
        self.streams, self.queued = [], set()
        self.buffers, self.half = r.randint(1, 4), r.choice([4096, 4096, 8192])
        self.iop_files = False
        self.together(*before, ("cmd", 0x2A, self.buffers, 2 * self.half + r.choice([0, 0, 100]),
                                r.randrange(3), r.choice([1, 1, 1, 0])))

    def stream(self):
        r = self.r
        if not self.buffers:
            return self.set_up()
        first, second, behind, flags = r.choice(SINGLES), 0, 0, r.choice([0, 0, 1, 2, 4, 5])
        kind = r.random()
        if kind < 0.2 and self.buffers > 1:
            first, second = r.choice([("long", "long2"), ("long2", "long")])
        elif kind < 0.35 and self.buffers > 1 and not self.few_voices:
            first = r.choice(["vpk", "vpk two", "vpk parts", "vpk 16K"])
        elif kind < 0.6 and self.streams:
            behind = r.choice(self.streams[-3:])
            if behind[2]:           # its queue is read from the same kind of memory
                behind = 0
        if behind:
            if behind[1] == "pair":
                first, second = "long", "long2"
            elif behind[1] == "vpk":
                behind = 0
            flags &= ~5
        if OFFSETS.get(first, 0) > 1984:
            flags &= ~4
        if first.startswith("ragged"):
            flags &= ~4
        source, tag = 0, 0
        if self.version >= "2.9.8":
            tag = r.randrange(4)
            if not behind and r.random() < 0.3 and first != "junk":
                source = r.choice([0x800, 0x2000]) if not first.startswith("ragged") else 0x2000
            if source == 0x800:
                self.iop_files = True
            elif self.iop_files and first.startswith("vpk"):
                first = "3H"        # the original forgets flags of one after files from IOP memory
        if self.version >= "2.9.5":
            if not behind and not second and not first.startswith("vpk") and r.random() < 0.15:
                flags |= 0x20
            flags |= r.choice([0, 0, 8, 0x10])
        volume, pan = r.choice([1024, r.randint(0, 1024)]), r.choice([0, r.randint(0, 359), 0xFFFF])
        handle = self.op("stream", first, second, behind and behind[0], flags, source, tag, volume, pan,
                         r.choice([2, 2, 3]))
        if behind:
            self.queued.add(behind[0][1])
        if first.startswith("ragged"):
            self.ragged.add((behind[0] if behind else handle)[1])
        if not behind:
            shape = "pair" if second else "vpk" if first.startswith("vpk") else "single"
            self.streams.append((handle, shape, source))

    def stream_change(self):
        r = self.r
        if not self.streams:
            return self.stream()
        h = r.choice(self.streams[-3:])[0]
        choices = [[0x2D, h], [0x2E, h], [0x2E, h], [0x2E, h], [0x13, h], [0x14, h], [0x30, h], [0x31, h],
                   [0x32, h], [0x33, h], [0x19, h], [0x4F, h],
                   [0x1B, h, self.volume(), r.choice([-1, -2, r.randint(0, 359)])],
                   [0x36, 0], [0x2F, h], [0x15, h]]
        if self.version >= "2.9.8":
            choices += [[0x20, h, r.randint(-3000, 3000)],
                        [0x63, h, r.choice([-1, 0, 1, 2]), r.randint(0, 1024), r.randint(0, 359)]]
        words = r.choice(choices)
        if words[0] == 0x20 and self.version < "2.9.13":
            words[2] = min(words[2], 1000)
        if words[0] in (0x31, 0x32) and h[1] in self.ragged and self.version < "2.9.13":
            words = [0x33, h]
        if words[0] in (0x2F, 0x15) and h[1] in self.queued and len(self.queued) > 1:
            words = [0x30, h]
        if words[0] in (0x2F, 0x15) and h[1] in self.queued:
            self.together(("cmd", *words), ("ticks", 60))
        else:
            self.op("cmd", *words)

    def data_read(self):
        r = self.r
        if self.buffers:
            self.op("read", r.randrange(40), r.randint(1, 24), r.choice([1, 3, r.randint(5, 80)]))
            if r.random() < 0.15:
                self.streams, self.queued = [], set()
                self.together(("cmd", 0x34), ("ticks", 2), ("cmd", 0x37), ("ticks", 40))

    def ring_work(self):
        r = self.r
        if self.ring is None:
            if self.ring_over:
                return
            voices = self.version >= "2.9.3" and r.random() < 0.3
            self.ring = [self.op("ring", 3 if voices else 2, r.randint(0, 1024), r.randint(0, 359),
                                 r.choice([2, 3])), voices, False]
            self.ring_over = voices
            return
        ring, voices, playing = self.ring
        kind = r.random()
        if not playing:
            self.op("ring start", ring, voices, r.choice([1, 2]), r.choice([44100, 48000, 22050]))
            self.ring[2] = True
        elif kind < 0.4:
            self.op("ring place", ring, voices)
        elif kind < 0.7 and self.version >= "2.9.3":
            self.op("cmd", 0x58, r.randint(0, 1024), r.randint(0, 359))
        elif kind < 0.85:
            self.op("cmd", 0x3D)
            self.ring[2] = False
        else:
            self.op("cmd", 0x3C)
            self.ring = None

    def lock(self):
        if not self.streams:
            self.together(("cmd", 0x43), ("ticks", self.r.randint(1, 12)), ("cmd", 0x46), ("ticks", 1))

    def stop_all(self):
        self.together(("cmd", 0x18), ("ticks", self.all_stopped()))

    def shutdown(self):
        if self.ring_over:
            return
        steps = [("cmd", 0x34), ("cmd", 0x18)] + ([("cmd", 0x3C)] if self.ring else [])
        steps += (self.close_streams()[1:] if self.buffers else []) + [("cmd", 0x51, 3, 0), ("ticks", 20)]
        self.together(*steps, ("cmd", 1), ("start",))
        self.no_pauses = self.version < "2.9.3"
        self.started()


# ---- running a plan ----

class Player:
    answers, results_of = ANSWERS, RESULTS

    def __init__(self, plan):
        self.plan = plan

    def prepare(self):
        """Starts the driver with all callbacks."""
        d = self.d
        d.sim.call("snd989", 100, d.sim.callback(ERROR, args=2))
        if d.version >= "2.9.3":
            table = d.sim.alloc(8)
            d.sim.write(table, [d.sim.callback(BANK, args=0), d.sim.callback(VOLUME, args=2)])
            d.sim.call("snd989", 107, table)
        d.start()

    def __call__(self, d):
        self.d, self.results, self.known, self.count = d, {}, {}, 0
        self.prepare()
        for number, kind, *arguments in self.plan["operations"]:
            result = self.do(kind, arguments)
            self.results[number] = result or 0
            if kind != "ticks":
                d.check(f"operation {number}, {kind} {show(arguments)}",
                        self.told(kind if kind != "together" else arguments[0][0][0], result))

    def do(self, kind, arguments):
        return getattr(self, "do_" + kind.replace(" ", "_"))(*map(self.value, arguments))

    def do_together(self, operations):
        results = [self.do(kind, arguments) for kind, *arguments in operations]
        self.d.check("results", [self.told(o[0], r) for o, r in zip(operations, results)])
        return results[0]

    def do_place(self, size, inner):
        """Sound chip memory at an address that is known to be free."""
        at = self.d.cmd(0x47, size)
        if not at:
            return 0
        self.d.cmd(0x49, at, size)
        return self.d.cmd(0x48, at + inner, 64)

    def value(self, x):
        """An argument with the results of earlier operations put in."""
        if isinstance(x, list) and x and x[0] == "r":
            return self.results.get(x[1], 0)
        return [self.value(y) for y in x] if isinstance(x, list) else x

    def told(self, kind, x):
        """A result to compare: addresses in the IOP's memory by the order they came in."""
        return self.known.get(x, x) if kind in ("bank", "ring") else x

    def address(self, x):
        if x:
            self.count += 1         # the same address may be given out again
            self.known[x] = f"address {self.count}"
        return x

    def do_cmd(self, number, *words):
        if number == 0x49 and not words[0]:
            return None             # there was nothing to free
        if (number == 0x1B and self.d.version < "2.9.8" and words[0] >> 24 & 0x1F == 4
                and self.d.cmd(0x4F, words[0]) != 1):
            return None             # the stream is not loaded, or gone
        result = self.d.cmd(number, *words)
        if number == 0x66:
            return result & 0xFF        # the rest of the word is what an earlier command has left, perhaps an address
        return result if self.answered(number) else None

    def answered(self, number):
        return (number in self.answers and not (number == 6 and self.d.version < "2.9.3")
                and not (number == 0x2A and self.d.version < "2.8.2"))

    def do_batch(self, commands):
        results = self.d.batch(*commands)
        return [r if self.answered(c[0]) else None for r, c in zip(results, commands)]

    def do_call(self, ordinal, *arguments):
        if ordinal == 30 and not arguments[0]:
            return None             # the bank could not be loaded
        result = harness.signed(self.d.sim.call("snd989", ordinal, *arguments))
        return result if ordinal in self.results_of else None

    def do_ticks(self, count):
        self.d.ticks(count)

    def do_start(self):
        self.d.start()

    def do_bank(self, i, source):
        data = bank_of(POOL * self.plan["pool"] + i, self.plan["version"])[0]
        if source == "disc":
            return self.address(self.d.load(3, DISC_BANKS + BANK_SECTORS * i, offset_of(data, i)))
        return self.address(self.d.bank(data, source, link=False))

    def do_named(self, bank, bank_name, name, volume, pan, pitch, bend):
        names = bank_name.encode().ljust(8, b"\0"), name.encode().ljust(16, b"\0")
        return self.d.cmd(0x54, bank, 0, *names, volume, pan, pitch, bend)

    def do_play5c(self, bank, index, flags, volume, pan, pitch, bend, *registers):
        words = struct.pack("<iiiih14xhh4bI", harness.signed(bank), 0, volume, pan, index, pitch, bend,
                            *registers, flags)
        return self.d.cmd(0x5C, words)

    def do_record(self, bank, index):
        at = EE_READ - 0x1000
        found = self.d.cmd(0x56, bank, index, bytes(24), at)
        self.d.ticks(1)
        return [found, *self.d.sim.words(at, 4, self.d.sim.ee)]

    def do_iop(self, size):
        at = self.address(self.d.cmd(0x39, size))
        self.d.cmd(0x3A, at)
        return bool(at)

    def do_reserve(self, channel, priority):
        voice = self.d.cmd(0x44, channel, priority)
        return voice + 100 if voice >= 0 else 0

    def do_give_back(self, voice):
        if voice:
            self.d.cmd(0x45, voice - 100)

    def do_key(self, voice, ordinal, reverb):
        if voice:
            core, bit = divmod(voice - 100, 24)
            self.d.sim.call("snd989", ordinal, core, bit, *([reverb] if ordinal == 90 else []))

    def do_stream(self, first, second, behind, flags, source, tag, volume, pan, channel):
        d, (sector, contents) = self.d, streams.FILES[first]
        words = [sector, streams.FILES[second][0] if second else 0]
        offsets = OFFSETS.get(first, 0), 0
        if source:
            for i, name in enumerate(x for x in (first, second) if x):
                data = streams.FILES[name][1]
                if source == 0x2000:
                    words[i] = EE_STREAM + 0x20000 * list(streams.FILES).index(name)
                    d.sim.ee[words[i]:words[i] + len(data)] = data
                else:
                    words[i] = d.sim.alloc(len(data) + 0x5000)
                    if not words[i]:
                        return 0
                    d.sim.write(words[i], data + bytes(0x5000))     # the original sends what is behind it too
        words += [volume << 16 | offsets[0], pan << 16 | offsets[1], channel, behind]
        return d.cmd(0x2C, *words, *([tag] if d.version >= "2.9.8" else []), flags | source)

    def do_read(self, first, count, ticks):
        d = self.d
        d.sim.write(d.packet, [1], d.sim.ee)
        streams.read_data(d, first, count, EE_READ)
        d.ticks(ticks)
        return [*d.status(), zlib.crc32(d.sim.ee[EE_READ:EE_READ + count * 2048])]

    def do_ring(self, format, volume, pan, channel):
        self.d.ticks(1)
        words = [0x400 if format == 3 else 0x6000, volume, pan, channel, format]
        if self.d.version >= "2.9.5":
            words.insert(1, 0x1000 if self.d.version == "2.9.5" else 0)
        elif self.d.version < "2.9.3":
            words.pop()         # it has no formats
        return self.address(self.d.cmd(0x3B, *words))

    def do_ring_start(self, ring, voices, channels, rate):
        if not ring:
            return None
        if voices:
            for slot in range(4):
                for channel in range(channels):
                    sc_ring.feed(self.d, ring, slot, channel)
            self.d.cmd(0x3E, ring, 0x1000, 0, rate, channels)
        else:
            self.d.sim.write(ring, sc_ring.pcm(0x6000))
            self.d.cmd(0x3E, ring, 0x6000, ring, 0, 0)

    def do_ring_place(self, ring, voices):
        if not ring:
            return None
        if voices:
            self.d.cmd(0x5B)
            return None
        return self.d.cmd(0x40) & 0xFFFFFF != 0         # the place moves with every microsecond


def show(x):
    if isinstance(x, list):
        if x and x[0] == "r":
            return f"<{x[1]}>"
        return " ".join(map(show, x))
    return f"{x:#x}" if isinstance(x, int) and abs(x) > 9 else str(x)
