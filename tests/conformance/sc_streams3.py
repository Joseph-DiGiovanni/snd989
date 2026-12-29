# SPDX-License-Identifier: MIT
"""Streams as versions 3.1.3 to 3.1.7 play them (docs/spec/70-streams.md, the sections at its end).

The files and commands are those of sc_streams.py. What a scenario expects is worked out from the specification, not
taken from a run."""
import math
import struct

import harness
import makebank
import sc_streams as old
from grains import bank, sound, tone, wait
from harness import scenario
from sc_streams import (CUED, EE, FILES, H, HEADER, LOOP, REVERB, SECTOR, call, disc, errors, finish, play, read_data,
                        setup, state, vag, voices)

LAST = "3.1.7"
MID, FROM_MID = "3.1.4", ("3.1.4", LAST)
NEW = ("3.1.3", *FROM_MID)
SINCE_2913 = ("2.9.13", "3.0.0", *NEW)
SINCE_300 = ("3.0.0", *NEW)
NOT_300 = ("2.9.13", *NEW)          # what 3.0.0 does as PAL
PRELOAD_NOT, TWO_VOICES, OWN_VOLUME, IN_IOP, IN_EE = 8, 0x20, 0x40, 0x800, 0x2000
RING_EE, RING_EE_BLOCK, RING_IOP, ENDLESS = 0x4000, 0x8000, 0x10000, 0x40000     # the last one from 3.1.4 on


def new_scenario(**options):
    return scenario(**{"iso": disc, "versions": NEW, "streams": True, **options})


# Records that hold addresses in the IOP's memory, which are others with a driver of another size. The checks of
# these scenarios look at what is in them.
CALLS, BLOCKS = {"skip": ("callback",)}, {"skip": ("callback", "sif_dma")}


# ---- what is expected ----

def since(d, start=0):
    return d.sim.trace()[start:]


def mark(d):
    return len(d.sim.trace())


def writes(d, start, *registers):
    """(register, voice or core, value) of the writes since a mark."""
    return [(r.register, r.where, r.value) for r in since(d, start) if r.register in registers]


def disc_reads(d, start=0):
    return [(r.sector, r.count) for r in since(d, start) if r.kind == "cd_read"]


def causes(d, start=0):
    """The errors since a mark, each its cause and first value."""
    return [(r.a0, r.a1) for r in since(d, start) if r.kind == "callback" and r.id == 1]


def pieces(d, start=0):
    """(address, size) of the transfers to the sound chip."""
    return [(r.spu, r.size) for r in since(d, start) if r.kind == "voice_trans"]


def square(x):
    return x * x // 127


