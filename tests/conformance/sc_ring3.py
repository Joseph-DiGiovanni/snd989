# SPDX-License-Identifier: MIT
"""The ring of samples in versions 3.1.3 to 3.1.7 (docs/spec/80-ring.md, the sections at its end)."""
from harness import scenario
from sc_ring import CHANNEL, SIZE, SLOT, VOICE, open_ring, open_voices, start_pcm, start_voices
from sc_streams import call, errors
from sc_streams3 import LAST, NEW, causes, mark, since, writes

SINCE_300 = ("3.0.0", "3.0.1", *NEW)
SINCE_2913 = ("2.9.13", *SINCE_300)


def new_scenario(**options):
    return scenario(**{"versions": NEW, **options})


def level(volume, pan):
    """BVOLL and BVOLR for a pan from 270 through 0 to 90, the channel's volume being 1024: nothing is squared."""
    a, i = 258 * (volume * 127 >> 10), (pan + 90) % 360
    if i == 180:
        return 0, a
    assert i < 180
    return a * (16383 if i <= 90 else 182 * (180 - i)) // 16383, a * (182 * i if i < 90 else 16383) // 16383


@new_scenario(versions=SINCE_2913)
def ring_opened_twice(d):
    """The second 0x3B is refused, and the first ring plays on."""
    d.start()
    errors(d)
    ring = open_ring(d)
    start_pcm(d, ring)
    d.check("again", d.cmd(0x3B, 0x1000, 0, 1024, 0, CHANNEL, 2), 0)
    d.check("cause", causes(d), [(0x70, 0)])
    d.ticks(4)
    d.check("position", (d.cmd(0x40) & 0xFFFFFF) - ring)
    d.cmd(0x3C)
    d.check("after closing", d.cmd(0x3B, 0x1000, 0, 1024, 0, CHANNEL, 2) != 0, True)
    d.cmd(0x3C)
    d.cmd(0x3C)
    d.check("no other cause", len(causes(d)), 1)


@new_scenario(versions=SINCE_2913)
def ring_refused(d):
    """After a refusal for want of voices or sound memory the ring counts as open until 0x3C."""
    d.start()
    errors(d)
    free = d.cmd(0x4A)

    def opens(name, expected):
        d.check(name, d.cmd(0x3B, 0x1000, 0, 0x400, 0, CHANNEL, 2) != 0, expected)
        if expected:
            d.cmd(0x3C)
    d.check("size 6", d.cmd(0x3B, 6, 0, 0x400, 0, CHANNEL, 2), 0)
    d.check("no IOP memory", d.cmd(0x3B, 0x400000, 0, 0x400, 0, CHANNEL, 2), 0)
    d.check("causes", causes(d), [(0x1E, 0), (0x1F, 0x400000)])
    opens("then it can be opened", True)
    before = mark(d)
    d.check("no sound memory", d.cmd(0x3B, 0x40000, 0, 0x400, 0, CHANNEL, VOICE), 0)
    opens("not at once", False)
    d.check("causes then", causes(d, before)[-2:], [(0x67, 0x200000), (0x70, 0)])
    d.cmd(0x3C)
    opens("after 0x3C", True)
    before = mark(d)
    d.cmd(0x4E, CHANNEL, 5, 5)
    d.check("one voice", d.cmd(0x3B, SLOT, 0, 0x400, 0, CHANNEL, VOICE), 0)
    opens("nor now", False)
    d.check("causes at last", causes(d, before), [(0x68, 0), (0x70, 0)])
    d.cmd(0x3C)
    d.check("nothing is kept", (d.cmd(0x4A), d.cmd(0x42, 0), d.cmd(0x42, 1)), (free, 0, 0))


