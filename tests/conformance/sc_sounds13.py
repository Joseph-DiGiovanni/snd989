# SPDX-License-Identifier: MIT
"""What 2.9.13 does and no other version (the sections "2.9.13" of 20-voices.md, 30-sounds.md, 40-banks.md and
60-blocks.md). What it has in common with those from 3.1.3 on is in sc_sounds3.py and sc_grains3.py."""
import harness
import makebank
from grains import *  # noqa: F403
from sc_banks3 import export
from sc_grains3 import begin, branch, errors, errors_so_far, key_ons, level, levels, mono, scenario, writes
from sc_sounds3 import LIMITED, OLDEST, QUIETEST, start, states

ONLY = ("2.9.13",)
RELEASED = [release_part(), tone(ONE_SHOT, volume=50)]


@scenario(("2.9.13", "3.0.0", "3.0.1"))
def the_release_part_of_one_that_gives_way(d):
    """It is played as after a stop, with its tones and children, and until it is over the sound counts for the limit."""
    d.start()
    b = d.bank(limited(bank(sound([tone(), wait(), release_part(), tone(ONE_SHOT, volume=50), child(1)], flags=LIMITED | OLDEST),
                            sound([tone(ONE_SHOT, volume=20), wait()])), [1]))
    t = d.sim.tick
    first = start(d, b)
    d.ticks(3)
    second = start(d, b)
    d.ticks(5)
    d.check("handles", states(d, [first, second]), [1, 1])
    d.check("key ons", [len(v) for _, v in key_ons(d, t)], [1, 2])
    third = start(d, b)
    d.ticks(2)
    d.check("the oldest is the one that has been stopped", states(d, [first, second, third]), [1, 1, 1])
    d.ticks(400)
    d.check("later", (states(d, [first, second, third]), d.playing()))
    d.cmd(0x18)
    d.ticks(2)
    d.check("nothing", d.playing(), [])


@scenario(("2.9.13", "3.0.0", "3.0.1"))
def the_quietest_gives_way_with_its_release(d):
    """As the banks of the disc have it: flags 0x18 and a release part."""
    d.start()
    b = d.bank(limited(bank(sound([tone(), wait(), *RELEASED], flags=LIMITED | QUIETEST)), [3]))
    hs = [start(d, b, 0, v) for v in (500, 300, 400)]
    d.ticks(2)
    d.check("refused", start(d, b, 0, 300), 0)
    hs.append(start(d, b, 0, 301))
    d.ticks(2)
    d.check("handles", states(d, hs), [1, 1, 1, 1])
    d.check("playing", len(d.playing()), 4)
    d.check("full of one that ends", start(d, b, 0, 1024) != 0, True)
    d.ticks(2)
    d.check("handles", states(d, hs))
    d.ticks(400)
    d.check("later", states(d, hs))


@scenario(("2.9.13", "3.0.0", "3.0.1"))
def a_family_stopped_by_channel(d):
    """0x61 takes the sounds behind the one it stops along; one in the middle takes only those behind it."""
    d.start()
    b = d.bank(bank(sound([tone(volume=30), child(1), wait()]), sound([tone(), child(2), wait()], channel=2), sound([tone(), wait()], channel=4),
                    sound([tone(), wait()], channel=5)))
    other = play(d, b, 3)
    for mask, left in (1 << 2, 1), (1, 0):
        h = play(d, b, 0)
        d.ticks(3)
        d.cmd(0x61, mask)
        d.ticks(2)
        d.check(f"mask {mask}", (states(d, [h, other]), len(d.playing())), ([left, 1], 1 + left))
        d.cmd(0x15, h)
        d.ticks(2)


@scenario(ONLY)
def a_channel_volume_that_is_no_change(d):
    """Command 0x09 with the volume the channel has, after it has been brought into range, writes nothing."""
    d.start()
    b = d.bank(bank(sound([tone(), wait()], channel=3)))
    play(d, b, 0)
    d.ticks(2)
    seen = len(d.sim.trace())
    for channel, volume in (3, 1024), (3, 5000), (16, 1024), (3, 1000), (3, 1000), (16, 0), (16, -5):
        d.cmd(0x09, channel, volume)
    d.check("writes", [r.register for r in d.sim.trace()[seen:] if r.kind == "set_param"], ["VOLL", "VOLR", "MVOLL", "MVOLR"])


@scenario(("2.9.13", "3.1.4p24"))
def a_load_looks_for_a_channel_every_33_ms(d):
    """It does not get the channel as soon as it is given back."""
    d.start()
    at = d.ee_data(bank(sound([tone()])))
    d.check("channels", [export(d, 88) for _ in range(2)], [0, 1])
    call = d.sim.rpc_start(harness.LOADS, 0x57, [at], 4)
    d.ticks(20)
    export(d, 89, 1)
    before = d.sim.time
    d.sim.rpc_result(call)
    d.check("later", 0.005 < d.sim.time - before < 0.034, True)
    export(d, 89, 0)


