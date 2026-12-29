#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Plays all sounds of a game's disc with a sound driver and with a reference, and compares what they do.

    python3 tests/conformance/disc.py --reference ORIGINAL.IRX --module build/989snd.irx \\
        --iso DISC.iso -j 16

The disc is searched for sound banks and for streams, which begin at the start of a sector (docs/spec,
40-banks.md and 70-streams.md). Copies of the same file are played once.

Games also keep banks in packed files. --banks plays such banks from a folder that has them unpacked, each a file.

- Every sound of a block bank is started three times, because grains choose at random: as the bank has it, then
  quieter, to one side and lower; each time until it ends, for at most --seconds, and is then stopped. Sounds that
  depend on their registers are started again with values that let them be heard, from 2.9.5 on.
- Every piece of music plays for --music seconds. Meanwhile the level and the registers its scripts test go
  through their values, up to 127 or, if the reference does not survive that, up to 3, or the
  sections 0 to 10 in register 0 at one level, as in Mz. Ruby's fight, or no registers; it is paused and
  continued, and its volume is faded.
- Every stream is played to its end, in turn as the game's two ways of starting one: cued, and at once.

What is heard with the reference is counted: a sound, piece or stream is heard if a voice is keyed on in its time and
one gets a volume other than 0. "Agree" says little about one that is not. The build of 3.1.7 with music refuses
groups of sequences in the layout of the other versions, as all games have them (50-midi.md, "3.1.7 with music", "Data"),
so for it they are brought into its layout, in which it plays them.

Left out are the sounds with a sine whose step is more than a period, and those that start such a sound. The
original reads other memory than its table there, and sounds different itself when it is loaded elsewhere
(60-blocks.md, "Great steps"). The demo on the European disc of Sly 2 has five.

Two sounds of Jak II are left out with 3.0.0 and 3.0.1, because the original never ends them (60-blocks.md, "3.0.0",
"Families of more than two").

All that both drivers write to the sound chip, transfer, read from the disc and answer must be the same."""
import argparse
import bisect
import collections
import concurrent.futures
import hashlib
import mmap
import os
import struct
import sys
import time

import harness

SECTOR = 2048
Item = collections.namedtuple("Item", "kind sector size count")
TONE, OSCILLATOR, CHILD, BRANCH, TEST, SINE, PERIOD = 1, 4, 5, 8, 0x22, 1, 1 << 27
NOISE = 9       # a tone, too
NEVER_END = {(682858, 31): {29, 30}}       # by sector and count of sounds, in 3.0.0 and 3.0.1


def find(path):
    """The banks and streams of an image, each content once, and how many copies there are of each kind.

    Right behind the end of a file of several channels its header stands once more, and then comes something else.
    Such a copy is not a file and is left out."""
    items, seen, copies, headers = [], set(), collections.Counter(), {}
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as disc:
        for tag, inside in ((b"SBlk", (0x18, 0x20)), (b"SBv2", (0x18, 0x20)), (b"VAGp", (0,)), (b"pGAV", (0,)),
                            (b" KPV", (0,))):
            at = disc.find(tag)
            while at >= 0:
                if at % SECTOR in inside:
                    start = at - at % SECTOR
                    item = bank_at(disc, start, at) if tag.startswith(b"SB") else stream_at(disc, start, tag)
                    if tag == b" KPV" and disc[start:start + SECTOR] == headers.get(start):
                        item = None
                    if item:
                        if tag == b" KPV":
                            headers[start + item.size] = disc[start:start + SECTOR]
                        copies[item.kind] += 1
                        content = hashlib.sha1(disc[start:start + item.size]).digest()
                        if content not in seen:
                            seen.add(content)
                            items.append(item)
                at = disc.find(tag, at + 1)
    return sorted(items, key=lambda i: i.sector), copies


def banks_of(folder):
    """The banks in a folder's files. A path stands in the place of the sector."""
    items = []
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        with open(path, "rb") as f:
            data = f.read()
        item = bank_at(data, 0, *struct.unpack_from("<I", data, 8))
        if not item:
            sys.exit(f"{path} is no bank")
        items.append(item._replace(sector=path))
    return items


