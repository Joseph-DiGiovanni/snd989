# SPDX-License-Identifier: MIT
"""Builds small sound banks for scenarios, after docs/spec/40-banks.md, 50-midi.md and 60-blocks.md.

    block_bank([sound([play(tone(0))]), sound([play(tone(1, vol=100), delay=10)], flags=1)])
    music_bank([program([tone(0)])], [track((0, note_on(0, 60, 100)), (480, note_off(0, 60)), (480, end()))])

Every function returns bytes, but for the grains and records, which are lists and dictionaries to put into a
bank. A sample is named by its place in the bank's list of samples: SAMPLES, a looping square wave (0) and a
short one-shot (1), unless a list is given.

Block banks have two formats: 1, of the drivers before 3.0.0, and 3, of those from 3.0.0 on. A scenario's
driver sets block_version to the one it takes, and block_bank makes that one unless told otherwise. In the same
way music_version is 1 for the groups and sequences of 2.9.x, and 2 for those from 3.1.3 on."""
import struct

block_version = music_version = 1
driver = None           # the version of the driver, which harness sets
WITH_DATA = (1, 4, 5, 6, 7, 8, 9, 10, 11)       # grains of format 3 whose arguments are in the data after the grains


# ---- samples ----

def adpcm(pcm, loop=False, loop_start=0):
    """ADPCM of 16-bit samples, without filters, made whole frames of 28. A loop goes back to the frame that
    has the sample loop_start; a one-shot is followed by a silent frame that repeats itself, as on the
    discs."""
    pcm = list(pcm) + [0] * (-len(pcm) % 28)
    out, count = b"", len(pcm) // 28
    for i in range(count):
        part = pcm[28 * i:28 * i + 28]
        shift = next((s for s in range(12, 0, -1) if all(-8 << 12 - s <= v <= 7 << 12 - s for v in part)), 0)
        nibbles = [max(-8, min(7, round(v / (1 << 12 - shift)))) & 15 for v in part]
        flags = 0
        if loop:
            flags = 2 | (4 if i == loop_start // 28 else 0) | (1 if i == count - 1 else 0)
        elif i == count - 1:
            flags = 1
        out += bytes([shift, flags]) + bytes(nibbles[k] | nibbles[k + 1] << 4 for k in range(0, 28, 2))
    return out if loop else out + bytes([0, 7]) + bytes(14)


def square(period=56, frames=8, amplitude=0x3000, loop=True):
    """A square wave with a period in samples; 56 is 857 Hz at the center note."""
    return adpcm([amplitude if i % period < period // 2 else -amplitude for i in range(28 * frames)], loop)


SAMPLES = [square(), square(frames=20, loop=False)]


def tone(sample=0, vol=127, pan=0, prio=64, center=-60, fine=0, bend_down=2, bend_up=2, adsr1=0x00FF,
         adsr2=0x1FC0, flags=0,
         low=0, high=127):
    """The 24 bytes of a tone. The envelope unless given rises at once, stays, and falls in 1/6000 s. A center
    note below 0 stands for a sample of 48000 Hz, others for one of 44100 Hz."""
    return struct.pack("<BbbbhbbbbHHHII", prio, vol, center, fine, pan, low, high, bend_down, bend_up, adsr1,
                       adsr2, flags, sample, sample)


# ---- block sounds: a grain is (type, delay, up to 32 bytes) ----

def grain(type, delay=0, *halves):
    """A grain whose arguments are signed 16-bit numbers from +8 on: loops, jumps, registers, random
    choices."""
    return type, delay, struct.pack(f"<{len(halves)}h", *halves)


def play(tone_bytes, delay=0):
    return 1, delay, tone_bytes


def oscillator(target, depth, step, shape=1, number=0, other=0, width=1024, flags=0, start=0, delay=0):
    """Grain 0x04. The step for a rate in Hz is 559240.5 times it."""
    return 4, delay, struct.pack("<BBBBHHBxHI", number, target, other, shape, width, depth, flags, start,
                                 int(step))


def child(index, vol=127, pan=0, delay=0):
    return 5, delay, struct.pack("<iiii", vol, pan, 0, index)


def stop_child(index, delay=0):
    return 6, delay, struct.pack("<iiii", 0, 0, 0, index)


def sound(grains, vol=127, channel=0, pan=0, flags=0):
    return dict(grains=grains, vol=vol, channel=channel, pan=pan, flags=flags)


def _samples(samples):
    data, places = b"", []
    for s in SAMPLES if samples is None else samples:
        places.append(len(data))
        data += s + bytes(-len(s) % 16)
    return data, places


def _container(kind, parts):
    out, at = struct.pack("<II", kind, len(parts)), 8 + 8 * len(parts)
    for p in parts:
        out += struct.pack("<II", at, len(p))
        at += len(p)
    return out + b"".join(parts)


def _id(value):
    return struct.unpack("<I", value.encode().ljust(4)[:4])[0] if isinstance(value, str) else value


def _names(bank, names):
    """The name block: names is a list of (name, index of the sound)."""
    table = [[] for _ in range(32)]
    for name, index in names:
        raw = name.encode().ljust(16, b"\0")[:16]
        table[(raw[0] + raw[4] + raw[8] + raw[12]) % 32].append(raw + struct.pack("<hh", index, 0))
    entries, first = [], []
    for part in table:
        first.append(len(entries))
        entries += part + [bytes(20)]
    head = 0x18 + 64
    return struct.pack("<8s4I32h", bank.encode(), head, head, head, head, *first) + b"".join(entries)


def _short_grain(type, delay, argument, data):
    """The 8 bytes of a grain of format 3; `data` is the bytes that such grains refer to, to which this adds."""
    if type in WITH_DATA:
        value = len(data)
        data += argument[:{1: 24, 9: 24, 4: 16}.get(type, 32)]
    elif type == 0x1A:
        value = struct.unpack_from("<h", argument)[0] & 0xFFFFFF
    else:
        try:
            value = int.from_bytes(struct.pack("<3b", *struct.unpack_from("<3h", argument)), "little")
        except struct.error:
            raise ValueError(f"grain {type:#x} of format 3 has only a byte for each argument") from None
    return struct.pack("<Ii", value | type << 24, delay)


def block_bank(sounds, samples=None, id=0, number=0, flags=4, spu=0x5040, spu_size=None, name="BANK",
               names=None, user=None, kind=3, version=None):
    """A bank of block sounds, given by sound(...) or as dictionaries like its result. names: a list of (name,
    index) for a name block; user: 16 bytes for each sound; version: the format, block_version unless given."""
    version = version or block_version
    data, places = _samples(samples)
    records, grains, grain_data, grain_size = b"", b"", bytearray(), 40 if version == 1 else 8
    flags |= (0x100 if names else 0) | (0x200 if user else 0)
    for s in sounds:
        s = {**sound([]), **s}
        at = len(grains) if s["grains"] else -grain_size & 0xFFFFFFFF
        records += struct.pack("<bbhBxHI", s["vol"], s["channel"], s["pan"], len(s["grains"]), s["flags"], at)
        for type, delay, *rest in s["grains"]:
            argument = bytearray((rest[0] if rest else b"").ljust(32, b"\0"))
            if type == 1:
                argument[16:24] = struct.pack("<II", places[struct.unpack_from("<I", argument, 16)[0]], 0)
            if version == 1:
                grains += struct.pack("<IhH", type, delay, 0) + argument
            else:
                grains += _short_grain(type, delay, argument, grain_data)
    head = 0x40 if version > 1 else 0x3C if flags & 0x300 else 0x34
    grains_at = head + len(records)
    end = grains_at + len(grains) + len(grain_data)
    name_block = _names(name, names) if names else b""
    out = struct.pack("<4s3Ib3x4h6I", b"SBlk", version, flags, _id(id), number, 0, len(sounds), len(grains) // grain_size,
                      len(places), head, grains_at,
                      spu, len(data), len(data) if spu_size is None else spu_size, 0)
    if version > 1:
        out += struct.pack("<I", grains_at + len(grains))
    if head > 0x34:
        out += struct.pack("<II", end if names else 0, end + len(name_block) if user else 0)
    out += records + grains + grain_data + name_block + b"".join(u.ljust(16, b"\0") for u in user or [])
    return _container(kind, [out + bytes(-len(out) % 4), data])


# ---- music: events are bytes, a track is a list of (pulses before, event) ----

def note_on(channel, key, velocity=127): return bytes([0x90 | channel, key, velocity])
def note_off(channel, key): return bytes([0xD0 | channel, key])          # the short form the games use
def midi_note_off(channel, key, velocity=0): return bytes([0x80 | channel, key, velocity])
def program_change(channel, number): return bytes([0xC0 | channel, number])
def control(channel, controller, value): return bytes([0xB0 | channel, controller, value])
def bend(channel, value): return bytes([0xE0 | channel, value & 127,
                                        value >> 7])       # 0 to 16383, 8192 the center
def tempo(microseconds): return b"\xff\x51\x03" + microseconds.to_bytes(3, "big")
def end(): return b"\xff\x2f\x00"


def script(*operations):
    """A script event; operations are bytes or numbers, one after another."""
    return b"\xf0\x75" + b"".join(bytes([o]) if isinstance(o,
                                                           int) else bytes(o) for o in operations) + b"\xf7"


def pulses(n):
    out = [n & 127]
    while n := n >> 7:
        out.insert(0, n & 127 | 128)
    return bytes(out)


def track(*events):
    """An event stream of (pulses, event) pairs. Nothing is added: the last one is normally end()."""
    return b"".join(pulses(n) + e for n, e in events)


def sequence(events, bank="TEST", id=0, tempo=500000, ppq=480, handle=0x03000000, begin=None):
    """A sequence block. `handle` has the part's kind in bits 24 to 28, 0 for a silent part, and its number
    from bit 16 on. begin: where the events begin; without a group that may be 0x28, in place of the handle word."""
    events_at = begin or (0xDC if music_version == 1 else 0xE4)
    out = struct.pack("<4s4b7IhHI", b"MID ", music_version, 0, 8 if handle >> 24 & 31 else 0, 0, _id(id), 0, _id(bank),
                      0, events_at, 0, tempo, ppq, 0, handle)
    out = out.ljust(events_at, b"\0")[:events_at] + events
    return out + bytes(-len(out) % 4)


def group(parts, id="TEST", version=None):
    """A group block of sequence blocks, whose handle words get their numbers. version: music_version unless given."""
    at, places, blocks = 16 + 4 * len(parts), [], []
    for i, p in enumerate(parts):
        handle = struct.unpack_from("<I", p, 0x28)[0] & ~0xFF0000 | i << 16
        blocks.append(p[:0x28] + struct.pack("<I", handle) + p[0x2C:])
        places.append(at)
        at += len(p)
    head = struct.pack("<4s4bII", b"MMID", version or music_version, 0, 0, len(parts), _id(id), 0)
    return head + struct.pack(f"<{len(parts)}I", *places) + b"".join(blocks)


def sequence_file(block):
    """The file commands 4 and 5 load, and the third part of a bank."""
    return struct.pack("<4I", 2, 1, 16, len(block)) + block


def program(tones, vol=127, pan=0):
    return dict(tones=tones, vol=vol, pan=pan)


def tone_record(program=0, note=60, fine=0, vol=127, channel=0, pan=0, kind=1, bank=None, index=0):
    """The record of a sound that plays a program's tones, or, for kinds 6 to 12, links to another bank."""
    return dict(kind=kind, tail=struct.pack("<bbbb", kind, program, note, fine), vol=vol, repeat=0,
                channel=channel, pan=pan, index=index, bank=bank)


def music_record(kind=5, sequence="TEST", vol=127, channel=1, pan=0, repeat=0, index=0, bank=None):
    """The record of music: kind 5 a group, kind 4 one sequence, or part `index` of a group, `repeat`
    times."""
    return dict(kind=kind, tail=struct.pack("<I", _id(sequence)), vol=vol, repeat=repeat, channel=channel,
                pan=pan, index=index, bank=bank)


def music_bank(programs, tracks=None, records=None, samples=None, id="TEST", number=0, flags=4, spu=0x5040,
               spu_size=None,
               kind=1, music=None):
    """A music bank. `tracks` are event streams that become the parts of a group with the bank's id, started
    by its record 0; or give `music`, a sequence or group block, and `records`. Without either the bank has no
    sequences."""
    data, places = _samples(samples)
    if music is None and tracks is not None:
        music = group([t if t[:4] == b"MID " else sequence(t, id) for t in tracks], id)
    if records is None:
        records = [music_record(sequence=id)] if music is not None else []
    record_bytes = b""
    for r in records:
        bank = _id(id if r["bank"] is None else r["bank"])
        record_bytes += struct.pack("<III4shBbhBBI", r["kind"], bank, bank, r["tail"], r["vol"], r["repeat"],
                                    r["channel"], r["pan"], r["index"], 2, 0)
    programs_at = 0x34 + len(record_bytes)
    tones_at = programs_at + 8 * len(programs)
    program_bytes, tones = b"", b""
    for p in programs:
        program_bytes += struct.pack("<bbhI", len(p["tones"]), p["vol"], p["pan"], tones_at + len(tones))
        for t in p["tones"]:
            index = struct.unpack_from("<I", t, 16)[0]
            tones += t[:16] + struct.pack("<II", places[index], index)
    out = struct.pack("<4s3Ib3x4h6I", b"SBv2", 2, flags, _id(id), number, len(records), len(programs),
                      len(tones) // 24, len(places), 0x34,
                      programs_at, tones_at, spu, len(data) if spu_size is None else spu_size, 0)
    parts = [out + record_bytes + program_bytes + tones, data]
    return _container(kind, parts + ([sequence_file(music)] if music is not None else []))