@scenario(("2.9.13", "3.0.0", "3.0.1"))
def a_branch_and_the_limit_of_a_family(d):
    """The one that gives way to a sound that goes over to its record is stopped with all behind it."""
    mono(d)
    data = limited(bank(sound([tone(volume=20), branch(2, delay=6), wait()]), sound([tone(volume=30), wait()]),
                        sound([tone(volume=40), child(1), wait(), *RELEASED], flags=LIMITED | OLDEST)), [0, 0, 1])
    b = d.bank(data)
    old = play(d, b, 2)
    d.ticks(2)
    new = play(d, b, 0)
    d.ticks(9)
    d.check("handles", states(d, [old, new]), [1, 1])
    d.check("levels", sorted(x for _, x in levels(d)), sorted([level(1024, 127, 50), level(1024, 127, 40), level(1024, 127, 30)]))


@scenario(("2.9.13", "3.0.0", "3.0.1"))
def children_as_loud_as_a_word_says(d):
    """The volume of a child is at most 127 and never below 0, whatever the grain has."""
    mono(d)
    for volume, base in (300, 127), (-6, 0), (127, 127), (64, 64):
        b, h = begin(d, sound([child(1, volume=volume), wait()]), sound([tone(), wait()]))
        d.ticks(2)
        d.check(f"{volume}", [x for _, x in levels(d)], [level(1024, base, 127)])
        d.cmd(0x18)
        d.ticks(2)


@scenario(ONLY)
def a_load_from_iop_memory_without_sound_memory(d):
    """0x59 says that it has failed, and leaves nothing behind. Later versions do not return then."""
    d.start()
    errors(d)
    data = makebank.block_bank([makebank.sound([wait()])], [makebank.adpcm([4000, -4000] * 14336)])
    at = d.sim.alloc(len(data))
    d.sim.write(at, data)
    d.cmd(0x47, d.cmd(0x4B) - 0x400)
    free = d.sim.call("sysmem", 8)
    d.check("result", (d.load(0x59, at), d.cmd(0x52)), (0, 0x103))
    d.check("errors", [code for code, _ in errors_so_far(d)], [0x20, 0x1A, 0x12])
    d.check("memory", (d.sim.call("sysmem", 8) - free, d.cmd(0x4A)), (0, 0x400))


@scenario(("2.9.13", "3.0.0", "3.0.1"))
def stopped_twice_by_channel(d):
    """A sound behind the one that 0x61 stops, with its channel and a release voice, and in the list after it: its release
    part runs twice. One started with the first grains of the other stands before it, and is stopped once."""
    d.start()
    for delay, voices in (0, [2]), (2, [3]):
        b = d.bank(bank(sound([tone(volume=30), child(1, delay=delay), wait()]), sound([tone(), wait(), release_part(), tone(ONE_SHOT, volume=40)])))
        t = d.sim.tick
        play(d, b, 0)
        d.ticks(5)
        d.cmd(0x61, 1)
        d.ticks(4)
        d.check(f"{delay}: release", key_ons(d, t)[-1][1], voices)
        d.cmd(0x18)
        d.ticks(3)


@scenario(("2.9.13", "3.0.0", "3.0.1"))
def volume_after_a_branch(d):
    """Before the next tone it is not limited to 127: a ramp starts from there, and the same volume again is a change,
    which children hear."""
    mono(d)
    b = d.bank(bank(sound([branch(1, delay=2)], volume=43), sound([tone(), wait()], volume=122),
                    sound([child(3), branch(4, delay=2)], volume=60), sound([tone(), wait()]), sound([wait()], volume=122)))
    for again, wanted in (False, [16383, 13904, 11629, 9557]), (True, [16383, 14384, 12515, 10776]):
        h = play(d, b, 0, volume=1853)
        d.ticks(3)
        t = d.sim.tick
        if again:
            d.cmd(0x1B, h, 1853, KEEP_PAN)
        d.cmd(0x22, h, 0, 45, 2)
        d.ticks(6)
        d.check(f"ramp, {again}", [v for _, _, v in writes(d, t, "VOLL") if v][:4], wanted)
        d.cmd(0x18)
        d.ticks(3)
    for volume, base in (1024, 60), (1074, 60), (1075, 122):        # 1075 x 122 is the first above 127
        h = play(d, b, 2, volume=volume)
        d.ticks(5)
        d.cmd(0x1B, h, volume, KEEP_PAN)
        d.check(f"child, {volume}", [x for _, x in levels(d)], [level(volume * base // 127, 127, 127)])
        d.cmd(0x18)
        d.ticks(3)
