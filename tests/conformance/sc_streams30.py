# SPDX-License-Identifier: MIT
"""What 3.0.0 does with streams unlike the versions beside it (docs/spec/70-streams.md, "3.0.0").

Files from a ring are checked in sc_streams3.py too, where the scenarios for 3.1.3 do without functions and semaphore."""
import harness
import makebank
import sc_streams as old
from grains import bank, sound, tone, wait
from sc_streams import CUED, FILES, H, HEADER, LOOP, SECTOR, call, errors, finish, play, setup, vag
from sc_streams3 import (IN_EE, IN_IOP, PRELOAD_NOT, RING_EE, TWO_VOICES, Source, base, causes, key_ons, mark, new_scenario, pieces, since,
                         start_source, writes)

ONLY = dict(versions=("3.0.0",))
RING_EE_BLOCK, RING_IOP = 0x8000, 0x10000       # 3.1.3's flags


@new_scenario(**ONLY)
def registers_of_3_0_0(d):
    """A VPK starts 48 bytes into its buffers, as a VAG. Its voices are cleared when they are taken."""
    setup(d, 2)
    names = ("PITCH", "LSAX", "SSA", "ADSR1", "ADSR2")
    for name, voices in (("two", 1), ("vpk two", 2)):
        start = mark(d)
        handle = play(d, name)
        while len(pieces(d, start)) < 1:
            d.ticks(1)
        d.ticks(4)
        at = base(d)
        for voice in range(voices):
            d.check(f"{name}, {voice}", [(r, v) for r, w, v in writes(d, start, *names) if w == voice][:5],
                    [("PITCH", 0x1000), ("LSAX", 0x5000), ("SSA", at + voice * H + HEADER), ("ADSR1", 0x080F), ("ADSR2", 0x1FC0)])
            d.check("cleared", [(r, v) for r, w, v in writes(d, start, "VOLL", "VOLR", "SSA") if w == voice][:2],
                    [("VOLL", 0), ("VOLR", 0)])
        finish(d, handle)


@new_scenario(**ONLY)
def loop_address_of_a_cued_file(d):
    """It comes in the first tick after 0x2E, so one after it was keyed on without a pause too."""
    setup(d)
    for flags in (0, CUED):
        start = mark(d)
        handle = play(d, "middle", flags=flags)
        while not key_ons(d, start):
            d.ticks(1)
        if flags:
            d.ticks(5)
            d.check("not yet", len(writes(d, start, "LSAX")), 1)
            d.cmd(0x2E, handle)
        first = d.sim.tick
        while len(writes(d, start, "LSAX")) < 2:
            d.ticks(1)
        d.check("ticks", d.sim.tick - first, 1)
        d.cmd(0x2F, handle)
        finish(d, handle)


@new_scenario(**ONLY)
def very_short_files_of_3_0_0(d):
    """There is no end after 121 ticks. A file has ended in the second tick, but a VPK with two channels of up to 48 bytes
    after 36. Smaller ones than here never end, a defect that a replacement does not have."""
    setup(d, 2)
    errors(d)
    for contents, sizes in ((vag, (32, 48, 64, 80)), (lambda size: old.vpk(size, 1), (80, 96)),
                            (lambda size: old.vpk(size, 2), (16, 32, 48, 80))):
        for size in sizes:
            at = d.sim.alloc(6 * H)
            d.sim.write(at, contents(size))
            start = mark(d)
            handle = play(d, at, flags=IN_IOP)
            finish(d, handle, 200)
            begin = next(r.tick for r in since(d, start) if r.register == "KON" and r.value)
            end = next(r.tick for r in since(d, start) if r.register == "KOFF" and r.value)
            d.check(f"{size} bytes", end - begin, 36 if len(sizes) == 4 and sizes[0] == 16 and size < 64 else 1)
            d.sim.free(at)
    d.check("causes", causes(d), [])


