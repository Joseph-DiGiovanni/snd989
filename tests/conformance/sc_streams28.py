# SPDX-License-Identifier: MIT
"""What 2.6.8 and 2.8.2 do with streams and with the ring and no later version (docs/spec/70-streams.md and 80-ring.md,
"2.6.8" and "2.8.2")."""
import atexit
import os
import struct
import tempfile

from harness import scenario
from sc_ring import CHANNEL, open_ring, start_pcm
from sc_streams import CUED, REVERB, FILES, H, HEADER, SECTOR, base_of, begun, call, errors, finish, setup, vag, vpk

ONLY = ("2.6.8", "2.8.2")
OLDEST, SECOND = ("2.6.8",), ("2.8.2",)


def with_marks(contents, marks, first=HEADER):
    """marks: (block from `first` on, flags)."""
    out = bytearray(contents)
    for block, flags in marks:
        out[first + 16 * block + 1] = flags
    return bytes(out)


def _files():
    plain, two = vag(60000, seed=50), vpk(60000, 2)
    yield "plain", plain
    for piece, block in ((1, 10), (3, 10), (1, 60), (2, 60), (3, 128)):
        yield f"mark {piece} {block}", with_marks(plain, [(piece * 256 + block, 3)])
    for piece, block in ((2, 40), (3, 10), (3, 128)):
        yield f"vpk mark {piece} {block}", with_marks(two, [(piece * 512 + 256 + block, 3)], SECTOR)
    yield "fast", vag(60000, rate=180000)
    yield "slow", vag(2000, rate=3000)
    yield "one block", vag(16)


OWN, _image = {}, None


