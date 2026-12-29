# SPDX-License-Identifier: MIT
"""The plans of fuzz.py for versions 3.1.3 to 3.1.7: random banks of the 8-byte grains, streams from the disc, from
memory and from rings with a control block, and random commands. In 3.1.4p24 there are no streams, reads, rings and
reverb, whose commands do nothing.

A plan keeps away from what docs/spec asks a replacement to do differently, and only from that:

- 10-module.md: a shutdown comes twelve ticks or more after a reverb type, with no reverb memory reserved; sound
  chip memory at an address is only taken where it is free, and memory is freed once.
- 20-voices.md: volume channels, voices and reverb types that exist; no tones of priority 127, and none
  that the volume can give it (flags 2 and 4, and over 81); exported 90 and 91
  only for voices reserved with priority 127; twelve ticks pass after each change of a reverb type, and the grain
  0x0B keeps the type; a voice is given back only if nobody can have taken it; the voice lock is not held while a
  stream plays.
- 30-sounds.md: ramps of the pan go to 0 to 359.
- 30-sounds.md, 60-blocks.md: "stop all" only in plans whose banks have no release parts that start children or
  fail, because it passes over sounds that are being stopped, and can wait for them without end.
- 30-sounds.md, 70-streams.md: 0x2D to 0x33 and 0x4F only with handles of streams.
- 10-module.md, "Data to the main processor": no bank is loaded while a data read is under way.
- 40-banks.md: the memory of an unloaded bank and its sequences stays as it was, since voices that die away read there.
  The grains of a bank share no tones. A piece of a bank brings at least the bytes that are missing to 16, and the
  first one all that is in front of part 1. A bank's place belongs to the caller only if he gives it. From 3.1.4 on no
  music bank has sequences, whose memory is lost, but in the build with music.
- Of the seeds up to 3000 the odd ones load no bank after streaming is set up, and in the even ones transfers to the
  sound chip take no time. While the ring has a channel, a reverb type is set for one core at a time, and for none if
  streaming is set up. The main processor's memory is read at once, so that no command comes in between.
- 60-blocks.md, section 13: registers and types that exist or are caught; release parts have no loops, no jumps, no
  0x26 and no 0x08; jumps to marks have a delay, and that of 0x15 and 0x26 is not below 0; no oscillator of a deep
  one's step is a sine. Grains start, stop and become only sounds with a higher index, so that no sound contains
  itself, and those that others become (even indexes) stop nobody at their start: a grain that ends the sound it
  belongs to leaves the original in low memory.
- 70-streams.md: no single file behind a pair; a VPK in a queue only behind one with as many channels, or with flag
  8 behind a file that has one voice; in 3.1.3 only when the header of the file in front has been read. No queue
  behind a VPK, and no VPK, if voices may be lacking, and none behind a VPK that loops: when the stream is stopped
  between two rounds, the voices of the next VPK are lost. Streams do not share voices with tones that die away
  slowly: what the original does with such a voice after streaming is closed depends on memory that it has freed. No
  VPK on two voices and none with flag 0x40. No 0x37 while a stream plays, and no cued stream of what is no file;
  time after a stream with a queue is stopped, which waits for the drive if others have a queue; in 3.1.3 a VPK
  behind another only with flag 8; no loops of files with a header offset over 1984. No VPK is played
  after a file that comes directly from the IOP's memory (0x800), until streaming is set up anew, and no such file
  once a VPK has been queued, which gets its buffers later. Files of ragged
  size are chosen as in plans.py, but may loop. Before 3.1.7 a VPK
  from a ring has the buffers for itself: if its own do not begin with the one that has its header, the original
  goes on in some other memory.
- 70-streams.md, 80-ring.md: before 3.1.7 no ring is opened while a stream plays, and a plan ends where the ring has stopped
  the streams for good.
- 80-ring.md: neither another ring nor a shutdown after one in voice mode.

Where that is not enough, a plan ends before the original reports one of these errors (see ruled_out):

- 0x74, 0x78 (60-blocks.md, "Ending"): it has lost a sound below another, or freed it while its voices sound.
- An error that ends a stream while a file is read, if another stream is started before that read is over: it may get
  the buffer that is read into, and then takes those data for its own header (70-streams.md, "Fast reuse").
- Without an error: it reads a file for a stream that has ended (70-streams.md, "Queues"), which its use of low memory
  tells.
"""
import functools
import os
import random
import re
import struct
import tempfile

import grains as g
import harness
import makebank as mb
import plans
import sc_banks3
import sc_streams as streams
from plans import BANK_SECTORS, DISC_BANKS, OFFSETS, POOL, UNCHANGED, offset_of
from sc_grains3 import branch, copy_register, set_ducking, set_reverb
from sc_sounds3 import LIMITED, OLDEST, QUIETEST, limited

PAUSE, OFF_TICKS = 100e-6, 17e-6     # seconds between two commands, and how far they keep from a tick
NEAR = 500e-6       # seconds, as in plans.py: here a command may come between two pieces of a file from main memory
MID, PRE24, LAST = "3.1.4", "3.1.4p24", "3.1.7"
CUED, REVERB, LOOP, NOT_AHEAD, ONLY_BEHIND, TWO_VOICES, OWN_VOLUME = 1, 2, 4, 8, 0x10, 0x20, 0x40
DISC, IN_IOP, IN_EE = 0, 0x800, 0x2000
RING_EE, RING_EE_BLOCK, RING_IOP, ENDLESS = 0x4000, 0x8000, 0x10000, 0x40000
SLOTS, SLOT, SLOT_EE = 8, 0xC100, 0x20000       # places for files in memory and rings, in the IOP's and the EE's
EE_SLOTS = 0x1E00000
FREE = 0x110000                                 # of the IOP's memory, for either driver: loads go by it
EXTENSION = 7
ANSWERS = plans.ANSWERS | {0x2B, 0x54, 0x65, 0x68, 0x69} - {0x66}
WITH_BANK = {0x11, 0x12, 0x1A, 0x1C}             # commands that want one: a load may have failed
RESULTS = plans.RESULTS | {24, 25, 26, 34, 53, 58, 59, 60, 61, 66, 99, 114, 115, 124, 126}


# ---- random banks ----

def features(pool):
    """What the banks of a pool, and so the plans with them, have: whether "stop all" is safe; tones that keep their
    voices from others; and tones that die away slowly."""
    r = random.Random(f"features {pool}")
    return r.random() < 0.6, r.random() < 0.3, r.random() < 0.5


def volume_of(r):
    return r.choice([127, r.randint(0, 127), r.randint(0, 127), r.randint(60, 127), -1, -2, -4, -5, -6, -7, -37])


def pan_of(r):
    return r.choice([0, r.randint(0, 359), r.randint(0, 359), -1, -3, -5, -6, -7, -37])


def register(r):
    return r.choice([0, 1, 2, 3, 0, 1, -1, -2, -32])


def byte(r):
    return r.choice([r.randint(-128, 127), r.randint(-20, 60), r.randint(-20, 60)])


def tone(r, delay, kept, slow):
    adsr1, adsr2 = plans.envelope(r)
    if not slow:
        adsr2 = adsr2 & ~0x3F | r.randint(0, 10)
    elif r.random() < 0.3:
        adsr2 = r.choice([0x1FCC, 0x1FCE, 0x1FD1])      # heard for some time after the key-off
    flags = r.choice([0, 0, 0, 1, 1, 2, 3, 4, 7, 8, 9, 0x10, 0x11, 0x40]) | (0x20 if kept and r.random() < 0.4 else 0)
    sample, volume, pan, priority = r.randrange(6), volume_of(r), pan_of(r), r.choice([r.randint(0, 126), 64, 64, 126])
    if flags & 6 == 6:
        priority = min(priority, 81)
    out = g.tone(sample, volume, pan, priority,
                 r.choice([-60, -60, 60, r.randint(-90, -30), r.randint(30, 90), -128]), r.randint(0, 127),
                 r.randint(0, 24), r.randint(0, 24), adsr1, adsr2, flags, delay=delay)
    return (9, *out[1:]) if flags & 8 and r.random() < 0.5 else out