def level(v, pan, channel=127, channel_pan=0, part=127, part_pan=0):
    """VOLL and VOLR of a stream's voice that has just been started, its channel's volume being 1024. v, channel and
    part are in 127ths. Output mode 0, angles in the front half only."""
    a = 258 * square(v) * 127 // 127 * square(channel) // 127 * square(part) // 127
    i = (pan + channel_pan + part_pan + 90) % 360
    if i == 180:                        # straight to the right
        return 0, a >> 1
    assert i < 180 and i != 1
    return tuple(a * int(16383 * f(math.radians(i / 2))) // 16383 >> 1 for f in (math.cos, math.sin))


def tail(version):
    return (0x88FF, 0x9FC6) if version >= LAST else (0x080F, 0x1FC0)


def base(d):
    """The address of the first stream buffer in the sound chip."""
    return pieces(d)[0][0]


# ---- voices and registers ----

@new_scenario(versions=SINCE_300)
def voice_is_cleared_when_taken(d):
    """At the command, before anything has been read; and when a file with several channels gets its other voices."""
    setup(d, 3)
    start = mark(d)
    a = play(d, "middle")
    d.check("mono", writes(d, start, "VOLL", "VOLR", "NON"), [("VOLL", 0, 0), ("VOLR", 0, 0), ("NON", 0, 0)])
    start = mark(d)
    b = play(d, "two", "two")
    d.check("pair", writes(d, start, "VOLL", "VOLR"), [("VOLL", 1, 0), ("VOLR", 1, 0), ("VOLL", 2, 0), ("VOLR", 2, 0)])
    finish(d, a)
    finish(d, b)
    start = mark(d)
    c = play(d, "vpk short")
    d.check("first of a VPK", writes(d, start, "VOLL", "VOLR"), [("VOLL", 0, 0), ("VOLR", 0, 0)])
    d.ticks(13)
    d.check("the other", writes(d, start, "VOLL", "VOLR")[2:4], [("VOLL", 1, 0), ("VOLR", 1, 0)])
    finish(d, c)


@new_scenario()
def registers_at_the_start(d):
    """LSAX is 0x5000 at first, a VAG starts behind its header, a VPK at the buffer's begin."""
    setup(d, 2)
    adsr = tail(d.version)
    names = ("VOLL", "VOLR", "PITCH", "LSAX", "SSA", "ADSR1", "ADSR2")
    start = mark(d)
    handle = play(d, "two", volume=700, pan=30)
    d.ticks(26)
    left, right = level(700 * 127 >> 10, 30)
    at = base(d)
    d.check("VAG", writes(d, start, *names)[2:9], [
        ("VOLL", 0, left), ("VOLR", 0, right), ("PITCH", 0, 0x1000), ("LSAX", 0, 0x5000), ("SSA", 0, at + HEADER),
        ("ADSR1", 0, adsr[0]), ("ADSR2", 0, adsr[1])])
    finish(d, handle)
    start = mark(d)
    handle = play(d, "vpk two", pan=0)
    d.ticks(15)
    d.check("VPK", [w for w in writes(d, start, *names[3:]) if w[1] < 2][:8], [
        ("LSAX", 0, 0x5000), ("SSA", 0, at), ("ADSR1", 0, adsr[0]), ("ADSR2", 0, adsr[1]),
        ("LSAX", 1, 0x5000), ("SSA", 1, at + H), ("ADSR1", 1, adsr[0]), ("ADSR2", 1, adsr[1])])
    finish(d, handle)


@new_scenario(versions=SINCE_2913)
def loop_address_only_for_two_halves(d):
    """A file that fits in one half leaves LSAX alone after the start."""
    setup(d)
    for name, more in (("short", 0), ("= H", 0), ("H + 16", 1), ("2H", 1)):
        start = mark(d)
        finish(d, play(d, name))
        d.check(name, len(writes(d, start, "LSAX")), 1 + more)


@new_scenario(versions=SINCE_2913)
def stopped_voices_are_muted(d):
    """VOLL, VOLR and PITCH are 0 before the key-off, in the tick in which a stopped stream ends; not at a file's own end."""
    setup(d, 2)
    handle = play(d, "long", "long2")
    d.ticks(100)
    d.cmd(0x2F, handle)
    start = mark(d)
    finish(d, handle)
    zero = [(r, v, 0) for v in (0, 1) for r in ("VOLL", "VOLR", "PITCH")]
    d.check("stopped", writes(d, start, "VOLL", "VOLR", "PITCH", "KOFF")[:7], zero + [("KOFF", 0, 3)])
    handle = play(d, "two")
    d.ticks(50)
    start = mark(d)
    finish(d, handle)
    d.check("ended", writes(d, start, "VOLL", "VOLR", "PITCH", "KOFF")[:1], [("KOFF", 0, 1)])


@new_scenario()
def volumes_are_squared_one_by_one(d):
    """The stream's volume, and for a VPK those of the channel and the part."""
    setup(d, 2)
    for volume, pan in ((1024, 0), (512, 90), (700, 270), (100, 45), (7, 0)):
        handle = play(d, "middle", volume=volume, pan=pan)
        d.ticks(60)
        v = d.sim.voice(0)
        d.check(f"{volume} at {pan}", (v.volume_left, v.volume_right), level(volume * 127 >> 10, pan))
        d.cmd(0x2F, handle)
        finish(d, handle)
    handle = play(d, "vpk parts", volume=900)
    d.ticks(60)
    d.check("second channel", (d.sim.voice(1).volume_left, d.sim.voice(1).volume_right), level(111, 0, 64, 90))
    d.cmd(0x63, handle, 9, 512, 0)
    d.check("and its part", (d.sim.voice(1).volume_left, d.sim.voice(1).volume_right), level(111, 0, 64, 90, 63))
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario(versions=SINCE_2913)
def volumes_over_1024(d):
    """In 3.1.7 nothing is louder than 1024; before, the values overflow."""
    setup(d)
    for volume in (1100, 1500, 4000):
        for pan in (0, 90):
            handle = play(d, "middle", volume=volume, pan=pan)
            d.ticks(60)
            v = d.sim.voice(0)
            d.check(f"{volume} at {pan}", (v.volume_left, v.volume_right), level(127, pan) if d.version >= MID else None)
            d.cmd(0x2F, handle)
            finish(d, handle)


@new_scenario()
def pan_of_a_part(d):
    """0x63 turns a part of a VPK, by the angle as it is given."""
    setup(d, 2)
    handle = play(d, "vpk parts", pan=0)
    d.ticks(60)
    for part, volume, pan in ((3, 1024, 90), (3, 512, 45), (9, 1024, -90), (9, 1024, -2), (9, 1024, -1)):
        d.cmd(0x63, handle, part, volume, pan)
        voices(d, f"part {part}, {volume}, {pan}")
        if part == 3:
            d.check("left", (d.sim.voice(0).volume_left, d.sim.voice(0).volume_right),
                    level(127, 0, 127, 270, volume * 127 >> 10, pan))
    d.cmd(0x63, handle, 3, 2000, 0)     # 248 in 127ths, of which 8 bits with a sign stay: -8
    d.check("too much is silent", (d.sim.voice(0).volume_left, d.sim.voice(0).volume_right), (0, 0))
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario()
def volume_ends_a_fade(d):
    """0x1B with a volume of 0 or more ends a volume ramp; with a negative one or none it goes on from the new value."""
    setup(d)
    for volume, stops in ((512, True), (0x7FFFFFFF, True), (-100, False)):
        handle = play(d, "long")
        d.ticks(40)
        d.cmd(0x22, handle, 0, 100, 0)
        d.ticks(20)
        d.cmd(0x1B, handle, volume, -2)
        start = mark(d)
        d.ticks(40)
        d.check(f"volume {volume} ends it", not writes(d, start, "VOLL"), stops)
        d.cmd(0x2F, handle)
        finish(d, handle)


@new_scenario()
def several_values_at_once(d):
    """Export 126: which of volume, pan, pan by a ramp and pitch are set."""
    setup(d)
    handle = play(d, "long", volume=800)
    d.ticks(40)
    for mask, volume, pan, pitch in ((1, 512, 90, 700), (2, 1024, 90, 700), (8, 1024, 0, 700), (11, 1024, 0, 0)):
        d.check(f"mask {mask}", call(d, 126, handle, mask, volume, pan, pitch, 0) == handle, True)
        voices(d, f"with mask {mask}")
    call(d, 126, handle, 6, 1024, 90, 0, 0)
    d.check("not yet", d.sim.voice(0).volume_left == d.sim.voice(0).volume_right, True)
    d.ticks(15)
    voices(d, "half way")
    d.ticks(20)
    d.check("there", (d.sim.voice(0).volume_left, d.sim.voice(0).volume_right), level(127, 90))
    before = d.voice(0)
    call(d, 126, handle, 16, 0, 0, 0, 0x3000)
    d.check("no pitch bend", d.voice(0) == before, True)
    call(d, 126, handle, 1, 0, 0, 0, 0)
    d.check("silent", d.sim.voice(0).volume_right, 0)
    d.cmd(0x2F, handle)
    finish(d, handle)
    d.check("stale", call(d, 126, handle, 1, 1024, 0, 0, 0), 0)


@new_scenario()
def pan_ramp_ends_a_volume_ramp(d):
    """With its first step, whichever of the two was started first."""
    setup(d)
    for commands in (((0x22, 0, 100, 0), (0x23, 90, 0, 20, 0)), ((0x23, 90, 0, 20, 0), (0x22, 0, 100, 0))):
        handle = play(d, "long")
        d.ticks(40)
        for number, *words in commands:
            d.cmd(number, handle, *words)
        d.ticks(30)
        start = mark(d)
        voices(d, "when the pan is there")
        d.ticks(80)
        d.check("no more", writes(d, start, "VOLL", "VOLR"), [])
        d.check("still heard", d.sim.voice(0).volume_right > 0x3000, True)
        d.cmd(0x2F, handle)
        finish(d, handle)


@new_scenario(versions=SINCE_2913)
def commands_while_it_loads(d):
    """Which of them write to the voice of a stream whose first file does not play yet."""
    setup(d)
    handle = play(d, "middle")
    silent = [("VOLL", 0, 0), ("VOLR", 0, 0)]
    as_in_pal = d.version == "3.0.0"
    for words, wanted in (((0x1B, handle, 300, 40), silent * as_in_pal), ((0x20, handle, 64), [("PITCH", 0, 0)] * as_in_pal),
                          ((0x22, handle, 100, 5, 0), []), ((0x09, 2, 700), silent),
                          ((0x2D, handle), silent + [("PITCH", 0, 0)]), ((0x2E, handle), []),
                          ((0x2F, handle), silent * as_in_pal)):
        start = mark(d)
        d.cmd(*words)
        d.check(f"{words[0]:#x}", writes(d, start, "VOLL", "VOLR", "PITCH"), wanted)
    start = mark(d)
    finish(d, handle)
    d.check("at its end", writes(d, start, "VOLL", "VOLR", "PITCH", "KOFF")[-5:-1], silent + [("PITCH", 0, 0), ("KOFF", 0, 1)])


@new_scenario(versions=NOT_300)
def cued_file_is_watched_later(d):
    """LSAX comes in the second tick in which the file plays and is not paused; the one of the key-on counts."""
    setup(d)
    for flags in (0, CUED):
        begin = mark(d)
        handle = play(d, "middle", flags=flags)
        while not [w for w in writes(d, begin, "KON") if w[2]]:
            d.ticks(1)
        if flags:
            d.ticks(5)
            d.check("not yet", len(writes(d, begin, "LSAX")), 1)
            d.cmd(0x2E, handle)
        first = d.sim.tick
        while len(writes(d, begin, "LSAX")) < 2:
            d.ticks(1)
        d.check("ticks", d.sim.tick - first, 2 if flags else 1)
        d.cmd(0x2F, handle)
        finish(d, handle)


# ---- ends ----

@new_scenario(versions=NOT_300)
def very_short_files(d):
    """The envelope is looked at after more than 32 bytes; before that, a stream is given 120 ticks."""
    setup(d)
    for size, ticks in ((16, 122), (32, 122), (48, 122), (64, 4), (80, 3)):
        at = d.sim.alloc(4 * SECTOR)
        d.sim.write(at, vag(size))
        handle = play(d, at, flags=IN_IOP)
        begin = d.sim.tick              # the voice is keyed on in the next one
        while d.cmd(0x4F, handle) != -1 and d.sim.tick < begin + 200:
            d.ticks(1)
        d.check(f"{size} bytes", d.sim.tick - begin, ticks)
        d.ticks(3)
        d.sim.free(at)


@new_scenario(versions=NOT_300)
def very_short_file_ends_its_queue(d):
    """What is queued behind a file that is given up is not played."""
    setup(d)
    handle = play(d, "two blocks")
    play(d, "short", behind=handle, what="queued")
    start = mark(d)
    finish(d, handle)
    d.check("one key-on", [w[2] for w in writes(d, start, "KON") if w[2]], [1])
    d.check("reads", {s for s, _ in disc_reads(d)}, {FILES["two blocks"][0]})


def voice_written_by_others(outside):
    """The voice is started again by another module, in its buffer or far from it."""
    def run(d):
        """An address that goes back within a half, or lies outside the buffer: the whole stream ends."""
        setup(d, 2)
        d.sim.call("snd989", 100, d.sim.callback(1, args=3))
        handle = play(d, "long")
        play(d, "short", behind=handle, what="queued")
        d.ticks(75)
        at = base(d) + (0x20000 if outside else HEADER)
        d.sim.call("libsd", 9, 0x2040, at)      # sceSdSetAddr, SSA of voice 0
        d.sim.call("libsd", 7, 0x1500, 1)       # sceSdSetSwitch, KON of core 0
        d.ticks(4)
        d.check("ended", d.cmd(0x4F, handle), -1)
        cause, *values = [(r.a0, d.handle(r.a1) == d.handle(handle), r.a2) for r in since(d) if r.kind == "callback"][0]
        d.check("cause", [cause, values[0]], [0x35 if outside else 0x37, True])
        d.check("its address", 0 <= values[1] - at < 0x1000 if outside else values[1] == 0, True)
    return run


new_scenario(name="voice goes back")(voice_written_by_others(False))
new_scenario(name="voice leaves its buffer")(voice_written_by_others(True))


@new_scenario(versions=SINCE_2913)
def pair_starts_with_its_right_side(d):
    """Files that fit in one half: both voices start when the second file is in the chip."""
    setup(d, 2)
    for left, right in (("short", "tiny"), ("tiny", "short")):
        start = mark(d)
        handle = play(d, left, right)
        while not writes(d, start, "SSA"):
            d.ticks(1)
        first = next(i for i, r in enumerate(since(d, start)) if r.register == "SSA")
        d.check("pieces before the start", sum(r.kind == "voice_trans" for r in since(d, start)[:first]), 2)
        finish(d, handle)


@new_scenario(versions=SINCE_2913)
def times_of_a_loop(d):
    """What is left of a looping file: 0, from 3.1.4 on -1, also while it loads."""
    setup(d)
    left = -1 if d.version >= MID else 0
    for name in ("short", "middle"):
        handle = play(d, name, flags=LOOP)
        d.check("loading", d.cmd(0x32, handle), left)
        d.ticks(60)
        d.check("playing", d.cmd(0x32, handle), left)
        d.check("length", d.cmd(0x33, handle), (len(FILES[name][1]) - HEADER) // 16 * 28 * 1024 // 48000)
        d.cmd(0x2F, handle)
        finish(d, handle)
    d.check("stale", [d.cmd(n, handle) for n in (0x31, 0x32, 0x33)], [0, 0, 0])


# ---- the drive ----

@new_scenario()
def data_reads_are_exact(d):
    """0x38 reads as many sectors as are wanted, also in the last piece."""
    setup(d)
    first = FILES["data"][0]
    for count in (1, 2, 3, 7):
        start = mark(d)
        read_data(d, 0, count)
        d.cmd(0x36, 1)
        d.check(f"{count} sectors", disc_reads(d, start),
                [(first + at, min(2, count - at)) for at in range(0, count, 2)])


@new_scenario()
def broken_off_read_has_an_error(d):
    """After 0x37 the status packet gets the error 1, and export 66 gives it."""
    setup(d)
    d.sim.write(d.packet, [1] * 8, d.sim.ee)
    read_data(d, 0, 40)
    d.ticks(3)
    d.check("broken off", d.cmd(0x37), 1)
    d.ticks(60)
    words = d.packet_words()
    d.check("packet", (words[0], words[4]), (0, 1))
    d.check("error", call(d, 66), 1)
    d.sim.write(d.packet, [1] * 8, d.sim.ee)
    read_data(d, 0, 4)
    d.ticks(60)
    words = d.packet_words()
    d.check("then right", (words[0], words[4]), (0, 0))


@new_scenario(versions=(LAST,))
def pause_after_a_small_read(d):
    """A read that follows in the same tick on one of a single sector waits for 1 ms; after longer ones it does not."""
    setup(d)
    handle = play(d, "long")
    d.ticks(40)
    records = [r for r in d.sim.trace() if r.kind in ("cd_read", "cd_done")]
    gaps = [round(1000 * (b.time - a.time), 1) for a, b in zip(records, records[1:]) if a.kind == "cd_done"]
    d.check("milliseconds from a read's end to the next read", gaps[:3], [1.0, gaps[1], gaps[2]])
    d.check("no pause", max(gaps[1:3]) < 0.5, True)
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario(versions=SINCE_2913)
def drive_speed_before_streaming(d):
    """Exports 62 and 64 without streaming: spindlctrl is 1, in 3.1.7 0, until 0x2A has set it."""
    d.start()
    at = d.sim.alloc(2 * SECTOR)

    def read():
        d.check("read", [call(d, 62, FILES["data"][0], 1, at), call(d, 64, 0), call(d, 66)], [1, 0, 0])
        return [r.mode for r in d.sim.trace() if r.kind == "cd_read"][-1] & 255
    d.check("at first", read(), 0 if d.version >= LAST else 1)
    d.check("set up", d.cmd(0x2A, 1, 2 * H, 3, 1), 1)
    d.cmd(0x35)
    d.check("after it", read(), 3)


@new_scenario(versions=SINCE_2913)
def read_of_nothing(d):
    """Export 62 with 0 sectors and no streaming: 3.1.7 answers 0 and leaves the drive alone."""
    d.start()
    at = d.sim.alloc(SECTOR)
    start = mark(d)
    d.check("result", call(d, 62, FILES["data"][0], 0, at), 0 if d.version >= MID else 1)
    call(d, 64, 0)
    d.check("reads", len(disc_reads(d, start)), 0 if d.version >= MID else 1)
    d.check("set up", d.cmd(0x2A, 1, 2 * H, 1, 1), 1)
    start = mark(d)
    d.check("then", [call(d, 62, FILES["data"][0], 0, at), call(d, 64, 0)], [1, 0])
    d.ticks(3)
    d.check("reads then", disc_reads(d, start), [])


@new_scenario()
def waiting_thread_before_the_packet(d):
    """A thread in export 64 goes on before the status packet is sent."""
    setup(d)
    read_data(d, 0, 2)
    jump = [0x0C000000 | d.sim.function(*f) >> 2 & 0x3FFFFFF for f in (("snd989", 64), ("cdvdman", 5))]
    code = [0x27BDFFE8, 0xAFBF0014, jump[0], 0x24040000, jump[1], 0, 0x8FBF0014, 0, 0x03E00008, 0x27BD0018]
    at = d.sim.alloc(4 * len(code))
    d.sim.write(at, code)
    d.sim.start_call(at, priority=8)      # it waits, then has the drive stand by
    d.ticks(20)
    kinds = [r.kind for r in since(d) if r.kind == "cd_command" or r.kind == "sif_dma" and r.size == 16]
    d.check("order", kinds, ["cd_command", "sif_dma", "sif_dma"])


@new_scenario(iso=True)
def files_are_found(d):
    """0x69 and export 127: a file of the disc's file system, by its path."""
    d.start()
    errors(d)
    found = EE + 0x100
    path = b"\\SYSTEM.CNF;1".ljust(32, b"\0")
    d.check("streaming is not set up", d.cmd(0x69, found, path), 0)
    d.check("cause", causes(d), [(0x39, 0)])
    d.check("set up", d.cmd(0x2A, 1, 2 * H, 1, 0), 1)
    d.check("no buffer for data", d.cmd(0x69, found, path), 0)
    d.check("cause then", causes(d)[1:], [(0x3A, 0)])
    d.cmd(0x35)
    d.check("set up again", d.cmd(0x2A, 1, 2 * H, 1, 1), 1)
    start = mark(d)
    d.check("found", d.cmd(0x69, found, path), 1)
    sent = [(r.ee, r.size) for r in since(d, start) if r.kind == "sif_dma"]
    d.check("sent", sent, [(found, 0x24)])
    sector, size = d.sim.words(found, 2, d.sim.ee)
    d.check("place and size", (sector, size))
    d.check("name", bytes(d.sim.ee[found + 8:found + 24]), b"SYSTEM.CNF;1".ljust(16, b"\0"))
    start = mark(d)
    d.check("not there", d.cmd(0x69, found, b"\\NOTHING.HER;1".ljust(32, b"\0")), 0)
    d.check("nothing sent", [r.ee for r in since(d, start) if r.kind == "sif_dma"], [])
    at = d.sim.alloc(256)
    d.sim.write(at, path)
    d.check("export", call(d, 127, at + 64, at), 1)
    d.check("the same", d.sim.words(at + 64, 2), [sector, size])


@new_scenario()
def file_search_behind_streams(d):
    """All stream reads that are due go before it, and the commands behind it wait."""
    setup(d, 2)
    a, b = play(d, "middle"), play(d, "two")
    d.check("not there", d.cmd(0x69, EE + 0x80000, b"\\A;1".ljust(32, b"\0")), 0)
    d.check("both have been loaded", [d.cmd(0x4F, h) for h in (a, b)], [1, 1])
    finish(d, b)
    finish(d, a)


@new_scenario()
def file_search_beside_a_data_read(d):
    """It is refused: the packet gets 1 at +0 and the error 0x13."""
    setup(d)
    errors(d)
    read_data(d, 0, 8)
    d.check("refused", d.cmd(0x69, EE + 0x80000, b"\\A;1".ljust(32, b"\0")), 0)
    d.check("cause", causes(d), [(0x3B, 0)])
    words = d.packet_words()
    d.check("packet", (words[0], words[4]), (1, 0x13))
    d.ticks(100)


# ---- buffers and voices ----

@new_scenario()
def vpk_keeps_to_the_buffers_of_its_channel(d):
    """The range of 0x62 holds for all of its buffers."""
    setup(d, 5)
    errors(d)
    d.cmd(0x62, 2, 0, 1)
    d.cmd(0x62, 3, 2, 4)
    finish(d, play(d, "vpk three", channel=2))
    d.check("not enough", causes(d), [(0x44, 0)])
    start = mark(d)
    finish(d, play(d, "vpk three", channel=3))
    d.check("enough", causes(d)[1:], [])
    d.check("where", pieces(d, start)[0][1], 3 * H)
    d.check("its first voice's buffer", writes(d, start, "SSA")[0][2] - d.sim.voice(0).ssa, 0)


@new_scenario()
def vpk_without_voices(d):
    """Too few voices for the channels: the stream ends, and all is given back."""
    setup(d, 3)
    errors(d)
    d.cmd(0x4E, 3, 30, 31)
    handle = play(d, "vpk three", channel=3)
    d.ticks(20)
    d.check("ended", d.cmd(0x4F, handle), -1)
    d.check("cause", causes(d), [(0x7A, 3)])
    d.check("voices", (d.cmd(0x42, 0), d.cmd(0x42, 1)), (0, 0))
    start = mark(d)
    finish(d, play(d, "vpk short", channel=3))
    d.check("two are enough", [w[2] for w in writes(d, start, "KON") if w[2]], [0xC0])


# ---- queues ----

@new_scenario(versions=SINCE_2913)
def queue_waits_for_the_first_header(d):
    """The next file is given its buffers at once in 3.1.3, from 3.1.4 on in the tick after the present
    one's header has come."""
    setup(d, 2)
    a, b = FILES["middle"][0], FILES["two"][0]
    handle = play(d, "middle")
    play(d, "two", behind=handle, what="queued")
    d.ticks(100)
    d.check("reads", [s for s, _ in disc_reads(d)][:5],
            [a, a, a + 2, b, b] if d.version >= MID else [a, a, b, b, a + 2])
    finish(d, handle)


@new_scenario()
def vpk_with_a_queue(d):
    """The next files get voices of their own when they are loaded, silent and without pitch until their turn."""
    setup(d, 5)
    errors(d)
    handle = play(d, "vpk two")
    d.ticks(30)
    play(d, "vpk short", behind=handle, what="queued")
    play(d, "short", behind=handle, what="queued")
    d.ticks(35)
    names = ("VOLL", "VOLR", "PITCH", "KON", "KOFF")
    d.check("both sound", [v.number for v in d.sim.voices()], [0, 1, 2, 3])
    d.check("one is silent", [d.sim.voice(n).pitch for n in range(4)], [0x1000, 0x1000, 0, 0])
    d.check("files", d.cmd(0x30, handle), 2)
    start = mark(d)
    while d.cmd(0x30, handle) == 2:
        d.ticks(1)
    full = 0x3FFF
    got = [w for w in writes(d, start, *names) if w[1] in (2, 3) or w[0] in ("KON", "KOFF") and w[2]]
    d.check("the change", got[:7], [("PITCH", 2, 0x1000), ("PITCH", 3, 0x1000), ("VOLL", 2, full), ("VOLR", 2, 0),
                                   ("VOLL", 3, 0), ("VOLR", 3, full), ("KOFF", 0, 3)])
    finish(d, handle)
    d.check("no errors", causes(d), [])
    d.check("voices", (d.cmd(0x42, 0), d.cmd(0x42, 1)), (0, 0))


@new_scenario()
def vpk_behind_a_vag(d):
    """It plays if it is loaded when the present file has ended; loaded ahead it ends the stream."""
    setup(d, 3)
    errors(d)
    handle = play(d, "two", flags=PRELOAD_NOT)
    play(d, "vpk short", behind=handle, what="queued")
    start = mark(d)
    finish(d, handle)
    d.check("both played", [w[2] for w in writes(d, start, "KON") if w[2]], [1, 3])
    d.check("no errors", causes(d), [])
    handle = play(d, "two")
    d.ticks(30)
    play(d, "vpk short", behind=handle, what="queued")
    d.ticks(20)
    d.check("ended", d.cmd(0x4F, handle), -1)
    d.check("cause", causes(d), [(0x7A, 2)])


@new_scenario(versions=SINCE_2913)
def pair_with_a_queue(d):
    """Pairs of more than one piece behind a pair, and a short one that is not loaded ahead."""
    setup(d, 4)
    errors(d)
    handle = play(d, "two", "two")
    play(d, "middle", "middle", behind=handle, what="queued")
    d.ticks(200)
    state(d, handle)
    finish(d, handle)
    handle = play(d, "two", "two", flags=PRELOAD_NOT)
    play(d, "short", "short", behind=handle, what="queued")
    start = mark(d)
    finish(d, handle)
    d.check("both played", [w[2] for w in writes(d, start, "KON") if w[2]], [3, 3])
    d.check("no errors", causes(d), [])


def key_ons(d, start=0):
    return [w[2] for w in writes(d, start, "KON") if w[2]]


@new_scenario(versions=SINCE_2913)
def short_pair_loaded_ahead(d):
    """It starts the present pair's voices again: what is in half 0 is repeated if all of that pair is in the chip."""
    setup(d, 4)
    errors(d)
    handle = play(d, "two", "two")
    play(d, "short", "short", behind=handle, what="queued")
    d.ticks(100)
    d.check("started twice", key_ons(d), [3, 3])
    d.check("SSA again", [w[2] - base(d) for w in writes(d, 0, "SSA")][2::2], [HEADER])
    places = []
    for _ in range(12):
        d.ticks(15)
        places.append(0 <= d.sim.voice(0).nax - base(d) < H)
    d.check("in half 0", places, [True] * 12)
    d.check("the next one still waits", [d.cmd(0x4F, handle), d.cmd(0x30, handle)], [1, 1])
    d.check("no errors", causes(d), [])
    d.cmd(0x2F, handle)
    finish(d, handle)
    d.check("voices", (d.cmd(0x42, 0), d.cmd(0x42, 1)), (0, 0))


def short_pair_behind_a_long_one(ticks, half):
    def run(d):
        """The present pair's voices are started again: in half 0 that ends the stream, in half 1 they go on from half 0. Then
        the short pair does not start in its turn."""
        setup(d, 4)
        errors(d)
        handle = play(d, "middle", "middle")
        d.ticks(ticks)
        play(d, "short", "short", behind=handle, what="queued")
        start = mark(d)
        while not key_ons(d, start):
            at = d.sim.voice(0).nax - base(d)
            d.ticks(1)
        d.check("half", at >= 4 * H, half == 1)     # the second halves lie behind the first ones of all four buffers
        d.ticks(500)
        d.check("causes", causes(d)[:1], [] if half else [(0x37, handle & 0xFFFFFFFF)])
        d.check("starts", key_ons(d), [3, 3])
        d.check("length", d.cmd(0x33, handle), 119 if half else 0)
        d.check("plays, files left", [d.cmd(0x4F, handle), d.cmd(0x30, handle)], [1, 1] if half else [-1, 0])
        d.cmd(0x2F, handle)
        finish(d, handle)
    return run


for _ticks, _half in ((80, 0), (110, 1)):
    new_scenario(name=f"short pair behind a long one in half {_half}", versions=SINCE_2913 if _half else NEW)(short_pair_behind_a_long_one(_ticks, _half))


@new_scenario()
def pair_behind_a_vpk(d):
    """Behind two channels or more its files play one after the other, each on one voice; behind one, only the first."""
    setup(d, 5)
    errors(d)
    for name, ticks, files, starts in (("vpk two", 30, 2, [4, 4]), ("vpk mono", 60, 1, [2]), ("vpk three", 60, 2, [8, 8])):
        handle = play(d, name)
        d.ticks(ticks)
        start = mark(d)
        play(d, "short", "middle", behind=handle, what="queued")
        d.check(f"{name}: files", d.cmd(0x30, handle), files)
        while d.cmd(0x30, handle):
            d.ticks(1)
        d.check("the last one's length", d.cmd(0x33, handle), 1493 if files == 2 else 119)
        finish(d, handle)
        d.check("starts", key_ons(d, start), starts)
    d.check("causes", causes(d), [])


@new_scenario()
def pair_behind_a_file_behind_a_vpk(d):
    """Queued while the VPK plays it counts as two files; queued when the file behind the VPK plays, as one."""
    setup(d, 6)
    errors(d)
    handle = play(d, "vpk two")
    d.ticks(20)
    play(d, "middle", behind=handle, what="queued")
    play(d, "short", "two", behind=handle, what="queued")
    d.check("files", d.cmd(0x30, handle), 3)
    while d.cmd(0x30, handle) > 2:
        d.ticks(1)
    d.ticks(5)
    play(d, "short", "two", behind=handle, what="queued")
    d.check("files then", d.cmd(0x30, handle), 3)
    finish(d, handle)
    d.check("starts", key_ons(d), [3, 4, 4, 4, 4])
    d.check("no errors", causes(d), [])


@new_scenario()
def voice_that_becomes_free_behind_a_vpk(d):
    """The next file asks again in every tick: when two tones of priority 126 have ended, it is read and keyed on silently while
    the VPK plays on."""
    for queued, voices_on in (("short", 0x1000), ("vpk short", 0x3000)):
        setup(d, 6)
        errors(d)
        d.cmd(0x4E, 3, 10, 13)
        b = d.bank(bank(sound([tone(priority=126), wait()], channel=3)))
        handle = play(d, "vpk", channel=3)
        while d.cmd(0x4F, handle) != 1:
            d.ticks(1)
        tones = [d.cmd(0x11, b, 0, 1024, 0, 0, 0) for _ in range(2)]
        d.ticks(3)
        start, sector = mark(d), FILES[queued][0]
        play(d, queued, behind=handle, what="queued", channel=3)
        d.ticks(40)
        d.check(f"{queued}: not read", any(r[0] == sector for r in disc_reads(d, start)), False)
        for h in tones:
            d.cmd(0x15, h)
        d.ticks(40)
        d.check("read", any(r[0] == sector for r in disc_reads(d, start)), True)
        d.check("keyed on", [w[2] for w in writes(d, start, "KON") if w[2]], [voices_on])
        d.check("the VPK plays on", (d.cmd(0x4F, handle), d.cmd(0x30, handle)), (1, 1))
        finish(d, handle)
        d.check("causes", causes(d, start), [])
        d.cmd(0x35)


@new_scenario()
def buffer_that_becomes_free_behind_a_vpk(d):
    """The same for buffers: another stream has the last ones, and is stopped while the VPK plays."""
    for queued, others in (("short", 1), ("vpk short", 2)):
        setup(d, 2 + others)
        errors(d)
        handle = play(d, "vpk")
        while d.cmd(0x4F, handle) != 1:
            d.ticks(1)
        other = play(d, "long", "long2" if others > 1 else None, channel=1)
        d.ticks(60)
        start, sector = mark(d), FILES[queued][0]
        play(d, queued, behind=handle, what="queued")
        d.ticks(30)
        d.check(f"{queued}: not read", any(r[0] == sector for r in disc_reads(d, start)), False)
        d.cmd(0x2F, other)
        d.ticks(50)
        d.check("read", any(r[0] == sector for r in disc_reads(d, start)), True)
        d.check("the VPK plays on", (d.cmd(0x4F, handle), d.cmd(0x30, handle)), (1, 1))
        d.check("keyed on", len([w for w in writes(d, start, "KON") if w[2]]), 1)
        finish(d, handle)
        d.check("causes", causes(d, start), [])
        d.cmd(0x35)


@new_scenario()
def vpk_without_voices_in_its_turn(d):
    """Behind a VAG that has ended: the voice is given back without a key-off."""
    setup(d, 3)
    errors(d)
    d.cmd(0x4E, 3, 30, 31)
    handle = play(d, "two", flags=PRELOAD_NOT, channel=3)
    play(d, "vpk three", behind=handle, what="queued", channel=3)
    finish(d, handle)
    d.check("cause", causes(d), [(0x7A, 3)])
    d.check("key-offs", [w for w in writes(d, 0, "KOFF") if w[2]], [])
    d.check("voices", d.cmd(0x42, 1), 0)


@new_scenario()
def queued_at_once_behind_a_vpk(d):
    """In 3.1.3 what is queued before the VPK's header has come gets no voices of its own; from 3.1.4 on it
    plays."""
    setup(d, 4)
    errors(d)
    late = d.version >= MID
    handle = play(d, "vpk two")
    play(d, "two", behind=handle, what="queued")
    d.ticks(300)
    d.check("VAG", [d.cmd(0x4F, handle), key_ons(d)], [-1, [3, 4]] if late else [1, [3]])
    d.check("files left", d.cmd(0x30, handle), 0 if late else 1)
    d.cmd(0x2F, handle)
    finish(d, handle)
    start = mark(d)
    handle = play(d, "vpk two")
    play(d, "vpk short", behind=handle, what="queued")
    finish(d, handle)
    d.check("VPK", key_ons(d, start), [3, 12] if late else [])
    d.check("causes", causes(d), [] if late else [(0x7A, 2)])
    d.check("voices", (d.cmd(0x42, 0), d.cmd(0x42, 1)), (0, 0))


@new_scenario()
def vag_behind_a_vpk_not_loaded_ahead(d):
    """It is loaded when the VPK has ended, and starts with a voice of its own."""
    setup(d, 2)
    handle = play(d, "vpk two", flags=PRELOAD_NOT)
    d.ticks(30)
    play(d, "two", behind=handle, what="queued", flags=PRELOAD_NOT)
    finish(d, handle)
    d.check("starts", key_ons(d), [3, 4])
    d.check("pieces of the VPK first", [size for _, size in pieces(d)][:2], [2 * H, 2 * H])


@new_scenario()
def queued_file_keeps_the_values(d):
    """With flag 0x40, a queued file whose pan is -1 or -2 and whose volume is 0x7FFFFFFF takes those of the stream as they
    are when it is queued."""
    setup(d, 2)
    sector = FILES["short"][0]
    handle = play(d, "two", volume=700, pan=30, flags=OWN_VOLUME)
    d.ticks(40)
    for pan in (-1, -2, 45):
        d.check("queued", call(d, 49, sector, 0, 0, 0, 0x7FFFFFFF, pan, 2, handle, 0, OWN_VOLUME), 1)
    d.cmd(0x1B, handle, 300, 60)        # too late for them
    got = []
    start = mark(d)
    finish(d, handle)
    for r in since(d, start):
        if r.register in ("VOLL", "VOLR") and r.value:
            got.append(r.value)
    v = (700 * 127 >> 10) * 1024 // 127 * 127 >> 10     # to 1024ths and back
    d.check("volumes", got, [x for pan in (30, 30, 45) for x in level(v, pan)])


@new_scenario(versions=SINCE_2913)
def list_without_room_for_a_pair(d):
    """A pair takes two of the 64 entries or none."""
    setup(d, 2)
    sector = FILES["two"][0]
    handle = play(d, "two", "two", flags=CUED | REVERB)
    words = (sector, sector, 1024 << 16, 0, 2, handle, 0, REVERB | LOOP)
    d.check("mono first", d.cmd(0x2C, sector, 0, *words[2:]), 1)
    d.check("pairs", [d.cmd(0x2C, *words) for _ in range(33)], [1] * 31 + [0, 0])
    d.check("the last entry is free", d.cmd(0x2C, sector, 0, *words[2:]), 1)
    d.check("now none is", d.cmd(0x2C, sector, 0, *words[2:]), 0)
    d.check("files", d.cmd(0x30, handle), 65)
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario()
def stopped_with_the_next_file_loaded(d):
    """The voices of the file that waits are keyed off as well, and those of a mono file on two voices."""
    setup(d, 4)
    handle = play(d, "vpk")
    d.ticks(40)
    play(d, "vpk short", behind=handle, what="queued")
    d.ticks(30)
    d.check("four voices", [v.number for v in d.sim.voices()], [0, 1, 2, 3])
    d.cmd(0x2F, handle)
    start = mark(d)
    finish(d, handle)
    d.check("all off", [w[2] for w in writes(d, start, "KOFF") if w[2]], [0xF])
    handle = play(d, "long", flags=TWO_VOICES)
    d.ticks(40)
    d.cmd(0x2F, handle)
    start = mark(d)
    finish(d, handle)
    d.check("both off", [w[2] for w in writes(d, start, "KOFF") if w[2]], [3])


def started_with(d, start=0):
    """(tick, VOLL, VOLR) of voice 0 each time it is set up for a file."""
    out, pair = [], []
    for r in since(d, start):
        if r.register in ("VOLL", "VOLR") and r.where == 0:
            pair.append(r.value)
        if r.register == "SSA" and r.where == 0:
            out.append(tuple(pair[-2:]))
    return out


@new_scenario()
def own_volume_comes_late(d):
    """Flag 0x40 with a queued file: files that have their buffers keep the values of then, those in the list are silent."""
    setup(d, 2)
    first, last = level(86, 30), level(900 * 127 >> 10, 45)
    handle = play(d, "two", volume=700, pan=30)
    play(d, "short", behind=handle, what="queued")
    play(d, "short", behind=handle, what="queued")
    d.ticks(70)                         # the first one sounds, the second is loaded, the third is in the list
    d.cmd(0x1B, handle, 500, 10)
    play(d, "short", behind=handle, volume=900, pan=45, flags=OWN_VOLUME, what="queued")
    d.cmd(0x1B, handle, 600, 20)
    finish(d, handle)
    d.check("late", started_with(d), [first, first, (0, 0), last])
    start = mark(d)
    handle = play(d, "two", volume=700, pan=30)
    d.cmd(0x1B, handle, 300, 60)        # is lost
    play(d, "short", behind=handle, volume=900, pan=45, flags=OWN_VOLUME, what="queued")
    finish(d, handle)
    d.check("before the start", started_with(d, start), [first, last])


@new_scenario()
def values_of_a_file_behind_a_vpk(d):
    """They are made when it is keyed on silently; 0x1B and 0x63 come too late then, 0x09 and 0x20 do not."""
    setup(d, 5)
    mine, next_one = level(86, 30), level(900 * 127 >> 10, 45)
    for flags in (0, OWN_VOLUME):
        old_values = next_one if flags else mine
        for words in ((0x1B, 300, 60), (0x63, -1, 200, 33), (0x09, 2, 700), (0x20, -256)):
            begin = mark(d)
            handle = play(d, "vpk two", volume=700, pan=30, flags=flags)
            d.ticks(25)
            play(d, "short", behind=handle, volume=900, pan=45, flags=flags, what="queued")
            while len(key_ons(d, begin)) < 2:
                d.ticks(1)
            start = mark(d)
            d.cmd(words[0], *([] if words[0] == 0x09 else [handle]), *words[1:])
            now = [w[2] for w in writes(d, start, "VOLL", "VOLR") if w[1] == 2]
            d.check(f"{words[0]:#x}, at once", len(now), 2 if words[0] == 0x09 else 0)
            start = mark(d)
            finish(d, handle)
            got = tuple(w[2] for w in writes(d, start, "VOLL", "VOLR") if w[1] == 2)[:2]
            d.check("in its turn", got, tuple(now) if now else old_values)
            pitch = next(w[2] for w in writes(d, start, "PITCH") if w[1] == 2)
            d.check("pitch", pitch, 3649 if words[0] == 0x20 else 0x1000)
            d.cmd(0x09, 2, 1024)


@new_scenario()
def volume_of_the_next_file_is_the_streams(d):
    """With flag 0x40, once the next file behind a VPK has been keyed on: 0x1B for the pan alone takes its volume."""
    setup(d, 5)
    handle = play(d, "vpk mono", volume=700, pan=30, flags=OWN_VOLUME)
    d.ticks(25)
    play(d, "short", behind=handle, volume=900, pan=45, flags=OWN_VOLUME, what="queued")
    while len(key_ons(d)) < 2:
        d.ticks(1)
    d.cmd(0x1B, handle, 0x7FFFFFFF, 20)
    d.check("the VPK", (d.sim.voice(0).volume_left, d.sim.voice(0).volume_right), level(900 * 127 >> 10, 20, 100, 45))
    finish(d, handle)


@new_scenario(versions=SINCE_2913)
def short_pair_and_the_own_volume(d):
    """The present pair is started again with its own volume."""
    setup(d, 4)
    handle = play(d, "two", "two", volume=700, pan=30, flags=OWN_VOLUME)
    play(d, "short", "short", behind=handle, volume=300, pan=80, flags=OWN_VOLUME, what="queued")
    d.ticks(100)
    d.check("starts", key_ons(d), [3, 3])
    twice = started_with(d)
    d.check("the same", twice[0] == twice[1], True)
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario(versions=NOT_300)
def short_vpk_loops_121_times(d):
    """A VPK of one or two pieces: one tick of each round counts for the 120 in which a voice must get going."""
    setup(d, 2)
    for size in (496, 2 * H):
        at = d.sim.alloc(6 * H)
        d.sim.write(at, old.vpk(size, 2))
        start = mark(d)
        handle = play(d, at, flags=IN_IOP | LOOP)
        for _ in range(1000):
            if d.cmd(0x4F, handle) == -1:
                break
            d.ticks(10)
        d.check(f"{size} bytes", len(key_ons(d, start)), 121)
        d.sim.free(at)
    at = d.sim.alloc(8 * H)
    d.sim.write(at, old.vpk(2 * H + 512, 2))
    start = mark(d)
    handle = play(d, at, flags=IN_IOP | LOOP)
    while len(key_ons(d, start)) < 125 and d.cmd(0x4F, handle) != -1:
        d.ticks(50)
    d.check("three pieces go on", len(key_ons(d, start)) >= 125, True)
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario()
def very_short_vpk(d):
    """Up to 48 bytes for each channel: cause 0x37 with two channels, the end after 120 ticks with one."""
    setup(d, 2)
    errors(d)
    for channels in (1, 2):
        for size in (16, 32, 48, 64):
            at = d.sim.alloc(6 * H)
            d.sim.write(at, old.vpk(size, channels))
            start, begin = mark(d), d.sim.tick
            finish(d, play(d, at, flags=IN_IOP), 200)
            ended = d.sim.tick
            given_up = size < 64
            d.check(f"{size} bytes, {channels}", [cause for cause, _ in causes(d, start)],
                    [0x37] if given_up and channels == 2 else [])
            d.check("ticks", ended - begin > 120, given_up and channels == 1)
            d.sim.free(at)


def stopped_by_marks(channels, marks, cause, ticks, size=60000, beside=False):
    """marks: (channel, block of that channel)."""
    def run(d):
        """End marks in blocks that the driver does not write: the cause, and the ticks from the key-on to it."""
        setup(d, 5 if channels < 5 else 6)
        errors(d)
        if beside:
            play(d, "long", channel=1)
            d.ticks(7)
        contents = bytearray(old.vpk(size, channels))
        for channel, block in marks:
            piece, place = divmod(16 * block, H)
            contents[SECTOR + (piece * channels + channel) * H + place + 1] = 3
        at = d.sim.alloc(len(contents))
        d.sim.write(at, bytes(contents))
        start = mark(d)
        finish(d, play(d, at, flags=IN_IOP))
        started = [r.tick for r in since(d, start) if r.register == "KON" and r.value][-1]  # the other stream comes first
        ended = [(r.a0, r.tick - started) for r in since(d, start) if r.kind == "callback"]
        # in 3.0.0 the voices begin 48 bytes further on
        d.check("cause and ticks", ended, [(cause, ticks - (d.version == "3.0.0"))])
    return run


for _name, _channels, _marks, _cause, _ticks in (
        ("just behind a change", 2, [(1, 3 * 256 + 10)], 0x36, 118),
        ("in the last of five", 5, [(4, 3 * 256 + 10)], 0x36, 118),
        ("in the first channel", 2, [(0, 3 * 256 + 10)], 0x37, 144),
        ("in the middle", 2, [(1, 3 * 256 + 128)], 0x37, 508),
        ("in three pieces", 2, [(1, n * 256 + 40) for n in (2, 4, 6)], 0x37, 119),
        ("in every piece", 2, [(1, n * 256 + 60) for n in range(1, 14)], 0x37, 53)):
    for _beside in (False, True):
        new_scenario(name=f"marks {_name}" + (", another stream" if _beside else ""),
                     versions=SINCE_2913 if _cause == 0x36 else NEW)(
            stopped_by_marks(_channels, _marks, _cause, _ticks, beside=_beside))


def with_marks(contents, marks, first=0):
    """marks: (block from `first` on, flags)."""
    out = bytearray(contents)
    for block, flags in marks:
        out[first + 16 * block + 1] = flags
    return bytes(out)


def run_until_the_end(d, words, flags=IN_IOP):
    """Ticks from the key-on to the end of a stream of files in IOP memory, and the errors with theirs."""
    places = [d.sim.alloc(len(contents) + SECTOR) for contents in words]
    for at, contents in zip(places, words):
        d.sim.write(at, contents)
    start = mark(d)
    handle = d.cmd(0x2C, places[0], places[1] if len(places) > 1 else 0, 1024 << 16, 0, 2, 0, 0, flags)
    for _ in range(300):
        if d.cmd(0x4F, handle) == -1:
            break
        d.ticks(1)
    started = next(r.tick for r in since(d, start) if r.register == "KON" and r.value)
    return d.sim.tick - started, [(r.a0, r.tick - started) for r in since(d, start) if r.kind == "callback"]


@new_scenario(versions=NOT_300)
def later_channel_is_outside_from_the_start(d):
    """The second voice of a VPK is started elsewhere by another module in every tick, before it has been looked at."""
    setup(d, 4)
    errors(d)
    for name in ("vpk short", "vpk two"):
        handle, start = play(d, name), mark(d)
        while d.cmd(0x4F, handle) != 1:
            d.ticks(1)
        for _ in range(20):
            d.sim.call("libsd", 9, 0x2042, 0x60000)     # sceSdSetAddr, SSA of voice 1
            d.sim.call("libsd", 7, 0x1500, 2)           # sceSdSetSwitch, KON of core 0
            d.ticks(1)
            if causes(d, start):
                break
        d.check(f"{name}: cause", [c for c, _ in causes(d, start)], [0x34])
        finish(d, handle)
        d.ticks(20)


@new_scenario(versions=SINCE_2913, options={"crc_to_end": 1})
def later_channel_runs_out_of_its_half(d):
    """The first channel is early, so that the last piece comes under the second voice: it runs on from half 0, and from
    half 1 it is outside."""
    setup(d, 5)
    errors(d)
    for size, piece, wanted in ((10992, 0, (88, [])), (14000, 1, (72, [(0x35, 72)]))):
        contents = with_marks(old.vpk(size, 2), [(piece * 512 + 195, 7)], SECTOR)
        d.check(f"{size} bytes", run_until_the_end(d, [contents]), wanted)


@new_scenario(options={"crc_to_end": 1})
def marks_when_all_is_in_the_chip(d):
    """The first channel and both files of a pair are not looked at any more, the later channels of a VPK are."""
    setup(d, 5)
    errors(d)
    plain = vag(10944)
    many = [(14, 3), (256 + 7, 3), (512 + 82, 3)]
    d.check("right file", run_until_the_end(d, [plain, with_marks(plain, many)]), (96, []))
    d.check("left file", run_until_the_end(d, [with_marks(plain, many), plain]), (96, []))
    d.check("right file silenced", run_until_the_end(d, [plain, with_marks(plain, [(512 + 60, 1)])]), (80, []))
    for block, ticks in ((8, 73), (60, 81)):
        contents = with_marks(old.vpk(10992, 2), [(1024 + 256 + block, 3)], SECTOR)
        d.check(f"second channel, {block}", run_until_the_end(d, [contents]), (ticks, [(0x37, ticks)]))


@new_scenario(versions=SINCE_2913, options={"crc_to_end": 1})
def pair_with_a_short_piece_at_its_seam(d):
    """The right voice's early changes are counted over the rounds: cause 0x36."""
    setup(d, 4)
    errors(d)
    places = [d.sim.alloc(4 * H) for _ in range(2)]
    for at in places:
        d.sim.write(at, FILES["late seam 1"][1])
    handle = d.cmd(0x2C, *places, 1024 << 16 | 1984, 1984, 2, 0, 0, IN_IOP | LOOP)
    finish(d, handle)
    started = next(r.tick for r in since(d) if r.register == "KON" and r.value)
    d.check("cause and ticks", [(r.a0, r.tick - started) for r in since(d) if r.kind == "callback"], [(0x36, 438)])


@new_scenario(versions=SINCE_2913, options={"cd_seek": 0.0001})
def halves_that_are_too_short(d):
    """0x20 makes the voices so fast that all changes come too early: a pair and a VPK end with the ninth, a mono file plays on."""
    setup(d, 2)
    errors(d)
    early = d.version == "3.0.0"        # where a VPK begins 48 bytes further on
    for bend, name, second, wanted in ((3000, "long", "long2", 39), (2700, "long", "long2", 85), (3000, "vpk", None, 40 - early),
                                       (2700, "vpk", None, 86 - early), (3000, "long", None, None)):
        start = mark(d)
        handle = play(d, name, second)
        d.cmd(0x20, handle, bend)
        finish(d, handle)
        on = next(r.tick for r in since(d, start) if r.register == "KON" and r.value)
        d.check(f"{bend}, {name}, {second}", [(r.a0, r.tick - on) for r in since(d, start) if r.kind == "callback"],
                [(0x36, wanted)] if wanted else [])
        d.ticks(5)


@new_scenario(versions=SINCE_2913, options={"cd_seek": 0.02})
def short_pairs_wait_for_both_files(d):
    """The key-on comes in the tick after the last of the two pieces, and 0x4F is 0 until then. Older versions do not wait, which
    is a defect."""
    setup(d, 2)
    for first, second, flags in (("short", "short", 0), ("= H", "= H", 0), ("short", "two", 0), ("short", "short", CUED)):
        start = mark(d)
        handle, begun = play(d, first, second, flags=flags), []
        while not key_ons(d, start):
            begun.append(d.cmd(0x4F, handle))
            d.ticks(1)
        on = d.sim.tick
        sent = [r.tick for r in since(d, start) if r.kind == "voice_trans"]
        d.check(f"{first}, {second}, {flags}", [key_ons(d, start), len(sent), on - sent[-1] <= 2, set(begun[:-1])], [[3], 2, True, {0}])
        d.check("apart", sent[1] - sent[0] >= 3, True)
        d.cmd(0x2E, handle)
        finish(d, handle)
        d.ticks(3)


@new_scenario(versions=SINCE_2913)
def vpk_on_two_voices(d):
    """The second voice is given back at once and can be one of the VPK's."""
    setup(d, 3)
    errors(d)
    d.cmd(0x4E, 3, 30, 31)
    handle = play(d, "vpk two", flags=TWO_VOICES, channel=3)
    finish(d, handle)
    d.check("causes", causes(d), [(0x6A, 0)])
    d.check("starts", key_ons(d), [0xC0])
    d.check("key-offs", [w[2] for w in writes(d, 0, "KOFF") if w[2]], [0xC0])


@new_scenario(versions=SINCE_2913)
def cued_file_counts_until_the_tick(d):
    """0x30 after 0x2E."""
    setup(d)
    handle = play(d, "middle", flags=CUED)
    d.ticks(60)
    before = d.cmd(0x30, handle)
    d.cmd(0x2E, handle)
    d.check("before, after, a tick later", [before, d.cmd(0x30, handle), (d.ticks(1), d.cmd(0x30, handle))[1]], [1, d.version != "3.0.0", 0])
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario(versions=SINCE_2913, options={"cd_seek": 0.03})
def stopped_while_a_piece_is_read(d):
    """Until the read is done the stream still plays for 0x4F, and 0x33 keeps its answer; 0x31 stands still."""
    setup(d, 2)
    play(d, "long2")
    handle = play(d, "long")
    first = FILES["long"][0]
    while not key_ons(d) or [r.kind for r in d.sim.trace() if r.kind in ("cd_read", "cd_done")][-1] == "cd_done" or \
            not first + 2 < disc_reads(d)[-1][0] < first + 60:
        d.ticks(1)
    d.cmd(0x2F, handle)
    place = [(d.ticks(1), d.cmd(0x31, handle))[1] for _ in range(3)]
    d.check("stands still", place[1] == place[2], True)
    d.check("plays, files left, length", [d.cmd(n, handle) for n in (0x4F, 0x30, 0x33)], [1, 0, 4480])
    finish(d, handle, 40)


@new_scenario(versions=SINCE_2913)
def last_block_of_a_vpk(d):
    """A last piece of 16 bytes: the block is moved for the first channel only, the others' gets flag 1 where it is."""
    setup(d, 2)
    at = d.sim.alloc(8 * H)
    contents = old.vpk(H + 16, 2)
    d.sim.write(at, contents)
    finish(d, play(d, at, flags=IN_IOP))
    chip = pieces(d)[-1][0]
    wanted = contents[SECTOR + 2 * H:]
    first, second = (bytes(d.sim.spu[chip + c * H:chip + c * H + 32]) for c in (0, 1))
    d.check("first channel", first == b"\0\1" + bytes(14) + wanted[:1] + b"\7" + wanted[2:16], True)
    d.check("second channel", second[:16] == wanted[H:H + 1] + b"\1" + wanted[H + 2:H + 16], True)


@new_scenario()
def goal_of_a_volume_ramp(d):
    """Whatever volume the stream was started with."""
    setup(d)
    for volume, goal in ((512, 1024), (512, 2000), (1024, 300), (2000, 600)):
        handle = play(d, "long", volume=volume)
        d.ticks(45)
        d.cmd(0x22, handle, goal, 20, 0)
        d.ticks(30)
        d.check(f"{volume} to {goal}", (d.sim.voice(0).volume_left, d.sim.voice(0).volume_right),
                level(min(goal * 127 >> 10, 127), 0))
        d.cmd(0x2F, handle)
        finish(d, handle)


@new_scenario()
def own_volume_over_1024(d):
    """8 bits with a sign are kept."""
    setup(d)
    for volume in (1024, 1100, 2000, 3000, 0xFFFF):
        handle = play(d, "long", volume=volume, flags=OWN_VOLUME)
        d.ticks(45)
        kept = ((volume * 127 >> 10) + 128) % 256 - 128
        d.check(f"{volume}", (d.sim.voice(0).volume_left, d.sim.voice(0).volume_right), level(kept, 0))
        d.cmd(0x2F, handle)
        finish(d, handle)


@new_scenario()
def volume_that_is_kept(d):
    """0x1B with 0x7FFFFFFF, and 0x63 on a VPK: a stream started over 1024 is limited, and a ramp ends."""
    setup(d, 2)
    handle = play(d, "long", volume=2000)
    d.ticks(45)
    d.cmd(0x1B, handle, 0x7FFFFFFF, 0)
    d.check("0x1B", d.sim.voice(0).volume_left, level(127, 0)[0])
    d.cmd(0x2F, handle)
    finish(d, handle)
    handle = play(d, "vpk", volume=2000)
    d.ticks(45)
    start = mark(d)
    d.cmd(0x63, handle, 9, 1024, 0)
    # 15 bits with a sign: in 3.1.3 the overflow at the start has turned it, and it stays so
    d.check("0x63", [min(w[2], 0x8000 - w[2]) for w in writes(d, start, "VOLL", "VOLR")],
            [*level(127, 0, 127, 270), *level(127, 0, 127, 90)])
    d.cmd(0x22, handle, 100, 100, 0)
    d.ticks(5)
    d.cmd(0x63, handle, 9, 1024, 0)
    start = mark(d)
    d.ticks(20)
    d.check("the ramp has ended", writes(d, start, "VOLL", "VOLR"), [])
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario(**CALLS)
def no_stream_in_a_queue(d):
    """0x4F goes back to 0 with the report, and then to -1."""
    setup(d)
    errors(d)
    handle = play(d, "short", flags=PRELOAD_NOT)
    play(d, "junk", behind=handle, what="queued")
    seen = []
    while not seen or seen[-1] != -1:
        now = d.cmd(0x4F, handle)
        if not seen or seen[-1] != now:
            seen.append(now)
        d.sim.run(1 / 960)
    d.check("0x4F", seen, [0, 1, 0, -1])
    d.check("cause", causes(d), [(0x45, FILES["junk"][0])])
    source = Source(d, FILES["junk"][1])
    handle = start_source(d, source, RING_IOP | (ENDLESS if d.version >= MID else 0))
    d.ticks(1)
    d.check("a ring's address", causes(d)[1][1] - source.ring, 0)
    d.ticks(2)
    d.check("ended", d.cmd(0x4F, handle), -1)


@new_scenario()
def refusal_drops_what_waits(d):
    """The second piece is refused while the first one waits for a transfer channel."""
    setup(d)
    errors(d)
    at = d.sim.alloc(32)        # counts down the word at 0x1C of the block and refuses at 0
    d.sim.write(at, [0x8C88001C, 0, 0x2508FFFF, 0xAC88001C, 0x03E00008, 0x2D020001])
    old.channels_taken(d)
    source = Source(d, FILES["long"][1], before=at)
    d.sim.write(source.at + 0x1C, [3])
    handle = start_source(d, source)
    d.check("cause", causes(d), [(0x7D, 1)])
    call(d, 89, 0)
    call(d, 89, 1)
    d.ticks(5)
    d.check("nothing sent", pieces(d), [])
    d.check("ended", d.cmd(0x4F, handle), -1)


@new_scenario()
def voices_that_die_away(d):
    """A stream on the only voice of its channel ends or is stopped: no other gets it before the next tick."""
    setup(d, 2)
    d.cmd(0x4E, 3, 30, 30)
    for stopped in (False, True):
        handle = play(d, "two", channel=3)
        d.ticks(40)
        if stopped:
            d.cmd(0x2F, handle)
        while d.cmd(0x4F, handle) != -1:
            d.ticks(1)
        d.check("at once", play(d, "short", channel=3, what="none"), 0)
        d.ticks(3)
        finish(d, play(d, "short", channel=3))


@new_scenario(versions=SINCE_2913)
def two_short_pairs_behind_a_long_one(d):
    """The second one makes the first one play; 0x31 goes two halves ahead when the long one is started again."""
    setup(d, 6)
    errors(d)
    handle = play(d, "middle", "middle")
    d.ticks(110)
    for _ in range(2):
        play(d, "short", "short", behind=handle, what="queued")
    places = {}
    while len(key_ons(d)) < 3 and d.sim.tick < 600:
        places[d.sim.tick] = d.cmd(0x31, handle)
        d.ticks(1)
    second = [r.tick for r in since(d) if r.register == "KON" and r.value][1]
    ahead = places[second + 1] - places[second - 1] - 2 * 1024 * 200 / 48000
    d.check("ahead by two halves", abs(ahead - 2 * H // 16 * 28 * 1024 / 48000) < 5, True)
    d.ticks(60)
    d.check("the last one waits", [d.cmd(n, handle) for n in (0x4F, 0x30)], [1, 1])
    d.check("no errors", causes(d), [])
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario(**CALLS)
def passed_over_while_the_drive_is_busy(d):
    """A VPK in a ring loops: the gap is passed over in the tick in which the voices end, the piece is taken in its turn."""
    setup(d, 3)
    source = Source(d, FILES["vpk short"][1].ljust(3 * H, b"\0") * 8, after=d.sim.callback(6, 0, 3))
    handle = start_source(d, source, RING_IOP | LOOP)
    d.ticks(24)
    read_data(d, 30, 4)
    d.ticks(30)
    calls = [r for r in since(d) if r.kind == "callback"][2:4]
    ended = next(r.time for r in since(d) if r.kind == "cd_done")
    d.check("bytes", [r.a2 for r in calls], [H, 2 * H])
    d.check("before and after the drive is done", [r.time < ended for r in calls], [True, False])
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario(versions=(LAST,))
def pause_after_a_piece_from_memory(d):
    """The end of any read counts, the size is that of the last one from the disc; 0x35 does not forget it."""
    setup(d, 3)
    contents = FILES["long"][1]
    at = d.sim.alloc(len(contents))
    d.sim.write(at, contents)
    for sectors, again in ((None, False), (1, False), (1, True), (2, False), (2, True)):
        if sectors:
            read_data(d, 0, sectors)
            d.ticks(40)
        if again:
            d.cmd(0x35)
            d.check("set up again", d.cmd(0x2A, 3, 2 * H, 1, 1), 1)
        d.ticks(1)
        start, begin = mark(d), d.sim.time
        handle = play(d, at, flags=IN_IOP)
        read_data(d, 20, 2)
        d.ticks(20)
        wait = next(r.time for r in since(d, start) if r.kind == "cd_read") - begin
        d.check(f"last {sectors}, {again}", wait > 0.001, sectors != 2)
        d.cmd(0x2F, handle)
        finish(d, handle)


# ---- files in the IOP's memory ----

@new_scenario(versions=SINCE_2913)
def vpk_in_iop_memory(d):
    """Sent from where it lies, all channels in one transfer; with a loop from there too."""
    setup(d, 2)
    errors(d)
    for flags, ticks in ((0, 0), (LOOP, 300)):
        at = old.in_memory(d, "vpk two", IN_IOP)
        start = mark(d)
        handle = play(d, at, flags=IN_IOP | flags)
        d.ticks(ticks)
        d.check("pieces", [(r.size, r.iop - at) for r in since(d, start) if r.kind == "voice_trans"][:2],
                [(2 * H, SECTOR), (2 * H, SECTOR + 2 * H)])
        state(d, handle)
        if ticks:
            d.cmd(0x2F, handle)
        finish(d, handle)
        d.ticks(2)
        d.sim.free(at)
    d.check("no errors", causes(d), [])


@new_scenario(versions=SINCE_2913)
def command_without_a_function(d):
    """0x2B and export 120."""
    d.start()
    errors(d)
    d.check("results", [d.cmd(0x2B), call(d, 120)], [0, 0])
    d.check("causes", causes(d), [(0x6C, 0)] * 2)


# ---- files from a ring in memory ----

class Source:
    """A file in a ring in memory with its control block, written on as it is read. ee: which of the two are in the main
    processor's memory, block and data."""

    def __init__(self, d, data, size=0xC000, block_in_ee=False, data_in_ee=False, before=0, after=0, semaphore=-1, place=0):
        if d.version < "3.1.3":             # the only place there is
            block_in_ee = data_in_ee = True
        self.d, self.data, self.size, self.block_in_ee = d, bytes(place) + data, size, block_in_ee
        self.memory = d.sim.ee if data_in_ee else d.sim.ram
        self.control = d.sim.ee if block_in_ee else d.sim.ram
        self.ring = d.ee_data(bytes(size)) if data_in_ee else d.sim.alloc(size)
        words = [size, self.ring, self.ring + place, 0x1234, before, after, semaphore, 0x99] + [0x77] * 8
        self.at = d.ee_data(bytes(64)) if block_in_ee else d.sim.alloc(64)
        d.sim.write(self.at, words, self.control)
        self.written = self.taken = 0
        self._write(size)

    def _write(self, count):
        end = min(self.written + count, len(self.data))
        while self.written < end:
            at = self.written % self.size
            part = self.data[self.written:min(end, self.written + self.size - at)]
            self.memory[self.ring + at:self.ring + at + len(part)] = part
            self.written += len(part)

    def words(self, count=4):
        return self.d.sim.words(self.at, count, self.control)

    def go_on(self):
        """Fills what the driver has read."""
        taken = self.words()[3]
        self._write(taken - self.taken)
        self.taken = taken

    def play(self, handle, ticks=4000):
        """Goes on until the stream has ended, or for so many ticks."""
        for _ in range(ticks):
            if self.d.cmd(0x4F, handle) == -1:
                break
            self.d.ticks(1)
            self.go_on()


def start_source(d, source, flags=RING_IOP, second=None, **more):
    words = dict(volume=1024, pan=0, channel=2, behind=0, offset=0, tag=0)
    words.update(more)
    if d.version < "3.1.3" and flags & RING_IOP:
        flags ^= RING_IOP | RING_EE
    handle = d.cmd(0x2C, source.at, second.at if second else 0, words["volume"] << 16 | words["offset"],
                   (words["pan"] & 0xFFFF) << 16, words["channel"], words["behind"], words["tag"], flags)
    d.check("handle", handle)
    return handle


def same_as_from_disc(name, flags=0, **more):
    """The pieces a file from the disc and one from the ring send to the chip."""
    def run(d):
        setup(d, 4)
        errors(d)
        start = mark(d)
        handle = play(d, name, flags=flags, offsets=(more.get("offset", 0), 0))
        finish(d, handle)
        wanted = [(r.size, r.crc) for r in since(d, start) if r.kind == "voice_trans"]
        start = mark(d)
        source = Source(d, FILES[name][1])
        handle = start_source(d, source, flags | RING_IOP, **more)
        source.play(handle)
        d.check("ended", d.cmd(0x4F, handle), -1)
        got = [(r.size, r.crc) for r in since(d, start) if r.kind == "voice_trans"]
        d.check("as many pieces", len(got), len(wanted))
        d.check("full pieces", got[:-2], wanted[:-2])
        d.check("no disc", disc_reads(d, start), [])
        d.check("no errors", causes(d), [])
        d.ticks(5)
    return run


for _name, _more in (("middle", {}), ("vpk", {}), ("offset 512", {"offset": 512}), ("offset 2016", {"offset": 2016})):
    new_scenario(name="ring source " + _name, versions=SINCE_300)(same_as_from_disc(_name, **_more))


@new_scenario(**CALLS)
def ring_source_calls_and_pointers(d):
    """Both functions of the block, their arguments, and what the driver writes into it."""
    setup(d, 2)
    size = 0x2400                       # not a multiple of H: the second piece goes around
    data = FILES["two"][1]
    source = Source(d, data, size, before=d.sim.callback(5, 0, 3), after=d.sim.callback(6, 0, 3), place=0x1800)
    source._write(0x4000)
    start = mark(d)
    handle = start_source(d, source)
    d.ticks(2)
    calls = [(r.id, r.a0 == source.at, d.handle(r.a1) == d.handle(handle), r.a2) for r in since(d, start)
             if r.kind == "callback"]
    rest = len(data) - H
    d.check("calls", calls, [(5, True, True, 2048), (5, True, True, H), (6, True, True, H), (5, True, True, rest),
                             (6, True, True, rest)])
    ring = source.ring
    d.check("block", [w - (ring if i in (1, 2) else 0) for i, w in enumerate(source.words(7)) if i not in (4, 5)],
            [size, 0, (0x1800 + len(data)) % size, len(data), 0xFFFFFFFF])
    finish(d, handle)


@new_scenario()
def ring_source_semaphore(d):
    """It is signalled each time something has been taken, not for the look at the header."""
    setup(d, 2)
    at = d.sim.alloc(16)
    d.sim.write(at, [0, 1, 0, 50])
    semaphore = d.sim.call("thsemap", 4, at)
    source = Source(d, FILES["middle"][1], semaphore=semaphore)
    source.play(start_source(d, source))
    signals = 0
    while not d.sim.call("thsemap", 9, semaphore) >> 31:
        signals += 1
    d.check("signals", signals, -(-len(FILES["middle"][1]) // H))


@new_scenario()
def ragged_file_from_a_ring(d):
    """Just the bytes that the file has are taken. Its last piece is played again and again, as from the disc."""
    setup(d)
    errors(d)
    data = FILES["ragged"][1]
    source = Source(d, data)
    handle = start_source(d, source)
    source.play(handle, 400)
    d.check("taken", source.words()[3], len(data))
    d.check("goes on", d.cmd(0x4F, handle), 1)
    d.check("no errors", causes(d), [])
    d.cmd(0x2F, handle)
    finish(d, handle)


def refused_by(which, result):
    def run(d):
        """A function that does not return 0 ends the stream."""
        setup(d)
        errors(d)
        functions = {which: d.sim.callback(5, result, 3)}
        source = Source(d, FILES["two"][1], **functions)
        handle = start_source(d, source)
        d.check("handle is good", d.cmd(0x4F, handle), 0)
        d.ticks(2)
        d.check("ended", d.cmd(0x4F, handle), -1)
        times = 2 if which == "before" and result < 0 else 1
        d.check("cause", causes(d), [(0x7D, result & 0xFFFFFFFF)] * times)
        d.check("nothing sent", pieces(d), [])
        d.ticks(3)
    return run


for _which, _result in (("before", 1), ("before", -3), ("after", 2), ("after", -3)):
    new_scenario(name=f"ring source refused, {_which} {_result}", **CALLS)(refused_by(_which, _result))


@new_scenario(versions=SINCE_300, **BLOCKS)
def ring_source_of_the_main_processor(d):
    """The block is fetched once, 64 bytes, and sent back after each piece with zeros behind its four words."""
    setup(d, 2)
    data = FILES["two"][1]
    for flag, in_ee in ((RING_EE, True), (RING_EE_BLOCK, False))[:1 if d.version < "3.1.3" else 2]:
        source = Source(d, data, block_in_ee=True, data_in_ee=in_ee)
        start = mark(d)
        handle = start_source(d, source, flag)
        d.ticks(2)
        fetched = [(r.ee, r.size) for r in since(d, start) if r.kind == "other_data"]
        d.check("the block first", (fetched[0][0] - source.at, fetched[0][1]), (0, 64))
        d.check("then the data", [(at - source.ring, size) for at, size in fetched[1:]],
                [(0, 2048), (0, H), (H, len(data) - H)] * in_ee)
        d.check("sent back", [(r.ee - source.at, r.size) for r in since(d, start) if r.kind == "sif_dma"], [(0, 64)] * 2)
        words = source.words(16)
        d.check("block", [words[0], words[2] - words[1], words[3]] + words[4:], [0xC000, len(data), len(data)] + [0] * 12)
        finish(d, handle)


@new_scenario(versions=SINCE_300)
def ring_source_pair_and_queue(d):
    """Each file of a pair has its block; queued files are blocks too."""
    setup(d, 4)
    errors(d)
    left, right = Source(d, FILES["two"][1]), Source(d, FILES["two"][1])
    handle = start_source(d, left, second=right)
    left.play(handle)
    d.check("taken", [s.words()[3] for s in (left, right)], [len(FILES["two"][1])] * 2)
    first, second = Source(d, FILES["two"][1]), Source(d, FILES["short"][1])
    handle = start_source(d, first)
    start_source(d, second, 0, behind=handle)       # its flag for the source is not looked at
    d.ticks(30)
    state(d, handle)
    first.play(handle)
    d.check("taken then", [s.words()[3] for s in (first, second)], [len(FILES[n][1]) for n in ("two", "short")])
    d.check("no errors", causes(d), [])


@new_scenario(**CALLS)
def ring_source_loop(d):
    """At its end the reader goes on to the next multiple of H, where the file stands again."""
    setup(d)
    errors(d)
    data = FILES["two"][1]
    source = Source(d, data.ljust(2 * H, b"\0") * 40, 4 * H, after=d.sim.callback(6, 0, 3))
    start = mark(d)
    handle = start_source(d, source, RING_IOP | LOOP)
    source.play(handle, 200)
    taken = [r.a2 for r in since(d, start) if r.kind == "callback" and r.id == 6]
    rest = len(data) - H
    d.check("taken", taken[:6], [H, rest, H - rest] * 2)
    _, ring, at, count = source.words()
    rounds = count // len(data)
    d.check("not counted", (at - ring) % (4 * H), (count + rounds * (H - rest)) % (4 * H))
    d.check("no errors", causes(d), [])
    state(d, handle)
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario(**CALLS)
def ring_source_vpk_loop(d):
    """The header's sector is passed over at each round, to a multiple of H and 2048 bytes more."""
    setup(d, 2)
    errors(d)
    data = FILES["vpk two"][1]          # a sector and two groups of 2H
    source = Source(d, data.ljust(5 * H, b"\0") * 40, 10 * H, after=d.sim.callback(6, 0, 3))
    start = mark(d)
    handle = start_source(d, source, RING_IOP | LOOP)
    source.play(handle, 200)
    taken = [r.a2 for r in since(d, start) if r.kind == "callback" and r.id == 6]
    d.check("taken", taken[:6], [2048, 2 * H, 2 * H, H, 2 * H, 2 * H])
    d.check("only the pieces are counted", source.words()[3], sum(x for x in taken if x == 2 * H))
    d.check("no errors", causes(d), [])
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario(**CALLS)
def ring_source_one_piece_loop(d):
    """With flag 4 a VAG that fits in one half is taken once; a VPK of one piece is taken again at each round."""
    setup(d, 3)
    errors(d)
    calls = d.sim.callback(5, 0, 3), d.sim.callback(6, 0, 3)
    data = FILES["short"][1]
    for second in (None, Source(d, data)):
        source = Source(d, data.ljust(H, b"\0") * 20, 0x3000)
        handle = start_source(d, source, RING_IOP | LOOP, second)
        source.play(handle, 200)
        d.check("taken", [s.words()[3] for s in (source, second) if s], [len(data)] * (2 if second else 1))
        d.check("plays on", d.cmd(0x4F, handle), 1)
        d.cmd(0x2F, handle)
        finish(d, handle)
    start = mark(d)
    source = Source(d, FILES["vpk short"][1].ljust(3 * H, b"\0") * 20, 6 * H, *(False, False), *calls)
    handle = start_source(d, source, RING_IOP | LOOP)
    source.play(handle, 100)
    got = [(r.id, r.a2) for r in since(d, start) if r.kind == "callback" and r.id != 1]
    d.check("calls", got[:7], [(5, 2048), (6, 2048), (5, 2 * H), (6, 2 * H), (6, H), (5, 2 * H), (6, 2 * H)])
    d.cmd(0x2F, handle)
    finish(d, handle)
    d.check("no errors", causes(d), [])


@new_scenario(versions=SINCE_300)
def ring_source_how_far_ahead(d):
    """Four pieces at the start and one at each change of halves; the block is read when the file gets its buffers."""
    setup(d)
    source = Source(d, FILES["long"][1])
    handle = start_source(d, source)
    d.ticks(2)
    d.check("at the start", source.words()[3], 4 * H)
    first = d.sim.tick
    while source.words()[3] < 7 * H:
        d.ticks(1)
        source.go_on()
    d.check("three more in the time of three halves", abs(d.sim.tick - first - 3 * (H // 16) * 28 / 200) < 2, True)
    d.cmd(0x2F, handle)
    finish(d, handle)
    first, wrong, right = (Source(d, FILES[n][1]) for n in ("two", "short", "tiny"))
    handle = start_source(d, first)
    start_source(d, wrong, behind=handle)
    d.sim.write(wrong.at, right.words(3), wrong.control)
    finish(d, handle)
    ring, at, taken = wrong.words()[1:]
    d.check("taken from the other ring", [ring - right.ring, at - ring, taken], [0, len(right.data), len(right.data)])


@new_scenario(**CALLS)
def ring_source_vpk_between(d):
    """A header that is not at a multiple of H: the data is looked for 2048 bytes behind the next one."""
    setup(d, 2)
    data = FILES["vpk two"][1]
    data = bytes(H // 2) + data[:SECTOR] + data      # H / 2 bytes, a header, and the file at a multiple of H
    source = Source(d, data, 8 * H, after=d.sim.callback(6, 0, 3))
    source.d.sim.write(source.at + 8, [source.ring + H // 2])
    start = mark(d)
    finish(d, start_source(d, source))
    d.check("taken", [r.a2 for r in since(d, start) if r.kind == "callback"], [H // 2 + SECTOR, 2 * H, 2 * H])


@new_scenario()
def ring_source_at_odd_places(d):
    """In IOP memory only the block has to be at a multiple of 4."""
    setup(d, 2)
    errors(d)
    data = FILES["two"][1]
    source = Source(d, data)
    odd = d.sim.alloc(0x4000) + 1
    d.sim.write(odd + 2, data)
    d.sim.write(source.at, [0x3001, odd, odd + 2])
    start = mark(d)
    finish(d, start_source(d, source))
    size, ring, at, taken = source.words()
    d.check("taken", [size, ring - odd, at - odd, taken], [0x3001, 0, 2 + len(data), len(data)])
    d.check("no errors", causes(d), [])
    crc = [r.crc for r in since(d, start) if r.kind == "voice_trans"]
    start = mark(d)
    finish(d, start_source(d, Source(d, data)))
    d.check("the same", [r.crc for r in since(d, start) if r.kind == "voice_trans"][0] == crc[0], True)


@new_scenario()
def ring_source_order_of_steps(d):
    """At the function after a piece the block has its new values and the semaphore has been signalled."""
    setup(d, 2)
    at = d.sim.alloc(16)
    d.sim.write(at, [0, 0, 1, 50])
    semaphore = d.sim.call("thsemap", 4, at)

    def program(place):
        """Copies the word at 0x0C and what PollSema says to the block, from `place` on, and returns 0."""
        poll = 0x0C000000 | d.sim.function("thsemap", 9) >> 2 & 0x3FFFFFF
        code = [0x27BDFFE8, 0xAFBF0014, 0xAFB00010, 0x00808021, 0x8E08000C, 0, 0xAE080000 | place, 0x8E040018,
                poll, 0, 0xAE020000 | place + 4, 0x00001021, 0x8FBF0014, 0x8FB00010, 0x03E00008, 0x27BD0018]
        to = d.sim.alloc(4 * len(code))
        d.sim.write(to, code)
        return to
    source = Source(d, FILES["short"][1], before=program(0x20), after=program(0x28), semaphore=semaphore)
    handle = start_source(d, source)
    d.ticks(2)
    before, polled, after, signalled = source.words(12)[8:]
    d.check("bytes taken", (before, after), (0x1234, len(FILES["short"][1])))
    d.check("not signalled, signalled", (polled >> 31, signalled), (1, 0))
    finish(d, handle)


@new_scenario(versions=SINCE_300, **BLOCKS)
def ring_source_without_functions(d):
    """With the block in the main processor's memory the words from 0x10 on are not looked at."""
    setup(d, 2)
    errors(d)
    function = d.sim.callback(5, 1, 3)
    for flag, in_ee in ((RING_EE, True), (RING_EE_BLOCK, False))[:1 if d.version < "3.1.3" else 2]:
        finish(d, start_source(d, Source(d, FILES["two"][1], 0xC000, True, in_ee, function, function, 77), flag))
    d.check("no calls, no errors", [r for r in since(d) if r.kind == "callback"], [])


@new_scenario(versions=SINCE_300)
def ring_source_waits_for_the_drive(d):
    """Its turn comes after a piece of a data read, as for other files in memory."""
    setup(d)
    d.ee_data(bytes(8 * SECTOR))            # where the data goes
    read_data(d, 0, 8)
    d.ticks(2)
    source = Source(d, FILES["middle"][1])
    handle = start_source(d, source)
    d.ticks(5)
    d.check("nothing yet", pieces(d), [])
    d.ticks(10)
    d.check("loaded in its turn", len(pieces(d)), 2)
    source.play(handle)
    d.ticks(5)


@new_scenario()
def as_the_games_set_up(d):
    """Ten buffers of 8 KiB and none for data, in three groups; music of two pairs and one voice from rings in the IOP."""
    d.start()
    d.check("set up", call(d, 48, 10, 0x2000, 0, 0), 1)
    for channel, first, last in ((0, 0, 3), (1, 4, 8), (2, 9, 9)):
        call(d, 121, channel, first, last)
    longest = 0x7FFFFFFF if d.version < LAST else 48000
    flags = RING_IOP | CUED | (0 if d.version < LAST else ENDLESS | LOOP)

    def endless(name):
        """A file whose header tells of more than there is, which the game goes on writing."""
        audio = FILES[name][1][HEADER:]
        head = b"VAGp" + struct.pack(">IIII", 0, 0, longest, 44100)
        return head.ljust(HEADER, b"\0") + audio * 4
    sources = [Source(d, endless(n)) for n in ("long", "long2", "long", "long2", "middle")]
    handles = []
    for left, right, pan in ((0, 1, 0), (2, 3, 180), (4, None, 0)):
        handle = call(d, 49, sources[left].at, sources[right].at if right else 0, 0, 0, 1024, pan, 0 if left < 4 else 1, 0,
                      0, flags)
        d.check("handle", handle)
        handles.append(handle)
    d.check("a third pair has no buffers", call(d, 49, sources[0].at, sources[1].at, 0, 0, 1024, 0, 0, 0, 0, flags), 0)
    d.ticks(4)
    d.check("ready", [call(d, 99, h) for h in handles], [1, 1, 1])
    d.check("no data read", d.cmd(0x36, 0), 1)
    start = mark(d)
    for h in handles:
        call(d, 28, h)
    d.check("all five start together", len([w for w in writes(d, start, "PITCH") if w[2] == 44100 * 4096 // 48000]), 5)
    for i in range(200):
        d.ticks(1)
        for s in sources:
            s.go_on()
        if i == 100:
            for h in handles:
                call(d, 126, h, 3, 400, 20, 0, 0)
            voices(d, "quieter")
        if i == 150:
            call(d, 27, handles[0])
    d.check("there", [call(d, 25, h) == h for h in handles], [True] * 3)
    d.check("taken", [s.words()[3] for s in sources])
    for h in handles:
        call(d, 29, h)
    d.ticks(3)
    d.check("gone", [call(d, 25, h) for h in handles], [0, 0, 0])


# ---- from 3.1.4 on: files without an end ----

@new_scenario(versions=FROM_MID)
def endless_files(d):
    """Flag 0x40000: the size in the header does not count, from the disc and from a ring; no length and no time left."""
    setup(d, 2)
    errors(d)
    first = FILES["vpk"][0]
    for name, flags in (("two", ENDLESS), ("two", ENDLESS | LOOP), ("vpk short", ENDLESS)):
        start = mark(d)
        handle = play(d, name, flags=flags)
        d.check("while it loads", d.cmd(0x32, handle), -1 if flags & LOOP else 0)
        d.ticks(150)
        d.check("times", [d.cmd(n, handle) for n in (0x32, 0x33)], [-1, -1])
        state(d, handle)
        reads = disc_reads(d, start)
        step = reads[1][1]
        d.check("reads go on", all(b[0] == a[0] + step for a, b in zip(reads[1:], reads[2:])) and len(reads) > 5, True)
        d.cmd(0x2F, handle)
        finish(d, handle)
    d.check("somewhere else", first > 0)
    d.check("no errors", causes(d), [])


@new_scenario(versions=FROM_MID)
def endless_does_not_hold_in_a_queue(d):
    """A queued file ends as its header says."""
    setup(d, 2)
    handle = play(d, "short")
    play(d, "short", behind=handle, flags=ENDLESS, what="queued")
    finish(d, handle, 200)


@new_scenario(versions=FROM_MID, **CALLS)
def endless_from_a_ring(d):
    """Neither the size in the header nor flag 4 leads back to the file's beginning."""
    setup(d)
    errors(d)
    for flags in (ENDLESS, ENDLESS | LOOP):
        data = FILES["short"][1][:HEADER] + FILES["long"][1][HEADER:]
        source = Source(d, data, after=d.sim.callback(6, 0, 3))
        start = mark(d)
        handle = start_source(d, source, RING_IOP | flags)
        source.play(handle, 200)
        d.check("times", [call(d, n, handle) for n in (59, 60)], [-1, -1])
        d.check("taken", {r.a2 for r in since(d, start) if r.kind == "callback" and r.id == 6}, {H})
        d.cmd(0x2F, handle)
        finish(d, handle)
    d.check("no errors", causes(d), [])


@new_scenario(versions=SINCE_2913)
def read_errors_left_alone(d):
    """Flag 0x1000, and from 3.1.4 on 0x20000 as well: a piece that can not be read does not end the stream."""
    setup(d)
    for flags, plays in ((0, False), (0x1000, True), (0x20000, d.version >= MID)):
        d.sim.cd_fault(FILES["middle"][0] + 4, 1, 0x30, 1)
        handle = play(d, "middle", flags=flags)
        d.ticks(60)
        d.check(f"flag {flags:#x}", d.cmd(0x4F, handle), 1 if plays else -1)
        d.cmd(0x2F, handle)
        finish(d, handle)
        finish(d, play(d, "middle"))        # so that no fault is left over


# ---- meetings ----

@new_scenario(versions=(LAST,))
def pair_from_iop_memory_and_the_ring(d):
    """The ring is opened while both channels carry pieces: in 3.1.7 the streams go on."""
    setup(d, 2)
    left, right = old.in_memory(d, "middle", IN_IOP), old.in_memory(d, "middle", IN_IOP)
    handle = d.cmd(0x2C, left, right, 1024 << 16, 0, 2, 0, 0, IN_IOP)
    d.check("ring", d.cmd(0x3B, 0x6000, 0, 1024, 0, 2, 2) != 0, True)
    d.ticks(30)
    d.check("plays", d.cmd(0x4F, handle), 1)
    finish(d, handle)
    d.cmd(0x3C)


# ---- files of the games' discs ----

# A VAG and a VPK with two channels. The disc of 3.1.4, the European Sly 2, has only VAGs of its demo.
RETAIL = {"3.1.3": (1206343, 351520), "3.1.4": (2191072, 2191248), "3.1.7": (792971, 1455264)}


@scenario(iso=True, versions=NEW)
def retail_streams3(d):
    """Each for some seconds."""
    setup(d, 2)
    for sector in RETAIL[d.version]:
        handle = play(d, sector, flags=CUED)
        d.ticks(100)
        state(d, handle, "loaded")
        d.cmd(0x2E, handle)
        for _ in range(4):
            d.ticks(200)
            state(d, handle, "goes on")
        d.cmd(0x2F, handle)
        finish(d, handle)


@scenario(iso=True, versions=("3.1.3", LAST))
def retail_music_as_the_games_play_it(d):
    """The game reads its VPK itself, and gives each channel to the driver in a ring, as a VAG."""
    d.start()
    d.check("set up", d.cmd(0x2A, 10, 0x2000, 0, 0), 1)
    group, sector = d.sim.alloc(4 * SECTOR), RETAIL[d.version][1]
    mode = d.sim.alloc(4)
    d.sim.write(mode, [0x0164])

    def fetch(first, count):
        d.check("read", d.sim.call("cdvdman", 6, first, count, group, mode), 1)
        d.sim.call("cdvdman", 11, 0)
        return d.sim.read(group, count * SECTOR)
    head = fetch(sector, 1)
    size, begin, buffer, rate, channels = struct.unpack_from("<5I", head, 4)
    d.check("header", (head[:4], begin, buffer, rate, channels), (b" KPV", SECTOR, 0x2000, 44100, 2))
    data = [bytearray(b"VAGp" + struct.pack(">IIII", 0, 0, size, rate)).ljust(HEADER, b"\0") for _ in range(2)]
    for i in range(16):
        both = fetch(sector + 1 + 4 * i, 4)
        for c in range(2):
            data[c] += both[c * H:c * H + H]
    left, right = Source(d, bytes(data[0])), Source(d, bytes(data[1]))
    handle = start_source(d, left, RING_IOP | CUED, second=right, channel=0)
    d.ticks(4)
    d.check("ready", d.cmd(0x4F, handle), 1)
    d.cmd(0x2E, handle)
    for _ in range(300):
        d.ticks(1)
        left.go_on()
        right.go_on()
    voices(d)
    d.check("taken", [s.words()[3] % H for s in (left, right)], [0, 0])
    d.cmd(0x2F, handle)
    finish(d, handle)


# ---- several things at once ----

@new_scenario(versions=SINCE_2913)
def ramps_of_quiet_streams(d):
    """From 3.1.3 on the goal of 0x22 is a volume of the game's, however loud the stream was started; so is one above 1024. In
    2.9.13 it goes by the volume at the start."""
    setup(d, 4)
    for volume in (300, 498, 1500):
        for goal in (100, 757, 1024, 2000):
            handle = play(d, "long", volume=volume)
            d.ticks(30)
            d.cmd(0x22, handle, goal, 20, 0)
            d.ticks(24)
            d.check(f"{volume} to {goal}", d.voice(0))
            d.cmd(0x34)
            d.ticks(20)


@new_scenario(versions=SINCE_2913)
def own_volume_above_full(d):
    """A file's own volume is a signed byte, and a ramp goes from there."""
    setup(d, 4)
    for volume in (1024, 1040, 1500, 2064, 2500, -300):
        handle = play(d, "long", volume=volume, flags=OWN_VOLUME)
        d.ticks(30)
        d.check(f"{volume}", d.voice(0))
        d.cmd(0x22, handle, 0, 20, 2)
        d.ticks(3)
        d.check(f"{volume} falls", d.voice(0))
        d.cmd(0x34)
        d.ticks(20)


@new_scenario(versions=SINCE_2913)
def part_of_a_vpk_in_a_ramp(d):
    """0x63 sets a part, and is a 0x1B that keeps volume and pan as well: from 3.1.3 on it ends the ramp."""
    setup(d, 8)
    for volume in (300, 1300):
        for ramp in (0, 1):
            handle = play(d, "vpk", volume=volume)
            d.ticks(60)
            if ramp:
                d.cmd(0x22, handle, 100, 100, 2)
            d.ticks(3)
            d.cmd(0x63, handle, 2, 500, 90)
            d.ticks(4)
            d.cmd(0x22, handle, 0, 20, 2)
            d.ticks(3)
            d.check(f"{volume} {ramp}", (d.voice(0), d.voice(1)))
            d.cmd(0x34)
            d.ticks(20)


@new_scenario(versions=SINCE_300, **CALLS)
def commands_to_a_stream_that_fails(d):
    """What is no file resets the stream before it ends in the next tick; a refused piece does not."""
    setup(d, 8)
    errors(d)
    for queued in ("junk", "refused"):
        for flags in (0, CUED, OWN_VOLUME):
            for words in ([0x13], [0x14], [0x1B, 500, 20], [0x20, 300], [0x4F], [0x30], [0x63, -1, 300, 40]):
                first = Source(d, FILES["long"][1])
                handle = start_source(d, first, RING_IOP | flags)
                d.ticks(40)
                if queued == "junk":
                    second = Source(d, FILES["junk"][1])
                else:
                    second = Source(d, FILES["long2"][1], before=d.sim.callback(5, 2))
                start_source(d, second, RING_IOP | flags & OWN_VOLUME, behind=handle)
                start = mark(d)
                for _ in range(3000):
                    if causes(d, start):
                        break
                    d.run(1e-4)
                result = d.cmd(words[0], handle, *words[1:])
                d.check(f"{queued} {flags:x} {words[0]:x}", result if words[0] in (0x4F, 0x30) else None)
                d.ticks(4)
                d.cmd(0x34)
                d.ticks(12)
                for s in (first, second):
                    d.sim.free(s.ring)
                    d.sim.free(s.at)


@new_scenario()
def voice_for_the_next_file_at_the_end_of_a_vpk(d):
    """A tone gives its voice, up to priority 125. But if a voice of the VPK is the first of the range, dying away, there is
    none, and the stream ends without reading the next file."""
    for vpk_first in (False, True):
        for priority in (20, 125, 126):
            for queued in ("short", "vpk short"):
                setup(d, 8)
                errors(d)
                d.cmd(0x4E, 3, 10, 13)
                b = d.bank(bank(sound([tone(priority=priority), wait()], channel=3)))

                def tones():
                    for _ in range(2):
                        d.cmd(0x11, b, 0, 1024, 0, 0, 0)
                    d.ticks(3)

                if not vpk_first:
                    tones()
                handle = play(d, "vpk two", channel=3, flags=PRELOAD_NOT)
                while d.cmd(0x4F, handle) != 1:
                    d.ticks(1)
                if vpk_first:
                    tones()
                start, sector = mark(d), FILES[queued][0]
                play(d, queued, behind=handle, what="queued", channel=3, flags=PRELOAD_NOT)
                finish(d, handle)
                name, plays = f"{priority} {queued} {vpk_first}", not vpk_first and priority < 126
                d.check(name, any(r[0] == sector for r in disc_reads(d, start)), plays)
                d.check("its first voice", [w[2] & 0x400 for w in writes(d, start, "KON") if w[2] & 0x400], [0x400] if plays else [])
                d.check("causes", causes(d, start), [])
                d.cmd(0x18)
                d.ticks(20)
                d.cmd(0x35)


@new_scenario()
def range_set_while_a_vpk_plays(d):
    """The next file's voice comes from the range of that moment: 0x4E leaves out the VPK's voices, and with 0x0D they are the
    first ones again."""
    for command, first in (([0x4E, 1, 2, 3], 2), ([0x0D, 1, 0], None)):
        setup(d, 8)
        errors(d)
        d.cmd(0x4E, 1, 0, 3)
        b = d.bank(bank(sound([tone(priority=20), wait()], channel=1)))
        handle = play(d, "vpk two", channel=1, flags=PRELOAD_NOT)
        while d.cmd(0x4F, handle) != 1:
            d.ticks(1)
        play(d, "short", behind=handle, what="queued", channel=1, flags=PRELOAD_NOT)
        d.cmd(*command)
        for _ in range(2 if first else 22):             # tones on all other voices of the new range
            d.cmd(0x11, b, 0, 1024, 0, 0, 0)
        d.ticks(3)
        start = mark(d)
        finish(d, handle)
        d.check(f"{command[0]:x}: keyed on", [w[2] for w in writes(d, start, "KON") if w[2]], [1 << first] if first else [])
        d.check("read", any(r[0] == FILES["short"][0] for r in disc_reads(d, start)), first is not None)
        d.check("causes", causes(d, start), [])
        d.cmd(0x18)
        d.ticks(20)
        d.cmd(0x35)


@new_scenario(versions=(LAST,))
def queued_vpk_answers_for_the_first(d):
    """0x4F is 1 with the silent key-on of a VPK that fits in one half, before the one in front of it is keyed on; not for a
    longer one. All have three channels, for the original reads a queued VPK in groups of the present one's number."""
    for queued, early in (("vpk three short", True), ("vpk three two", False)):
        setup(d, 10)
        handle, start = play(d, "vpk three"), mark(d)
        while not d.cmd(0x33, handle):
            d.run(5e-4)
        play(d, queued, behind=handle, what="queued")
        while not d.cmd(0x4F, handle):
            d.ticks(1)
        d.check(f"{queued}: keyed on by then", [w[2] for w in writes(d, start, "KON") if w[2]], [0x38] if early else [7])
        d.ticks(20)
        d.check("both", [w[2] for w in writes(d, start, "KON") if w[2]], [0x38, 7] if early else [7, 0x38])
        d.cmd(0x34)
        d.ticks(40)
        d.cmd(0x35)


@new_scenario(versions=SINCE_2913)
def short_pair_when_the_present_one_ends(d):
    """The present pair's sound is over in the tick of its new key-on: the short one has its turn and does not start. In
    3.1.7 that key-on would come a tick later, and the short pair starts."""
    late = d.version >= LAST
    for present in ("H + 16", "= H"):
        setup(d, 6)
        errors(d)
        start = mark(d)
        handle = play(d, present, present)
        d.ticks(30)
        play(d, "two blocks", "short", behind=handle, what="queued")
        while len(key_ons(d, start)) < 2:
            d.ticks(1)
        d.ticks(50)
        d.check(f"{present}: its turn", [d.cmd(n, handle) for n in (0x4F, 0x30, 0x33)], [1, 0 if late else 1, 1])
        d.ticks(200)
        d.check("later", d.cmd(0x4F, handle), -1 if late else 1)
        if not late:
            d.check("in half 0", 0 <= d.sim.voice(0).nax - base(d) < H, True)
        d.cmd(0x34)
        d.ticks(20)
        d.check("causes", causes(d, start), [])
        d.cmd(0x35)


@new_scenario(versions=SINCE_2913)
def several_short_pairs(d):
    """The one behind a pair that has lost its start by the one before gives it back."""
    d.start()
    for names in (["short"] * 3, ["short", "= H", "short"], ["short"] * 4, ["middle"] + ["short"] * 3):
        d.check("set up", d.cmd(0x2A, 10, 2 * H, 1, 1))
        handle = 0
        for i, name in enumerate(names):
            handle = play(d, name, name, behind=handle, volume=1024 - 200 * i) or handle
        d.ticks(400)
        d.cmd(0x34)
        d.ticks(20)
        d.cmd(0x35)


@new_scenario(versions=SINCE_2913)
def stop_in_a_ramp(d):
    """Also while a read of the stream holds up its end. From 3.1.3 on it ends the ramp."""
    setup(d, 4)
    for wait in range(1, 37, 3):
        handle = play(d, "long", "long2")
        d.ticks(60)
        d.cmd(0x22, handle, 93, 144, 2)
        d.ticks(wait)
        d.cmd(0x34)
        d.ticks(30)


@new_scenario(versions=SINCE_2913)
def voices_of_a_stopped_stream_are_kept(d):
    """They die away as slowly as the sound that had them before, and nobody gets them in that time."""
    setup(d, 4)
    b = d.bank(bank(sound([tone(adsr2=0x9FD0, priority=50), wait()], channel=5),
                    sound([tone(priority=60), wait()], channel=5)))
    for first in (0, 1):
        d.cmd(0x4E, 5, 0, 3)
        d.cmd(0x4E, 1, first, 3)
        for _ in range(4):
            d.cmd(0x11, b, 0, 1024, 0, 0, 0)
        d.ticks(5)
        handle = play(d, "two", channel=1)
        d.ticks(3)
        d.cmd(0x2F, handle)
        finish(d, handle)
        start = mark(d)
        for _ in range(3):
            d.cmd(0x11, b, 1, 1024, 0, 0, 0)
        d.check(f"stolen from {first} on", [r.where for r in since(d, start) if r.register == "ADSR2"])
        d.cmd(0x18)
        d.ticks(400)


@new_scenario(versions=("2.9.8", *SINCE_2913))
def voices_let_go_go_by_the_place_of_their_stream(d):
    """Whether 0x09 writes to a voice that dies away, and whether it triggers a ducker: by the pause of the stream that had it, or
    of the one that has its place in the table by now. Before 3.1.3 always."""
    for ended in ("plays", "cued", "paused"):
        cued = ended != "plays"
        for new in (None, 0, CUED):
            setup(d, 4)
            for channel, voice in ((5, 0), (1, 0), (2, 10), (4, 20)):
                d.cmd(0x4E, channel, voice, voice)
            b = d.bank(bank(sound([tone(adsr2=0x9FD0, priority=50), wait()], channel=5), sound([tone(), wait()], channel=4)))
            d.cmd(0x11, b, 0, 1024, 0, 0, 0)
            d.ticks(5)
            old = play(d, "two", channel=1, flags=CUED if ended == "cued" else 0)
            d.ticks(2)                                      # it has the voice, and is stopped before its key-on
            if ended == "paused":
                d.cmd(0x2D, old)
            d.cmd(0x2F, old)
            d.ticks(25)
            if new is not None:
                handle = play(d, "long", channel=2, flags=new)
                d.check("the place", handle >> 16 & 0xFF, old >> 16 & 0xFF)
                d.ticks(3)
            counts = d.version < "3.1.3" or not (cued if new is None else new)
            name = f"{ended} {new}"
            d.check(f"{name}: dies away", d.cmd(0x42, 0) & 1, 1)
            start = mark(d)
            d.cmd(0x09, 1, 700)
            d.check(f"{name}: written", bool(writes(d, start, "VOLL")), counts)
            d.cmd(0x09, 1, 1024)
            d.cmd(0x11, b, 1, 1024, 0, 0, 0)
            d.ticks(4)
            d.cmd(0x60, 0, 1, 1 << 4, 0, 0, 0, 0)           # channel 1 turns channel 4 down to 0
            d.ticks(8)
            d.check(f"{name}: triggers", d.voice(20)["volume_left"] == 0, counts)
            d.cmd(0x60, 0, -1, 0, 0, 0, 0, 0)
            d.cmd(0x18)
            d.ticks(400)
            d.cmd(0x35)
            d.cmd(0x0D, 0, 0)


@new_scenario(versions=SINCE_2913)
def closing_waits_for_data_first(d):
    """The streams go on until the data read is done."""
    setup(d, 4, for_data=1)
    play(d, "long")
    d.ticks(40)
    d.cmd(0x38, FILES["data"][0], 9, EE)
    d.ticks(1)
    d.cmd(0x35)
    d.ticks(4)


@new_scenario(versions=(LAST,))
def smooth_pan_that_is_there(d):
    """0x23 with mode 4 and 0x21 with flag 16 write nothing for a stream that has the pan already."""
    setup(d, 4)
    for pan in (0, 90):
        handle = play(d, "long", pan=pan)
        d.ticks(40)
        for words in ([0x23, handle, pan, 0, 40, 4], [0x21, handle, 0x15, 1024, pan, 0, 0]):
            start = mark(d)
            d.cmd(*words)
            d.ticks(4)
            d.check(f"{pan} {words[0]:x}", len(writes(d, start, "VOLL")), int(words[0] == 0x21))
        d.cmd(0x34)
        d.ticks(20)


# ---- the position ----

def shown(b, rate):
    """What 0x31 makes of a count of bytes."""
    n = b // 16 * 28 + max(b % 16 - 4, 0) * 2 & 0xFFFFFFFF
    return n // rate * 1024 + n % rate * 1024 // rate & 0xFFFFFFFF


def far_from_the_rule(d, handle, start, buffers, rate, ticks, events=None):
    """Compares 0x31 in each tick with the rule under "The position in detail". The voice is looked at just before the
    tick, so some samples may be missing: gives the ticks in which it is not within 4 ms. `start` is a mark set before
    the stream, the first one's voice being 0; `events` are what to call before a tick."""
    out, count, last, half, changed, seen, places = [], 0, None, 0, None, 0, None
    for i in range(ticks):
        if events and i in events:
            events[i]()
        started = [r.tick for r in since(d, start) if r.register == "KON" and r.value & 1]
        tick = d.sim.tick
        while d.sim.tick == tick:
            nax = d.sim.voice(0).nax
            d.sim.run(2e-5)
        ssa = [r.value for r in since(d, start) if r.register == "SSA" and r.where == 0]
        if len(ssa) > seen:
            last, seen = ssa[-1], len(ssa)
        d.sim.run(2e-3)
        if d.cmd(0x4F, handle) == -1 or causes(d, start):
            break                           # a stream that fails is there until its read is done, but stands still
        if not started or tick < started[0]:
            continue
        places = places or [base(d), base(d) + buffers * H]
        now = int(not places[0] <= nax < places[1])
        if now != half and (changed is None or tick >= changed + 11):
            half, changed = now, tick
        nax, was = min(nax, places[1] + H), int(not places[0] <= last < places[0] + H)
        count += nax - last if was == half else places[was] + H - last + nax - places[half]
        last = nax
        got = d.cmd(0x31, handle) & 0xFFFFFFFF
        d.check(f"tick {i}", got)
        off = got - shown(count & 0xFFFFFFFF, rate) & 0xFFFFFFFF
        if min(off, -off & 0xFFFFFFFF) > 4:
            out.append(i)
    return out


@new_scenario(versions=SINCE_2913)
def position_with_short_halves(d):
    """A change of halves that comes 10 ticks or less after the last one gets the distance of the halves into it."""
    setup(d, 4)
    for rate in (96000, 170000, 190000):
        at = d.sim.alloc(0x20000)
        d.sim.write(at, vag(60000, rate))
        start = mark(d)
        handle = d.cmd(0x2C, at, 0, 1024 << 16, 0, 2, 0, 0, IN_IOP)
        # Until the last piece is in the chip; the start is quick, as nothing is read from the disc.
        ticks = (60000 * 240 // rate) - 2 * H // 16 * 28 * 240 // rate - 4
        d.check(f"{rate}", far_from_the_rule(d, handle, start, 4, rate, ticks), [])
        finish(d, handle)
        d.ticks(4)


@new_scenario(versions=SINCE_2913)
def position_of_a_pair_started_again(d):
    """By one or more short pairs behind it, in either half, and 10 ticks or less after a change."""
    def behind(handle):
        for _ in range(2):
            play(d, "short", "short", behind=handle, what="queued")

    setup(d, 6)
    errors(d)
    for when in (95, 104, 112, 125):
        start = mark(d)
        handle = play(d, "long", "long")
        d.check(f"{when}", far_from_the_rule(d, handle, start, 6, 48000, when + 90, {when: lambda: behind(handle)}), [])
        d.cmd(0x2F, handle)
        finish(d, handle)
        d.ticks(4)


@new_scenario(versions=SINCE_2913)
def pair_with_a_larger_offset_on_the_right(d):
    """The left file fits in one half, the right one does not: its second piece goes over the first."""
    setup(d, 2)
    errors(d)
    left, right = vag(3200, offset=16, seed=23), vag(20000, offset=2000, seed=21)
    at = [d.sim.alloc(0x8000) for _ in range(2)]
    for place, data in zip(at, (left, right)):
        d.sim.write(place, data)
    for flags, files in ((0, [FILES[name][0] for name in ("offset 16", "offset 2000")]), (IN_IOP, at)):
        start = mark(d)
        handle = d.cmd(0x2C, *files, 1024 << 16 | 16, 2000, 2, 0, 0, flags)
        finish(d, handle)
        first = pieces(d, start)[0][0]
        d.check(f"pieces {flags:x}", [p[0] - first for p in pieces(d, start)], [0, H, H])
        d.check("right", [w[2] for w in writes(d, start, "LSAX") if w[1] == 1],
                [0x5000, first + 3 * H, first + H])
        d.check("no error", causes(d, start), [])


@new_scenario(versions=SINCE_2913)
def last_block_of_a_pair_that_loops(d):
    """It is sent with flag 0, though it is not played, also where it lies behind the end of the right file."""
    setup(d, 2)
    left, right = FILES["2H"][1], FILES["two"][1]
    at = [d.sim.alloc(0x8000) for _ in range(2)]
    for place, data in zip(at, (left, right)):
        d.sim.write(place, data + bytes([0xD4]) * (0x4000 - len(data)))
    handle = d.cmd(0x2C, *at, 1024 << 16, 0, 2, 0, 0, IN_IOP | LOOP)
    d.ticks(10)
    first = pieces(d)[0][0]
    for side in 0, 1:
        half = first + (2 + side) * H
        d.check(f"side {side}", [d.sim.spu[half + H - n + 1] for n in (48, 32, 16)],
                [d.sim.spu[half + H - 47], 3, 0])
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario(versions=SINCE_2913)
def late_read_ends_the_next_stream(d):
    """One for the next file, a header's or a piece's, that is not done when its stream is gone."""
    setup(d, 6)
    errors(d)
    for skip in (0, 1):
        for name, pair in (("middle", True), ("long", False)):
            old = play(d, name, name if pair else None)
            while d.cmd(0x4F, old) != 1:
                d.ticks(1)
            d.ticks(20)
            start, sector = mark(d), FILES["2H + 48"][0]
            play(d, "2H + 48", "2H + 48" if pair else None, behind=old, what="queued")
            while sum(sector <= r[0] < sector + 9 for r in disc_reads(d, start)) <= skip:
                d.run(5e-4)
            d.cmd(0x2F, old)
            while d.cmd(0x4F, old) != -1:
                d.ticks(1)
            start = mark(d)
            new = play(d, "short")
            d.check("the place of the old one", new >> 16 & 0xFF, old >> 16 & 0xFF)
            d.check("not yet", d.cmd(0x4F, new), 0)
            d.ticks(20)
            d.check(f"{name} {skip}", (d.cmd(0x4F, new), causes(d, start)), (-1, []))
            d.ticks(30)


@new_scenario()
def stop_of_all_with_a_failing_stream(d):
    """0x18 writes no volume of its own for one that is stopped already, but is there until
    its read is done; others do."""
    setup(d, 4)
    for words in ([0x18], [0x2F], [0x15], [0x61, 4], [0x09, 2, 600], [0x1B, 700, 40], [0x2D], [0x34]):
        handle = play(d, "long")
        d.ticks(41)
        while not d.cmd(0x31, handle):
            d.ticks(1)
        start = mark(d)
        while not disc_reads(d, start):
            d.run(2e-4)
        d.cmd(0x2F, handle)
        start = mark(d)
        if len(words) == 1 and words[0] not in (0x18, 0x34) or words[0] == 0x1B:
            words = [words[0], handle, *words[1:]]
        call = d.sim.rpc_start(harness.COMMANDS, words[0], words[1:], 4) if words[0] in (0x18, 0x34) else d.cmd(*words)
        d.ticks(1)
        # One by the command, which for 0x18 is that of the row of all voices, and one when the stream goes.
        d.check(f"{words[0]:x}", len([w for w in writes(d, start, "VOLL") if w[1] == 0]), 2)
        if words[0] in (0x18, 0x34):
            d.sim.rpc_result(call)
        finish(d, handle)
        d.cmd(0x09, 2, 1024)
        d.ticks(20)


@new_scenario(**CALLS)
def piece_that_waits_for_a_bank_load(d):
    """The end of the bank's transfer does not make it go, but export 89 does. Without that the stream ends."""
    setup(d, 2)
    errors(d)
    data = makebank.block_bank([sound([tone(), wait()])], [vag(0x30000 // 16 * 28)[HEADER:]])
    at = d.sim.alloc(len(data))
    d.sim.write(at, data)
    for given_back in (True, False):
        handle = play(d, "long")
        while not d.cmd(0x31, handle):
            d.ticks(1)
        d.ticks(33)                         # two before the first change of halves
        d.check("a channel", call(d, 88), 0)
        start = mark(d)
        load = d.sim.rpc_start(harness.LOADS, 0x59, [at, 0, 0], 4)
        d.ticks(20)
        d.check("the bank", d.sim.rpc_poll(load) is not None, True)
        d.check("the piece waits", [p[1] == H for p in pieces(d, start)], [False])
        if given_back:
            call(d, 89, 0)
            d.ticks(1)
            d.check("it goes", [p[1] == H for p in pieces(d, start)], [False, True])
        else:
            d.ticks(30)
            d.check("too late", (causes(d, start), d.cmd(0x4F, handle)), ([(0x37, handle & 0xFFFFFFFF)], -1))
            call(d, 89, 0)
        d.cmd(0x2F, handle)
        finish(d, handle)


@new_scenario(versions=SINCE_2913)
def values_that_stay_in_a_buffer(d):
    """A VPK whose run of buffers begins elsewhere takes volume and pan from the first one of that run."""
    def start():
        a = play(d, "long", channel=3)
        words = [FILES["vpk"][0], 0, 1024 << 16, 45 << 16, 1, 0, 0, OWN_VOLUME]
        handle = d.cmd(0x2C, *words)                                # its header comes into buffer 1
        b = play(d, "long", channel=3)                              # and the run begins at 3
        while d.cmd(0x4F, handle) != 1:
            d.ticks(1)
        d.ticks(2)
        return a, b, handle

    def values(mark_):
        found = writes(d, mark_, "SSA", "VOLL", "VOLR")
        voice = next(w[1] for w in found if w[0] == "SSA" and w[2] == base(d) + 3 * H + HEADER * (d.version == "3.0.0"))
        last = {w[0]: w[2] for w in found if w[1] == voice}
        return last["VOLL"], last["VOLR"]

    setup(d, 6)
    begin = mark(d)
    a, b, handle = start()
    d.check("after 0x2A", values(begin), (0, 0))
    for h in (a, b, handle):
        d.cmd(0x2F, h)
        finish(d, h)
    d.ticks(60)
    d.cmd(0x62, 5, 3, 3)
    c = d.cmd(0x2C, FILES["long"][0], 0, 500 << 16, 0, 5, 0, 0, 0)      # it leaves its values in buffer 3
    d.ticks(60)
    d.cmd(0x2F, c)
    finish(d, c)
    d.ticks(60)
    begin = mark(d)
    a, b, handle = start()
    d.check("after another file", values(begin), (3870 if d.version >= "3.1.3" else 3904, 0))        # volume 500, and the first part is on the left


@new_scenario(versions=SINCE_2913)
def many_pieces_at_once(d):
    """Eight pieces from IOP memory: up to 3.1.4 one is sent at a time after the first two, in 3.1.7 two."""
    setup(d, 8)
    at = [d.sim.alloc(0x8000) for _ in range(4)]
    for i, place in enumerate(at):
        d.sim.write(place, vag(20000, seed=i))
    start = mark(d)
    for i in 0, 2:
        d.cmd(0x2C, at[i], at[i + 1], 1024 << 16, 0, 2, 0, 0, IN_IOP)
    d.ticks(4)
    sent = [r for r in since(d, start) if r.kind == "voice_trans"]
    d.check("channels", [r.channel for r in sent], [0, 1] * 4)
    whole = sent[2].time - sent[0].time             # of one transfer
    d.check("turns", [round((r.time - sent[0].time) / whole) for r in sent],
            [0, 0, 1, 1, 2, 2, 3, 3] if d.version >= LAST else [0, 0, 1, 2, 3, 4, 5, 6])


@new_scenario(versions=NOT_300)
def idle_ticks_that_stay_in_a_buffer(d):
    """A VPK whose run begins with a buffer in which a file has played no more than 32 bytes goes on with its count."""
    setup(d, 6)
    errors(d)
    d.cmd(0x62, 5, 3, 3)
    for ticks, ends in ((60, False), (118, True)):
        tiny = d.cmd(0x2C, FILES["two blocks"][0], 0, 1024 << 16, 0, 5, 0, 0, LOOP)
        while d.cmd(0x4F, tiny) != 1:
            d.ticks(1)
        d.ticks(ticks)
        d.cmd(0x2F, tiny)
        finish(d, tiny)
        d.ticks(20)
        a = play(d, "long", channel=3)
        start = mark(d)
        handle = d.cmd(0x2C, FILES["vpk short"][0], 0, 1024 << 16, 0, 1, 0, 0, LOOP)      # its header comes into buffer 1
        b = play(d, "long", channel=3)                                                    # and its run begins at 3
        while not d.cmd(0x33, handle):
            d.ticks(1)
        d.ticks(60)
        for _ in range(5):
            d.ticks(20)
            d.check(f"after {ticks}", d.cmd(0x4F, handle))
        d.check(f"ended after {ticks}", d.cmd(0x4F, handle) == -1, ends)
        d.check("no error", causes(d, start), [])
        for h in (a, b, handle):
            d.cmd(0x2F, h)
            finish(d, h)
        d.ticks(30)


@new_scenario(versions=SINCE_2913)
def outside_with_all_in_the_chip(d):
    """A pair that has had no piece to come may leave its halves: started again just at the end of its half, it goes to
    0x5000, the LSAX of the start. There is no 0x35."""
    setup(d, 4)
    errors(d)
    at = [d.sim.alloc(0x3000) for _ in range(4)]
    seen = 0
    for wait in range(40, 78):
        for place, name in zip(at, ("= H", "= H", "short", "short")):
            d.sim.write(place, FILES[name][1])
        start = mark(d)
        handle = d.cmd(0x2C, at[0], at[1], 1024 << 16, 0, 2, 0, 0, IN_IOP | LOOP)
        d.ticks(wait)
        d.cmd(0x2C, at[2], at[3], 1024 << 16, 0, 2, handle, 0, IN_IOP)
        first, outside = pieces(d, start)[0][0], False
        for _ in range(40):
            d.sim.run(1 / 2400)
            outside |= d.sim.voice(0).nax < first
        d.check(f"{wait}", [d.cmd(n, handle) for n in (0x4F, 0x31)])
        seen += outside
        d.check("no 0x35", causes(d, start), [])
        d.cmd(0x2F, handle)
        finish(d, handle)
        d.ticks(4)
    d.check("one was outside", seen > 0, True)


@new_scenario(versions=SINCE_2913)
def rounds_of_a_vpk_while_others_read(d):
    """The request that is left behind the file's end is still on the list when the next round begins: 0x49. For half 0
    the VPK goes on, for half 1 the stream ends."""
    for name, wait, ends in (("vpk short", 10, False), ("vpk", 270, True)):
        setup(d, 16)
        errors(d)
        handle = play(d, name, flags=LOOP)
        while d.cmd(0x4F, handle) != 1:
            d.ticks(1)
        d.ticks(wait)
        start = mark(d)
        others = [play(d, "long") for _ in range(4 if ends else 3)]
        d.ticks(120)
        d.check(name, (causes(d, start), d.cmd(0x4F, handle)), ([(0x49, 0)], -1 if ends else 1))
        if not ends:                            # the piece is read at the place of the old request, in front of others
            reads = [r[0] for r in disc_reads(d, start)]
            at = reads.index(FILES[name][0] + 1)
            d.check("in front", at < len(reads) - 1 and reads[at + 1:].count(104) > 0, True)
        d.cmd(0x34)
        for h in others:
            finish(d, h)
        d.cmd(0x35)


@new_scenario(versions=("3.1.3", MID), options=dict(spu_rate=1000000), **CALLS)
def piece_put_on_the_list_twice(d):
    """Export 88 has channel 0, and a bank has channel 1 from the first piece until just before the first change of halves.
    The change puts the right file's first piece, which waits in front of all others, on the list once more, and the
    others are lost."""
    setup(d, 4)
    errors(d)
    data = makebank.block_bank([sound([tone(), wait()])], [vag(130000)[HEADER:]])
    where = d.sim.alloc(len(data))
    d.sim.write(where, data)
    at = [d.sim.alloc(0x8000) for _ in range(2)]
    for i, place in enumerate(at):
        d.sim.write(place, vag(20000, seed=i))
    before = d.cmd(0x2C, *at, 1024 << 16, 0, 2, 0, 0, IN_IOP)
    d.ticks(60)                             # so that the buffers hold pieces with the jumps at their ends
    d.cmd(0x2F, before)
    finish(d, before)
    d.ticks(4)
    d.check("channel", call(d, 88), 0)
    start = mark(d)
    handle = d.cmd(0x2C, *at, 1024 << 16, 0, 2, 0, 0, IN_IOP)
    load = d.sim.rpc_start(harness.LOADS, 0x59, [where, 0, 0], 4)
    d.ticks(90)
    d.check("the bank", d.sim.rpc_poll(load) is not None, True)
    first = pieces(d, start)[0][0]
    d.check("pieces", [(p[0] - first) // H for p in pieces(d, start) if p[1] == H], [0, 1])
    d.check("state", (d.cmd(0x4F, handle), causes(d, start)), (-1, [(0x37, handle & 0xFFFFFFFF)]))
    call(d, 89, 0)
    d.cmd(0x34)


@new_scenario()
def pair_started_again_while_paused(d):
    """The place of the last look before the pause still counts: from half 0 the voices have gone back, which is seen in
    the first tick after the pause. From half 1 they have changed halves."""
    setup(d, 4)
    errors(d)
    for ticks, ends in ((8, True), (45, False)):
        handle = play(d, "long", "long2")
        while d.cmd(0x4F, handle) != 1:
            d.ticks(1)
        d.ticks(ticks)
        d.cmd(0x2D, handle)
        start = mark(d)
        play(d, "short", "short", behind=handle, what="queued")
        while not key_ons(d, start):
            d.ticks(1)
        d.ticks(20)
        d.check("not while paused", causes(d, start), [])
        start = mark(d)
        d.cmd(0x2E, handle)
        d.ticks(2)
        d.check("in half 0" if ends else "in half 1", causes(d, start), [(0x37, handle & 0xFFFFFFFF)] if ends else [])
        d.check("the second voice", len([w for w in writes(d, start, "LSAX") if w[1] == 1]) > 0, not ends)
        d.cmd(0x2F, handle)
        finish(d, handle)
        d.ticks(4)


@new_scenario(versions=FROM_MID)
def queued_vpk_beside_a_lone_buffer(d):
    """Its header is read into a free buffer that has no free one behind it, so that the file itself gets others. In its
    turn it plays."""
    setup(d, 8)
    errors(d)
    first = play(d, "long", flags=CUED)
    d.ticks(30)
    handle = play(d, "vpk")
    d.ticks(30)
    others = []
    for _ in range(2):
        others.append(play(d, "long", flags=CUED))
        d.ticks(20)
    d.cmd(0x2F, first)
    finish(d, first)
    start = mark(d)
    play(d, "vpk", behind=handle, what="queued")
    finish(d, handle, 1600)
    groups = [at for at, size in pieces(d, start) if size == 2 * H]
    d.check("groups of both files", len(groups) > 10 and len(set(groups)) == 4, True)
    d.check("causes", causes(d, start), [])
    for h in others:
        d.cmd(0x2F, h)
        finish(d, h)
