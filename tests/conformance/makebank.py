# SPDX-License-Identifier: MIT
"""Builds small sound banks for scenarios, after docs/spec/40-banks.md, 50-midi.md and 60-blocks.md.

    block_bank([sound([play(tone(0))]), sound([play(tone(1, vol=100), delay=10)], flags=1)])
    music_bank([program([tone(0)])], [track((0, note_on(0, 60, 100)), (480, note_off(0, 60)), (480, end()))])

Every function returns bytes, but for the grains and records, which are lists and dictionaries to put into a
bank. A sample is named by its place in the bank's list of samples: SAMPLES, a looping square wave (0) and a
short one-shot (1), unless a list is given."""
import struct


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


def block_bank(sounds, samples=None, id=0, number=0, flags=4, spu=0x5040, spu_size=None, name="BANK",
               names=None, user=None, kind=3):
    """A bank of block sounds, given by sound(...) or as dictionaries like its result. names: a list of (name,
    index) for a name block; user: 16 bytes for each sound."""
    data, places = _samples(samples)
    records, grains = b"", b""
    flags |= (0x100 if names else 0) | (0x200 if user else 0)
    for s in sounds:
        s = {**sound([]), **s}
        at = len(grains) if s["grains"] else 0xFFFFFFD8
        records += struct.pack("<bbhBxHI", s["vol"], s["channel"], s["pan"], len(s["grains"]), s["flags"], at)
        for type, delay, *rest in s["grains"]:
            argument = bytearray((rest[0] if rest else b"").ljust(32, b"\0"))
            if type == 1:
                argument[16:24] = struct.pack("<II", places[struct.unpack_from("<I", argument, 16)[0]], 0)
            grains += struct.pack("<IhH", type, delay, 0) + argument
    head = 0x3C if flags & 0x300 else 0x34
    grains_at = head + len(records)
    end = grains_at + len(grains)
    name_block = _names(name, names) if names else b""
    out = struct.pack("<4s3Ib3x4h6I", b"SBlk", 1, flags, _id(id), number, 0, len(sounds), len(grains) // 40,
                      len(places), head, grains_at,
                      spu, len(data), len(data) if spu_size is None else spu_size, 0)
    if head == 0x3C:
        out += struct.pack("<II", end if names else 0, end + len(name_block) if user else 0)
    out += records + grains + name_block + b"".join(u.ljust(16, b"\0") for u in user or [])
    return _container(kind, [out + bytes(-len(out) % 4), data])
def midi_note_off(channel, key, velocity=0): return bytes([0x80 | channel, key, velocity])
def bend(channel, value): return bytes([0xE0 | channel, value & 127,
                                        value >> 7])       # 0 to 16383, 8192 the center
def end(): return b"\xff\x2f\x00"