def oscillator(r, delay):
    target, shape = r.choice([0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 6]), r.randrange(6)
    depth = r.choice([r.randint(0, 1024), r.randint(0, 200), 1024, 1024 if target == 5 else r.randint(0, 9000)])
    return g.lfo(r.randrange(4), target, shape, depth,
                 r.choice([r.randint(1000, 4000000), r.randint(1000000, 60000000)]), r.randint(0, 2048),
                 r.randrange(4), r.randrange(4), r.randrange(2048), delay=delay)


def plain_grain(r, delay, version, kept, slow):
    """One that neither jumps nor concerns another sound."""
    new = version >= LAST
    return r.choice([
        lambda: tone(r, delay, kept, slow), lambda: tone(r, delay, kept, slow), lambda: tone(r, delay, kept, slow),
        lambda: tone(r, delay, kept, slow), lambda: oscillator(r, delay), lambda: oscillator(r, delay),
        lambda: g.wait(max(delay, 0)),
        lambda: g.random_delay(r.choice([r.randint(0, 40), r.randint(0, 40), -1]), delay),
        lambda: g.random_bend(r.randint(0, 125), delay),
        lambda: g.set_bend(r.randint(-128, 127), delay), lambda: g.add_bend(r.randint(-128, 127), delay),
        lambda: g.set_register(register(r), r.randint(-128, 127), delay),
        lambda: g.random_register(register(r), *sorted((r.randint(-128, 127), r.randint(-128, 127))), delay=delay),
        lambda: g.increment(register(r), delay), lambda: g.decrement(register(r), delay),
        lambda: g.add_register(register(r), r.randint(-128, 127), delay),
        lambda: copy_register(register(r), register(r), delay),
        lambda: g.key_off(delay), lambda: g.silence(delay),
        lambda: g.test(register(r), r.randint(0, 3), byte(r), delay),
        lambda: (7, delay, struct.pack("<ii", EXTENSION, r.choice([0, 0, 1, 1, 4])) + bytes(24)),
        lambda: set_ducking(r.randint(0, 4), r.randint(-1, 6), r.randrange(1 << 7), r.choice([0, 0x4000, 0xC000]),
                            r.randint(0, 0x20000), r.randint(0, 0x20000), delay) if new else g.wait(max(delay, 0)),
        lambda: set_reverb(r.randint(1, 2), -1, r.randint(-1, 1024), r.randint(-1, 127), r.randint(-1, 127),
                           delay) if new else g.wait(max(delay, 0)),
        lambda: g.grain(r.choice([0, 2, 3]), delay=delay),
    ])()


def family_grain(r, delay, index, count, released):
    """One that starts, stops or becomes a sound with a higher index, by its number or by a name in any bank."""
    later = range(index + 1, count)
    if not later:
        return g.wait(max(delay, 0))
    kind, which = r.random(), r.choice(later)
    named = {"name": f"S{which}"} if r.random() < 0.15 else {}
    if kind < 0.7:
        return g.child(-1 if named else which, volume_of(r), pan_of(r), delay, **named)
    if kind < 0.85 or released:
        return g.stop_child(-1 if named else which, delay, **named)
    which = r.choice([i for i in range(index + 1, 12) if i % 2 == 0 and i < count] or [0])
    if not which:
        return g.wait(max(delay, 0))
    return branch(-1 if named else which, delay, **({"name": f"S{which}"} if named else {}))


def failing_grain(r, delay, version):
    unknown = [*range(0x0A if version < LAST else 0x0C, 0x14), *([0x2D, 0x80, 0xFF] if version >= MID else [])]
    return r.choice([lambda: g.end(delay), lambda: g.goto(r.randint(50, 60), max(delay, 1)), lambda: g.loop_exit(delay),
                     lambda: (r.choice(unknown), delay, b""),
                     lambda: (7, delay, struct.pack("<ii", EXTENSION, 2) + bytes(24))])()


def block_grains(r, index, count, version, pool):
    safe, kept, slow = features(pool)
    out = []
    pause = lambda: r.choice([0, 0, 0, 0, 1, 2, -1, r.randint(1, 30), r.randint(20, 120)])
    plain = lambda: plain_grain(r, pause(), version, kept, slow)
    if r.random() < 0.75:
        out.append(tone(r, r.choice([0, 0, 0, 1, 2]), kept, slow))
    for _ in range(r.randint(1, 5)):
        kind = r.random()
        if kind < 0.4:
            out += [plain() for _ in range(r.randint(1, 4))]
        elif kind < 0.55:
            body = [plain() for _ in range(r.randint(1, 3))]
            if r.random() < 0.3:
                body += [g.test(register(r), r.randint(0, 2), byte(r)), g.loop_exit()]
            if r.random() < 0.15:
                body.append(family_grain(r, pause(), index, count, False))
            out += [g.loop_start(max(pause(), 0)), *body, g.loop_end(r.choice([0, r.randint(1, 40), r.randint(1, 40)]))]
        elif kind < 0.68:
            choices, size = r.randint(1, 4), r.randint(1, 2)
            runs = [plain() for _ in range(choices * size)]
            out += [r.choice([g.random_play, g.play_in_turn])(choices, size, pause()), *runs]
        elif kind < 0.75:
            number = r.randint(-2, 2)
            out += [g.mark(number, pause()), plain(), g.test(register(r), r.randint(0, 2), byte(r)),
                    r.choice([lambda: g.goto(number, r.randint(1, 60)),
                              lambda: g.goto_random(number, number + r.randint(0, 1), r.randint(1, 60))])()]
        elif kind < 0.92:
            out.append(family_grain(r, pause(), index, count, False))
        elif kind < 0.97:
            out.append(g.wait_for_voices(max(pause(), 0)))
        else:
            out.append(failing_grain(r, pause(), version))
    if r.random() < 0.4:
        out.append(g.wait(r.choice([g.ALWAYS, r.randint(50, 600)])))
    if r.random() < 0.35:
        out.append(g.release_part(pause()))
        for _ in range(r.randint(1, 4)):
            kind = r.random()
            out.append(family_grain(r, pause(), index, count, True) if kind < 0.3 and not safe
                       else failing_grain(r, pause(), version) if kind > 0.95 and not safe else plain())
    return out[:120]


@functools.lru_cache(200)
def block_bank(seed, version):
    """The sounds of a bank with their limits, and what mb.block_bank needs besides."""
    r, pool = random.Random(f"block 3 {seed}"), seed // POOL
    count, sounds, limits = r.randint(3, 10), [], []
    for i in range(count):
        flags = r.choice([0, 0, 0, 1, 4])
        kind = r.random()
        if kind < 0.35:
            flags |= LIMITED | r.choice([0, QUIETEST, OLDEST, OLDEST, QUIETEST | OLDEST])
        elif kind < 0.45:
            flags |= 2
        if i % 2 == 0 and i:                    # another sound may become this one
            flags &= ~(2 | QUIETEST | OLDEST)
        limits.append(r.choice([1, 1, 2, 2, 3, 5, 0]))
        sounds.append(g.sound(block_grains(r, i, count, version, pool), r.choice([127, 127, 100, r.randint(0, 127)]),
                              r.choice([4, 5, 6, 14] if features(pool)[2] else [0, 0, 1, 2, 3, 4, 5, 14]),
                              r.choice([0, 0, r.randint(0, 359)]), flags))
    names = [(f"S{i}", i) for i in range(count)] if r.random() < 0.5 else None
    user = [bytes([i] * 16) for i in range(count)] if r.random() < 0.4 else None
    return sounds, limits, dict(samples=plans.some_samples(r), number=20 + seed % POOL, names=names, user=user,
                                name=f"B{seed % 100}")


def is_music(seed, version):
    return random.Random(f"kind 3 {seed}").random() < (0.4 if version.music else 0.08)