@new_scenario(**ONLY)
def very_short_file_and_its_queue(d):
    """A file of two blocks ends at once, and the next one plays."""
    setup(d)
    start = mark(d)
    handle = play(d, "two blocks")
    play(d, "short", behind=handle, what="queued")
    finish(d, handle)
    d.check("two key-ons", key_ons(d, start), [1, 1])


@new_scenario(**ONLY)
def short_vpk_goes_round(d):
    """With flag 4 there is no end after 121 rounds."""
    setup(d, 2)
    at = d.sim.alloc(6 * H)
    d.sim.write(at, old.vpk(496, 2))
    start = mark(d)
    handle = play(d, at, flags=IN_IOP | LOOP)
    d.ticks(900)
    d.check("rounds", len(key_ons(d, start)) > 125, True)
    d.check("plays", d.cmd(0x4F, handle), 1)
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario(iso=old.disc, **ONLY)
def piece_that_waits_goes_behind_a_bank(d):
    """The end of a bank's transfer gives the channel to a piece that waits."""
    setup(d, 2)
    errors(d)
    data = makebank.block_bank([sound([tone(), wait()])], [vag(0x30000 // 16 * 28)[HEADER:]])
    at = d.sim.alloc(len(data))
    d.sim.write(at, data)
    handle = play(d, "long")
    while not d.cmd(0x31, handle):
        d.ticks(1)
    d.ticks(33)                             # two before the first change of halves
    d.check("a channel", call(d, 88), 0)
    start = mark(d)
    load = d.sim.rpc_start(harness.LOADS, 0x59, [at, 0, 0], 4)
    d.ticks(20)
    d.check("the bank", d.sim.rpc_poll(load) is not None, True)
    d.check("the piece", [p[1] == H for p in pieces(d, start)], [False, True])
    d.ticks(100)
    d.check("goes on", (d.cmd(0x4F, handle), causes(d)), (1, []))
    call(d, 89, 0)
    d.cmd(0x2F, handle)
    finish(d, handle)


# ---- files from a ring in the main processor's memory ----

def taken(d, source, start):
    """(from the beginning of the ring, size) of what was fetched from it since a mark."""
    return [(r.ee - source.ring, r.size) for r in since(d, start) if r.kind == "other_data" and r.ee != source.at]


@new_scenario(**ONLY)
def loop_from_a_ring(d):
    """The file stands in the ring again at the next multiple of H. What is passed over is not counted in the last word."""
    setup(d)
    errors(d)
    data = FILES["two"][1]
    source = Source(d, data.ljust(2 * H, b"\0") * 40, 4 * H)
    start = mark(d)
    handle = start_source(d, source, RING_EE | LOOP)
    written = 0
    for _ in range(300):                    # the address tells how far the driver is
        d.ticks(1)
        _, ring, at, _ = source.words()
        written += (at - ring - written) % (4 * H)
        source._write(written + 4 * H - source.written)
    rest = len(data) - H
    d.check("taken", taken(d, source, start)[:5],
            [(0, SECTOR), (0, H), (H, rest), (2 * H, H), (3 * H, rest)])
    _, ring, at, count = source.words()
    rounds, more = divmod(count, len(data))
    # what is passed over gets into the block only with the next piece
    d.check("not counted", (at - ring) % (4 * H), (rounds * 2 * H + (more or rest - H)) % (4 * H))
    d.check("goes on", (rounds > 3, d.cmd(0x4F, handle), causes(d)), (True, 1, []))
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario(**ONLY)
def vpk_loop_from_a_ring(d):
    """The sector with the header is passed over at each round, up to a multiple of H and 2048 bytes more."""
    setup(d, 2)
    errors(d)
    data = FILES["vpk two"][1]
    source = Source(d, data.ljust(5 * H, b"\0") * 2, 10 * H)     # both places stay as they are
    start = mark(d)
    handle = start_source(d, source, RING_EE | LOOP)
    d.ticks(200)
    d.check("taken", taken(d, source, start)[:6],
            [(0, SECTOR)] + [(SECTOR + n, 2 * H) for n in (0, 2 * H, 5 * H, 7 * H, 0)])
    d.check("only the pieces are counted", source.words()[3], 2 * H * (len(taken(d, source, start)) - 1))
    d.check("goes on", (d.cmd(0x4F, handle), causes(d)), (1, []))
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario(**ONLY)
def vpk_between_in_a_ring(d):
    """A header that is not at a multiple of H: the data is looked for 2048 bytes behind the next one."""
    setup(d, 2)
    data = FILES["vpk two"][1]
    source = Source(d, bytes(H // 2) + data[:SECTOR] + data, 8 * H)
    d.sim.write(source.at + 8, [source.ring + H // 2], source.control)
    start = mark(d)
    finish(d, start_source(d, source))
    d.check("taken", taken(d, source, start), [(H // 2, SECTOR), (H + SECTOR, 2 * H), (3 * H + SECTOR, 2 * H)])


@new_scenario(**ONLY)
def short_loop_from_a_ring(d):
    """A VAG or a pair that fits in one half is taken once."""
    setup(d, 2)
    errors(d)
    data = FILES["short"][1]
    for second in (None, Source(d, data)):
        source = Source(d, data)
        handle = start_source(d, source, RING_EE | LOOP, second)
        d.ticks(200)
        d.check("taken", [s.words()[3] for s in (source, second) if s], [len(data)] * (2 if second else 1))
        d.check("plays on", d.cmd(0x4F, handle), 1)
        d.cmd(0x2F, handle)
        finish(d, handle)
    d.check("causes", causes(d), [])


@new_scenario(**ONLY)
def one_kind_of_ring_only(d):
    """The flags 0x8000 and 0x10000 are not looked at: the words are sectors of the disc."""
    setup(d)
    for flag in (RING_EE_BLOCK, RING_IOP):
        start = mark(d)
        handle = play(d, "short", flags=flag)
        finish(d, handle)
        d.check("from the disc", [r.sector for r in since(d, start) if r.kind == "cd_read"], [FILES["short"][0]] * 2)


def refused(offset, *wanted):
    """offset: from the beginning of the block, of what can not be fetched."""
    def run(d):
        setup(d, 2)
        errors(d)
        source = Source(d, FILES["two"][1])
        handle = start_source(d, source)
        d.ticks(3)
        d.check("ended", d.cmd(0x4F, handle), -1)
        d.check("causes", causes(d), list(wanted))
        d.ticks(5)
    return run


@new_scenario(versions=("2.9.8", "2.9.13", "3.0.0", "3.1.3", "3.1.4", "3.1.7"), options=dict(other_fault=0x400000))
def file_in_main_memory_that_can_not_be_read(d):
    """The stream ends with cause 0x6E."""
    setup(d)
    errors(d)
    at = d.ee_data(FILES["two"][1])
    handle = play(d, at, flags=IN_EE)
    d.ticks(4)
    d.check("ended", d.cmd(0x4F, handle), -1)
    d.check("causes", causes(d), [(0x6E, 0)])


# Driver.ee_data gives out the main processor's memory from its fifth megabyte on: first the ring, then the block.
_RING, _BLOCK = 0x400000, 0x40C000
for _name, _at, _causes in (("block", _BLOCK, [(0x72, 0), (0x6E, 0)]), ("header", _RING, [(0x6E, 0)]),
                            ("second piece", _RING + H, [(0x6E, 0)])):
    new_scenario(name=f"ring that can not be read, {_name}", options=dict(other_fault=_at), **ONLY)(refused(_at, *_causes))


@new_scenario(**ONLY)
def paused_streams_are_written(d):
    """By 0x09 and by a ducker, while loading, cued and paused in either way, if the buffer is new. For other sounds that
    waits until they go on."""
    setup(d, 2)
    effects = d.bank(bank(sound([tone(), wait()], channel=3)))

    def changes(name, loaded=True):
        start = mark(d)
        d.cmd(9, 2, 700)
        volume = 3827 if loaded else 0
        d.check(f"{name}, 0x09", [(r, v) for r, w, v in writes(d, start, "VOLL", "VOLR") if w == 0], [("VOLL", volume), ("VOLR", volume)])
        d.cmd(9, 2, 1024)
        if not loaded:
            return
        start = mark(d)
        d.cmd(0x60, 0, 3, 0b100, 0x4000, 0, 0, 0)
        other = d.cmd(0x11, effects, 0, 1024, -1, 0, 0)
        d.ticks(6)
        d.check(f"{name}, ducker", [(r, v) for r, w, v in writes(d, start, "VOLL", "VOLR") if w == 0][:2],
                [("VOLL", 8190 // 16), ("VOLR", 8190 // 16)])
        d.cmd(0x15, other)
        d.cmd(0x61, 0)
        d.ticks(10)

    handle = play(d, "long", flags=CUED)
    changes("loading", False)
    d.ticks(60)
    changes("cued")
    d.cmd(0x2E, handle)
    d.ticks(20)
    for pause in (0x2D, 0x13):
        d.cmd(pause, handle)
        d.ticks(3)
        changes(f"paused by {pause:#x}")
        d.cmd(0x2E, handle)
        d.ticks(5)
    finish(d, handle)


@new_scenario(**ONLY)
def pause_of_the_place_that_had_the_buffer(d):
    """A voice is passed over while the place is paused that used the stream's buffer before; here that is the first
    stream's for both. The voices of a VPK and a second voice go by their own stream."""
    setup(d, 4)
    effects = d.bank(bank(sound([tone(), wait()], channel=3)))

    def voices(what, *wanted):
        start = mark(d)
        d.cmd(9, 2, 700)
        d.check(f"{what}, 0x09", sorted(w for _, w, _ in writes(d, start, "VOLL")), list(wanted))
        d.cmd(9, 2, 1024)
        d.cmd(0x60, 0, 3, 0b100, 0x4000, 0, 0, 0)
        other = d.cmd(0x11, effects, 0, 1024, -1, 0, 0)
        own = next(i for i in range(47, -1, -1) if d.cmd(0x42, i // 24) >> i % 24 & 1)
        start = mark(d)
        d.ticks(6)
        d.check(f"{what}, ducker", sorted({w for _, w, _ in writes(d, start, "VOLL")} & {0, 1}), list(wanted))
        d.check("the effect's voice", own > 1 or not wanted, True)
        d.cmd(0x15, other)
        d.cmd(0x61, 0)
        d.ticks(40)
    pair = play(d, "long", "long2")
    d.ticks(60)
    d.cmd(0x2F, pair)
    finish(d, pair)
    d.ticks(200)
    first, second = play(d, "long"), play(d, "long2")
    d.ticks(120)
    voices("both play", 0, 1)
    d.cmd(0x2D, first)
    voices("the first is paused")
    d.cmd(0x2E, first)
    d.cmd(0x2D, second)
    voices("the second is paused", 0, 1)
    d.cmd(0x2E, second)
    d.cmd(0x2D, first)
    d.cmd(0x2F, first)
    finish(d, first)
    start = mark(d)
    d.cmd(9, 2, 700)
    d.check("the first has ended in the pause", writes(d, start, "VOLL"), [])
    d.cmd(9, 2, 1024)
    d.cmd(0x2F, second)
    finish(d, second)
    for name, flags, wanted in (("vpk", CUED, []), ("long", CUED | TWO_VOICES, [0])):
        d.cmd(0x35)
        d.cmd(0x2A, 4, 2 * H, 1, 1)
        d.ticks(200)
        handle = play(d, name, flags=flags)
        d.ticks(60)
        start = mark(d)
        d.cmd(9, 2, 700)
        d.check(f"{name}, cued", [w for _, w, _ in writes(d, start, "VOLL")], wanted)
        d.cmd(9, 2, 1024)
        d.cmd(0x2F, handle)
        finish(d, handle)


@new_scenario(**ONLY)
def voices_let_go_go_by_the_place_they_name(d):
    """0x09 to a voice that dies away behind a stream that was stopped before its key-on: it is written unless the place it names
    is paused, its own or another. It triggers a ducker in any case."""
    for other in (False, True):
        for paused in (False, True):
            setup(d, 4)
            effects = d.bank(bank(sound([tone(adsr2=0x9FD0, priority=50), wait()], channel=5),
                                  sound([tone(), wait()], channel=4)))
            for channel, first, last in ((5, 0, 0), (1, 0, 0), (3, 30, 40), (4, 20, 20)):
                d.cmd(0x4E, channel, first, last)
            pair = play(d, "long", "long2", channel=3)      # buffers 0 and 1 for the first place
            d.ticks(60)
            d.cmd(0x2F, pair)
            finish(d, pair)
            d.ticks(200)
            if other:                                       # the first place again
                holder = play(d, "long", channel=3)
                d.ticks(60)
            d.cmd(0x11, effects, 0, 1024, 0, 0, 0)
            d.ticks(5)
            old = play(d, "two", channel=1, flags=CUED * (paused != other))
            d.ticks(2)
            d.cmd(0x2F, old)
            d.ticks(25)
            if other and paused:
                d.cmd(0x2D, holder)
            name = f"{'other' if other else 'own'}, {'paused' if paused else 'plays'}"
            d.check(f"{name}: dies away", d.cmd(0x42, 0) & 1, 1)
            start = mark(d)
            d.cmd(0x09, 1, 700)
            d.check(f"{name}: written", bool(writes(d, start, "VOLL")), not paused)
            d.cmd(0x09, 1, 1024)
            d.cmd(0x11, effects, 1, 1024, 0, 0, 0)
            d.ticks(4)
            d.cmd(0x60, 0, 1, 1 << 4, 0, 0, 0, 0)           # channel 1 turns channel 4 down to 0
            d.ticks(8)
            d.check(f"{name}: triggers", d.voice(20)["volume_left"], 0)
            d.cmd(0x60, 0, -1, 0, 0, 0, 0, 0)
            d.cmd(0x18)
            d.ticks(400)
            d.cmd(0x35)
            d.ticks(4)


@new_scenario(**ONLY)
def names_through_a_queue(d):
    """The second file's voice keeps the name of the first. A voice passed over gets its volume with the next write."""
    setup(d, 4)
    pair = play(d, "long", "long2")
    d.ticks(60)
    d.cmd(0x2F, pair)
    finish(d, pair)
    d.ticks(200)
    first, second = play(d, "long", channel=1), play(d, "middle")
    play(d, "long2", behind=second, what="queued")
    d.ticks(500)
    d.check("the second file", d.cmd(0x30, second), 0)

    def written(*words):
        start = mark(d)
        d.cmd(*words)
        return [v for _, w, v in writes(d, start, "VOLL") if w == 1]
    d.cmd(0x2D, first)
    d.check("the first is paused", written(9, 2, 700), [])
    d.check("it goes on", written(0x2E, first), [])
    d.ticks(20)
    d.check("still the old volume", d.voice(1)["volume_left"], 8190)
    d.check("0x1B", written(0x1B, second, 1024, 0), [3827])
    d.cmd(0x2D, second)
    d.check("the second is paused", len(written(9, 2, 1024)), 1)
    for handle in (first, second):
        d.cmd(0x2F, handle)
        finish(d, handle)


@new_scenario(**ONLY)
def names_of_a_queued_vpk(d):
    """Its voices name their own stream. Before it, ramps write to a voice that is passed over, the ducking does not."""
    setup(d, 6)
    effects = d.bank(bank(sound([tone(), wait()], channel=3)))
    pair = play(d, "long", "long2")
    d.ticks(60)
    d.cmd(0x2F, pair)
    finish(d, pair)
    d.ticks(200)
    first, second = play(d, "long", channel=1), play(d, "middle", flags=PRELOAD_NOT)
    play(d, "vpk", behind=second, what="queued", flags=PRELOAD_NOT)
    while not all(d.cmd(0x4F, h) == 1 and d.cmd(0x31, h) for h in (first, second)):
        d.ticks(1)

    def written(ticks, *words):
        start = mark(d)
        result = d.cmd(*words)
        d.ticks(ticks)
        return result, [w for _, w, _ in writes(d, start, "VOLL") if w in (1, 2)]
    d.cmd(0x2D, first)
    d.check("a ramp", written(6, 0x22, second, 500, 4, 0)[1], [1] * 4)
    d.cmd(0x60, 0, 3, 0b100, 0x4000, 0x8000, 0, 0)          # 15 steps of 4 ticks
    effect, steps = written(8, 0x11, effects, 0, 1024, -1, 0, 0)
    d.check("a ducker", [w for w in steps if w == 1], [])   # 2 is the effect's own
    d.check("the other one goes on", written(8, 0x2E, first)[1], [1, 1])
    d.cmd(0x2D, first)
    d.ticks(60)
    d.check("the ducker is at rest", written(8, 0x2E, first)[1], [])
    d.check("0x09", written(0, 9, 2, 1024)[1], [1])
    d.cmd(0x15, effect)
    d.cmd(0x61, 0)
    while d.cmd(0x30, second):
        d.ticks(1)
    d.ticks(60)
    d.cmd(0x2D, first)
    d.check("VPK, the first is paused", written(0, 9, 2, 700)[1], [1, 2])
    d.cmd(0x2D, second)
    d.check("VPK, its own is paused", written(0, 9, 2, 1024)[1], [])
    for handle in (first, second):
        d.cmd(0x2F, handle)
        finish(d, handle)


@new_scenario(**ONLY)
def refused_pair_has_used_no_buffer(d):
    """A pair that gets only one voice fails, and its buffers keep their name: none if they are new, else the old one."""
    for used in (False, True):
        setup(d, 3)
        d.cmd(0x4E, 2, 0, 0)                                # one voice for channel 2
        holder = 0
        if used:
            d.cmd(0x4E, 1, 1, 2)
            pair = play(d, "long", "long2", channel=1)      # buffers 0 and 1 for the first place
            d.ticks(60)
            d.cmd(0x2F, pair)
            finish(d, pair)
            d.ticks(200)
            holder = play(d, "long", channel=1)             # the first place again, buffer 0
            d.ticks(60)
        d.check("the pair", d.cmd(0x2C, FILES["long"][0], FILES["long2"][0], 1024 << 16, 0, 2, 0, 0, 0), 0)
        handle = play(d, "long", flags=CUED)
        d.ticks(60)

        def written():
            start = mark(d)
            d.cmd(9, 2, 700)
            return [w for _, w, _ in writes(d, start, "VOLL")]
        d.check(f"used {used}: cued", written(), [0])
        if used:
            d.cmd(0x2D, holder)
            d.check("the first place is paused", written(), [])
        for h in (holder, handle):
            if h:
                d.cmd(0x2F, h)
                finish(d, h)
        d.cmd(0x35)
        d.ticks(100)


@new_scenario(**ONLY)
def refused_file_has_used_no_buffer(d):
    """The same for a mono file that gets no voice at all."""
    setup(d, 3)
    d.cmd(0x4E, 1, 0, 0)
    d.cmd(0x4E, 2, 5, 5)
    holder = play(d, "long", channel=1)                     # the only voice of channel 1, and buffer 0
    d.ticks(60)
    d.check("no voice", d.cmd(0x2C, FILES["long2"][0], 0, 1024 << 16, 0, 1, 0, 0, 0), 0)
    handle = play(d, "long", flags=CUED)                    # buffer 1
    d.ticks(60)
    start = mark(d)
    d.cmd(9, 2, 700)
    d.check("written", [w for _, w, _ in writes(d, start, "VOLL")], [5])
    for h in (holder, handle):
        d.cmd(0x2F, h)
        finish(d, h)