def bank_at(disc, start, tag_at):
    kind, parts = struct.unpack_from("<II", disc, start)
    if kind not in (1, 3) or parts not in (2, 3) or tag_at - start != 8 + 8 * parts:
        return None
    end = max(sum(struct.unpack_from("<II", disc, start + 8 + 8 * i)) for i in range(parts))
    music = disc[tag_at:tag_at + 4] == b"SBv2"
    count, = struct.unpack_from("<h", disc, tag_at + (0x14 if music else 0x16))
    return Item("music" if music else "bank", start // SECTOR, end, count)


def stream_at(disc, start, tag):
    if tag == b" KPV":
        size, _, group, rate, channels = struct.unpack_from("<5I", disc, start + 4)
        size = SECTOR + (size + group // 2 - 1) // (group // 2) * (group // 2) * channels if group else 0
    else:
        size, rate = struct.unpack_from(">II" if tag == b"VAGp" else "<II", disc, start + 0x0C)
        size += 48
    if not 4000 <= rate <= 96000 or size < 64 or start + size > len(disc):
        return None
    return Item("stream", start // SECTOR, size, rate)


def content(path, item):
    """The bytes of a bank, from the image or from a file of its own."""
    packed = not isinstance(item.sector, int)
    with open(item.sector if packed else path, "rb") as f:
        f.seek(0 if packed else item.sector * SECTOR)
        return f.read(item.size)


def grains_of(data, count):
    """(index of the sound, type, the bytes of the grain's data) of all grains of a block bank."""
    bank = data[struct.unpack_from("<I", data, 8)[0]:]
    version, = struct.unpack_from("<I", bank, 4)
    records, grains, more = (*struct.unpack_from("<II", bank, 0x1C), struct.unpack_from("<I", bank, 0x34)[0])
    for index in range(count):
        number, first = struct.unpack_from("<4xb3xI", bank, records + 12 * index)
        for grain in range(number):
            if version == 1:
                at = grains + first + 40 * grain
                yield index, bank[at], bank[at + 8:at + 40]
                continue
            word, = struct.unpack_from("<I", bank, grains + first + 8 * grain)
            kind, at = word >> 24, more + (word & 0xFFFFFF)
            yield index, kind, bank[at:at + 32] if kind == TONE or 4 <= kind <= 9 else struct.pack("<I", word & 0xFFFFFF)


def without_a_table(data, count):
    """The sounds of a block bank that have a sine whose point leaves its period, or that start one that has."""
    great, starts = set(), {}
    for index, kind, grain in grains_of(data, count):
        if kind == OSCILLATOR and grain[3] == SINE:
            step, = struct.unpack_from("<I", grain, 12)
            if 2 * step & 0xFFFFFFFF > PERIOD:
                great.add(index)
        elif kind in (CHILD, BRANCH):
            starts.setdefault(index, set()).add(struct.unpack_from("<i", grain, 12)[0])
    while found := {i for i, others in starts.items() if others & great} - great:
        great |= found
    return great


def register_values(data, count):
    """For each sound of a block bank that depends on its registers the values to start it with: 100 if a tone takes its
    volume from one, and those that make its tests come out true."""
    old = struct.unpack_from("<I", data, struct.unpack_from("<I", data, 8)[0] + 4)[0] == 1
    values = collections.defaultdict(set)
    for index, kind, grain in grains_of(data, count):
        if kind in (TONE, NOISE) and -4 <= struct.unpack_from("<b", grain, 1)[0] < 0:
            values[index].add(100)
        elif kind == TEST:
            _, test, value = struct.unpack_from("<3h" if old else "<3b", grain)
            values[index].add(max(-128, min(127, value + {0: -1, 2: 1}.get(test, 0))))
    return {index: sorted(v)[:8] for index, v in values.items()}


# ---- what is played ----

def setup(d):
    d.start()
    buffers = 10 if d.version >= "3" else 1      # as many as Sly 2 has: its files have up to 5 channels
    d.check("disc access", d.cmd(0x2A, buffers, 0x2000, 1, 1))
    # A bank is read in pieces as large as there is memory for. Before the buffers of streams have been taken, a part
    # of what is left could be in a gap that only one of the drivers has.
    d.leave(0xF0000)


def load(d, item, iso=None):
    if item.kind == "music" and d.version == "3.1.7m":
        return d.bank(newer_layout(content(iso, item)))
    if isinstance(item.sector, int):
        bank = d.load(3, item.sector, 0)
        d.cmd(8)
        return bank
    return d.bank(content(None, item))


def newer_layout(data):
    """A music bank whose group has the layout that 3.1.7 with music takes: version 2, and the events of each part 8
    bytes further on. Others, and sequences without a group, are left as they are."""
    begin, size = struct.unpack_from("<II", data, 8 * struct.unpack_from("<I", data, 4)[0])
    group = data[begin + 16:begin + size]           # behind the head of the file of sequences
    if group[:4] != b"MMID" or struct.unpack_from("<h", group, 4)[0] > 1:
        return data
    places = [*struct.unpack_from(f"<{group[7]}I", group, 16), len(group)]
    out = bytearray(group[:places[0]])
    struct.pack_into("<h", out, 4, 2)
    for i, (at, end) in enumerate(zip(places, places[1:])):
        struct.pack_into("<I", out, 16 + 4 * i, len(out))
        events, = struct.unpack_from("<I", group, at + 0x18)
        block = bytearray(group[at:at + events] + bytes(8) + group[at + events:end])
        struct.pack_into("<I", block, 0x18, events + 8)
        out += block
    file = bytearray(data[:begin + 16] + out)
    struct.pack_into("<I", file, begin + 12, len(out))
    struct.pack_into("<I", file, 8 * struct.unpack_from("<I", data, 4)[0] + 4, len(out) + 16)
    return bytes(file)


def until_end(d, handle, limit, step=8):
    for _ in range(0, limit, step):
        if d.cmd(0x19, handle) != handle:
            return True
        d.ticks(step)
    return False


def play_bank(d, item, seconds, times, left_out, registers):
    setup(d)
    bank = load(d, item)
    d.check("loaded", bank != 0)
    ways = ((0x400, -1, 0, 0), (0x180, 90, 0, 0), (0x400, 200, -1524, -0x4000))
    for index in range(item.count):
        if index in left_out:
            continue
        times.append((index, d.sim.time))
        d.check(f"loops {index}", d.cmd(0x1A, bank, index) != 0)
        d.check(f"pitch {index}", d.cmd(0x1C, bank, index))
        for volume, pan, pitch, bend in ways:
            handle = d.cmd(0x11, bank, index, volume, pan, pitch, bend)
            d.check(f"start {index}", handle)
            if handle and not until_end(d, handle, round(240 * seconds)):
                d.cmd(0x1B, handle, 0x200, 300)
                d.ticks(4)
                d.cmd(0x15, handle)
            d.ticks(20)
        for value in registers.get(index, ()) if d.version >= "2.9.5" else ():
            handle = d.cmd(0x5C, bank, 0, 0x400, 0, index, 0, 0, 0, 0, (value & 0xFF) * 0x01010101, 0x47)
            d.check(f"start {index} with {value}", handle)
            if handle:
                until_end(d, handle, round(240 * seconds))
            d.cmd(0x18)
            d.ticks(20)
        d.cmd(0x18)
        d.ticks(2)
    d.cmd(6, bank)
    d.cmd(8)
    d.ticks(2)
    d.check("sound memory", d.cmd(0x4A))


WIDE, NARROW = (0, 1, 2, 3, 5, 10, 64, 127), (0, 1, 2, 3, 2, 1, 0, 1)      # values for the registers


def play_music(d, item, seconds, values, times, iso):
    setup(d)
    bank = load(d, item, iso)
    d.check("loaded", bank != 0)
    ticks = round(240 * seconds)
    for index in range(item.count):
        times.append((index, d.sim.time))
        handle = d.cmd(0x11, bank, index, 0x400, -1, 0, 0)
        d.check(f"start {index}", handle)
        d.ticks(ticks // 4)
        for i in range(48):                 # the level, and each register the games use, through what is tested
            d.cmd(0x27, (i * 37) % 128)
            if values == "sections":
                d.cmd(0x27, 20)
                d.cmd(0x29, handle, *((2, 1) if i == 47 else (0, min(i // 4, 10))))
            elif values:
                d.cmd(0x29, handle, i % 8, values[(i // 8 + i) % 8])
            d.ticks(ticks // 80)
            d.check("registers", [d.cmd(0x28, handle, r) for r in range(16)])
        d.cmd(0x13, handle)
        d.ticks(30)
        d.cmd(0x14, handle)
        d.cmd(0x1B, handle, 0x200, -2)
        d.ticks(ticks // 20)
        d.cmd(0x20, handle, 700)
        d.ticks(ticks // 20)
        d.cmd(0x22, handle, 0, 240, 2)
        d.ticks(260)
        d.check("still there", d.cmd(0x19, handle) == handle)
        d.cmd(0x15, handle)
        d.ticks(60)
    d.cmd(0x18)
    d.cmd(6, bank)
    d.cmd(8)
    d.ticks(2)
    d.check("sound memory", d.cmd(0x4A))


def play_streams(d, items, times):
    """Streams one after another, with a line of the state every quarter of a second."""
    setup(d)
    for n, item in enumerate(items):
        cued = n % 2 == 0
        times.append((item.sector, d.sim.time))
        words = [item.sector, 0, 0x400 << 16, 0, 2, 0] + ([0] if d.version >= "2.9.8" else []) + [int(cued)]
        handle = d.cmd(0x2C, *words)
        d.check(f"start {item.sector}", handle)
        if cued:
            for _ in range(200):
                if d.cmd(0x4F, handle):
                    break
                d.ticks(1)
            d.ticks(5)
            d.cmd(0x2E, handle)
        length = item.size / 16 * 28 / item.count
        for _ in range(round(4 * length) + 40):
            if d.cmd(0x19, handle) != handle:
                break
            d.check("position", [d.cmd(c, handle) for c in (0x30, 0x31, 0x32, 0x33)])
            d.ticks(60)
        d.check(f"ended {item.sector}", d.cmd(0x19, handle))
        d.ticks(4)


# ---- comparing ----

def key_ons(run, times):
    """For each thing played, by its number and the time it began, how many voices were keyed on; 0 if none got a
    volume."""
    counts, begins = {}, [t for _, t in times]
    loud = set()
    for r in run.trace:
        if r.kind not in ("set_param", "set_switch") or r.register not in ("KON", "VOLL", "VOLR") or not r.value:
            continue
        i = bisect.bisect_right(begins, r.time) - 1
        if i < 0:
            continue
        if r.register == "KON":
            counts[i] = counts.get(i, 0) + r.value.bit_count()
        else:
            loud.add(i)
    return {number: counts.get(i, 0) if i in loud else 0 for i, (number, _) in enumerate(times)}


def place_of(item):
    return item.sector if isinstance(item.sector, int) else os.path.basename(item.sector)


def job(name, items, a):
    begin, values, note, left_out, times = time.time(), WIDE, "", (), []
    if items[0].kind == "stream":
        function = lambda d: play_streams(d, items, times)
    elif items[0].kind == "music":
        function = lambda d: play_music(d, items[0], a.music, values, times, a.iso)
    else:
        data = content(a.iso, items[0])
        left_out, registers = without_a_table(data, items[0].count), register_values(data, items[0].count)
        if "3.0.0" <= a.version < "3.1.3":
            left_out |= NEVER_END.get((items[0].sector, items[0].count), set())
        function = lambda d: play_bank(d, items[0], a.seconds, times, left_out, registers)
        if left_out:
            note = f", without {', '.join(map(str, sorted(left_out)))}"
    entry = harness.Scenario(name, function, True, (a.version,), (), {"clear_memory": 1}, ())
    first = harness.run_scenario(entry, a.reference, a.version, a.iso)
    for less, what in ((NARROW, "small register values"), ("sections", "the sections of a boss fight"),
                       (None, "the level alone")):
        if first.error and items[0].kind == "music":
            note, values = f", with {what}, for {first.error.splitlines()[0]}", less
            times.clear()
            first = harness.run_scenario(entry, a.reference, a.version, a.iso)
    heard = key_ons(first, times)
    lines = ["the reference: " + first.error] if first.error else []
    if a.module:
        second = harness.run_scenario(entry, a.module, a.version, a.iso, True)
        lines += ["the module: " + second.error] if second.error else []
        lines += harness.compare(first, second, exact=True)
    silent = [n for n, count in heard.items() if not count]
    head = f"{'FAIL' if lines else 'ok  '} {name}: {len(first.checks)} checks, {len(first.trace)} records"
    head += f", {first.seconds:.0f} s in {time.time() - begin:.0f} s" + f", {sum(heard.values())} key-ons" + note
    if silent:
        head += ", SILENT" + (": " + ", ".join(map(str, silent)) if len(heard) > 1 else "")
    return items[0].kind, not lines, "\n     ".join([head] + lines), first.seconds, len(first.trace), len(left_out), heard


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--reference", required=True, help="the original module")
    p.add_argument("--module", help="the module to compare with it; without one only the reference runs")
    p.add_argument("--version", type=harness.Version, choices=harness.VERSIONS, default="3.1.7")
    p.add_argument("--iso", help="the game's disc")
    p.add_argument("--banks", metavar="FOLDER", help="banks to play as well, each a file")
    p.add_argument("--only", choices=("bank", "music", "stream"), help="one kind of content")
    p.add_argument("--seconds", type=float, default=8, help="the longest time a sound of a block bank plays")
    p.add_argument("--music", type=float, default=120, help="the time a piece of music plays, about")
    p.add_argument("--list", action="store_true", help="only list what is on the disc")
    p.add_argument("-j", type=int, default=1, metavar="N", help="how many to run at the same time")
    a = p.parse_args()
    items, copies = find(a.iso) if a.iso else ([], collections.Counter())
    packed = banks_of(a.banks) if a.banks else []
    items += packed
    copies.update(i.kind for i in packed)
    for kind in ("bank", "music", "stream"):
        own = [i for i in items if i.kind == kind]
        what = {"bank": "sounds", "music": "pieces"}.get(kind)
        more = f", {sum(i.count for i in own)} {what}" if what else \
            f", {sum(i.size / 16 * 28 / i.count for i in own) / 60:.0f} minutes"
        print(f"{kind}: {len(own)} different ones of {copies[kind]}{more}")
    if a.list:
        for i in items:
            print(f"  {i.kind:6} at {place_of(i)}, {i.size} bytes, {i.count}")
        return 0
    todo = [(f"{i.kind} {place_of(i)}", [i]) for i in items if i.kind != "stream" and a.only in (None, i.kind)]
    if a.only in (None, "stream"):
        streams = sorted((i for i in items if i.kind == "stream"), key=lambda i: -i.size)
        groups = [streams[n::max(1, min(200, len(streams)))] for n in range(max(1, min(200, len(streams))))]
        todo += [(f"streams {g[0].sector} and {len(g) - 1} more", g) for g in groups if g]
    good, total, records, left_out, played = 0, 0, 0, 0, collections.defaultdict(list)
    with concurrent.futures.ProcessPoolExecutor(a.j) as pool:
        for future in concurrent.futures.as_completed([pool.submit(job, name, own, a) for name, own in todo]):
            kind, ok, text, seconds, count, without, heard = future.result()
            played[kind] += heard.values()
            good, total, records, left_out = good + ok, total + seconds, records + count, left_out + without
            print(text, flush=True)
    print(f"{good} of {len(todo)} agree, {records} records in {total / 60:.0f} minutes of driver time")
    for kind, counts in played.items():
        what = {"bank": "sounds", "music": "pieces of music"}.get(kind, "streams")
        print(f"{len(counts)} {what}, {sum(map(bool, counts))} of them heard")
    if left_out:
        print(f"{left_out} sounds left out: their sine leaves its table, or the original never ends them")
    return 0 if good == len(todo) else 1


if __name__ == "__main__":
    sys.exit(main())