@functools.lru_cache(200)
def bank_of(seed, version, silent=()):
    """The bytes of a bank and what a planner has to know of it. silent: (sound, grain) that do nothing."""
    if is_music(seed, version):
        if version.music:
            mb.music_version = 2
            data, about = plans.music_bank(seed, version)
            return data, dict(about, named=False, user=False)
        data = mb.music_bank([mb.program([mb.tone(0)])], records=[mb.tone_record(0)] * 3, id="SONG") \
            if version >= MID else sc_banks3.song(1 if seed % 4 == 0 else 2)
        return data, dict(kind="music", sounds=3 if version >= MID else 1, named=False, user=False)
    sounds, limits, more = block_bank(seed, version)
    sounds = [dict(s, grains=[(0, max(x[1], 0) if x[0] != 0x26 else 0, b"") if (i, k) in silent else x
                              for k, x in enumerate(s["grains"])]) for i, s in enumerate(sounds)]
    data = limited(mb.block_bank(sounds, version=3, **more), limits)
    return data, dict(kind="block", sounds=len(sounds), named=bool(more["names"]), user=bool(more["user"]),
                      name=more["name"])


def options_of(plan):
    return {**plans.options_of(plan), "sif_rate": 20000000000, "sif_latency": 0, "poll_step": 1e-6}


ENDS_A_STREAM = (0x34, 0x36, 0x37, 0x48, 0x49)      # those that can come while its next file is read


def reused(run):
    """The errors that ended a stream during a read that was not over when another stream was started."""
    errors = [r for r in run.trace if r.kind == "callback" and r.id == plans.ERROR and r.a0 in ENDS_A_STREAM]
    starts = [c.tick for c in run.checks if re.match(r"operation \d+, stream", c.name) and (c.value or 0) < 0]
    reads = [r for r in run.trace if r.kind == "cd_read"]
    out = []
    for i, read in enumerate(reads):
        # The drive does one read at a time. Behind the last one it has long been idle after so many ticks.
        end = min([read.tick + 60, *(r.tick for r in reads[i + 1:i + 2])])
        out += [e for e in errors if e.time >= read.time and any(e.tick <= t <= end for t in starts)]
    return out


def ruled_out(plan, run):
    """The record of the first error in a run of the original that a replacement must not come to."""
    # It has ended a stream behind whose VPK a file waits, and takes low memory for the stream's buffer (70-streams.md).
    low = {(r.tick, r.address): r for r in run.low if not r.write}
    ended = [r for (tick, address), r in low.items() if address == 0x3C and (tick, 0x10) in low] + reused(run)
    for r in run.trace:
        if r.kind == "callback" and r.id == plans.ERROR and r.a0 in (0x74, 0x78):
            ended.append(r)
            break
    return min(ended, key=lambda x: x.tick, default=None)


def hangs_since(plan, run):
    """The tick in which the reads of all streams stopped for good, or for long. In all versions two threads that wait
    for the end of a DMA can do that, one with a bank load's packet and the other with the control block of a ring in
    the main processor's memory (10-module.md): the last one then does nothing until something else wakes it, not even
    for a new stream, and pieces of those that play come too late. Before 3.1.7 the ring of samples can, too
    (70-streams.md, "Many pieces at once"), which shows in a command that waits without end, or until
    it gives the drive up after five times 480 ticks."""
    records = [r for r in run.trace if r.kind == "sif_dma"]
    started = [c.tick for c in run.checks if re.match(r"operation \d+, stream", c.name) and (c.value or 0) < 0]
    late = [r.tick for r in run.trace if r.kind == "callback" and r.id == plans.ERROR and r.a0 == 0x48]
    # A command that sends something waits with them, and does not return before the next DMA.
    held = [a.tick for a, b in zip(run.checks, run.checks[1:]) if ", record " in b.name and b.tick - a.tick > 20]
    for one, other in zip(records, records[1:]):
        if one.args["size"] == 64 and other.args["size"] == 16 and other.time - one.time < 1e-4:
            after = next((r.tick for r in run.trace if r.context == one.context and r.time > one.time), 1 << 30)
            if any(one.tick < t < after - 20 for t in started + late) or any(one.tick <= t < after for t in held):
                return one.tick
    ticks = [c.tick for c in run.checks]
    gives_up = plan["version"] < LAST and any(b - a > 2000 for a, b in zip(ticks, ticks[1:]))
    if "TimeoutError" not in (run.error or "") and not gives_up:
        return None
    writers = {r.context for r in run.trace if r.register == "LSAX"} - {1, 2}
    threads = writers | {w - 1 for w in writers}            # those that read are among them
    reads = sorted({r.tick for r in run.trace if r.context in threads and r.tick and (
        r.kind in ("cd_read", "other_data") or r.kind == "callback" and r.id == 10)})
    gaps = [a for a, b in zip(reads, reads[1:] + [run.trace[-1].tick + 1000]) if b - a >= 1000]
    return gaps[0] if gaps else None


def silent_in(plan, i):
    return tuple((s, k) for bank, s, k in plan.get("silent", []) if bank == i)


def image_of(plan):
    pool, version = plan["pool"], plan["version"]
    banks = lambda i: bank_of(POOL * pool + i, version, silent_in(plan, i))[0]
    if plan.get("silent"):
        return plans.write_image(os.path.join(tempfile.gettempdir(), f"fuzz-{os.getpid()}.iso"), banks)
    path = os.path.join(tempfile.gettempdir(), f"fuzz-{version}-{pool}.iso")
    return path if os.path.exists(path) else plans.write_image(path, banks)


def banks_in(plan):
    """The places in the pool of the block banks that a plan loads."""
    every = [o for x in plan["operations"] for o in (x[2] if x[1] == "together" else [x[1:]])]
    return sorted({o[1] for o in every if o[0] == "bank" and not is_music(POOL * plan["pool"] + o[1], plan["version"])})


def grains_of(plan):
    """What shrinking may take out: (bank, sound, grain)."""
    return [[i, s, k] for i in banks_in(plan)
            for s, sound in enumerate(block_bank(POOL * plan["pool"] + i, plan["version"])[0])
            for k in range(len(sound["grains"]))]


NAMES = {1: "tone", 4: "oscillator", 5: "child", 6: "stop child", 7: "extension", 8: "branch", 9: "noise",
         0x0A: "ducking", 0x0B: "reverb", 0x14: "wait", 0x15: "loop", 0x16: "loop end", 0x17: "loop exit", 0x18: "end",
         0x19: "random play", 0x1A: "random delay", 0x1B: "random bend", 0x1C: "set bend", 0x1D: "add bend",
         0x1E: "set", 0x1F: "random", 0x20: "increment", 0x21: "decrement", 0x22: "test", 0x23: "mark", 0x24: "go to",
         0x25: "go to one of", 0x26: "wait for voices", 0x27: "play in turn", 0x28: "add", 0x29: "key off",
         0x2A: "silence", 0x2B: "release part", 0x2C: "copy"}


def show_grain(kind, delay, data):
    if kind in (1, 9):
        x = struct.unpack("<BbbbhbbbbHHHII", data)
        text = f"volume {x[1]} pan {x[4]} priority {x[0]} center {x[2]} sample {x[13]} adsr {x[9]:x} {x[10]:x} " \
               f"flags {x[11]:x}"
    elif kind in (5, 6, 8):
        x = struct.unpack_from("<iiii", data)
        text = f"{x[3] if x[3] >= 0 else data[16:].decode()} volume {x[0]} pan {x[1]}"
    elif kind == 4:
        text = str(struct.unpack("<BBBBHHBBHI", data))
    elif kind in (7, 0x0A, 0x0B):
        text = str(struct.unpack_from(f"<{min(len(data), 20) // 4}i", data))
    else:
        text = " ".join(map(str, struct.unpack(f"<{len(data) // 2}h", data)))
    return f"{NAMES.get(kind, hex(kind))} {text}".strip() + (f" @{delay}" if delay else "")


def show_banks(plan):
    out = []
    for i in banks_in(plan):
        sounds, limits, _ = block_bank(POOL * plan["pool"] + i, plan["version"])
        silent = silent_in(plan, i)
        for s, x in enumerate(sounds):
            grains = [show_grain(*y) if (s, k) not in silent else f"- @{y[1]}" if y[1] > 0 else "-"
                      for k, y in enumerate(x["grains"])]
            if any(y[0] != "-" for y in grains):
                out.append(f"bank {i} sound {s} volume {x['vol']} channel {x['channel']} pan {x['pan']} "
                           f"flags {x['flags']:x} limit {limits[s]}: {'; '.join(grains)}")
    return out