def disc():
    global _image
    if _image is None:
        handle, path = tempfile.mkstemp(suffix=".iso", prefix="streams28-")
        with os.fdopen(handle, "wb") as f:
            sector = 16
            for name, contents in _files():
                OWN[name] = sector
                f.seek(sector * SECTOR)
                f.write(contents)
                sector += -(-len(contents) // SECTOR) + 1
            for sector, contents in FILES.values():
                f.seek((sector + 2000) * SECTOR)
                f.write(contents)
            f.truncate(-(-f.seek(0, 2) // SECTOR) * SECTOR)
        atexit.register(lambda: os.path.exists(path) and os.unlink(path))
        _image = path
    return _image


def own_scenario(versions=ONLY, **options):
    return scenario(iso=disc, versions=versions, **options)


def start(d, name, second=None, **options):
    """A stream of files of this image."""
    words = [OWN[n] if n in OWN else FILES[n][0] + 2000 if n else 0 for n in (name, second)]
    return d.cmd(0x2C, *words, options.get("volume", 1024) << 16, 0, 2, options.get("behind", 0), options.get("flags", 0))


def causes(d):
    return [r.a0 for r in d.sim.trace() if r.kind == "callback"]


def ending(d, handle, limit=700):
    """Ticks from the first key-on to the end of the stream, and the causes of errors."""
    before = len([r for r in d.sim.trace() if r.kind == "callback"])
    while begun(d, handle) != -1 and limit:
        d.ticks(1)
        limit -= 1
    tick = next(r.tick for r in reversed(d.sim.trace()) if r.register == "KON" and r.value)
    return d.sim.tick - tick, causes(d)[before:]


def elsewhere(d, voice, address):
    """Another module starts the voice at an address."""
    d.sim.call("libsd", 9, 0x2040 + 2 * voice, address)     # sceSdSetAddr, SSA
    d.sim.call("libsd", 7, 0x1500, 1 << voice)              # sceSdSetSwitch, KON of core 0


def marks(name, second, wanted):
    def run(d):
        """A mark that takes a voice to LSAX: the tick and the cause that ends the stream."""
        setup(d, 4)
        errors(d)
        d.check("ticks and causes", ending(d, start(d, name, second)), wanted)
    return run


for _name, _second, _wanted in (
        ("mark 1 10", None, (42, [0x36])), ("mark 3 10", None, (114, [0x36])), ("mark 1 60", None, (498, [])),
        ("plain", "mark 1 10", (49, [0x32])), ("plain", "mark 2 60", (85, [0x32])), ("plain", "mark 3 128", (508, [])),
        ("vpk mark 2 40", None, (77, [0x32])), ("vpk mark 3 10", None, (109, [0x32])), ("vpk mark 3 128", None, (507, [0x37])),
        ("fast", None, (39, [0x36])), ("one block", None, (41, [0x34])),
        ("mark 1 10", "mark 1 10", (49, [0x33]))):
    own_scenario(name=f"ends of {_name}" + (f", {_second}" if _second else ""))(marks(_name, _second, _wanted))


@own_scenario()
def voice_started_again(d):
    """An address that goes back within its half: 0x37. A pair whose voices have come apart by more than 2048 bytes: 0x32."""
    for wait, second, voice, wanted in ((75, None, 0, None), (100, None, 0, [0x37]), (75, "long2", 0, [0x37]), (75, "long2", 1, [0x32]),
                                        (100, "long2", 0, [0x32]), (100, "long2", 1, [0x32])):
        setup(d, 4)
        errors(d)
        before = len(causes(d))
        handle = start(d, "long", second)
        d.ticks(wait)
        elsewhere(d, voice, base_of(d) + voice * 2 * H + HEADER)
        d.ticks(100)
        d.check(f"{wait}, {second}, {voice}", causes(d)[before:], wanted or [])
        d.check("still there", d.cmd(0x19, handle) == handle, wanted is None)
        d.cmd(0x35)


@own_scenario()
def errors_carry_nothing(d):
    """The causes 0x34 to 0x37 have no handle with them."""
    d.start()
    d.sim.call("snd989", 100, d.sim.callback(1, args=4))
    for name in ("mark 1 10", "one block", "vpk mark 3 128", "long"):
        d.cmd(0x2A, 4, 2 * H, 1, 0)
        handle = start(d, name)
        d.ticks(75)
        if name == "long":
            elsewhere(d, 0, base_of(d) + 0x20000)
        finish(d, handle)
        d.cmd(0x35)
        for at in range(base_of(d), base_of(d) + 8 * H, H):     # the next one finds no old marks
            d.sim.spu[at:at + H] = bytes(H)
    d.check("values", [(r.a0, r.a1, r.a2) for r in d.sim.trace() if r.kind == "callback"],
            [(0x36, 0, 0), (0x34, 0, 0), (0x37, 0, 0), (0x35, 0, 0)])


@own_scenario()
def pause_moves_the_voices(d):
    """0x2D writes the place of the first voice, a multiple of 16, to NAX of each, and the position goes back by less than a
    block."""
    setup(d, 3)
    handle = start(d, "vpk mark 2 40")
    apart = []
    d.ticks(40)
    for wait in (3, 7, 1, 2):
        d.ticks(wait)
        before, start_of_trace = d.sim.voice(0).nax, len(d.sim.trace())
        d.cmd(0x2D, handle)
        written = [(r.register, r.where, r.value) for r in d.sim.trace()[start_of_trace:] if r.register]
        places = [value for register, _, value in written if register == "NAX"]
        d.check("order", [(register, where) for register, where, _ in written],
                [(r, v) for v in (0, 1) for r in ("VOLL", "VOLR", "PITCH")] + [("NAX", 0), ("NAX", 1)])
        d.check("places", [places[0] % 16, places[1] - places[0]], [0, H])
        apart.append(0 <= before - places[0] < 32)
        d.ticks(3)
        still = d.cmd(0x31, handle)
        d.ticks(3)
        d.check("stands", d.cmd(0x31, handle) - still, 0)
        d.cmd(0x2E, handle)
    d.check("near", apart, [True] * 4)
    d.cmd(0x2F, handle)
    finish(d, handle)


@own_scenario()
def pause_before_the_key_on(d):
    """It keeps the place the voice has from another sound, and a file with pieces to come ends in the first tick after its key-on
    if that is higher than its start."""
    setup(d, 2)
    errors(d)
    for address, name, wanted in ((0x60000, "long", [(0x37, 1)]), (0x1000, "long", []), (0x60000, "short", [])):
        for voice in (0, 1):
            elsewhere(d, voice, address)
        d.ticks(2)
        at = len(d.sim.trace())
        handle = start(d, name)
        d.ticks(3)
        d.cmd(0x2D, handle)
        d.cmd(0x2E, handle)
        d.ticks(50)
        started = next(r.tick for r in d.sim.trace()[at:] if r.register == "KON" and r.value)
        d.check(f"{address:#x}, {name}", [(r.a0, r.tick - started) for r in d.sim.trace()[at:] if r.kind == "callback"], wanted)
        d.cmd(0x2F, handle)
        finish(d, handle)


def paused_and_let_go(d, handle):
    d.cmd(0x2D, handle)
    d.cmd(0x2E, handle)


def after_the_last_key_on(d, at):
    """The causes since a place in the trace, with their ticks from the last key-on."""
    ticks = [r.tick for r in d.sim.trace()[at:] if r.register == "KON" and r.value]
    return len(ticks), [(r.a0, r.tick - ticks[-1]) for r in d.sim.trace()[at:] if r.kind == "callback"]


@own_scenario()
def pause_before_a_queued_file(d):
    """A pause while the first file plays does not reach the second, whose buffer is lower; one while the second is loaded behind
    the end of the first does, and ends the stream after its key-on."""
    setup(d, 2)
    errors(d)
    at = len(d.sim.trace())
    other, handle = start(d, "short"), start(d, "middle")
    finish(d, other)
    start(d, "long", behind=handle)
    for _ in range(3):
        d.ticks(80)
        paused_and_let_go(d, handle)
    d.ticks(150)
    d.check("loaded ahead", [after_the_last_key_on(d, at), d.cmd(0x19, handle) == handle], [(3, []), True])
    d.cmd(0x35)
    d.cmd(0x2A, 1, 2 * H, 1, 0)
    at = len(d.sim.trace())
    handle = start(d, "middle")
    start(d, "long", behind=handle)
    while d.cmd(0x33, handle) != 0 or len([r for r in d.sim.trace()[at:] if r.register == "KON" and r.value]) == 0:
        d.ticks(1)
    d.ticks(3)
    paused_and_let_go(d, handle)
    d.ticks(60)
    d.check("one buffer", [after_the_last_key_on(d, at), d.cmd(0x19, handle)], [(2, [(0x37, 1)]), 0])
    at = len(d.sim.trace())
    handle = start(d, "long")
    d.ticks(60)
    d.check("the next stream", [after_the_last_key_on(d, at), d.cmd(0x19, handle) == handle], [(1, []), True])


@own_scenario()
def pause_before_the_header_of_a_vpk(d):
    """The header sets the last addresses back, so a pause before it does nothing."""
    setup(d, 2)
    errors(d)
    for voice in (0, 1):
        elsewhere(d, voice, 0x60000)
    d.ticks(2)
    at = len(d.sim.trace())
    handle = start(d, "vpk mark 3 128")
    d.ticks(5)
    paused_and_let_go(d, handle)
    d.ticks(80)
    d.check("plays", [after_the_last_key_on(d, at), d.cmd(0x19, handle) == handle], [(1, []), True])


@own_scenario()
def pause_while_the_voices_are_apart(d):
    """The second voice, some 1900 bytes ahead and in its next half, is moved to the first one's place. A VPK ends with 0x37 when
    it comes back to the half it counts as in, a pair with 0x32, as its count is a half too high."""
    for name, second, cause in (("vpk mark 3 128", None, 0x37), ("plain", "mark 3 128", 0x32)):
        setup(d, 4)
        errors(d)
        before, tick = len(causes(d)), d.sim.tick
        handle = start(d, name, second)
        d.ticks(300)
        d.check("apart", causes(d)[before:], [])
        d.cmd(0x2D, handle)
        d.ticks(3)
        d.cmd(0x2E, handle)
        d.ticks(8)
        d.check("ended", [causes(d)[before:], d.cmd(0x19, handle)], [[cause], 0])
        d.cmd(0x35)


@own_scenario()
def position_after_a_pause(d):
    """The count goes on from the look before the pause: at a low rate the position falls."""
    setup(d, 1)
    handle = start(d, "slow")
    fallen = 0
    d.ticks(30)
    for _ in range(12):
        d.ticks(7)
        before = d.cmd(0x31, handle)
        d.cmd(0x2D, handle)
        d.ticks(3)
        d.check("stands", d.cmd(0x31, handle), before)
        d.cmd(0x2E, handle)
        d.ticks(1)
        after = d.cmd(0x31, handle)
        d.check("position", after)
        fallen += after < before
    d.check("fallen", fallen > 0, True)
    d.cmd(0x2F, handle)
    finish(d, handle)


@own_scenario(options={"cd_seek": 0.2})
def stopped_is_not_begun(d):
    """After 0x2F 0x4F is 0 at once, though the handle is good until the read is done; a pause is forgotten, so that 0x1B
    writes the volume."""
    setup(d, 2)
    handle = start(d, "long")
    while d.cmd(0x4F, handle) != 1:
        d.ticks(1)
    d.cmd(0x2D, handle)
    d.check("paused", [d.cmd(0x4F, handle), d.cmd(0x30, handle)], [1, 1])
    d.cmd(0x2F, handle)
    d.check("stopped", [d.cmd(0x4F, handle), d.cmd(0x19, handle) == handle], [0, True])
    d.cmd(0x2E, handle)
    d.check("still counted", d.cmd(0x30, handle), 1)
    before = len(d.sim.trace())
    d.cmd(0x1B, handle, 512, 0)
    d.check("volume", [r.register for r in d.sim.trace()[before:] if r.register], ["VOLL", "VOLR"])
    d.cmd(0x1B, handle, 0, 0)
    finish(d, handle)
    d.check("gone", [d.cmd(0x4F, handle), d.cmd(0x19, handle)], [0, 0])


@own_scenario(options={"spu_rate": 1000000})
def stopped_on_the_way_to_its_start(d):
    """The transfer that would start the stream ends after 0x2F: the voice is set up, silent, and keyed off."""
    setup(d, 2)
    for name, flags, pitch in (("short", 0, 0x1000), ("short", CUED, 0), ("long", 0, None)):
        before = len(d.sim.trace("voice_trans"))
        handle = start(d, name, flags=flags)
        while len(d.sim.trace("voice_trans")) == before:
            d.run(2e-4)
        d.cmd(0x2F, handle)
        at = len(d.sim.trace())
        d.ticks(20)
        written = [(r.register, r.value) for r in d.sim.trace()[at:] if r.register]
        each = [("VOLL", 0), ("VOLR", 0), ("PITCH", pitch), ("ADSR1", 0x0F), ("ADSR2", 0x1FC0)] if pitch is not None else []
        d.check(f"{name}, {flags}", [w for w in written if w[0] in ("VOLL", "VOLR", "PITCH", "ADSR1", "ADSR2")], each)
        d.check("keys", [w for w in written if w[0] in ("KON", "KOFF") and w[1]], [("KOFF", 1)])
        d.check("gone", d.cmd(0x19, handle), 0)


@own_scenario()
def bytes_played_at_an_early_change(d):
    """0x31 in the ticks in which a mark takes the voice back to half 0 too early; the count of bytes wraps."""
    setup(d, 4)
    handle = start(d, "mark 1 10")
    while not any(r.register == "KON" and r.value for r in d.sim.trace("set_switch")):
        d.ticks(1)
    d.ticks(35)
    d.check("positions", [(d.ticks(1), d.cmd(0x31, handle) & 0xFFFFFFFF)[1] for _ in range(6)],
            [153, 157, 68719018, 68718564, 68718109, 68717655])
    finish(d, handle)


@own_scenario()
def files_do_not_loop(d):
    """Flag 4 and all others above 2 do nothing."""
    setup(d, 1)
    for flags in (0, 4, 8, 0x10, 0x20, 0x40, 0x800):
        handle = start(d, "short", flags=flags)
        d.ticks(40)
        left = d.cmd(0x32, handle)
        d.check(f"{flags:#x}", (left > 0, d.cmd(0x33, handle)), (True, 119))
        finish(d, handle, 200)


@own_scenario()
def stale_handle_starts_a_stream(d):
    """0x2C with a handle that is no longer good in word 5, and what 0x4F says for one."""
    setup(d, 2)
    first = start(d, "short")
    finish(d, first)
    second = start(d, "middle", behind=first)
    d.check("a new handle", second not in (0, 1, first), True)
    d.check("queued", start(d, "short", behind=second), 1)
    d.check("0x4F", [d.cmd(0x4F, h) for h in (first, 0, second)], [0, 0, 0])
    d.ticks(60)
    d.check("begun", d.cmd(0x4F, second), 1)
    finish(d, second)


@own_scenario(options={"cd_seek": 60})
def drive_that_never_answers(d):
    """Three rounds of 480 ticks and a message; the drive's work is not broken off."""
    setup(d, 2)
    errors(d)
    a, b = start(d, "long"), start(d, "middle")
    d.ticks(3)
    before = d.sim.tick
    d.cmd(0x34)
    d.check("ticks", 1435 <= d.sim.tick - before <= 1445, True)
    d.check("one is left", [d.cmd(0x19, a) == a, d.cmd(0x19, b)], [True, 0])
    d.ticks(500)
    d.check("no break", [r.function for r in d.sim.trace("cd_command")], [])
    d.check("still", [d.cmd(0x19, a) == a, d.cmd(0x36, 0), causes(d)], [True, 0, []])


@own_scenario()
def drive_is_not_waited_for(d):
    """A read that another module has under way: the driver's own is refused, and that is its end."""
    setup(d, 2)
    errors(d)
    at = d.sim.alloc(20 * SECTOR)
    d.sim.call("cdvdman", 6, FILES["data"][0] + 2000, 20, at, 0)
    handle = start(d, "short")
    d.ticks(3)
    d.check("ended", [d.cmd(0x19, handle), causes(d)], [0, [0x3E]])
    d.sim.call("cdvdman", 11, 0)
    d.ticks(5)
    handle = start(d, "long")
    d.ticks(60)
    d.check("then right", d.cmd(0x4F, handle), 1)
    finish(d, handle)


@own_scenario()
def second_read_for_the_iop(d):
    """Export 62 gives 0 while a data read is under way, and 66 keeps the error of the one before."""
    setup(d)
    at = d.sim.alloc(24 * SECTOR)
    first = FILES["data"][0] + 2000
    d.check("answers", [call(d, 62, first, 20, at), call(d, 62, first, 2, at), call(d, 66), call(d, 64, 1), call(d, 64, 0), call(d, 66)],
            [1, 0, 0, 1, 0, 0])
    d.check("read", bytes(d.sim.ram[at:at + 20 * SECTOR]) == FILES["data"][1][:20 * SECTOR], True)


@own_scenario(versions=SECOND, options={"cd_seek": 0.1})
def refused_reads(d):
    """The error of a refused 0x38 is in the packet, but not in export 66, nor with a later read that is broken off before its first
    piece."""
    def read(count):
        d.sim.write(d.packet, [1, 0, 0, 0, 77], d.sim.ee)
        d.cmd(0x38, FILES["data"][0] + 2000, count, 0x400000)
        d.ticks(2)

    def answers():
        words = d.packet_words()
        return [words[0], words[4], call(d, 66)]
    d.start()
    read(2)
    d.check("not set up", answers(), [0, 0xFFFFFFFF, 0])
    d.cmd(0x2A, 2, 2 * H, 1, 0)
    read(2)
    d.check("no buffer", answers(), [0, 0xFFFFFFFF, 0])
    d.cmd(0x35)
    d.cmd(0x2A, 2, 2 * H, 1, 1)
    read(0)
    d.check("no sectors", answers(), [0, 0x22, 0])
    handle = start(d, "long")
    d.ticks(2)
    read(4)
    d.cmd(0x37)
    d.ticks(60)
    d.check("broken off", answers(), [0, 0, 0])
    d.cmd(0x34)
    finish(d, handle)
    read(4)
    read(4)
    d.check("under way", answers(), [0, 0x13, 0])
    d.ticks(100)
    d.check("done", answers(), [0, 0, 0])


# ---- 2.6.8 ----

def volumes(d, start):
    return [(r.register, r.value) for r in d.sim.trace()[start:] if r.register in ("VOLL", "VOLR")]


@own_scenario(versions=OLDEST)
def volume_in_a_pause(d):
    """0x1B writes the registers of a stream that is paused or cued, and a stop does; the voice stays at pitch 0."""
    setup(d, 2)
    handle = start(d, "long", flags=CUED)
    d.ticks(60)
    for when in ("cued", "paused"):
        at = len(d.sim.trace())
        d.cmd(0x1B, handle, 700, 90)
        d.check(when, volumes(d, at), [("VOLL", 0), ("VOLR", 7454)])
        d.ticks(60)
        if when == "cued":
            d.cmd(0x2E, handle)
            d.ticks(20)
            d.cmd(0x2D, handle)
        d.check("pitch", d.voice(0)["pitch"], 0)
    at = len(d.sim.trace())
    d.cmd(0x2F, handle)
    d.check("stopped", volumes(d, at), [("VOLL", 0), ("VOLR", 0)])
    finish(d, handle)


@own_scenario(versions=OLDEST)
def cued_vpk_sounds(d):
    """A VPK of two channels does not wait for 0x2E, nor does it take flag 2, though it counts as paused for 0x2D."""
    setup(d, 2)
    handle = start(d, "vpk mark 3 128", flags=CUED | REVERB)
    d.ticks(60)
    d.check("plays", [d.cmd(0x4F, handle), d.cmd(0x30, handle), d.cmd(0x31, handle) > 100], [1, 0, True])
    d.check("no reverb", [r.value for r in d.sim.trace("set_switch") if r.register == "VMIXEL" and r.where == 0], [0])
    before = d.cmd(0x31, handle)
    d.cmd(0x2D, handle)
    d.ticks(5)
    d.check("goes on", d.cmd(0x31, handle) > before, True)
    d.cmd(0x2E, handle)
    d.cmd(0x2D, handle)
    before = d.cmd(0x31, handle)
    d.ticks(5)
    d.check("paused", d.cmd(0x31, handle) - before, 0)
    d.cmd(0x2F, handle)
    finish(d, handle)


@own_scenario(versions=OLDEST, options={"cd_seek": 0.1})
def set_up_without_waiting(d):
    """0x2A does not wait until the drive is free."""
    d.start()
    at = d.sim.alloc(20 * SECTOR)
    d.sim.call("cdvdman", 6, FILES["data"][0] + 2000, 20, at, 0)
    before = d.sim.tick
    d.cmd(0x2A, 1, 2 * H, 1, 1)
    d.check("ticks", d.sim.tick - before, 0)
    d.ticks(60)
    finish(d, start(d, "short"))


@own_scenario(versions=OLDEST, options={"cd_seek": 0.1})
def refused_reads_have_no_answer(d):
    """But for the one that comes while another is under way. Nor does a read of no sectors."""
    def sent(count, ticks=5):
        at = len(d.sim.trace())
        d.cmd(0x38, FILES["data"][0] + 2000, count, 0x400000)
        d.ticks(ticks)
        return [(r.a0 if r.kind == "callback" else struct.unpack("<II", r.data[:8])) for r in d.sim.trace()[at:]
                if r.kind == "callback" or r.kind == "sif_command" and r.command == 0x80000001]
    d.start()
    errors(d)
    d.check("not set up", sent(2), [0x39])
    d.cmd(0x2A, 1, 2 * H, 1, 0)
    d.check("no buffer", sent(2), [0x3A])
    d.cmd(0x35)
    d.cmd(0x2A, 1, 2 * H, 1, 1)
    d.check("no sectors", [sent(0, 60), call(d, 64, 1)], [[], 0])
    d.cmd(0x38, FILES["data"][0] + 2000, 4, 0x400000)
    d.check("under way", sent(2, 60), [0x3B, (9, 0x13), (8, 0), (9, 0), (8, 0)])


# ---- the ring ----

@scenario(versions=ONLY)
def ring_volumes(d):
    """The registers after the start, by output mode. In 2.6.8 a side that is turned over is at its loudest instead."""
    d.start()

    def side(value):
        return 0x7FFF if d.version == OLDEST[0] and (value > 0x7FFF or value == 0x6E62) else value
    for mode, volume, pan, left, right in (
            (0, 1024, 0, 0x7EFA, 0x7EFA), (0, 1024, 90, 0, 0x7FFF), (0, 1024, 180, 0x8106, 0x7EFA), (0, 1024, 200, 0x7FFF, 0xAC76),
            (0, 1024, -90, 0x7FFF, 0), (0, 341, 45, 0x410, 0x17B4), (0, 8, 0, 0, 0), (0, 512, 90, 0, 0x3E80), (0, 1100, 0, 0x7FFF, 0x7FFF),
            (0, 1024, 500, 0xD2A6, 0x7FFF), (1, 1024, 0, 0x7FFF, 0x7FFF), (1, 341, 45, 0x1BC6, 0x1BC6), (1, 512, 90, 0x3E80, 0x3E80),
            (0, 1100, 180, 0x6E62, 0x7FFF)):
        d.cmd(0x0B, mode)
        ring = open_ring(d, 0x1000, volume, pan)
        before = len(d.sim.trace())
        start_pcm(d, ring, size=0x1000)
        d.check(f"{mode}: {volume}, {pan}", [r.value for r in d.sim.trace()[before:] if r.register in ("BVOLL", "BVOLR")],
                [side(left), side(right)])
        d.cmd(0x3C)
    d.cmd(0x0B, 0)
    for channel_volume, right in ((0x200, 0x0FA0), (0x155, 0x06EC)):
        d.cmd(0x09, CHANNEL, channel_volume)
        ring = open_ring(d, 0x1000, 512, 90)
        start_pcm(d, ring, size=0x1000)
        d.check(f"channel {channel_volume}", [r.value for r in d.sim.trace("set_param") if r.register == "BVOLR"][-1], right)
        d.cmd(0x3C)


@scenario(versions=ONLY)
def ring_pan_tables(d):
    """It goes by the table in use, 0x53 and export 92. A ring on channel 7 is neither scaled nor squared. There are no
    limits but one for the side."""
    d.start()

    def sides(what, *expected, channel=CHANNEL, volume=341, pan=45):
        ring = open_ring(d, 0x1000, volume, pan, channel=channel)
        before = len(d.sim.trace())
        start_pcm(d, ring, size=0x1000)
        d.check(what, [r.value for r in d.sim.trace()[before:] if r.register in ("BVOLL", "BVOLR")], list(expected))
        d.cmd(0x3C)
    if d.version in SECOND:
        d.cmd(0x53, 1)
        sides("linear", 0x06F0, 0x1BC6)
        d.cmd(0x53, 0)
    sides("constant power", 0x0410, 0x17B4)
    sides("channel 7", 0x2024, 0x4D98, channel=7)
    sides("2048", *[0xA412 if d.version in SECOND else 0x7FFF] * 2, volume=2048, pan=0)
    sides("-1024", *[0x8106 if d.version in SECOND else 0x7FFF] * 2, volume=-1024, pan=0)
    table = d.sim.alloc(720)
    d.sim.write(table, struct.pack("<360h", *[0x1000, 0x2000] * 180))
    d.sim.call("snd989", 92, table)
    sides("own table", 0x01BC, 0x06F0)


@scenario(versions=ONLY)
def ring_keeps_its_volume(d):
    """A change of its volume channel is heard from the next start on."""
    d.start()
    ring = open_ring(d, 0x1000, 512, 90)
    start_pcm(d, ring, size=0x1000)

    def written(command, *words):
        before = len(d.sim.trace())
        d.cmd(command, *words)
        return [(r.register, r.value) for r in d.sim.trace()[before:] if r.register in ("BVOLL", "BVOLR")]
    d.check("0x09", written(0x09, CHANNEL, 0x200), [])
    d.check("0x3E", written(0x3E, ring, 0x1000, ring), [("BVOLL", 0), ("BVOLR", 0x0FA0)])
    d.cmd(0x3C)


@scenario(versions=ONLY)
def ring_beside_streams(d):
    """0x3C without a ring does nothing, to streams either."""
    d.start()
    d.cmd(0x3C)
    d.cmd(0x3D)
    d.cmd(0x2A, 1, 0x2000, 1, 0)
    d.cmd(0x3C)
    errors(d)
    d.check("refused", [d.cmd(0x3B, 6, 1024, 0, 2), d.cmd(0x3B, 0x400000, 1024, 0, 2)], [0, 0])
    d.check("causes", [(r.a0, r.a1) for r in d.sim.trace("callback")], [(0x1E, 0), (0x1E if d.version == OLDEST[0] else 0x1F, 0x400000)])
    ring = open_ring(d, 0x1000)
    d.check("four words", ring != 0, True)
    d.cmd(0x3C)
