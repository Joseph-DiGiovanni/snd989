# SPDX-License-Identifier: MIT
"""What 2.9.13, and mostly 3.0.0, does with streams and no other version (docs/spec/70-streams.md, "2.9.13", "Only here")."""
import sc_streams as old
from sc_streams import CUED, FILES, H, HEADER, SECTOR, errors, finish, play, setup
from sc_streams3 import (IN_IOP, OWN_VOLUME, PRELOAD_NOT, base, causes, key_ons, mark, new_scenario, pieces, run_until_the_end,
                         since, with_marks)

ONLY, BOTH = ("2.9.13",), ("2.9.13", "3.0.0")


@new_scenario(versions=BOTH)
def voice_outside_ends_the_file(d):
    """Cause 0x35 has the address, and the queued file has its turn."""
    setup(d, 2)
    d.sim.call("snd989", 100, d.sim.callback(1, args=3))
    handle = play(d, "long")
    play(d, "short", behind=handle, what="queued")
    d.ticks(75)
    at = base(d) + 0x20000
    d.sim.call("libsd", 9, 0x2040, at)      # sceSdSetAddr, SSA of voice 0
    d.sim.call("libsd", 7, 0x1500, 1)       # sceSdSetSwitch, KON of core 0
    start = mark(d)
    d.ticks(6)
    d.check("goes on", [d.cmd(0x4F, handle), d.cmd(0x30, handle), d.cmd(0x33, handle)], [1, 0, 119])
    cause, value = [(r.a0, r.a2) for r in since(d, start) if r.kind == "callback"][0]
    d.check("cause and address", (cause, 0 <= value - at < 0x1000), (0x35, True))
    finish(d, handle)


@new_scenario(versions=BOTH)
def voice_that_goes_back(d):
    """It is started again in its half by another module: no cause, and the file plays to its end."""
    setup(d, 2)
    errors(d)
    handle = play(d, "middle")
    d.ticks(75)
    d.sim.call("libsd", 9, 0x2040, base(d) + HEADER)
    d.sim.call("libsd", 7, 0x1500, 1)
    d.ticks(4)
    d.check("goes on", d.cmd(0x4F, handle), 1)
    finish(d, handle)
    d.check("causes", causes(d), [])


@new_scenario(versions=BOTH)
def short_pair_behind_a_pair_in_half_0(d):
    """The present pair is started again and goes round in its two halves, with no more pieces."""
    setup(d, 4)
    errors(d)
    handle = play(d, "long", "long2")
    d.ticks(80)
    play(d, "short", "short", behind=handle, what="queued")
    d.ticks(100)
    start = mark(d)
    d.check("started again", key_ons(d), [3, 3])
    d.ticks(1500)
    d.check("no more pieces", (pieces(d, start), causes(d)), ([], []))
    d.check("still there", [d.cmd(0x4F, handle), d.cmd(0x30, handle)], [1, 1])
    d.cmd(0x2F, handle)
    finish(d, handle)


@new_scenario(versions=BOTH, options={"crc_to_end": 1})
def marks_do_not_end_a_file(d):
    """Blocks in the first and in the second channel that take the voice back."""
    setup(d, 5)
    errors(d)
    for piece in (0, 1):
        contents = with_marks(old.vpk(30000, 2), [((4 + piece) * (H // 16) + 128, 3)], SECTOR)
        _, reported = run_until_the_end(d, [contents])
        d.check(f"channel {piece}", [cause for cause, _ in reported if cause != 0x36], [])


@new_scenario(versions=ONLY)
def very_short_vpk_without_a_cause(d):
    setup(d, 2)
    errors(d)
    for channels in (1, 2):
        for size in (16, 48, 64):
            at = d.sim.alloc(6 * H)
            d.sim.write(at, old.vpk(size, channels))
            start, begin = mark(d), d.sim.tick
            finish(d, play(d, at, flags=IN_IOP), 200)
            ended = d.sim.tick
            d.check(f"{size} bytes, {channels}", causes(d, start), [])
            d.check("ticks", ended - begin > 120, size < 64)
            d.sim.free(at)


@new_scenario(versions=BOTH)
def vpk_in_a_queue_not_loaded_ahead(d):
    """It takes over the voice of the VAG before it."""
    setup(d, 6)
    errors(d)
    handle = play(d, "short", flags=PRELOAD_NOT)
    play(d, "vpk short", behind=handle, what="queued", flags=PRELOAD_NOT)
    finish(d, handle)
    d.check("voices", (d.cmd(0x42, 0), d.cmd(0x42, 1)), (0, 0))
    d.check("causes", causes(d), [])


@new_scenario(versions=BOTH, skip=("callback",))
def commands_to_a_stream_behind_which_is_no_file(d):
    """What is no file resets the stream before it ends in the next tick."""
    setup(d, 8)
    errors(d)
    for flags in (0, CUED, OWN_VOLUME):
        for words in ([0x13], [0x14], [0x1B, 500, 20], [0x20, 300], [0x4F], [0x30], [0x63, -1, 300, 40]):
            handle = play(d, "long", flags=flags)
            d.ticks(40)
            start = mark(d)
            play(d, "junk", behind=handle, what="queued", flags=flags & OWN_VOLUME)
            for _ in range(3000):
                if causes(d, start):
                    break
                d.run(1e-4)
            d.check("cause", causes(d, start), [(0x45, FILES["junk"][0])])
            result = d.cmd(words[0], handle, *words[1:])
            d.check(f"{flags:x} {words[0]:x}", result if words[0] in (0x4F, 0x30) else None,
                    {0x4F: 0, 0x30: 2 if flags & CUED else 1}.get(words[0]))
            d.ticks(4)
            d.check("ended", d.cmd(0x4F, handle), -1)
            d.ticks(12)