# ---- plans ----

SINGLES = [*plans.SINGLES, "2H + 32", "3H - 2048"]
# For the IOP's memory.
SHORT_ENOUGH = [n for n in SINGLES if len(streams.FILES[n][1]) <= SLOT - 0x100 and not n.startswith("ragged")]
PAIRS = [("long", "long2"), ("long2", "long"), ("two", "2H"), ("2H", "two"), ("= H", "= H"), ("short", "short"),
         ("3H", "3H"), ("2H + 16", "2H + 16"), ("middle", "middle"), ("ragged", "ragged 2")]
VPKS = {4096: ("vpk", "vpk two", "vpk short", "vpk parts", "vpk mono", "vpk three", "vpk ragged", "vpk ragged 2"),
        8192: ("vpk 16K",)}


def channels_of(name):
    return struct.unpack_from("<I", streams.FILES[name][1], 0x14)[0]


class Planner(plans.Planner):
    def __init__(self, seed, version, length, shutdowns=True):
        self.seed = seed
        self.safe, self.kept, self.slow = features(seed % 64)
        super().__init__(seed, version, length, shutdowns)

    def started(self):
        self.banks, self.sounds, self.groups, self.pieces, self.reserved = {}, [], [], [], []
        self.streams, self.queued, self.buffers, self.ring = [], set(), 0, None
        self.vpk_queued = False
        self.ring_over = self.few_voices = self.iop_files = self.alone = False
        if self.slow:
            self.together(*(("cmd", 0x4E, x, *((30, 47) if x < 4 else (0, 29))) for x in range(15)))

    def plan(self):
        choices = [(self.play, 28), (self.change, 22), (self.stop, 8), (self.wait, 28), (self.ramp, 6),
                   (self.volumes, 5), (self.load, 7), (self.unload, 1.5), (self.stream, 13), (self.stream_change, 13),
                   (self.registers, 6), (self.reverb, 2.5), (self.ducking, 2), (self.memory, 2), (self.voices, 3),
                   (self.ranges, 1), (self.ask, 6), (self.batch, 4), (self.exports, 5), (self.data_read, 2),
                   (self.ring_work, 2.5), (self.set_up, 1), (self.lock, 0.7), (self.stop_all, 0.6),
                   (self.stop_channels, 1), (self.shutdown, 0.3 if self.shutdowns else 0)]
        if not self.version.streams:
            missing = {self.stream, self.stream_change, self.reverb, self.data_read, self.ring_work, self.set_up}
            choices = [(c, w) for c, w in choices if c not in missing]
        for _ in range(3):
            self.load()
        if self.version.streams:
            self.set_up()
        while len(self.out) < self.length:
            self.r.choices([c for c, _ in choices], [w for _, w in choices])[0]()
        self.wait()
        self.op("cmd", 0x61, 0xFFFF)
        if self.version.streams:
            self.together(("cmd", 0x34), ("ticks", 60), ("cmd", 0x35))
        for number in self.banks:
            self.op("unload", ["r", number])
        self.op("ticks", 10)
        for words in ([0x4A], [0x4B], [0x42, 0], [0x42, 1]):
            self.op("cmd", *words)
        return dict(version=self.version, pool=self.pool, fast=self.fast, operations=self.out)

    # what the words may be

    def volume(self):
        r = self.r
        return r.choice([1024, 1024, r.randint(0, 1024), r.randint(0, 3000), 0, -r.randint(1, 1500), UNCHANGED,
                         r.randint(0, 1024)])

    def pan(self):
        r = self.r
        return r.choice([0, r.randint(0, 359), r.randint(0, 359), -1, -2, r.randint(360, 1000), -r.randint(3, 400)])

    def several(self):
        """The words of 0x21 behind the handle. Flag 4 is a ramp of the pan, which goes to 0 to 359 only."""
        r, flags = self.r, self.r.randrange(32)
        return [flags, self.volume(), r.randint(0, 359) if flags & 4 else self.pan(), self.signed16(), self.signed16()]

    def signed16(self):
        r = self.r
        return r.choice([0, r.randint(-0x8000, 0x7FFF), r.randint(-1600, 1600)])

    def global_register(self):
        return self.r.choice([1, 2, 7, 32, 32, 0, 33])

    # banks

    def load(self):
        r = self.r
        if self.buffers and not self.fast and self.seed <= 3000:
            if self.banks:
                return
            self.together(("cmd", 0x34), ("ticks", 20), ("cmd", 0x35))
            self.streams, self.queued, self.buffers = [], set(), 0
        if len(self.banks) >= 6:
            return self.unload()
        i = r.randrange(POOL)
        seed = POOL * self.pool + i
        if any(known["seed"] == seed for known in self.banks.values()):
            return
        about = bank_of(seed, self.version)[1]
        way = r.choice(["ee", "iop", "disc", "disc", "pieces", "pieces"])
        more = [[sorted(r.random() for _ in range(r.randint(0, 6))), r.randint(0, 3),
                 r.choice(["load", "cmd", "export"]),
                 r.random() < 0.1]] if way == "pieces" else []
        place = r.choice(["", "", "", "place", "own" if self.version >= MID else "place"])
        handle = self.together(("bank", i, way, place, *more), ("cmd", 8))
        if not (more and more[0][3]) and not (about["kind"] == "music" and self.version < MID and seed % 4 == 0):
            self.banks[handle[1]] = dict(about, seed=seed)

    def unload(self):
        if self.banks:
            number = self.r.choice(list(self.banks))
            self.banks.pop(number)
            self.together(("unload", ["r", number]), ("cmd", 8))

    # sounds

    def play_words(self):
        r = self.r
        number = r.choice(list(self.banks))
        bank = self.banks[number]
        index = r.randrange(bank["sounds"]) if r.random() < 0.98 else r.choice([bank["sounds"], -1, 300])
        pitch = r.choice([0, 0, r.randint(-1524, 1524), r.randint(-6000, 6000)])
        bend = r.choice([0, 0, self.signed16()])
        return [["r", number], index, self.volume(), self.pan(), pitch, bend], bank, False

    def play(self):
        r = self.r
        if not self.banks:
            return self.load()
        words, bank, _ = self.play_words()
        kind = r.random()
        if bank["named"] and kind < 0.2:
            handle = self.op("named", r.choice([0, 1]) and words[0], bank["name"], f"S{max(words[1], 0)}", *words[2:],
                             r.choice(["export", "command"]))
        elif bank["kind"] == "block" and kind < 0.4:
            handle = self.op("play5c", words[0], words[1], r.randrange(64) << 2 & 0x7C | 3, *words[2:],
                             *(r.randint(-128, 127) for _ in range(4)))
        elif kind < 0.45:
            self.op("cmd", 0x12, *words)
            return
        elif kind < 0.5:
            handle = self.op("call", 24, *words)
        elif kind < 0.52:
            handle = self.op("cmd", 0x11, -1, *words[1:])
        else:
            handle = self.op("cmd", 0x11, *words)
        self.sounds.append(handle)

    def change_words(self):
        r, h = self.r, self.any()
        return r.choice([
            lambda: [0x1B, h, self.volume(), self.pan()], lambda: [0x1B, h, self.volume(), self.pan()],
            lambda: [0x1B, h, UNCHANGED, self.pan()],
            lambda: [0x1E, h, r.randint(20 * 128, 100 * 128)], lambda: [0x1F, h, self.signed16()],
            lambda: [0x20, h, self.signed16()], lambda: [0x13, h], lambda: [0x14, h], lambda: [0x14, h],
            lambda: [0x21, h, *self.several()],
            lambda: [r.choice([0x16, 0x17, 0x17]), r.randrange(1 << 8)],
            lambda: [0x5E, h, r.randrange(4), r.randint(-128, 127)],
            lambda: [0x67, self.global_register(), r.randint(-128, 127)]])()

    def stop(self):
        r = self.r
        if not self.sounds:
            return
        blocks = [n for n, b in self.banks.items() if b["kind"] == "block"]
        kind = r.random()
        if kind < 0.08 and blocks:
            self.op("call", 30, ["r", r.choice(blocks)], r.randrange(2))
        elif kind < 0.14:
            self.op("call", 128, r.choice(self.sounds[-20:]))
        else:
            self.op("cmd", 0x15, r.choice(self.sounds[-20:]))

    def stop_channels(self):
        """0x61, for streams, too."""
        self.together(("cmd", 0x61, 1 << self.r.randrange(6) | 1 << self.r.randrange(15)),
                      *([("ticks", 60)] if self.queued else []))

    def ramp(self):
        r, h = self.r, self.any()
        ticks, mode = r.choice([0, 1, r.randint(1, 60), r.randint(30, 900)]), r.choice([0, 1, 2, 2, 3, 3, 4, 4])
        target = r.choice([-4, -4, 0, 1024, r.randint(0, 1024), r.randint(-1000, 3000)])
        words = r.choice([
            lambda: [0x22, h, target, ticks, mode], lambda: [0x22, h, target, ticks, mode],
            lambda: [0x23, h, r.randint(0, 359), r.choice([-1, 0, 1]), ticks, mode],
            lambda: [0x24, h, r.randint(20 * 128, 100 * 128), ticks, mode],
            lambda: [0x25, h, r.randint(-0x8000, 0x7FFF), ticks, mode]])()
        if r.random() < 0.15:                   # the exports take periods of 32 bits
            words[-2] = r.choice([ticks, r.randint(65000, 200000)])
            self.op("call", words[0] + 40 - 0x22, *words[1:])
        else:
            self.op("cmd", *words)

    def registers(self):
        r, h = self.r, self.any()
        self.op("cmd", *r.choice([
            [0x26], [0x27, r.randint(-3, 130)], [0x28, h, r.randrange(16)], [0x29, h, r.randrange(16), 5],
            [0x5D, h, r.randrange(5)], [0x5E, h, r.randrange(5), r.randint(-200, 200)],
            [0x5F, h, r.getrandbits(32)], [0x67, self.global_register(), r.randint(-200, 200)],
            [0x67, r.randint(1, 32), byte(r)]]))
        if r.random() < 0.5:
            self.op("global", self.global_register())

    def ducking(self):
        r = self.r
        words = [r.randint(0, 3), r.choice([-1, *range(6)]), r.randrange(1 << 15), r.randint(0, 0x10000),
                 r.randint(0, 0x30000), r.randint(0, 0x30000), 0]
        self.op("cmd", 0x60, *words)

    def ranges(self):
        r = self.r
        if self.slow:
            return
        if r.random() < 0.3:
            self.op("cmd", 0x0D, r.randrange(3), r.randrange(2))
            self.few_voices = True              # half of them for most channels
        elif r.random() < 0.3:
            self.op("cmd", 0x64, r.randrange(2))
        else:
            low = r.choice([0, 0, r.randint(-2, 40)])
            high = r.choice([47, 50, r.randint(max(low, 0), 47)])
            self.op("cmd", 0x4E, r.randrange(15), low, high)
            self.few_voices |= high - low < 36

    def ask(self):
        r, h = self.r, self.any()
        choices = [[0x19, h], [0x19, h], [0x1D, h], [0x41], [0x0C], [0x52], [0x26], [0x5D, h, r.randrange(4)],
                   [0x4C, EXTENSION, r.randint(0, 4), 1, 2, 3, 4, 5], [0x4C, 5, 0, 1, 2, 3, 4, 5],
                   [0x68, EXTENSION, r.randint(0, 4), 8, 1, 2], [0x54, *[0] * 12], [0x2B], [0x42, r.randrange(2)]]
        if self.banks:
            number = r.choice(list(self.banks))
            index = r.randrange(self.banks[number]["sounds"])
            choices += [[0x1A, ["r", number], index], [0x1C, ["r", number], index]]
        if r.random() < 0.5:
            self.op("states", self.sounds[-10:])
        else:
            self.op("cmd", *r.choice(choices))

    def exports(self):
        r, h = self.r, self.any()
        choices = [[37, h], [39, h], [47], [19], [70], [78], [79], [80, r.randint(-2000, 2000)],
                   [84, r.randint(0, 127)], [67, r.randrange(256)], [68, r.randrange(256)], [69, r.randrange(48)],
                   [32, h, self.volume(), self.pan()], [33, h, r.randint(2560, 12800)], [36, h, self.signed16()],
                   [38, h, self.signed16()], [29, h], [27, h], [28, h], [110], [35, h], [18, r.randrange(3)],
                   [16, r.choice(self.channels), r.randint(0, 1024)], [44, h, 1, 2], [45, h, 1], [51],
                   [115, h, r.randrange(4)], [116, h, r.randrange(4), r.randint(-128, 127)],
                   [124, self.global_register()], [125, self.global_register(), r.randint(-128, 127)],
                   [126, h, *self.several()], [126, h, *self.several()]]
        blocks = [n for n, b in self.banks.items() if b["kind"] == "block"]
        if blocks and r.random() < 0.2:
            number = r.choice(blocks)
            self.op("change record", ["r", number], r.randrange(self.banks[number]["sounds"]), r.randint(0, 127),
                    r.choice([0, r.randint(0, 359)]))
        else:
            self.op("call", *r.choice(choices))

    def stop_all(self):
        if self.safe:
            self.together(("cmd", 0x18), ("ticks", self.all_stopped()))

    # streams

    def set_up(self):
        """Streaming on, or off and on again; as Sly 2 has it, or with other sizes."""
        r = self.r
        before = []
        if self.buffers:
            before = [("cmd", 0x34), ("ticks", 20)] if self.queued or r.random() < 0.6 else []
            before += [("cmd", 0x35)]
        self.streams, self.queued, self.iop_files, self.alone, after = [], set(), False, False, []
        self.vpk_queued = False
        if r.random() < 0.5:
            self.buffers, self.half, words = 10, 4096, [10, 0x2000, 0, r.choice([0, 0, 1])]
            after = [("cmd", 0x62, *x) for x in ((0, 0, 3), (1, 4, 8), (2, 9, 9))]
        else:
            self.buffers, self.half = r.randint(1, 6), r.choice([4096, 4096, 4096, 8192])
            words = [self.buffers, 2 * self.half + r.choice([0, 0, 100]), r.randrange(3), r.choice([1, 1, 1, 0])]
        self.together(*before, ("set up", *words, self.half), *after)

    def ring_words(self, shape, name, flags):
        """How a file lies in a ring: the ring's size, where in it the file begins, whether its header tells of no
        end, what the functions of the control block return and whether it has a semaphore."""
        r, half = self.r, self.half
        most = SLOT - 0x100
        step = channels_of(name) * half if shape == "vpk" else half
        if flags & LOOP and not flags & ENDLESS or shape == "vpk":
            size = r.choice([n for n in range(half, most + 1, half) if n >= 5 * step] or [most // half * half])
            place = r.randrange(size // half) * half
        else:
            unit = r.choice([16, 16, 16, 16, 1]) if flags & RING_IOP else 16
            size = r.choice([most, most, r.randint(5 * half, most)]) // unit * unit
            place = r.choice([0, r.randrange(size) // unit * unit])
        functions = [0, 0]
        if flags & RING_IOP and r.random() < 0.4:
            functions = [r.choice([1, 1, 1, 1, 1, 1, 2, 3]), r.choice([1, 1, 1, 1, 1, 1, 2, 3])]
        endless = shape != "vpk" and not flags & LOOP and r.random() < 0.2
        return [size, place, int(endless or bool(flags & ENDLESS)), *functions, r.randrange(2)]

    def stream(self):
        r = self.r
        if not self.buffers:
            return self.set_up()
        behind = r.choice(self.streams[-3:]) if self.streams and r.random() < 0.45 else None
        if behind:
            self.queue(behind)
        else:
            self.new_stream()

    def new_stream(self):
        if self.alone:
            return
        r, second, kind = self.r, 0, self.r.random()
        source = r.choice([DISC, DISC, DISC, IN_IOP, IN_EE, RING_EE, RING_EE_BLOCK, *[RING_IOP] * 7])
        if source == IN_IOP and self.vpk_queued:
            source = IN_EE
        old = self.version < LAST and source >= RING_EE
        flags = r.choice([0, 0, CUED, REVERB, LOOP, LOOP, LOOP | CUED]) | r.choice([0, 0, 0, NOT_AHEAD, ONLY_BEHIND])
        if self.version >= MID and r.random() < 0.3:
            flags |= ENDLESS
        shape = "single"
        if kind < 0.35 and self.buffers > 1:
            (first, second), shape = r.choice(PAIRS), "pair"
        elif kind < 0.5 and not self.few_voices and not self.kept and not self.iop_files and not (old and self.streams):
            first, shape, self.alone = r.choice(VPKS[self.half]), "vpk", old
        else:
            first = r.choice(SINGLES)
        if source == IN_IOP:
            if max(len(streams.FILES[n][1]) for n in (first, second) if n) > SLOT - 0x100:
                first, second, shape = r.choice(SHORT_ENOUGH), 0, "single"
            self.iop_files = True
            flags &= ~ENDLESS               # it would play the driver's memory
        if OFFSETS.get(first, 0) > 1984:
            flags &= ~LOOP
        if first == "junk":
            flags &= ~CUED
        if shape != "vpk" and r.random() < 0.15:
            flags |= OWN_VOLUME
        if shape == "single" and r.random() < 0.15:
            flags |= TWO_VOICES
        if source == DISC and r.random() < 0.1:
            flags |= 0x1000
        ring = self.ring_words(shape, first, flags | source) if source >= RING_EE else []
        volume, pan = r.choice([1024, r.randint(0, 1024), r.randint(0, 1500)]), r.choice([0, r.randint(0, 359), 0xFFFF])
        handle = self.op("stream", first, second, 0, flags, source, r.randrange(4), volume, pan,
                         r.choice([0, 0, 1, 1, 2, 3]), r.choice(["cmd", "cmd", "call"]), 0, *ring)
        self.streams.append(dict(handle=handle, last=shape, loops=shape == "vpk" and flags & LOOP,
                                 source=source, flags=flags,
                                 channels=channels_of(first) if shape == "vpk" else 1))

    def queue(self, stream):
        """A file behind what a stream has already. `last` is the shape of the last file of its queue."""
        r, last, source, second, wait = self.r, stream["last"], stream["source"], 0, 0
        vpks = [n for n in VPKS[self.half] if channels_of(n) == stream["channels"] or stream["flags"] & NOT_AHEAD]
        if source == IN_IOP or self.few_voices or self.kept or self.iop_files:
            vpks = []
        if self.version < LAST and source >= RING_EE and not self.alone:
            vpks = []
        if last == "vpk" and (self.few_voices or self.kept) or stream["loops"]:
            return
        flags = r.choice([0, 0, REVERB]) | (stream["flags"] & NOT_AHEAD)
        if stream["flags"] & OWN_VOLUME and r.random() < 0.8:
            flags |= OWN_VOLUME
        elif last != "vpk" and r.random() < 0.03:
            flags |= OWN_VOLUME
        names = SHORT_ENOUGH if source == IN_IOP else SINGLES
        if last == "pair":
            first, second = r.choice([p for p in PAIRS if source != IN_IOP or p[0] in SHORT_ENOUGH])
        elif vpks and r.random() < 0.6 and (last == "vpk" or stream["flags"] & NOT_AHEAD) \
                and not stream["flags"] & (TWO_VOICES | OWN_VOLUME):
            first, last, wait = r.choice(vpks), "vpk", int(self.version < MID or r.random() < 0.5)
            stream["channels"] = channels_of(first)
            self.vpk_queued = True
        else:
            first, last = r.choice(names), "single"
            if r.random() < 0.3:
                second = r.choice(names)        # one more file behind a VPK, else ignored
        if r.random() < 0.5:
            flags |= r.choice([0, LOOP if OFFSETS.get(first, 0) <= 1984 and not second else 0])
        if first.startswith("vpk") and stream["last"] == "vpk" and self.version < MID:
            flags |= NOT_AHEAD
            stream["flags"] |= NOT_AHEAD
        stream["last"], stream["loops"] = last, last == "vpk" and flags & LOOP
        shape = "vpk" if first.startswith("vpk") else "single"
        ring = self.ring_words(shape, first, flags | source) if source >= RING_EE else []
        self.op("stream", first, second, stream["handle"], flags, source, r.randrange(4), r.randint(0, 1024),
                r.choice([0, r.randint(0, 359)]), 2, r.choice(["cmd", "cmd", "call"]), wait, *ring)
        self.queued.add(stream["handle"][1])

    def stream_modifier(self):
        """Some make a half last less than the 10 ticks in which the driver looks for no change of halves."""
        x = self.r.randint(-3000, 850)
        return x if x < 700 else 700 + 15 * (x - 700)

    def stream_change(self):
        r = self.r
        if not self.streams:
            return self.stream()
        h = r.choice(self.streams[-3:])["handle"]
        ticks = r.choice([0, r.randint(1, 60), r.randint(30, 900)])
        words = r.choice([
            [0x2D, h], [0x2E, h], [0x2E, h], [0x2E, h], [0x13, h], [0x14, h], [0x30, h], [0x31, h],
            [0x32, h], [0x33, h],
            [0x19, h], [0x1B, h, self.volume(), r.choice([-1, -2, r.randint(0, 359)])], [0x36, 0], [0x2F, h], [0x15, h],
            [0x20, h, self.stream_modifier()],
            [0x63, h, r.choice([-1, 0, 1, 2, 3, 9]), r.randint(0, 1100), r.randint(-2, 359)],
            [0x21, h, r.randrange(32), self.volume(), r.randint(0, 359), self.stream_modifier(), 0],
            [0x22, h, r.choice([-4, 0, r.randint(0, 1024)]), ticks, r.randint(0, 4)],
            [0x23, h, r.randint(0, 359), r.choice([-1, 0, 1]), ticks, r.randint(0, 4)],
            [0x4F, h]])
        stops = words[0] in (0x2F, 0x15) or words[0] == 0x22 and words[2] == -4
        if stops and h[1] in self.queued:
            words = [0x2F, h]
            idle = [("cmd", 0x36, 1)] if len(self.queued) > 1 else []
            self.together(*idle, ("cmd", *words), ("ticks", 60))
        elif r.random() < 0.3 and not stops:
            self.op("call", *r.choice([
                [27, h], [28, h], [52, h], [32, h, self.volume(), r.randint(0, 359)],
                [53, h], [58, h], [59, h], [60, h],
                [54, h, self.volume(), r.randint(-2, 359)],
                [126, h, r.randrange(32), self.volume(), r.randint(0, 359), self.stream_modifier(), 0]]))
        else:
            self.op("cmd", *words)

    # the rest

    def ring_work(self):
        r = self.r
        if self.ring is None:
            if self.ring_over:
                return
            if self.streams and self.version < LAST:        # it could stop them all for good then
                self.together(("cmd", 0x34), ("ticks", 20))
                self.streams = []
            voices = r.random() < 0.3
            self.ring = [self.op("ring", 3 if voices else 2, r.randint(0, 1024), r.randint(0, 359), r.choice([2, 3])),
                         voices, False]
            self.ring_over = voices
            return
        ring, voices, playing = self.ring
        kind = r.random()
        if kind < 0.1:
            self.op("ring", 2, 1024, 0, 2)              # refused
        elif not playing:
            self.op("ring start", ring, voices, r.choice([1, 2]), r.choice([44100, 48000, 22050]))
            self.ring[2] = True
        elif kind < 0.4:
            self.op("ring place", ring, voices)
        elif kind < 0.7:
            self.op("cmd", 0x58, r.randint(0, 1024), r.randint(0, 359))
        elif kind < 0.85:
            self.op("cmd", 0x3D)
            self.ring[2] = False
        else:
            self.op("cmd", 0x3C)
            self.ring = None

    def lock(self):
        """Commands while the voice lock is taken. Before 3.1.7 the first that uses it itself gives it back."""
        if self.streams:
            return
        r, times = self.r, self.r.choice([1, 1, 2])
        inside = [("cmd", *self.change_words()) for _ in range(r.randint(0, 4))]
        self.together(*[("cmd", 0x43)] * times, *inside, ("ticks", r.randint(1, 12)), *[("cmd", 0x46)] * times,
                      ("ticks", 1))

    def shutdown(self):
        if self.ring_over:
            return
        r = self.r
        steps = [("cmd", 0x51, 3, 0), ("ticks", 20)]
        if self.queued or r.random() < 0.5:
            steps = [("cmd", 0x34), ("ticks", 20)] + ([("cmd", 0x35)] if self.buffers else []) + steps
        self.together(*steps, ("cmd", 1), ("start",))
        self.started()


# ---- running a plan ----

class Source:
    """A file in a ring in memory with its control block. go_on writes more of it where the driver has read, going
    by the address in the block, as a game does."""

    def __init__(self, d, control, block, memory, ring, size, place, data, repeat, functions, semaphore):
        self.control, self.block, self.memory, self.ring, self.size = control, block, memory, ring, size
        self.data, self.repeat, self.at, self.read = data, repeat, place, place
        self.written = 0                        # of the file
        d.sim.write(block, [size, ring, ring + place, 0x1234, *functions, semaphore] + [0] * 9, control)
        self.write(size)

    def write(self, count):
        while count:
            part = min(count, self.size - self.at)
            if self.repeat is None:
                piece = self.data[self.written:self.written + part].ljust(part, b"\0")
            else:                               # from this place on again and again
                first, piece = self.written, b""
                while len(piece) < part:
                    begin = first + len(piece)
                    if begin >= len(self.data):
                        begin = self.repeat + (begin - self.repeat) % (len(self.data) - self.repeat)
                    piece += self.data[begin:begin + part - len(piece)]
            self.memory[self.ring + self.at:self.ring + self.at + part] = piece
            self.written, self.at, count = self.written + part, (self.at + part) % self.size, count - part

    def go_on(self):
        now = int.from_bytes(self.control[self.block + 8:self.block + 12], "little") - self.ring
        if now != self.read:
            self.write((now - self.read) % self.size)
            self.read = now


class Player(plans.Player):
    answers, results_of = ANSWERS, RESULTS

    def prepare(self):
        """Memory for files and rings, at the same place for both drivers, and as much left free for either."""
        d = self.d
        size = 0x400 + SLOTS * SLOT
        at = d.sim.alloc(size + 0xFFFF)
        d.sim.free(at)
        self.arena = d.sim.alloc(size, at + 0xFFFF & ~0xFFFF) + 0x400
        self.semaphore = 0
        d.leave(FREE)
        self.slots = [None] * SLOTS             # the handle of the stream that uses each, and the ring if it is one
        self.own, self.sizes, self.half, self.reading = {}, {}, 4096, False
        self.sequences = {}         # of a bank: how they begin, and their size
        callback = d.sim.callback
        # The first may not return less than 0: then the original leaves out the pause of the drive after small reads.
        self.functions = [[0, callback(10, 0, 3), callback(11, 3, 3), callback(12, 7, 3)],
                          [0, callback(13, 0, 3), callback(14, 4, 3), callback(15, -5, 3)]]
        record = self.arena - 0x100
        functions = [callback(20 + i, x, 1) for i, x in enumerate((0, 3, -1, 99))]
        d.sim.write(record, [EXTENSION, len(functions), 0, 0, *functions])
        d.sim.write(self.arena - 0x200, [0, 1, 0, 0x7FFF])
        # Its number is the same for both: a stream without an end can read over a ring that has it.
        while self.semaphore < 20:
            self.semaphore = d.sim.call("thsemap", 4, self.arena - 0x200)
        super().prepare()
        d.sim.call("snd989", 93, record)

    def __call__(self, d):
        super().__call__(d)
        self.do_ticks(4)

    def do_start(self):
        self.slots, self.own = [None] * SLOTS, {}
        super().do_start()

    def do_cmd(self, number, *words):
        return None if number in WITH_BANK and not words[0] else super().do_cmd(number, *words)

    def do_batch(self, commands):
        return super().do_batch([c for c in commands if c[0] not in WITH_BANK or c[1]])

    def do_call(self, ordinal, *arguments):
        return None if ordinal in (24, 30) and not arguments[0] else super().do_call(ordinal, *arguments)

    def do_play5c(self, bank, *words):
        return super().do_play5c(bank, *words) if bank else 0

    def do(self, kind, arguments):
        """A remote call takes its time on the console, too, and what a command sets going is done by the next one.
        All begin at the same moments in both drivers, whatever time the last one took, and none of them near a
        tick."""
        result = super().do(kind, arguments)
        if kind != "together":
            time = self.d.sim.time - OFF_TICKS
            self.d.run((time // PAUSE + 1) * PAUSE - time + (PAUSE if time % PAUSE > 0.8 * PAUSE else 0))
        return result

    def do_ticks(self, count):
        rings = [s[1] for s in self.slots if s and s[1]]
        if not rings:
            return super().do_ticks(count)
        for _ in range(count):
            self.d.ticks(1)
            for ring in rings:
                ring.go_on()

    def do_states(self, handles):
        return [int(bool(h) and self.d.cmd(0x19, h) == h) for h in handles]

    def do_global(self, number):
        return self.d.cmd(0x66, number) & 0xFF          # the rest of the word may be a part of an address

    def do_change_record(self, bank, index, volume, pan):
        if bank:
            at = bank + 0x40 + 12 * index
            self.d.sim.write(at, struct.pack("<b", volume))
            self.d.sim.write(at + 2, struct.pack("<h", pan))
            self.d.sim.call("snd989", 109, at)

    # banks

    def do_bank(self, i, way, place, pieces=None):
        d, plan = self.d, self.plan
        data = bank_of(POOL * plan["pool"] + i, plan["version"], silent_in(plan, i))[0]
        where = [0, 0]
        if place:
            part, = struct.unpack_from("<I", data, 8)
            size = struct.unpack_from("<I", data, part + 0x2C)[0] + 63 & ~63
            at = d.cmd(0x47, size)
            if at:
                where = [at, size]
                if place != "own":
                    d.cmd(0x49, at, size)
        more = where + ([int(place == "own" and where[0] != 0)] if d.version >= MID else [])
        handle = self.loaded(i, data, way, more, pieces)
        if place == "own" and where[0]:
            if handle:
                self.own[handle] = where
            else:
                d.cmd(0x49, *where)
        self.sizes[handle] = struct.unpack_from("<I", data, 12)[0]
        if struct.unpack_from("<I", data, 4)[0] == 3:
            head = struct.unpack_from("<I", data, 0x18)[0]
            begin, size = struct.unpack_from("<II", data, head + 8)
            self.sequences[handle] = data[head + begin:head + begin + 12], size
        return self.address(handle)

    def loaded(self, i, data, way, more, pieces):
        """The handle of a bank. A data read is over by then: when the status of both is sent at the same time, a
        thread of the original can wait for the end of the other's DMA (10-module.md)."""
        d = self.d
        for _ in range(9000):           # streams that never end can hold it up for long
            if not self.reading or not d.packet_words(1)[0]:
                break
            self.do_ticks(1)
        self.reading = False
        call = lambda ordinal, *words: harness.signed(d.sim.call("snd989", ordinal, *words))
        sector, offset = DISC_BANKS + BANK_SECTORS * i, offset_of(data, i)
        if way == "disc":
            return call(10, sector, offset, *more) if more[0] else d.load(3, sector, offset)
        if way == "ee":
            return call(111, d.ee_data(data), *more) if more[0] else d.bank(data, "ee", link=False)
        room = d.sim.alloc(len(data) + 64)
        d.sim.write(room + len(data), bytes(64))        # a transfer takes some of what lies behind along
        if way == "iop":
            d.sim.write(room, data)
            handle = call(113, room, *more) if more[0] else d.load(0x59, room)
        else:
            handle = self.in_pieces(data, room, more, *pieces)
        d.sim.free(room)
        return handle

    def in_pieces(self, data, room, more, cuts, ticks, service, given_up):
        """Command 0x6A by pieces that end near the given parts of the file."""
        d, (parts, first, _, samples, _, music) = self.d, struct.unpack_from("<IIIIII", data, 4)
        send = {"load": lambda *w: d.load(0x6A, *w, *more[:2]), "cmd": lambda *w: d.cmd(0x6A, *w),
                "export": lambda *w: harness.signed(d.sim.call("snd989", 129, *w, *more))}
        if more[0]:
            service = "export"
        ends = sorted(first + round(c * (len(data) - first)) for c in cuts)
        if parts > 2:       # none may lie behind the sequences' header or in the 15 bytes after that
            ends = [e if not 16 <= e - music < 32 else music + 32 for e in ends]
        ends = [e for e in ends if e < len(data)] + [len(data)]
        at, missing, results, result = 0, 0, [], 0
        while at < len(data):
            end = next(e for e in ends if e > at)
            end = max(end, at + missing)
            d.sim.write(room, data[at:end])
            result = send[service](room, end - at)
            done = not 1 <= result <= 4
            results.append("done" if done and result else result)
            if done:
                break
            if d.version < PRE24 and missing and end - at > missing:
                at, missing = at + missing, 0           # what came after that is lost
            else:
                at, missing = end, -(end - samples) % 16 if samples < end < (music if parts > 2 else len(data)) else 0
            if given_up and at > len(data) // 2:
                results.append(send[service](0, 0))
                result = 0
                break
            self.do_ticks(ticks)
        if not result:
            send[service](0, 0)     # after a group of the older games the original goes on with that load
        d.check("pieces", results)
        return result

    def do_unload(self, bank):
        """Voices that die away go on using the bank and its sequences in the original, so their memory stays as it was."""
        if not bank:
            return
        d, block = self.d, bank & ~0xFF
        data = d.sim.read(block, bank - block + self.sizes[bank])
        blocks = [(block, data)]
        begin, size = self.sequences.pop(bank, (b"", 0))
        for at in range(0, len(d.sim.ram) if size else 0, 256):
            if d.sim.read(at, 4) == begin[:4] and d.sim.read(at + 8, 4) == begin[8:]:
                blocks.append((at, d.sim.read(at, size)))
        d.cmd(6, bank)
        for at, data in blocks:
            try:
                d.sim.alloc(len(data), at)
            except MemoryError:
                continue            # another copy, which is still in use
            d.sim.write(at, data)
        if bank in self.own:
            d.cmd(0x49, *self.own.pop(bank))

    def do_named(self, bank, bank_name, name, volume, pan, pitch, bend, way):
        bank_name, name = bank_name.encode().ljust(16, b"\0"), name.encode().ljust(16, b"\0")
        if way == "command":
            which = struct.pack("<I4x", bank & 0xFFFFFFFF) if bank else bank_name[:8]
            return self.d.cmd(0x5C, which + struct.pack("<ii", volume, pan) + name
                              + struct.pack("<hh4xI", pitch, bend, 0x3C | bool(bank)))
        at = self.arena - 0x300
        self.d.sim.write(at, bank_name + name)
        words = [bank, 0 if bank else at, at + 16, volume, pan, pitch, bend]
        return harness.signed(self.d.sim.call("snd989", 105, *words))

    def do_read(self, *words):
        self.reading = True
        return super().do_read(*words)

    # streams

    def do_set_up(self, buffers, size, speed, for_data, half):
        done = self.d.cmd(0x2A, buffers, size, speed, for_data)
        if done:                # else, in a plan cut down, the streams from before may still play
            self.half, self.slots = half, [None] * SLOTS
        return done

    def free_slots(self, count):
        for i, s in enumerate(self.slots):
            if s and self.d.cmd(0x19, s[0]) != s[0]:
                self.slots[i] = None
        free = [i for i, s in enumerate(self.slots) if s is None]
        return free[:count] if len(free) >= count else None

    def in_memory(self, name, source, slot, ring, flags):
        """Puts a file into a slot; the word that a command has for it, and the ring if it is one."""
        d, data, place = self.d, streams.FILES[name][1], self.arena + SLOT * slot
        if source == IN_EE:
            d.sim.write(EE_SLOTS + SLOT_EE * slot, data, d.sim.ee)
            return EE_SLOTS + SLOT_EE * slot, None
        if source == IN_IOP:
            d.sim.write(place, data + bytes(SLOT - len(data)))      # a loop sends what lies behind it, too
            return place, None
        size, begin, endless, before, after, semaphore = ring
        repeat = None
        if endless:
            repeat = OFFSETS.get(name, 0) + 48 if not name.startswith("vpk") else 2048
            if not flags & ENDLESS:             # the header tells of more than there will ever be
                at = OFFSETS.get(name, 0)
                order = "little" if data[at:at + 4] == b"pGAV" else "big"
                data = data[:at + 12] + 0x7FFFFF00.to_bytes(4, order) + data[at + 16:]
        elif flags & LOOP:
            data, repeat = data + bytes(-len(data) % self.half), 0
        block_in_ee = source != RING_IOP
        control, block = (d.sim.ee, EE_SLOTS + SLOT_EE * slot) if block_in_ee else (d.sim.ram, place)
        in_ee = source == RING_EE
        memory, start = (d.sim.ee, EE_SLOTS + SLOT_EE * slot + 0x100) if in_ee else (d.sim.ram, place + 0x100)
        functions = self.functions[0][before], self.functions[1][after]
        return block, Source(d, control, block, memory, start, size, begin, data, repeat, functions,
                             self.semaphore if semaphore else -1)

    def streams_play(self):
        numbers = [o[0] for o in self.plan["operations"] if o[1] == "stream"]
        handles = {self.results.get(n, 0) for n in numbers} - {0, 1}
        return any(self.d.cmd(0x19, h) == h for h in handles)

    def do_stream(self, first, second, behind, flags, source, tag, volume, pan, channel, way, wait, *ring):
        d, names = self.d, [n for n in (first, second) if n]
        # A VPK from a ring that is not behind another stream any more has the buffers for itself, or is not played.
        if d.version < LAST and first.startswith("vpk") and source not in (DISC, IN_IOP, IN_EE):
            if not (behind and d.cmd(0x19, behind) == behind) and self.streams_play():
                return 0
        words, used = [streams.FILES[n][0] for n in names], []
        if source:
            slots = self.free_slots(len(names))
            if slots is None:
                return 0
            for name, slot in zip(names, slots):
                at, one = self.in_memory(name, source, slot, ring, flags)
                used.append((slot, one))
                words[len(used) - 1] = at
        # Until the header of the file in front is known. Before 3.1.7 a VPK from a ring goes on in the kernel's memory
        # if what is behind it gets the buffer next to its first one.
        front = next((o for o in reversed(self.plan["operations"]) if behind and o[1] == "stream"
                      and self.results.get(o[0]) == behind), None)
        from_ring = front and d.version < LAST and front[2].startswith("vpk") and front[6] not in (0, IN_IOP, IN_EE)
        # Not as long as what hangs_since takes for a stop of the original, and not for a stream that is over.
        for _ in range(1500 if from_ring else 60 if wait and behind else 0):
            if d.cmd(0x33, behind) or from_ring and d.cmd(0x19, behind) != behind:
                break
            self.do_ticks(1)
        if behind and second and (first, second) not in PAIRS:
            flags |= ONLY_BEHIND        # they are no pair, if the stream is over by now
        words += [0] * (2 - len(words))
        offsets = OFFSETS.get(first, 0), OFFSETS.get(second, 0) if second else 0
        if way == "call":
            pan = pan if pan != 0xFFFF else -1
            handle = harness.signed(d.sim.call("snd989", 49, *words, *offsets, volume, pan, channel, behind, tag,
                                               flags | source))
        else:
            handle = d.cmd(0x2C, *words, volume << 16 | offsets[0], pan << 16 | offsets[1], channel, behind, tag,
                           flags | source)
        for slot, one in used if handle else ():
            self.slots[slot] = (behind if handle == 1 else handle, one)
        return handle