@new_scenario()
def ring_volumes(d):
    """In a straight line from the volume to the register; the channel's volume alone is squared."""
    d.start()
    ring = open_ring(d, 0x1000)
    start_pcm(d, ring, size=0x1000)
    for volume, pan in ((1024, 0), (512, 90), (512, 0), (341, 45), (700, 270), (100, 330), (7, 0)):
        start = mark(d)
        d.cmd(0x58, volume, pan)
        d.check(f"{volume} at {pan}", tuple(w[2] for w in writes(d, start, "BVOLL", "BVOLR")), level(volume, pan))
    d.cmd(0x58, 1024, 0)
    start = mark(d)
    d.cmd(0x09, CHANNEL, 512)
    d.check("channel at 512", tuple(w[2] for w in writes(d, start, "BVOLL", "BVOLR")), (32766 // 4,) * 2)
    d.cmd(0x3C)


def ring_on_a_core(first, last, free_core):
    def run(d):
        """The core whose block input is used, by the voices that the volume channel may use."""
        d.start()
        d.cmd(0x4E, CHANNEL, first, last)
        core = free_core if d.version >= LAST else 0
        ring = open_ring(d)
        start = mark(d)
        start_pcm(d, ring)
        d.ticks(2)
        d.check("core", [w[:2] for w in writes(d, start, "BVOLL", "BVOLR", "MMIX")],
                [("BVOLL", core), ("BVOLR", core), ("MMIX", core)])
        d.check("the other channel is free", call(d, 88), 1 - core)
        d.cmd(0x3C)
        d.check("then both are", call(d, 88), core)
    return run


for _first, _last, _core in ((0, 23, 0), (24, 47, 1), (0, 47, 0), (20, 30, 0)):
    new_scenario(name=f"ring for voices {_first} to {_last}", versions=SINCE_2913)(ring_on_a_core(_first, _last, _core))


@new_scenario(versions=(LAST,))
def ring_waits_for_its_channel(d):
    """With voices of core 1 it takes channel 1 only, holds what else it gets while it waits, and gives it back."""
    d.start()
    d.cmd(0x4E, CHANNEL, 24, 47)
    d.check("both taken", [call(d, 88), call(d, 88)], [0, 1])
    opening = d.sim.rpc_start(0x123456, 0x3B, [SIZE, 0, 1024, 0, CHANNEL, 2], 12)
    d.ticks(3)
    call(d, 89, 0)
    d.ticks(3)
    d.check("not with channel 0", d.sim.rpc_poll(opening) is None, True)
    d.check("which it holds", call(d, 88), -1)
    call(d, 89, 1)
    d.ticks(3)
    d.check("open", d.sim.rpc_poll(opening) is not None, True)
    d.check("cleared by channel", [r.channel for r in since(d) if r.kind == "block_trans"], [1])
    d.check("the other is free", call(d, 88), 0)
    d.cmd(0x3C)


@new_scenario(versions=SINCE_2913)
def ring_voices_wait_for_any_channel(d):
    """In voice mode either channel will do."""
    d.start()
    d.cmd(0x4E, CHANNEL, 24, 47)
    d.check("both taken", [call(d, 88), call(d, 88)], [0, 1])
    opening = d.sim.rpc_start(0x123456, 0x3B, [SLOT, 0, 1024, 0, CHANNEL, VOICE], 12)
    d.ticks(3)
    d.check("waits", d.sim.rpc_poll(opening) is None, True)
    call(d, 89, 0)
    d.ticks(3)
    d.check("open", d.sim.rpc_poll(opening) is not None, True)
    d.cmd(0x3C)
    d.ticks(2)


@new_scenario(versions=(LAST,))
def ring_sleeps_while_it_waits(d):
    """3.3 ms between two looks at the channels."""
    d.start()
    d.check("both taken", [call(d, 88), call(d, 88)], [0, 1])
    begin = d.sim.time
    opening = d.sim.rpc_start(0x123456, 0x3B, [SIZE, 0, 1024, 0, CHANNEL, 2], 12)
    d.sim.run(0.0005)
    call(d, 89, 0)
    while d.sim.rpc_poll(opening) is None:
        d.sim.run(0.0001)
    d.check("answer after 3.3 ms", 3.2 < 1000 * (d.sim.time - begin) < 3.7, True)
    d.cmd(0x3C)


@new_scenario(versions=SINCE_300)
def ring_voices_are_cleared(d):
    """When they are taken, before anything is played."""
    d.start()
    start = mark(d)
    open_ring(d, SLOT, format=VOICE)
    d.check("written", writes(d, start, "VOLL", "VOLR", "NON"),
            [(name, 0 if name == "NON" else voice, 0) for voice in (0, 1) for name in ("VOLL", "VOLR", "NON")])
    d.cmd(0x3C)


@new_scenario()
def ring_voices_in_mono(d):
    """Output mode 1 with two channels: 3.1.7 plays both in the middle at half the level, but a change of volume mutes the
    right side of the first voice."""
    d.start()
    d.cmd(0x0B, 1)
    ring = open_voices(d)
    start = mark(d)
    start_voices(d, ring)
    full, half = 0x3FFF, 0x1FFF
    volumes = [(v, x) for v, x in (("VOLL", 0), ("VOLR", 0), ("VOLL", 1), ("VOLR", 1))]
    wanted = (half,) * 4 if d.version >= LAST else (full, 0, 0, full)
    d.check("at the start", writes(d, start, "VOLL", "VOLR"), [(*v, x) for v, x in zip(volumes, wanted)])
    a = 258 * 63
    wanted = (a >> 2,) * 4 if d.version >= LAST else (a >> 1, 0, 0, a >> 1)
    for command, words in ((0x58, (512, 90)), (0x09, (CHANNEL, 1024))):
        d.cmd(command, *words)
        d.check(f"after {command:#x}", [d.sim.voice(n)[i] for n in (0, 1) for i in (1, 2)],
                [wanted[0], 0, wanted[2], wanted[3]])
    d.ticks(4)
    d.cmd(0x3C)
    d.ticks(2)


@new_scenario()
def ring_voices_and_the_mode(d):
    """Stereo again: the first voice left, the second right."""
    d.start()
    ring = open_voices(d)
    start_voices(d, ring)
    d.cmd(0x58, 512, 0)
    a = 258 * 63 >> 1
    d.check("volumes", [d.sim.voice(n)[i] for n in (0, 1) for i in (1, 2)], [a, 0, 0, a])
    start_voices(d, ring, 1)
    d.check("one channel", (d.sim.voice(0).volume_left, d.sim.voice(0).volume_right), (a, a))
    d.cmd(0x3C)
    d.ticks(2)
