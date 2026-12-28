# SPDX-License-Identifier: MIT
"""Streams from the disc and data reads through the driver (docs/spec/70-streams.md).

The files are generated: a small sparse disc image with VAG and VPK files whose ADPCM blocks are all different, so that
every piece of sound memory shows which part of a file it holds. H is half a stream buffer, 4096 bytes here.
"""
import atexit
import os
import struct
import tempfile
import zlib

import grains
import makebank as mb
from harness import SINCE_282, SINCE_293, VERSIONS, scenario

CUED, REVERB, LOOP = 1, 2, 4
H = 4096
SECTOR = 2048
HEADER = 48
EE = 0x400000           # where data reads go in the main processor's memory


# ---- the disc ----

def adpcm(size, seed):
    """Blocks with a running number in their second pair of bytes, some sound in the others and no flags."""
    out = bytearray()
    for i in range(size // 16):
        x = (seed * 7919 + i * 31) & 0xFFFF
        out += struct.pack("<BBH", 0x04 + (i & 0x10), 0, (seed + i) & 0xFFFF) + bytes((x >> (k % 9) ^ k * 37) & 0x77 for k in range(12))
    return bytes(out)


def vag(size, rate=48000, little=False, offset=0, seed=1):
    e = "<" if little else ">"
    head = (b"pGAV" if little else b"VAGp") + struct.pack(e + "IIII", 0x20, 0, size, rate)
    return bytes(offset) + head.ljust(HEADER, b"\0") + adpcm(size, seed)


def vpk(size, channels, buffer=2 * H, rate=48000, parts=None):
    parts = parts or [(127, i, (270, 90, 0, 180)[i % 4]) for i in range(channels)]
    head = b" KPV" + struct.pack("<5I", size, SECTOR, buffer, rate, channels)
    head += b"".join(struct.pack("<BBh", *p) for p in parts)
    half, data = buffer // 2, [adpcm((size + buffer) // 16 * 16, 1000 * (c + 1)) for c in range(channels)]
    groups = b"".join(d[at:at + half].ljust(half, b"\0") for at in range(0, size, half) for d in data)
    return head.ljust(SECTOR, b"\0") + groups


def ragged(total, seed, marked=0):
    """A VAG that reaches `total` bytes, whatever its size: the last bytes are a part of a block. marked: the blocks behind
    one with flag 1, the end mark of the file itself."""
    size = total - HEADER
    out = bytearray(vag(size + 15, seed=seed)[:total])
    out[12:16] = struct.pack(">I", size)
    if marked:
        out[HEADER + (size // 16 - marked - 1) * 16 + 1] = 1
    return bytes(out)


def data_of(total):
    """The size of the ADPCM data of a VAG that reaches `total` bytes, its header included."""
    return total - HEADER


FILES = {
    # name: (sector, contents)
    "long": (100, vag(120000)), "long2": (200, vag(120000, seed=9000)),
    "middle": (300, vag(40000, seed=3)), "short": (330, vag(3200, seed=5)), "two": (340, vag(6400, seed=6)),
    "tiny": (345, vag(64, seed=7)), "two blocks": (347, vag(32, seed=8)),
    "= H": (350, vag(data_of(H))), "H + 16": (360, vag(data_of(H + 16))), "2H": (370, vag(data_of(2 * H))),
    "2H + 16": (380, vag(data_of(2 * H + 16))), "2H + 32": (390, vag(data_of(2 * H + 32))),
    "2H + 48": (400, vag(data_of(2 * H + 48))), "3H": (410, vag(data_of(3 * H))),
    "3H - 2032": (420, vag(data_of(3 * H - 2032))), "3H - 2048": (430, vag(data_of(3 * H - 2048))),
    "8 kHz": (440, vag(8000, 8000)), "22 kHz": (450, vag(20000, 22050)), "44 kHz": (460, vag(30000, 44100)),
    "96 kHz": (480, vag(60000, 96000)), "little": (520, vag(20000, 32000, little=True)),
    "offset 512": (540, vag(20000, offset=512, seed=20)), "offset 2000": (560, vag(20000, offset=2000, seed=21)),
    "offset 2016": (580, vag(20000, offset=2016, seed=22)), "offset 16": (600, vag(3200, offset=16, seed=23)),
    "late seam 1": (630, vag(3 * H - 3104 - 1984 - HEADER, offset=1984, seed=100)),
    "late seam 2": (640, vag(3 * H - 2048 - 1984 - HEADER, offset=1984, seed=200)),
    "junk": (620, b"bad!" * 2048),      # nor does it look like flags where it stays in a buffer
    "vpk": (700, vpk(40000, 2)), "vpk short": (760, vpk(3200, 2)), "vpk two": (780, vpk(6400, 2)),
    "vpk mono": (800, vpk(20000, 1, parts=[(100, 0, 45)])), "vpk three": (840, vpk(20000, 3)),
    "vpk 16K": (900, vpk(20000, 2, buffer=16384)), "vpk parts": (960, vpk(40000, 2, parts=[(127, 3, 270), (64, 9, 90)])),
    "ragged": (1170, ragged(4 * H + 1001, 31)), "ragged 2": (1190, ragged(5 * H + 385, 32)),
    "ragged marked": (1210, ragged(4 * H + 1001, 33, marked=5)), "ragged short": (1225, ragged(H + 390, 34)),
    "ragged front": (1230, ragged(4 * H + 17, 35)), "vpk ragged": (1250, vpk(4 * H + 1001, 2)),
    "vpk ragged 2": (1280, vpk(3 * H + 1001, 2)),
    "ragged 3": (1310, ragged(4 * H + 3001, 36)), "ragged 4": (1330, ragged(5 * H + 3001, 37)),
    "vpk ragged 3": (1346, vpk(2 * H - 35, 2)), "vpk ragged mono": (1358, vpk(2 * H - 35, 1)),
    "seam of 32": (1366, vag(H + 48 - 1984 - HEADER, offset=1984, seed=38)),
    "seam of 16": (1372, vag(H + 32 - 1984 - HEADER, offset=1984, seed=39)),
    "data": (1100, bytes((i * 167 + (i >> 8)) & 255 for i in range(64 * SECTOR))),
    "vpk three short": (1380, vpk(3200, 3)), "vpk three two": (1390, vpk(6400, 3)),
}
SECTORS = 1410
_image = None


def disc():
    """The path of the image, made once in a run."""
    global _image
    if _image is None:
        handle, path = tempfile.mkstemp(suffix=".iso", prefix="streams-")
        with os.fdopen(handle, "wb") as f:
            f.truncate(SECTORS * SECTOR)
            for sector, contents in FILES.values():
                f.seek(sector * SECTOR)
                f.write(contents)
        atexit.register(lambda: os.path.exists(path) and os.unlink(path))   # fuzz.py removes the whole folder
        _image = path
    return _image


def stream_scenario(**options):
    return scenario(iso=disc, **options)


# ---- the commands ----

def set_up(d, what, *words, wanted=None):
    """Command 0x2A, whose result 2.6.8 does not give."""
    answer = d.cmd(0x2A, *words)
    if d.version >= "2.8.2":
        d.check(what, answer, wanted)


def setup(d, buffers=1, size=2 * H, speed=1, for_data=1):
    d.start()
    set_up(d, "set up", buffers, size, speed, for_data)


def begun(d, handle):
    """Command 0x4F: 0 until the stream has been loaded, then 1, and -1 when it is gone. 2.8.2 gives 0 for that, too, and
    0x19 tells the two apart."""
    answer = d.cmd(0x4F, handle)
    return -1 if d.version < "2.9.3" and answer == 0 and d.cmd(0x19, handle) != handle else answer


def play(d, name, second=None, volume=1024, pan=0, channel=2, behind=0, flags=0, tag=0, offsets=(0, 0), what="handle"):
    first = FILES[name][0] if isinstance(name, str) else name
    words = [first, FILES[second][0] if second else 0, volume << 16 | offsets[0], (pan & 0xFFFF) << 16 | offsets[1], channel, behind]
    handle = d.cmd(0x2C, *words, *([tag] if d.version >= "2.9.8" else []), flags)
    d.check(what, handle)
    return handle


def state(d, handle, name="state", place=True):
    """What a game can ask of a stream. Without `place` the position and the time left are left out."""
    d.check(name, [d.cmd(n, handle) for n in ((0x4F, 0x30, 0x31, 0x32, 0x33) if place else (0x4F, 0x30, 0x33))]
            + [d.cmd(0x19, handle) == handle])


def voices(d, name="voices"):
    d.check(name, [(v.number, v.volume_left, v.volume_right, v.pitch, v.starts) for v in d.sim.voices()])


def follow(d, handle, ticks, step=20, place=True):
    """Runs on, asking for the state now and then."""
    for i in range(0, ticks, step):
        d.ticks(step)
        state(d, handle, f"after {i + step}", place)


def finish(d, handle, limit=4000):
    """Runs until the stream has ended; the handle must go stale."""
    for _ in range(limit):
        if begun(d, handle) == -1:
            break
        d.ticks(1)
    d.check("ended", begun(d, handle), -1)
    d.ticks(3)
    voices(d, "voices at the end")


def data_sum(d, sectors, at=EE):
    return zlib.crc32(bytes(d.sim.ee[at:at + sectors * SECTOR]))


def read_data(d, first, count, to=EE):
    d.cmd(0x38, FILES["data"][0] + first, count, to)


# ---- setting up ----

@stream_scenario()
def streams_not_set_up(d):
    d.start()
    play(d, "short", what="no stream")
    d.check("idle", [d.cmd(0x36, 0), d.cmd(0x36, 1)])
    read_data(d, 0, 1)
    d.ticks(5)
    d.cmd(0x34)
    d.cmd(0x35)


@stream_scenario()
def streams_set_up_twice(d):
    setup(d)
    set_up(d, "again", 2, 4 * H, 1, 1)
    finish(d, play(d, "two"))


@stream_scenario()
def streams_set_up_impossible(d):
    d.start()
    set_up(d, "no buffers", 0, 2 * H, 1, 1)
    set_up(d, "too much", 40, 0x10000, 1, 1)
    set_up(d, "then right", 1, 2 * H, 1, 1)
    finish(d, play(d, "two"))


@stream_scenario()
def streams_buffer_sizes(d):
    """Rounded down to 4096, at least 8192; the reads and transfers show the size."""
    d.start()
    for size in (0, -5, 4096, 8191, 12288, 16384 + 100):
        set_up(d, f"size {size}", 1, size, 1, 1)
        handle = play(d, "middle")
        d.ticks(100)
        state(d, handle)
        d.cmd(0x35)


@stream_scenario()
def streams_drive_speed(d):
    """The third word goes into the read mode, its low byte only."""
    d.start()
    for speed in (0, 1, 0x101):
        set_up(d, f"speed {speed}", 1, 2 * H, speed, 1)
        finish(d, play(d, "short"))
        d.cmd(0x35)


@stream_scenario()
def streams_close_and_reopen(d):
    setup(d, 2)
    old = play(d, "long")
    d.ticks(60)
    d.cmd(0x35)
    voices(d, "none left")
    d.check("closed", [play(d, "short", what="not set up"), d.cmd(0x36, 0)])
    d.cmd(0x35)
    set_up(d, "open again", 1, 2 * H, 1, 1)
    new = play(d, "short")
    d.check("numbered anew", old == new)
    finish(d, new)


# ---- one file ----

def one_file(name, flags=0, ticks=None):
    def run(d):
        setup(d)
        handle = play(d, name, flags=flags)
        state(d, handle, "at the start")
        if ticks:
            follow(d, handle, ticks, 40)
            d.cmd(0x2F, handle)
        finish(d, handle)
    return run


for _name in ("tiny", "two blocks", "short", "= H", "H + 16", "two", "2H", "2H + 16", "2H + 32", "2H + 48", "3H", "middle",
              "8 kHz", "22 kHz", "44 kHz", "96 kHz", "little"):
    stream_scenario(name="stream file " + _name)(one_file(_name))
for _name in ("short", "= H", "H + 16", "2H", "2H + 16", "2H + 32", "2H + 48", "3H", "3H - 2032", "3H - 2048", "22 kHz"):
    stream_scenario(name="stream loop " + _name)(one_file(_name, LOOP, 400))


@stream_scenario()
def stream_offsets(d):
    """The offset is part of the first piece; a header over byte 2000 takes two sectors."""
    setup(d)
    for offset in (16, 512, 2000, 2016):
        finish(d, play(d, f"offset {offset}", offsets=(offset, 0)))


@stream_scenario()
def stream_loop_with_offset(d):
    setup(d)
    for offset in (16, 512):
        handle = play(d, f"offset {offset}", offsets=(offset, 0), flags=LOOP)
        follow(d, handle, 400, 50)
        d.cmd(0x2F, handle)
        finish(d, handle)


@stream_scenario()
def stream_reverb_flag(d):
    setup(d, 2)
    a, b = play(d, "middle", flags=REVERB), play(d, "middle", flags=0)
    d.ticks(80)
    d.check("wet", [(v.wet_left, v.wet_right) for v in d.sim.voices()])
    finish(d, a)
    finish(d, b)


@stream_scenario()
def stream_bad_header(d):
    """The handle comes first, and goes stale when the header is seen."""
    setup(d)
    handle = play(d, "junk")
    d.check("not yet", begun(d, handle))
    finish(d, handle)
    finish(d, play(d, "short"))


@stream_scenario()
def streams_many(d):
    """No buffer left gives 0; buffers are given back and slots numbered on."""
    setup(d, 3)
    handles = [play(d, n) for n in ("long", "middle", "two")]
    play(d, "short", what="none left")
    d.ticks(100)
    voices(d)
    finish(d, handles[2])
    play(d, "short", "short", what="no pair")
    d.check("other", play(d, "short"))
    for h in handles:
        d.cmd(0x2F, h)
    d.ticks(100)
    voices(d)


@stream_scenario()
def stream_without_voice(d):
    """A volume channel with one voice has room for one stream, and none for a pair."""
    setup(d, 3)
    d.cmd(0x4E, 3, 30, 30)
    play(d, "middle", "middle", channel=3, what="no pair")
    a = play(d, "middle", channel=3)
    play(d, "middle", channel=3, what="no voice")
    d.ticks(80)
    voices(d)
    b = play(d, "middle", channel=2)
    finish(d, a)
    finish(d, b)


# ---- pairs and volume ----

@stream_scenario()
def stream_pair(d):
    setup(d, 2)
    handle = play(d, "long", "long2")
    follow(d, handle, 400, 50)
    voices(d)
    finish(d, handle)


@stream_scenario()
def stream_pair_two_pieces(d):
    setup(d, 2)
    finish(d, play(d, "two", "two", pan=180))


@stream_scenario()
def stream_pair_loop(d):
    setup(d, 2)
    handle = play(d, "middle", "middle", flags=LOOP, pan=20)
    follow(d, handle, 800, 100)
    d.cmd(0x2F, handle)
    finish(d, handle)


@stream_scenario()
def stream_pair_cued(d):
    setup(d, 2)
    handle = play(d, "middle", "middle", flags=CUED, pan=300)
    d.ticks(100)
    state(d, handle)
    voices(d)
    d.cmd(0x2E, handle)
    d.ticks(30)
    d.cmd(0x2D, handle)
    voices(d, "paused")
    d.cmd(0x2E, handle)
    finish(d, handle)


@stream_scenario()
def stream_volumes_at_start(d):
    setup(d, 4)
    for volume, pan in ((0, 0), (1, 0), (100, 45), (512, 90), (1000, 135), (1024, 180), (1024, 225), (700, 270), (1024, 359), (1024, -1)):
        handle = play(d, "middle", volume=volume, pan=pan)
        d.ticks(80)
        voices(d, f"volume {volume} pan {pan}")
        d.cmd(0x2F, handle)
        d.ticks(40)


@stream_scenario()
def stream_volume_changes(d):
    setup(d)
    handle = play(d, "long", volume=512, pan=30)
    d.ticks(50)
    for volume, pan in ((1024, -2), (4096, 90), (0x7FFFFFFF, 200), (300, -1), (-127, 0), (-64, 300), (-200, -2), (0, 10), (1024, 359), (1024, 400)):
        d.cmd(0x1B, handle, volume, pan)
        voices(d, f"volume {volume} pan {pan}")
    d.cmd(0x1B, handle, 1024, 0)
    for volume in (1024, 700, 300, 0, 1024):
        d.cmd(9, 2, volume)
        voices(d, f"channel volume {volume}")


@stream_scenario()
def stream_volume_before_load(d):
    """What is set while the file loads counts when it starts."""
    setup(d)
    handle = play(d, "middle")
    d.cmd(0x1B, handle, 400, 120)
    d.cmd(9, 2, 800)
    d.ticks(80)
    voices(d)


@stream_scenario()
def stream_pitch_modifier(d):
    """Without effect in US."""
    setup(d)
    handle = play(d, "long", flags=CUED)
    d.ticks(50)
    d.cmd(0x20, handle, 300)
    voices(d, "cued")
    d.cmd(0x2E, handle)
    for m in (0, 1, 64, 127, 128, 129, 200, 1536, 2000, -1, -64, -127, -128, -129, -1536, 0):
        d.cmd(0x20, handle, m)
        voices(d, f"modifier {m}")


@stream_scenario()
def stream_ramps(d):
    """Volume and pan ramps work on streams; a fade to -4 ends one."""
    setup(d)
    handle = play(d, "long", volume=800)
    d.ticks(60)
    d.cmd(0x22, handle, 512, 60, 0)
    d.cmd(0x23, handle, 90, 0, 60, 0)
    d.ticks(100)
    voices(d)
    d.cmd(0x22, handle, -4, 50, 0)
    finish(d, handle)


# ---- cue, pause, stop ----

@stream_scenario()
def stream_cued(d):
    setup(d)
    handle = play(d, "middle", flags=CUED)
    state(d, handle, "loading")
    d.ticks(200)
    state(d, handle, "loaded")
    voices(d, "silent")
    d.cmd(0x2E, handle)
    d.cmd(0x2E, handle)
    voices(d, "sounds")
    follow(d, handle, 60)
    finish(d, handle)


@stream_scenario()
def stream_cued_and_let_go_early(d):
    setup(d)
    handle = play(d, "middle", flags=CUED)
    d.cmd(0x2E, handle)
    state(d, handle, "loading")
    finish(d, handle)


@stream_scenario()
def stream_paused(d):
    setup(d)
    handle = play(d, "middle")
    d.ticks(100)
    d.cmd(0x2D, handle)
    d.cmd(0x2D, handle)
    voices(d, "paused")
    before = d.cmd(0x31, handle)
    d.ticks(300)
    d.check("stood still", d.cmd(0x31, handle) == before)
    state(d, handle)
    d.cmd(0x1B, handle, 500, 90)
    voices(d, "still silent")
    d.cmd(0x2E, handle)
    voices(d, "goes on")
    d.cmd(0x13, handle)
    d.ticks(10)
    d.cmd(0x14, handle)
    d.cmd(0x16, 1 << 2)
    voices(d, "its group paused")
    d.cmd(0x17, 1 << 2)
    finish(d, handle)


@stream_scenario()
def stream_paused_while_loading(d):
    setup(d)
    handle = play(d, "middle")
    d.ticks(5)
    d.cmd(0x2D, handle)
    d.ticks(100)
    state(d, handle)
    voices(d)
    d.cmd(0x2E, handle)
    finish(d, handle)


@stream_scenario()
def stream_stopped(d):
    """At each stage: while the header is read, while pieces are, while it plays, cued, paused."""
    setup(d)
    for wait, flags in ((0, 0), (5, 0), (18, 0), (80, 0), (80, CUED), (80, LOOP)):
        handle = play(d, "middle", flags=flags)
        d.ticks(wait)
        d.cmd(0x2F, handle)
        d.check("muted", [(v.volume_left, v.volume_right) for v in d.sim.voices()])
        finish(d, handle)
    handle = play(d, "middle")
    d.ticks(80)
    d.cmd(0x2D, handle)
    d.cmd(0x15, handle)
    finish(d, handle)
    finish(d, play(d, "short"))


@stream_scenario()
def stream_stale_handles(d):
    setup(d)
    handle = play(d, "short")
    finish(d, handle)
    for command in (0x2D, 0x2E, 0x2F):
        d.cmd(command, handle)
    state(d, handle)
    d.cmd(0x1B, handle, 100, 0)


@stream_scenario()
def streams_all_stopped(d):
    setup(d, 4)
    handles = [play(d, "long"), play(d, "long", "long2"), play(d, "middle", flags=CUED)]
    play(d, "short", behind=handles[0], what="queued")
    d.ticks(100)
    d.cmd(0x34)
    d.check("gone when it returns", [begun(d, h) for h in handles])
    d.check("then idle", d.cmd(0x36, 1))
    d.ticks(3)
    voices(d, "none")
    d.cmd(0x34)
    finish(d, play(d, "two", "two"))


@stream_scenario()
def streams_all_stopped_while_reading(d):
    setup(d)
    handle = play(d, "long")
    d.cmd(0x34)
    d.check("gone when it returns", begun(d, handle), -1)


# ---- queued files ----

def queue(buffers):
    def run(d):
        setup(d, buffers)
        handle = play(d, "two", volume=700, pan=90)
        play(d, "short", behind=handle, what="queued")
        play(d, "22 kHz", behind=handle, flags=REVERB, volume=100, pan=0, what="queued")
        play(d, "tiny", behind=handle, what="queued")
        follow(d, handle, 700, 10)
        finish(d, handle)
    return run


for _n in (1, 2, 3):
    stream_scenario(name=f"stream queue with {_n} buffers")(queue(_n))


@stream_scenario(versions=SINCE_293)
def stream_queue_of_pairs(d):
    setup(d, 4)
    handle = play(d, "two", "two")
    play(d, "short", "tiny", behind=handle, what="queued")
    play(d, "middle", "middle", behind=handle, what="queued")
    follow(d, handle, 500, 10)
    finish(d, handle)


@stream_scenario()
def stream_queue_mono_ignores_second(d):
    setup(d, 2)
    handle = play(d, "two")
    play(d, "short", "long", behind=handle, what="queued")
    d.check("files", d.cmd(0x30, handle))
    finish(d, handle)


@stream_scenario()
def stream_queue_added_late(d):
    """A file queued while the last one plays, with time to load and without."""
    setup(d, 2)
    handle = play(d, "middle")
    d.ticks(200)
    play(d, "two", behind=handle, what="queued")
    d.ticks(180)
    play(d, "short", behind=handle, what="queued")
    follow(d, handle, 300, 10)
    finish(d, handle)
    finish(d, play(d, "short", behind=handle, what="its stream has ended"))


@stream_scenario()
def stream_queue_full(d):
    setup(d)
    handle = play(d, "middle", flags=CUED)
    d.check("taken", [d.cmd(0x2C, FILES["short"][0], 0, 1024 << 16, 0, 2, handle, *([0] if d.version >= "2.9.8" else []), 0) for _ in range(66)])
    d.check("files", d.cmd(0x30, handle))
    d.cmd(0x2F, handle)
    finish(d, handle)
    again = play(d, "two", flags=CUED)
    play(d, "short", behind=again, what="entries are back")


@stream_scenario()
def stream_queue_stopped_and_paused(d):
    setup(d, 2)
    handle = play(d, "two", flags=CUED)
    play(d, "short", behind=handle, what="queued")
    d.ticks(150)
    state(d, handle, "both loaded")
    d.cmd(0x2E, handle)
    d.ticks(10)
    d.cmd(0x2D, handle)
    d.ticks(100)
    state(d, handle, "paused")
    d.cmd(0x2E, handle)
    d.ticks(5)
    d.cmd(0x2F, handle)
    finish(d, handle)


@stream_scenario()
def stream_queue_behind_loop(d):
    setup(d, 2)
    handle = play(d, "short", flags=LOOP)
    play(d, "two", behind=handle, what="queued")
    follow(d, handle, 400, 100)
    d.cmd(0x2F, handle)
    finish(d, handle)


# ---- interleaved files ----

def interleaved(name, buffers, flags=0, ticks=0):
    def run(d):
        setup(d, buffers)
        handle = play(d, name, flags=flags, pan=10, volume=900)
        if ticks:
            follow(d, handle, ticks, 25)
            voices(d)
            d.cmd(0x2F, handle)
        finish(d, handle)
    return run


for _name, _buffers in (("vpk", 2), ("vpk short", 2), ("vpk two", 2), ("vpk mono", 1), ("vpk three", 3), ("vpk parts", 2)):
    # 2.6.8 loses the channels from the third on
    stream_scenario(name="stream " + _name, versions=SINCE_282 if _name == "vpk three" else VERSIONS)(interleaved(_name, _buffers))
stream_scenario(name="stream vpk loop")(interleaved("vpk", 2, LOOP, 900))
stream_scenario(name="stream vpk loop short")(interleaved("vpk short", 2, LOOP, 400))


@stream_scenario()
def stream_vpk_refused(d):
    """Another buffer size, or too few neighboring buffers."""
    setup(d, 2)
    finish(d, play(d, "vpk 16K"))
    finish(d, play(d, "vpk three"))
    a = play(d, "middle", flags=CUED)
    d.ticks(60)
    finish(d, play(d, "vpk"))
    d.cmd(0x2F, a)
    d.ticks(5)
    finish(d, play(d, "vpk short"))


@stream_scenario()
def stream_vpk_cued_and_changed(d):
    setup(d, 2)
    handle = play(d, "vpk parts", flags=CUED)
    d.ticks(60)
    state(d, handle)
    d.cmd(0x2E, handle)
    d.cmd(0x1B, handle, 600, 180)
    voices(d)
    d.cmd(0x2D, handle)
    d.cmd(0x2E, handle)
    voices(d)
    finish(d, handle)


# ---- sizes that are no multiple of 16 ----

def base_of(d):
    """Where the halves 0 of the stream buffers begin in the sound chip's memory: the first piece is for the first one."""
    return next(r.spu for r in d.sim.trace("voice_trans"))


def in_the_last_half(d, half, buffers=1, buffer=0):
    place = d.sim.voice(0).nax - base_of(d) - (half * buffers + buffer) * H
    return 0 <= place < H


def known(d):
    """Whether the position is fixed behind the end of a ragged file's data."""
    return False


def ragged_file(name, half):
    def run(d):
        """The marks of the last piece lie beside the flags, so the voice goes on behind the data. There is a piece of the
        same file, and its mark leads back to the start of the last piece: the file never ends."""
        setup(d)
        handle = play(d, name)
        d.ticks(60)
        state(d, handle)
        d.ticks(340)
        for i in range(3):
            d.check("in the last half", in_the_last_half(d, half), True)
            d.ticks(50)
        d.check("goes on", d.cmd(0x19, handle) == handle, True)
        state(d, handle, "long after the end", place=known(d))
        d.cmd(0x2F, handle)
        finish(d, handle)
    return run


for _name, _half in (("ragged", 0), ("ragged 2", 1)):
    stream_scenario(name=f"stream file {_name}")(ragged_file(_name, _half))


@stream_scenario()
def ragged_file_that_fills_half_0(d):
    """The rest of its last sector reaches the end of the half. The voice goes on through the halves 0 that follow and
    into half 1, whose mark leads back to the last piece: no end."""
    for buffers in (2, 1):
        setup(d, buffers)
        handle = play(d, "ragged 3")
        d.ticks(260)
        places = set()
        for _ in range(60):
            d.ticks(5)
            places.add((d.sim.voice(0).nax - base_of(d)) // H)
        d.check("halves", sorted(places), list(range(buffers + 1)))
        d.check("goes on", d.cmd(0x19, handle) == handle, True)
        d.cmd(0x2F, handle)
        finish(d, handle)
        d.cmd(0x35)


@stream_scenario()
def ragged_file_that_fills_half_1(d):
    """The voice leaves the buffer at the end of the half, and that ends the file. What is queued behind it follows."""
    setup(d, 2)
    handle = play(d, "ragged 4")
    d.ticks(200)
    play(d, "two", behind=handle, what="queued")
    d.ticks(80)
    d.check("goes on", d.cmd(0x19, handle) == handle, True)
    finish(d, handle)


@stream_scenario()
def ragged_file_with_its_own_mark(d):
    """A flag 1 in the last piece ends it, if it is not in the first block of the piece."""
    setup(d)
    finish(d, play(d, "ragged marked"))


@stream_scenario()
def ragged_file_of_two_pieces(d):
    """Behind its data is what the last file has left in the buffer: here the end of its last piece, which ends this file,
    too."""
    setup(d)
    finish(d, play(d, "middle"))
    handle = play(d, "ragged short")
    d.ticks(200)
    state(d, handle, place=known(d))
    finish(d, handle)


@stream_scenario()
def ragged_pair(d):
    setup(d, 2)
    handle = play(d, "ragged", second="ragged 2")
    d.ticks(400)
    state(d, handle, "goes on", place=known(d))
    d.cmd(0x2F, handle)
    finish(d, handle)


@stream_scenario()
def nothing_follows_a_ragged_file(d):
    """What is queued behind it waits for good."""
    setup(d, 2)
    handle = play(d, "ragged")
    play(d, "short", behind=handle, what="queued")
    d.ticks(500)
    state(d, handle, "still the first", place=known(d))
    d.check("one start", [v.starts for v in d.sim.voices()], [1])
    d.cmd(0x2F, handle)
    finish(d, handle)


@stream_scenario()
def ragged_file_behind_another(d):
    setup(d, 2)
    handle = play(d, "two")
    play(d, "ragged", behind=handle, what="queued")
    d.ticks(600)
    state(d, handle, "goes on", place=known(d))
    d.cmd(0x2F, handle)
    finish(d, handle)


@stream_scenario()
def ragged_file_beside_another(d):
    """With 17 bytes in the last piece one mark is written in front of it: into the end of the same half of the buffer
    before, which holds a piece of another stream that waits to be sent."""
    setup(d, 2)
    other = play(d, "long", flags=CUED)
    while begun(d, other) != 1:
        d.ticks(1)
    d.ticks(30)
    handle = play(d, "ragged front")
    d.ticks(250)
    d.cmd(0x2F, handle)
    d.ticks(20)
    d.cmd(0x2E, other)
    d.ticks(200)
    d.cmd(0x2F, other)
    finish(d, other)


def ragged_loop(name, flags=LOOP):
    def run(d):
        """The start of the file follows its end at once, not at the next multiple of 16: the blocks behind the seam are
        noise. Seen until the voice leaves the buffer."""
        setup(d)
        handle = play(d, name, flags=flags)
        d.ticks(TICKS_OF_LOOPS[name])
        state(d, handle, place=known(d))
        d.cmd(0x2F, handle)
        finish(d, handle)
    return run


TICKS_OF_LOOPS = {"ragged": 400, "ragged 2": 400, "ragged 3": 350, "ragged 4": 230}
for _name in TICKS_OF_LOOPS:
    stream_scenario(name=f"stream loop {_name}")(ragged_loop(_name))


def ragged_vpk(name):
    def run(d):
        """Nothing leads back from the end of the last group: from half 1 the voices leave their buffers."""
        setup(d, 2)
        handle = play(d, name)
        d.ticks(400)
        state(d, handle, place=known(d))
        d.cmd(0x2F, handle)
        finish(d, handle)
    return run


for _name in ("vpk ragged", "vpk ragged 2"):
    stream_scenario(name=f"stream file {_name}")(ragged_vpk(_name))


@stream_scenario(versions=SINCE_293)
def right_voice_is_outside_from_the_start(d):
    """Another module starts it elsewhere in every tick from the key-on: cause 0x34 with the ninth, and what is queued ends too.
    The left voice may stay outside: its count begins again in every tick."""
    setup(d, 4)
    errors(d)
    for voice in (0, 1):
        before = len(d.sim.trace())
        handle = play(d, "two", "two")
        play(d, "short", "short", behind=handle, what="queued")
        while not any(r.register == "KON" and r.value for r in d.sim.trace("set_switch")[-2:]):
            d.run(1e-4)
        for _ in range(12):
            d.sim.call("libsd", 9, 0x2040 + 2 * voice, 0x60000)     # sceSdSetAddr, SSA
            d.sim.call("libsd", 7, 0x1500, 1 << voice)              # sceSdSetSwitch, KON of core 0
            d.ticks(1)
        d.check("causes", [r.a0 for r in d.sim.trace()[before:] if r.kind == "callback"], [0x34] if voice else [])
        d.check("ended", begun(d, handle), -1 if voice else 1)
        d.cmd(0x34)
        d.ticks(30)


@stream_scenario()
def later_channel_is_outside_from_the_key_on(d):
    """The second voice of a VPK, started elsewhere in the same way: 0x35 in the second tick.
    In 2.8.2 the two are apart after one tick, 0x32."""
    wanted = (1, [0x32]) if d.version < "2.9.3" else (2, [0x35])
    setup(d, 8)
    errors(d)
    for name in ("vpk short", "vpk two", "vpk"):
        before = len(d.sim.trace())
        handle, ticks = play(d, name), 0
        while not any(r.register == "KON" and r.value for r in d.sim.trace("set_switch")[-2:]):
            d.run(1e-4)
        while ticks < 20 and not any(r.kind == "callback" for r in d.sim.trace()[before:]):
            d.sim.call("libsd", 9, 0x2042, 0x60000)
            d.sim.call("libsd", 7, 0x1500, 2)
            d.ticks(1)
            ticks += 1
        causes = [r.a0 for r in d.sim.trace()[before:] if r.kind == "callback"]
        d.check(name, (ticks, causes), wanted)
        finish(d, handle)
        d.ticks(20)


@stream_scenario()
def queued_file_answers_for_the_first(d):
    """0x4F is 1 before the first key-on if a queued file that fits in one half is in the chip; of a pair up to PAL."""
    for queued, pair, early in (("short", False, True), ("= H", False, True), ("H + 16", False, False), ("2H", False, False),
                                ("short", True, True)):
        setup(d, 4)
        handle = play(d, "middle", "middle" if pair else None)
        play(d, queued, queued if pair else None, behind=handle, what="queued")
        while begun(d, handle) == 0:
            d.ticks(1)
        d.check(f"{queued}, {pair}: before the key-on", not d.sim.voices(), early)
        d.cmd(0x34)
        d.ticks(20)
        d.cmd(0x35)


@stream_scenario()
def ramp_goes_on_after_a_stop(d):
    """Steps between the stop and the end start from 0: a falling ramp is at its goal at once, a rising one climbs while a
    read holds up the end."""
    setup(d, 4)
    last = 0x79 if d.version < "2.9.3" else 0x7A
    for command in (0x2F, 0x15, 0x34):
        for start, goal, wait, steps in ((1024, 93, 4, [last]), (1024, 93, 13, []), (400, 1024, 8, [1, 4, 9, 16, 25])):
            handle = play(d, "long", "long2")
            d.ticks(59)
            d.cmd(0x1B, handle, start, 0)
            d.ticks(1)
            d.cmd(0x22, handle, goal, 144, 2)
            d.ticks(wait)
            before = len(d.sim.trace())
            d.cmd(command, *([] if command == 0x34 else [handle]))
            d.ticks(30)
            d.check(f"{command:x}: {start} to {goal}, after {wait}", [r.value for r in d.sim.trace()[before:] if r.register == "VOLL" and r.where == 0],
                    [0] + steps * True + [0] * False)


@stream_scenario()
def goal_of_a_ramp_goes_by_the_start(d):
    """Started with 300 and sent to 100, a stream comes to 100 * 37 / 1024 = 3."""
    setup(d)
    up, down = (689, 72) if d.version < "2.9.3" else (695, 73)
    for volume, goal, old, new in ((300, 100, 4, 91), (300, 1024, up, 0x2D40), (1024, 100, down, 91)):
        handle = play(d, "long", volume=volume)
        d.ticks(40)
        d.cmd(0x22, handle, goal, 20, 0)
        d.ticks(40)
        d.check(f"{volume} to {goal}", d.voice(0)["volume_left"], old)
        d.cmd(0x2F, handle)
        finish(d, handle)


@stream_scenario()
def loop_address_after_a_piece_of_a_vpk(d):
    """Once for each voice."""
    setup(d, 4)
    handle = play(d, "vpk")
    d.ticks(60)
    before = len(d.sim.trace())
    d.ticks(40)
    d.check("voices", [r.where for r in d.sim.trace()[before:] if r.register == "LSAX"],
            [0, 1])
    d.cmd(0x2F, handle)
    finish(d, handle)


@stream_scenario()
def kept_volume_is_limited(d):
    """A stream started over 1024 becomes as loud as 1024 by 0x1B with volume and pan kept."""
    setup(d)
    handle = play(d, "long", volume=1300)
    d.ticks(60)
    full, before = (0x1FBE, 0x3304) if d.version < "2.9.3" else (0x1FFE, 0x336A)
    d.check("before", d.voice(0)["volume_left"], before)
    d.cmd(0x1B, handle, 0x7FFFFFFF, -1)
    d.ticks(2)
    level = d.voice(0)["volume_left"]
    d.check("after", 0x8000 - level if level & 0x4000 else level, full)


# ---- disc errors ----

@stream_scenario()
def stream_read_errors(d):
    """An error at any piece ends the stream, and the next one plays."""
    setup(d)
    first = FILES["middle"][0]
    for sector in (0, 2, 6, 8, 14):
        d.sim.cd_fault(first + sector, 1, 0x30, 1)
        handle = play(d, "middle")
        finish(d, handle)
    finish(d, play(d, "middle"))


@stream_scenario()
def stream_read_error_in_queue(d):
    setup(d, 2)
    d.sim.cd_fault(FILES["short"][0], 1, 0x30, 1)
    handle = play(d, "middle")
    play(d, "short", behind=handle, what="queued")
    finish(d, handle)
    finish(d, play(d, "two"))


@stream_scenario()
def data_read_errors(d):
    """The error reaches the status packet; what came before it was sent."""
    setup(d)
    d.sim.cd_fault(FILES["data"][0] + 4, 1, 0x30, 1)
    read_data(d, 0, 10)
    d.ticks(100)
    d.check("sent", data_sum(d, 10))
    d.sim.cd_fault(FILES["data"][0] + 20, 1, 0x13, 1)
    read_data(d, 20, 1)
    d.ticks(100)
    read_data(d, 20, 1)
    d.ticks(100)
    d.check("then right", data_sum(d, 1))


# ---- data reads ----

@stream_scenario()
def data_reads(d):
    setup(d)
    for i, count in enumerate((1, 2, 3, 4, 5, 33)):
        at = EE + i * 0x20000
        read_data(d, i, count, at)
        d.check(f"wait for {count}", d.cmd(0x36, 1))
        d.ticks(2)
        d.check(f"data of {count}", data_sum(d, count + 2, at))
    d.check("idle", d.cmd(0x36, 0))


@stream_scenario()
def data_read_large_buffer(d):
    """The pieces are as long as half a stream buffer."""
    setup(d, 1, 16 * H)
    read_data(d, 0, 40)
    d.check("busy", d.cmd(0x36, 0))
    d.ticks(200)
    d.check("data", data_sum(d, 40))


@stream_scenario()
def data_reads_refused(d):
    setup(d)
    read_data(d, 0, 0)
    d.ticks(5)
    read_data(d, 0, 20)
    read_data(d, 1, 1, EE + 0x40000)
    d.ticks(300)
    d.check("the first", data_sum(d, 20))
    d.check("not the second", data_sum(d, 1, EE + 0x40000))
    d.cmd(0x35)
    set_up(d, "without a buffer", 1, 2 * H, 1, 0)
    read_data(d, 0, 1)
    d.ticks(5)
    finish(d, play(d, "short"))


@stream_scenario()
def data_read_broken_off(d):
    """The piece under way ends the read, without an error."""
    setup(d)
    d.check("nothing to break off", d.cmd(0x37))
    d.ticks(3)
    read_data(d, 0, 40)
    d.ticks(5)
    d.check("broken off", d.cmd(0x37))
    d.ticks(60)
    d.check("what came", data_sum(d, 40))
    read_data(d, 30, 3)
    d.ticks(60)
    d.check("the next is whole", data_sum(d, 3))


@stream_scenario()
def data_reads_beside_a_stream(d):
    """The stream goes first, and nothing of either is lost."""
    setup(d)
    handle = play(d, "long")
    d.ticks(60)
    for i in range(6):
        read_data(d, i * 8, 8, EE + i * 8 * SECTOR)
        d.ticks(80)
    d.check("data", data_sum(d, 48))
    state(d, handle)
    finish(d, handle)


@stream_scenario()
def data_read_while_streams_load(d):
    setup(d, 3)
    read_data(d, 0, 24)
    handles = [play(d, "middle"), play(d, "two", "two")]
    d.ticks(200)
    d.check("data", data_sum(d, 24))
    for h in handles:
        finish(d, h)


# ---- exported functions ----

def call(d, number, *arguments):
    value = d.sim.call("snd989", number, *arguments)
    return value - (1 << 32) if value >> 31 else value


@stream_scenario()
def exports_read_to_iop(d):
    d.start()
    at = d.sim.alloc(8 * SECTOR)
    first = FILES["data"][0]

    def sums():
        return zlib.crc32(d.sim.read(at, 8 * SECTOR))
    d.check("before set-up", [call(d, 62, first, 3, at), call(d, 64, 0), call(d, 66), sums()])
    set_up(d, "set up", 1, 2 * H, 1, 1)
    for count in (1, 2, 5, 8):
        d.sim.write(at, bytes(8 * SECTOR))
        d.check(f"read {count}", [call(d, 62, first + count, count, at), call(d, 64, 1), call(d, 62, first, 1, at),
                                  call(d, 64, 0), call(d, 64, 0x11), call(d, 66), sums()])
    d.sim.cd_fault(first + 3, 1, 0x30, 1)
    d.check("error", [call(d, 62, first, 8, at), call(d, 64, 0x10), call(d, 66)])


@stream_scenario()
def exports_of_streams(d):
    setup(d, 3)
    sector = FILES["middle"][0]
    tag = [0] if d.version >= "2.9.8" else []
    a = call(d, 49, sector, 0, 0, 0, 1024, 90, 2, 0, *tag, 0)
    b = call(d, 49, sector, 0, 0, 0, 512, -1, 2, 0, *tag, REVERB)
    c = call(d, 49, sector, 0, 0, 0, 512, -2, 2, 0, *tag, CUED)
    d.check("handles", [a, b, c])
    d.ticks(100)
    voices(d)
    call(d, 51)
    voices(d, "all paused")
    d.check("asked", [[call(d, n, h) for n in (53, 58, 59, 60, 99)] for h in (a, b, c)])
    for h in (a, b, c):
        call(d, 52, h)
    call(d, 54, b, 1024, 200)
    voices(d, "all go on")
    call(d, 50, a)
    call(d, 55, b)
    d.ticks(5)
    voices(d, "one paused, one stopped")
    call(d, 57)
    d.check("idle", call(d, 61, 1))
    call(d, 56)


# ---- a drive and a chip that are not free ----

def errors(d):
    """Has the causes of all errors and their first value in the trace."""
    d.sim.call("snd989", 100, d.sim.callback(1, args=2))


def take_drive(d):
    """Another module, with a thread more urgent than the driver's, sends the drive to stand by twice. The second time it
    does so when the driver has just waited for the drive, so that the driver's read is refused."""
    def jal(library, number):
        return 0x0C000000 | d.sim.function(library, number) >> 2 & 0x3FFFFFF
    d.check("free", d.cmd(0x36, 1))             # takes the driver's callback off the drive
    code = [0x27BDFFE8, 0xAFBF0014]             # keeps ra on the stack
    for _ in range(2):
        code += [jal("cdvdman", 11), 0x24040010, jal("cdvdman", 5), 0]      # sceCdSync(0x10), sceCdStandby()
    code += [0x8FBF0014, 0, 0x03E00008, 0x27BD0018]
    at = d.sim.alloc(4 * len(code))
    d.sim.write(at, code)
    d.sim.start_call(at, priority=8)


@stream_scenario()
def drive_refuses_reads(d):
    """A read that can not even be started: the error is -1 when the drive has none to report."""
    setup(d)
    if d.version >= "2.9.8":
        errors(d)       # US reports an error too many here, 0x40, for what the drive does for others
    take_drive(d)
    finish(d, play(d, "middle"))
    d.ticks(30)
    take_drive(d)
    read_data(d, 0, 12)
    d.ticks(60)
    d.check("no data", data_sum(d, 12))
    at = d.sim.alloc(4 * SECTOR)
    take_drive(d)
    d.check("for the IOP", [call(d, 62, FILES["data"][0], 4, at), call(d, 64, 0), call(d, 66)], [1, 0, -1])
    d.ticks(30)
    if d.version < "2.9.8":       # in PAL the original takes the next read for a failed one
        read_data(d, 3, 2)
        d.ticks(60)
        d.check("then right", data_sum(d, 2))
        finish(d, play(d, "short"))


@stream_scenario(options={"cd_seek": 0.05})
def waiting_read_broken_off(d):
    """0x37 for a data read that waits behind a stream's read: it does not wait for the others in the queue. More
    than the end of the drive's read brings its end. 0x35 is left out for 2.8.2, which does not wait for data reads."""

    def times(kind, at):
        return [r.tick for r in d.sim.trace()[at:] if r.kind == kind]

    def data_read(at):
        d.sim.write(d.packet, [1], d.sim.ee)
        read_data(d, 0, 4)
        d.run(8e-3)

    def ended(at):
        """The tick in which the state of the read goes out."""
        for _ in range(300):
            for r in d.sim.trace()[at:]:
                if r.kind == "sif_dma" and r.ee == d.packet or r.kind == "sif_command" and r.command == 0x80000001:
                    return r.tick
            d.ticks(1)
        raise TimeoutError("the read does not end")

    for second in (None, "long2"):
        setup(d, 5)
        d.ticks(5)
        at = len(d.sim.trace())
        play(d, "long", second)
        d.ticks(2)
        data_read(at)
        d.cmd(0x37)
        end = ended(at)
        d.check(f"header, {second}", (end - times("cd_done", at)[0], d.status()[1]), (0, 0))
        d.check("66", call(d, 66), 0)
        d.ticks(80)
        d.cmd(0x34)
        d.cmd(0x35)

    for what in ("drive", "twice", "start", "stop", *(["close"] if d.version >= "2.9.3" else [])):
        setup(d, 6)
        first, second = play(d, "long"), play(d, "long2")
        while begun(d, second) != 1:
            d.ticks(1)
        d.ticks(40)
        reads = len(d.sim.trace("cd_read"))
        while len(d.sim.trace("cd_read")) == reads:
            d.run(2e-4)
        at = len(d.sim.trace())
        other = first if d.sim.trace("cd_read")[-1].sector >= FILES["long2"][0] else second
        d.run(4e-3)
        data_read(at)
        d.cmd(0x37)
        if what == "twice":
            d.run(8e-3)
            d.cmd(0x37)
        now = d.sim.tick
        if what == "start":
            play(d, "short", what="new")
        elif what == "stop":
            d.cmd(0x2F, other)
            now += 1
        elif what == "close":
            d.cmd(0x35)
        end = ended(at)
        early = what in ("start", "stop")
        d.check(what, end - (now if early else times("cd_done", at)[0]), 0)
        d.check("error", d.status()[1], 0)
        if what != "close":
            d.ticks(60)
            d.cmd(0x34)
            d.cmd(0x35)
        d.ticks(5)


@stream_scenario()
def drive_errors_with_two_users(d):
    """An error of a data read leaves a stream alone, and the other way round."""
    setup(d)
    errors(d)
    handle = play(d, "long")
    d.ticks(60)
    d.sim.cd_fault(FILES["data"][0] + 5, 1, 0x30, 1)
    read_data(d, 0, 10)
    d.ticks(80)
    state(d, handle)
    d.sim.cd_fault(FILES["long"][0] + 20, 1, 0x30, 1)
    read_data(d, 0, 40)
    d.ticks(400)
    d.check("stream", begun(d, handle), -1)
    d.check("data", data_sum(d, 40))


@stream_scenario()
def stream_loop_error_at_seam(d):
    """The file's start can not be read again, behind the last piece and as a piece of its own."""
    setup(d)
    errors(d)
    for name in ("3H - 2048", "3H"):
        handle = play(d, name, flags=LOOP)
        d.ticks(14)         # the first piece is under way
        d.sim.cd_fault(FILES[name][0], 1, 0x30, 1)
        finish(d, handle)


@stream_scenario(options={"cd_seek": 0.0005})
def stream_loop_with_a_short_piece(d):
    """The voice changes halves within a few ticks at each seam: no error, however often."""
    setup(d)
    errors(d)
    handle = play(d, "late seam 1", flags=LOOP, offsets=(1984, 1984))
    d.ticks(1500)
    state(d, handle, place=False)       # the original's position is wrong after such a seam
    d.cmd(0x2F, handle)
    finish(d, handle)


@stream_scenario()
def data_read_two_waiters(d):
    """One thread waits for the read, a second is sent away."""
    setup(d)
    errors(d)
    at = d.sim.alloc(8 * SECTOR)
    call(d, 62, FILES["data"][0], 8, at)
    waiting = d.sim.start_call(d.sim.function("snd989", 64), 0)
    d.ticks(1)
    d.check("others", [call(d, 64, how) for how in (0, 1, 0x10, 0x11)])
    d.check("the first", d.sim.finish_call(waiting))
    d.check("over", [call(d, 64, 0), call(d, 66)])


@stream_scenario()
def drive_without_streaming(d):
    """The functions that go straight to the drive."""
    d.start()
    errors(d)
    at = d.sim.alloc(8 * SECTOR)
    d.check("nothing to break off", d.cmd(0x37))
    d.check("read", [call(d, 62, FILES["data"][0], 8, at), call(d, 64, 1)])
    d.check("broken off", d.cmd(0x37))
    d.check("over", [call(d, 64, 0), call(d, 66)])
    d.sim.cd_fault(FILES["data"][0], 1, 0x30, 1)
    d.check("error", [call(d, 62, FILES["data"][0], 1, at), call(d, 64, 0), call(d, 66)])


@stream_scenario(options={"cd_seek": 60}, versions=SINCE_293)
def streams_all_stopped_with_a_dead_drive(d):
    """0x34 breaks the read off after its fourth round."""
    setup(d, 2)
    errors(d)
    a, b = play(d, "long"), play(d, "middle")
    d.ticks(3)
    before = d.sim.tick
    d.cmd(0x34)
    d.check("ticks", (d.sim.tick - before) // 10)
    d.check("gone", [begun(d, h) for h in (a, b)], [-1, -1])
    d.check("idle", d.cmd(0x36, 0))


@stream_scenario(options={"cd_seek": 60})
def streams_all_stopped_with_a_dead_data_read(d):
    """The streams that wait for the drive end at once."""
    setup(d, 2)
    errors(d)
    read_data(d, 0, 4)
    d.ticks(2)
    a = play(d, "long")
    d.ticks(3)
    before = d.sim.tick
    d.cmd(0x34)
    d.check("ticks", d.sim.tick - before)
    d.check("gone", begun(d, a), -1)
    d.check("not idle", d.cmd(0x36, 0))


@stream_scenario(options={"cd_seek": 60}, versions=SINCE_293)
def drive_is_watched(d):
    """After 2400 ticks a read is broken off: a stream's, and data's."""
    setup(d)
    errors(d)
    handle = play(d, "long")
    d.ticks(2300)
    state(d, handle, "still waits")
    d.ticks(150)
    state(d, handle, "given up")
    read_data(d, 0, 4)
    d.ticks(2450)
    d.check("idle", d.cmd(0x36, 0))


@stream_scenario()
def streams_without_memory(d):
    """Setting up fails for want of IOP memory, and gives back what it took."""
    d.start()
    set_up(d, "too large", 1, 0x180000, 1, 1)
    set_up(d, "too many", 100, 0x10000, 1, 1)
    kept, size = [], 0x100000
    while size >= 256:
        try:
            kept.append(d.sim.alloc(size))
        except MemoryError:
            size //= 2
    set_up(d, "nothing free", 1, 2 * H, 1, 1)
    for at in kept:
        d.sim.free(at)
    for _ in range(3):
        set_up(d, "enough", 4, 0x10000, 1, 1)
        d.cmd(0x35)
    set_up(d, "then right", 1, 2 * H, 1, 1)
    finish(d, play(d, "short"))


@stream_scenario()
def streams_without_data_buffer(d):
    """There is room for the streams but not for the buffer of 0x38."""
    d.start()
    errors(d)
    half = 0x90000
    set_up(d, "no room", 1, 2 * half, 1, 1, wanted=0)
    set_up(d, "room without it", 1, 2 * half, 1, 0, wanted=1)
    d.cmd(0x35)
    d.check("sound memory is back", d.cmd(0x47, 2 * half) > 0)


@stream_scenario()
def streams_without_sound_memory(d):
    d.start()
    errors(d)
    kept, size = [], 0x100000
    while size >= 64:
        at = d.cmd(0x47, size)
        if at:
            kept.append((at, size))
        else:
            size //= 2
    d.check("taken", kept)
    set_up(d, "none left", 1, 2 * H, 1, 1, wanted=0)
    for at, size in kept:
        d.cmd(0x49, at, size)
    set_up(d, "then right", 1, 2 * H, 1, 1, wanted=1)
    finish(d, play(d, "short"))


def stopped_at(name, second, buffers, flags=0):
    def run(d):
        """Stopped at each point of the loading, in steps finer than a transfer."""
        setup(d, buffers)
        errors(d)
        for wait in (0.0001, 0.0503, 0.0505, 0.0506, 0.1011, 0.1012, 0.10125, 0.1014, 0.1020, 0.1021, 0.1022, 0.1029, 0.1030,
                     0.1037, 0.1038, 0.1519, 0.1520, 0.1528, 0.1529, 0.2035, 0.2036, 0.2044):
            handle = play(d, name, second, flags=flags)
            d.run(wait)
            d.cmd(0x2F, handle)
            finish(d, handle)
            d.ticks(20)
        finish(d, play(d, "short"))
    return run


stream_scenario(name="stream stopped at each point")(stopped_at("middle", None, 1))
stream_scenario(name="stream stopped at each point, pair")(stopped_at("middle", "long", 2))
stream_scenario(name="stream stopped at each point, vpk")(stopped_at("vpk", None, 2, CUED))
stream_scenario(name="stream stopped at each point, queue")(stopped_at("two", None, 1, LOOP))


def channels_taken(d):
    """Takes both transfer channels, as other modules can."""
    d.check("taken", [call(d, 88) for _ in range(3)], [0, 1, -1])


@stream_scenario()
def stream_waits_for_a_transfer(d):
    """Its pieces are sent when a channel is given up: the second one first here."""
    setup(d, 2)
    errors(d)
    channels_taken(d)
    handle = play(d, "middle", "middle")
    d.ticks(100)
    state(d, handle, "waits")
    call(d, 89, 1)
    d.ticks(60)
    state(d, handle, "plays")
    call(d, 89, 0)
    finish(d, handle)


@stream_scenario()
def stream_stopped_while_it_waits_for_a_transfer(d):
    """It ends in the next tick, and nothing of it is sent when a channel is free."""
    setup(d)
    errors(d)
    channels_taken(d)
    handle = play(d, "middle")
    d.ticks(60)
    d.cmd(0x2F, handle)
    finish(d, handle)
    call(d, 89, 0)
    d.ticks(5)
    call(d, 89, 1)
    finish(d, play(d, "short"))


@stream_scenario()
def stream_beside_ring_and_reverb(d):
    """The ring has one channel, setting a reverb type takes the other for 10 ticks."""
    setup(d, 2)
    errors(d)
    format_words = (0x6000, 1024, 0, 2, 2)
    d.handle(d.cmd(0x3B, *format_words))
    handle = play(d, "middle")
    d.ticks(20)
    d.cmd(0x0E, 2, 3)
    d.ticks(30)
    state(d, handle)
    other = play(d, "two")
    d.ticks(100)
    d.cmd(0x0E, 2, 5)
    finish(d, other)
    d.cmd(0x3C)
    finish(d, handle)


@stream_scenario(music=True)
def stream_beside_a_bank_load(d):
    """The transfer of a large bank holds the only channel when a half is due to be sent."""
    setup(d, 2)
    errors(d)
    d.check("other channel", call(d, 88), 0)
    bank = d.ee_data(mb.block_bank([mb.sound([mb.play(mb.tone(0))])], samples=[mb.adpcm([0] * 28 * 20000)]))
    handle = play(d, "middle")
    d.ticks(58)
    d.handle(d.load(0x57, bank))
    d.ticks(60)
    state(d, handle)
    call(d, 89, 0)
    finish(d, handle)


@stream_scenario(options={"cd_rate": 20000})
def stream_with_a_slow_drive(d):
    """The next piece does not come in time: the stream ends."""
    setup(d)
    errors(d)
    handle = play(d, "long")
    d.run(5)
    d.check("ended", begun(d, handle), -1)


# ---- meetings of commands ----

def stopped_while_loading(command, wait):
    def run(d):
        """Three streams and a data read are under way; the data read goes on."""
        setup(d, 4)
        handles = [play(d, "long"), play(d, "long", "long2"), play(d, "middle", flags=CUED)]
        read_data(d, 0, 12)
        d.ticks(wait)
        d.cmd(command)
        d.check("all gone", [begun(d, h) for h in handles], [-1, -1, -1])
        d.ticks(60)
        d.check("data", data_sum(d, 12))
        finish(d, play(d, "short"))
    return run


for _command in (0x34, 0x18):
    for _wait in (0, 3, 14, 25, 40):
        stream_scenario(name=f"streams stopped by {_command:x} after {_wait}")(stopped_while_loading(_command, _wait))


@stream_scenario()
def stream_stopped_before_its_header(d):
    """What is wrong with the file is not reported then; a failed read is."""
    setup(d, 2)
    for name in ("junk", "vpk 16K", "vpk three"):
        for wait in (0, 5):
            handle = play(d, name)
            d.ticks(wait)
            d.cmd(0x2F, handle)
            finish(d, handle)
    d.sim.cd_fault(FILES["short"][0], 1, 0x30, 1)
    handle = play(d, "short")
    d.cmd(0x2F, handle)
    finish(d, handle)


@stream_scenario()
def drive_speed_stays(d):
    """Direct reads take the last speed set, also after 0x35 and a shutdown."""
    d.start()
    at = d.sim.alloc(2 * SECTOR)

    def read(name):
        d.check(name, [call(d, 62, FILES["data"][0], 1, at), call(d, 64, 0), call(d, 66)])
    read("at first")
    for speed in (3, 0x102):
        set_up(d, "set up", 1, 2 * H, speed, 1)
        read("set up")
        d.cmd(0x35)
        read("closed")
    d.cmd(1)
    d.start()
    read("after a shutdown")


@stream_scenario()
def stream_loop_with_largest_right_offset(d):
    """The piece at the first one's seam lasts less than 10 ticks, and the original's position is wrong after it."""
    setup(d)
    for name in ("late seam 1", "late seam 2"):
        handle = play(d, name, offsets=(1984, 0), flags=LOOP)
        follow(d, handle, 400, 50, place=name != "late seam 1")
        d.cmd(0x2F, handle)
        finish(d, handle)


# ---- only in PAL ----

PRELOAD_NOT, ONLY_BEHIND, TWO_VOICES, OWN_VOLUME, IN_EE = 8, 0x10, 0x20, 0x40, 0x2000
pal = dict(versions=("2.9.8",))


@stream_scenario(**pal)
def pal_unsupported_command(d):
    setup(d)
    d.check("result", d.cmd(0x2B))


@stream_scenario(versions=("2.9.5", "2.9.8"))
def pal_two_voices(d):
    setup(d)
    handle = play(d, "middle", flags=TWO_VOICES, pan=30)
    d.ticks(60)
    voices(d)
    d.cmd(0x1B, handle, 700, 100)
    voices(d, "moved")
    d.cmd(0x20, handle, 200)
    voices(d, "bent")
    d.cmd(0x2D, handle)
    voices(d, "paused")
    d.cmd(0x2E, handle)
    voices(d, "goes on")
    finish(d, handle)


@stream_scenario(**pal)
def pal_own_volumes_and_tags(d):
    setup(d, 2)
    handle = play(d, "middle", flags=OWN_VOLUME, tag=5)
    play(d, "short", behind=handle, flags=OWN_VOLUME, tag=6, volume=512, pan=90, what="queued")
    play(d, "two", behind=handle, flags=OWN_VOLUME, tag=7, volume=256, pan=270, what="queued")
    play(d, "short", behind=handle, flags=OWN_VOLUME, tag=8, volume=1024, pan=45, what="queued")
    d.ticks(100)
    d.cmd(0x63, handle, 5, 700, 0)
    voices(d, "the one that plays")
    d.cmd(0x63, handle, 6, 128, -2)
    d.cmd(0x63, handle, 7, 0x7FFFFFFF, 450)
    d.cmd(0x63, handle, 9, 1024, 0)
    voices(d, "others")
    for i in range(60):
        d.ticks(10)
        voices(d, f"later {i}")
    finish(d, handle)


@stream_scenario(**pal)
def pal_volumes_by_tag_of_others(d):
    """All files with tag -1; parts of a VPK; nothing on a plain stream."""
    setup(d, 2)
    handle = play(d, "middle", flags=OWN_VOLUME, tag=5)
    play(d, "short", behind=handle, flags=OWN_VOLUME, tag=6, what="queued")
    d.ticks(100)
    d.cmd(0x63, handle, -1, 300, 90)
    voices(d)
    finish(d, handle)
    handle = play(d, "vpk parts")
    d.ticks(60)
    for part, volume in ((3, 512), (9, 1024), (4, 0), (-1, 0), (9, 100)):
        d.cmd(0x63, handle, part, volume, 0)
        voices(d, f"part {part} volume {volume}")
    d.cmd(0x2F, handle)
    finish(d, handle)
    handle = play(d, "middle")
    d.ticks(60)
    d.cmd(0x63, handle, -1, 100, 0)
    voices(d, "plain")


@stream_scenario(versions=("2.9.5", "2.9.8"))
def pal_queue_flags(d):
    setup(d, 2)
    d.check("only behind", play(d, "short", behind=0x84000077, flags=ONLY_BEHIND, what="nothing to queue behind"))
    handle = play(d, "two", flags=PRELOAD_NOT)
    play(d, "short", behind=handle, what="queued")
    follow(d, handle, 300, 10)
    finish(d, handle)
    handle = play(d, "short")
    play(d, "two", behind=handle, flags=LOOP, what="queued loop")
    follow(d, handle, 500, 50)
    d.cmd(0x2F, handle)
    finish(d, handle)


@stream_scenario(versions=("2.9.5", "2.9.8"))
def pal_only_behind(d):
    """Flag 0x10 with no handle, a stale one and one of a stream that plays."""
    setup(d, 2)
    for behind in (0x84000077, 0x84010002, -1, 0x85000002):
        play(d, "short", behind=behind, flags=ONLY_BEHIND, what=f"behind {behind}")
    d.ticks(30)
    handle = play(d, "short", behind=0, flags=ONLY_BEHIND)
    play(d, "tiny", behind=handle, flags=ONLY_BEHIND, what="queued")
    finish(d, handle)
    play(d, "short", behind=handle, flags=ONLY_BEHIND, what="ended")


IN_IOP = 0x800


def in_memory(d, name, source):
    """Puts a file into a memory; its address."""
    contents = FILES[name][1]
    if source == IN_IOP:
        at = d.sim.alloc(len(contents) + 2 * H)
        d.sim.write(at, contents)
        return at
    d.sim.write(EE + 0x100000, contents, d.sim.ee)
    return EE + 0x100000


@stream_scenario()
def ragged_vpk_that_is_all_in_the_chip(d):
    """The second channel ends it when it leaves its buffer; with one channel the voice goes on, and so does the file, but not
    in 2.8.2, which takes the first voice for outside, too.
    This counts on memory without end marks behind the buffers, which is 0 in the simulator."""
    setup(d, 2)
    for name, ends in (("vpk ragged 3", True), ("vpk ragged mono", False)):
        handle = play(d, name)
        d.ticks(200)
        d.check("over", begun(d, handle), -1 if ends or d.version < "2.9.3" else 1)
        d.cmd(0x2F, handle)
        finish(d, handle)


@stream_scenario()
def seam_with_a_last_piece_of_two_blocks(d):
    """With the largest offset a seam can make a piece of 32 or 16 bytes, which gets the flags of a last one of that size."""
    setup(d)
    for name in ("seam of 32", "seam of 16"):
        handle = play(d, name, offsets=(1984, 0), flags=LOOP)
        d.ticks(200)
        d.cmd(0x2F, handle)
        finish(d, handle)


def ragged_in_memory(source):
    def run(d):
        """From the IOP's memory the pieces go to the chip from where they are, H bytes each, so that what lies behind the
        file is heard: here a block with flag 1, which ends it. From the main processor's only the file's bytes are
        fetched, and the last piece repeats itself."""
        setup(d)
        contents = FILES["ragged"][1]
        behind = bytearray(adpcm(H, 77))
        behind[16 * 20 + 1 - len(contents) % 16] = 1         # in line with the blocks of the file
        at = d.sim.alloc(len(contents) + H) if source == IN_IOP else EE + 0x100000
        d.sim.write(at, contents + behind, d.sim.ram if source == IN_IOP else d.sim.ee)
        handle = play(d, at, flags=source)
        d.ticks(500)
        d.check("goes on", begun(d, handle), -1 if source == IN_IOP else 1)
        d.cmd(0x2F, handle)
        finish(d, handle)
    return run


for _name, _source in (("IOP", IN_IOP), ("main", IN_EE)):
    stream_scenario(name=f"pal ragged file in {_name} memory", **pal)(ragged_in_memory(_source))


def beside_data(source):
    def run(d):
        """The stream waits for the piece the drive is at and goes before the next one."""
        setup(d)
        at = in_memory(d, "middle", source)
        read_data(d, 0, 8)
        d.ticks(2)
        handle = play(d, at, flags=source)
        d.ticks(60)
        d.check("data", data_sum(d, 8))
        finish(d, handle)
    return run


for _name, _source in (("main", IN_EE), ("IOP", IN_IOP)):
    stream_scenario(name=f"pal file in {_name} memory beside a data read", **pal)(beside_data(_source))


@stream_scenario(**pal)
def pal_pair_from_iop_memory_beside_a_ring(d):
    """The ring is there first and leaves one transfer channel."""
    setup(d, 2)
    left, right = in_memory(d, "two", IN_IOP), in_memory(d, "two", IN_IOP)
    d.handle(d.cmd(0x3B, 0x6000, 1024, 0, 2, 2))
    handle = d.cmd(0x2C, left, right, 1024 << 16, 0, 2, 0, 0, IN_IOP)
    d.check("handle", handle)
    follow(d, handle, 200, 50)
    finish(d, handle)
    d.cmd(0x3C)


@stream_scenario(**pal)
def pal_buffers_of_a_channel(d):
    """Which stream buffers a volume channel may use; the reads and transfers show it."""
    setup(d, 4)
    d.cmd(0x62, 2, 2, 2)
    d.cmd(0x62, 3, 0, 1)
    a = play(d, "middle", channel=2)
    play(d, "middle", channel=2, what="its only one is taken")
    b = play(d, "middle", "middle", channel=3)
    c = play(d, "middle", channel=1)
    d.ticks(200)
    for h in (a, b, c):
        finish(d, h)


@stream_scenario(**pal)
def pal_file_in_main_memory(d):
    setup(d, 2)
    for name, flags in (("middle", 0), ("short", 0), ("two", LOOP), ("middle", LOOP)):
        contents = FILES[name][1]
        d.sim.write(EE, contents, d.sim.ee)
        handle = play(d, EE, flags=IN_EE | flags)
        follow(d, handle, 500, 50)
        d.cmd(0x2F, handle)
        finish(d, handle)
        d.check("as it was", bytes(d.sim.ee[EE:EE + len(contents)]) == contents)


@stream_scenario()
def volume_before_the_header(d):
    """0x1B and 0x22 go by the file whose header was last read into the buffer; in 2.9.8 0x2A forgets it."""
    half, full = (0x1FBE, 0x3F80) if d.version < "2.9.3" else (0x1FFE, 0x3FFF)

    def written(before):
        return [r.value for r in d.sim.trace()[before:] if r.register in ("VOLL", "VOLR")]

    def check(what, *wanted):
        handle = play(d, "middle")
        before = len(d.sim.trace())
        d.cmd(0x1B, handle, 1024, -1)
        d.check(what, written(before), list(wanted))
        before = len(d.sim.trace())
        d.cmd(0x22, handle, 300, 3, 0)
        d.ticks(2)
        d.check("steps", [v > 0 for v in written(before)], [v > 0 for v in wanted] * 2)
        d.cmd(0x2F, handle)                 # before the header is looked at, so that the values in the buffer stay
        finish(d, handle)
        d.ticks(4)
    setup(d, 2)
    if d.version >= "2.9.8":                # before, it is what the memory holds
        check("a new buffer", 0, 0)
    for name, second, wanted in (("long", None, (half, half)), ("long", "long2", (full, 0)), ("vpk", None, (full, 0))):
        handle = play(d, name, second)
        d.ticks(40)
        d.cmd(0x2F, handle)
        finish(d, handle)
        d.ticks(4)
        check(f"after {name}, {second}", *wanted)
    if d.version >= "2.9.8":
        d.cmd(0x35)
        d.cmd(0x2A, 2, 2 * H, 1, 1)
        check("after 0x2A", 0, 0)


@stream_scenario()
def channel_volume_before_the_key_on(d):
    """0x09 writes a loading stream's voice with the pair it remembers: that of the sound before, or what 0x1B has made."""
    setup(d, 2)

    def written():
        before = len(d.sim.trace())
        d.cmd(0x09, 2, 1024)
        return [r.value for r in d.sim.trace()[before:] if r.register in ("VOLL", "VOLR")]

    def changed():
        d.cmd(0x09, 2, 700)
        return written()
    handle = play(d, "short", volume=900, pan=40)
    d.check("a new voice", changed(), [0, 0])
    while d.cmd(0x4F, handle) != 1:
        d.ticks(1)
    pair = changed()
    d.check("the first plays", min(pair) > 0, True)
    finish(d, handle)                       # by itself, so that the voice keeps its pair
    d.ticks(4)
    handle = play(d, "middle")
    d.check("behind it", changed(), pair)
    before = len(d.sim.trace())
    d.cmd(0x1B, handle, 500, 0)
    set_ = [r.value for r in d.sim.trace()[before:] if r.register in ("VOLL", "VOLR")]
    d.check("after 0x1B", changed(), set_ or pair)
    d.check("0x1B writes", bool(set_), True)
    d.cmd(0x2F, handle)
    d.check("after a stop", changed(), [0, 0])
    finish(d, handle)
    d.ticks(4)
    handle = play(d, "short")
    d.check("behind it", changed(), [0, 0])
    d.cmd(0x2F, handle)
    finish(d, handle)


@stream_scenario()
def stream_started_while_all_are_stopped(d):
    """Export 57 marks the streams there are, one after another, and waits without holding the tick, so another thread can
    start one. That plays until all are marked again, 480 ticks later."""
    setup(d, 2)
    handle = play(d, "long")
    d.ticks(60)
    begin = d.sim.tick
    stop = d.sim.start_call(d.sim.function("snd989", 57), priority=20)
    d.run(1 / 4800)
    tag = [0] if d.version >= "2.9.8" else []
    start = d.sim.start_call(d.sim.function("snd989", 49), FILES["long2"][0], 0, 0, 0, 1024, 0, 2, 0, *tag, LOOP, priority=10)
    d.run(1 / 4800)
    new = d.sim.finish_call(start)
    d.check("started", new)
    d.ticks(5)
    d.check("the first has ended", d.cmd(0x19, handle), 0)
    d.ticks(460)
    d.check("the new one plays", d.cmd(0x4F, new), 1)
    d.ticks(500 - (d.sim.tick - begin))
    d.check("marked again", d.cmd(0x19, new), 0)
    d.sim.finish_call(stop)


@stream_scenario()
def calls_wait_for_the_lock_while_a_stream_plays(d):
    """The game has the lock for 60 ticks (0x43), and modules' calls of equal priority wait for it: a volume, and the stop of the
    stream. After the release they come back and the stream ends; one that nobody stops plays to its end. A driver fails in
    which a call or the stream never ends."""
    setup(d, 2)
    effect = d.cmd(0x11, d.bank(grains.bank(grains.sound([grains.tone(), grains.wait()]))), 0, 1024, 0, 0, 0)
    for name, stop in ("long", True), ("short", False):
        stream = play(d, name)
        while begun(d, stream) != 1:
            d.ticks(1)
        d.check("the lock", d.cmd(0x43), 1)
        calls = [(32, effect, 300 + stop, 0)] + [(29, stream)] * stop
        threads = [d.sim.start_call(d.sim.function("snd989", number), *words, priority=20) for number, *words in calls]
        d.run(60 / 240)
        d.check("still there", d.cmd(0x19, stream), stream)
        d.cmd(0x46)
        for thread in threads:
            d.sim.finish_call(thread, timeout=5)
        for _ in range(60 if stop else 2400):
            if d.cmd(0x19, stream) != stream:
                break
            d.ticks(1)
        d.check("over", d.cmd(0x19, stream), 0)


# ---- files of the game's disc ----

RETAIL = {"2.6.8": (186638, 186742), "2.8.2": (62062, 62399), "2.9.3": (12517, 12631), "2.9.8": (12345, 12363)}


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8"), iso=True)
def retail_streams(d):
    """As the game plays them: one buffer of 8 KiB, cued and let go."""
    setup(d)
    for sector in RETAIL[d.version]:
        handle = play(d, sector, flags=CUED)
        d.ticks(150)
        state(d, handle, "loaded")
        d.cmd(0x2E, handle)
        finish(d, handle)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8"), iso=True)
def retail_stream_and_data(d):
    setup(d)
    handle = play(d, RETAIL[d.version][1], volume=700, pan=45)
    for i in range(4):
        d.cmd(0x38, RETAIL[d.version][0] + i * 4, 4, EE + i * 4 * SECTOR)
        d.ticks(100)
    d.check("data", data_sum(d, 16))
    d.cmd(0x34)
    d.check("stopped", begun(d, handle))


@stream_scenario(versions=("2.9.5", "2.9.8"))
def pal_vpk_with_two_voices(d):
    """A VPK has a voice for each channel, whatever the flag says."""
    setup(d, 2)
    errors(d)
    handle = play(d, "vpk", flags=TWO_VOICES)
    d.ticks(100)
    state(d, handle)
    d.check("voices", len(d.playing()))
    finish(d, handle)


@stream_scenario(versions=("2.9.8",), options=dict(other_fault=0x400000))
def file_in_main_memory_that_can_not_be_read(d):
    """The stream ends with cause 0x6E."""
    setup(d)
    errors(d)
    at = d.ee_data(FILES["two"][1])
    handle = play(d, at, flags=IN_EE)
    d.ticks(4)
    d.check("ended", d.cmd(0x4F, handle), -1)
    d.check("causes", [(r.a0, r.a1) for r in d.sim.trace("callback")], [(0x6E, 0)])


@stream_scenario(versions=("2.9.8",))
def voices_let_go_go_by_the_place_of_their_stream(d):
    """Whether 0x09 writes to a voice that dies away, and whether it triggers a ducker: always, also when the stream
    that had it was paused, or the one that has its place in the table by now is."""
    for ended in ("plays", "cued", "paused"):
        for new in (None, 0, CUED):
            setup(d, 4)
            for channel, voice in ((5, 0), (1, 0), (2, 10), (4, 20)):
                d.cmd(0x4E, channel, voice, voice)
            b = d.bank(grains.bank(grains.sound([grains.tone(adsr2=0x9FD0, priority=50), grains.wait()], channel=5),
                                   grains.sound([grains.tone(), grains.wait()], channel=4)))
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
            name = f"{ended} {new}"
            d.check(f"{name}: dies away", d.cmd(0x42, 0) & 1, 1)
            before = len(d.sim.trace())
            d.cmd(0x09, 1, 700)
            d.check(f"{name}: written", any(r.register == "VOLL" for r in d.sim.trace()[before:]), True)
            d.cmd(0x09, 1, 1024)
            d.cmd(0x11, b, 1, 1024, 0, 0, 0)
            d.ticks(4)
            d.cmd(0x60, 0, 1, 1 << 4, 0, 0, 0, 0)           # channel 1 turns channel 4 down to 0
            d.ticks(8)
            d.check(f"{name}: triggers", d.voice(20)["volume_left"] == 0, True)
            d.cmd(0x60, 0, -1, 0, 0, 0, 0, 0)
            d.cmd(0x18)
            d.ticks(400)
            d.cmd(0x35)
            d.cmd(0x0D, 0, 0)
