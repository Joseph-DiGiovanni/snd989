# SPDX-License-Identifier: MIT
"""What only version 2.6.8 does: the sections "2.6.8" of 10-module.md and 20-voices.md. What it has in common with 2.8.2 is in
sc_commands.py; for sounds and streams see the other files."""
import functools

import grains
import harness
import sc_streams as streams
from sc_midi import bank, end, on
from sc_reverb import mark, what
from sc_commands import catch_errors, errors, export

scenario = functools.partial(harness.scenario, versions=("2.6.8",))
SET_REGISTER = 0x80000001


@scenario(iso=streams.disc)
def reads_are_told_by_commands(d):
    """The error goes to the main processor's software register 9, and after it the state to register 8. The packet's address is not
    used."""
    d.start()
    d.sim.ee[d.packet:d.packet + 32] = b"\xAA" * 32
    d.cmd(0x2A, 1, 0x2000, 1, 1)
    d.check("nothing yet", len(d.sim.trace("sif_command")), 0)
    d.cmd(0x38, 1100, 4, harness.EE_DATA)
    d.cmd(0x36, 1)
    sent = [(r.command, r.size, r.ee, r.more, r.data.hex()) for r in d.sim.trace("sif_command")]
    d.check("sent", sent, [(SET_REGISTER, 24, 0, 0, "0900000000000000"), (SET_REGISTER, 24, 0, 0, "0800000000000000")])
    d.check("status", d.status(), (0, 0))
    d.check("packet", bytes(d.sim.ee[d.packet:d.packet + 32]), b"\xAA" * 32)


@scenario()
def digital_output_leaves_the_mixer(d):
    d.start()
    for flags in (0, 0), (0, 1), (1, 0), (1, 1), (2, 1):
        since = mark(d)
        d.cmd(0x0D, *flags)
        d.check(f"{flags}", what(d, since), [])


@scenario()
def first_voice_reserved(d):
    """Voice 0 is in state 2 when it is reserved, the others in state 3. It is given back like the others."""
    d.start()
    d.check("reserved", [d.cmd(0x44, 2, 5) for _ in range(3)], [0, 1, 2])
    d.check("states", [export(d, 69, n) for n in range(4)], [2, 3, 3, 0])
    for n in range(3):
        d.cmd(0x45, n)
    d.check("free", [export(d, 69, n) for n in range(4)], [0] * 4)


def written(d, since):
    return [(n, v) for n, v in what(d, since) if n[:3] in ("VOL", "PIT")]


@scenario()
def paused_effect_is_written(d):
    """What is set in a pause goes to the voices at once, so that the sound can be heard again."""
    d.start()
    h = d.cmd(0x11, d.bank(grains.bank(grains.sound([grains.tone(), grains.wait()]))), 0, 1024, 0, 0, 0)
    d.ticks(3)
    d.cmd(0x13, h)
    for name, words, wanted in (
            ("volume", (0x1B, h, 500, 30), [("VOLL[0]", 968), ("VOLR[0]", 2905)]), ("note", (0x1E, h, 70 * 128), [("PITCH[0]", 7298)]),
            ("bend", (0x1F, h, 2000), [("PITCH[0]", 7348)]), ("modifier", (0x20, h, 100), [("PITCH[0]", 7687)]),
            ("channel", (9, 0, 700), [("VOLL[0]", 452), ("VOLR[0]", 1357)]),
            ("continued", (0x14, h), [("VOLL[0]", 452), ("VOLR[0]", 1357), ("PITCH[0]", 4314)])):
        since = mark(d)
        d.cmd(*words)
        d.check(name, written(d, since), wanted)


@scenario()
def paused_music_is_written(d):
    d.start()
    h = d.cmd(0x11, d.bank(bank([on(0) + on(300) + end()])), 0, 1024, 0, 0, 0)
    d.ticks(3)
    d.cmd(0x13, h)
    for name, words, wanted in (("volume", (0x1B, h, 500, 30), [("VOLL[0]", 372), ("VOLR[0]", 1116)]),
                                ("modifier", (0x20, h, 100), [("PITCH[0]", 4285)]), ("channel", (9, 0, 700), []),
                                ("continued", (0x14, h), [("VOLL[0]", 372), ("VOLR[0]", 1116), ("PITCH[0]", 4285)])):
        since = mark(d)
        d.cmd(*words)
        d.check(name, written(d, since), wanted)


@scenario()
def memory_of_size_0(d):
    """0x47 gives the place that a piece would get, and takes nothing. 0x49 does so for a size of 0 without an error."""
    d.start()
    catch_errors(d)
    free = d.cmd(0x4A)
    d.check("place", (d.cmd(0x47, 0), d.cmd(0x47, 0), d.cmd(0x4A) == free), (0x5040, 0x5040, True))
    d.check("a piece", d.cmd(0x47, 64), 0x5040)
    d.cmd(0x49, 0x5040, 0)
    d.check("still taken", free - d.cmd(0x4A), 64)
    d.cmd(0x49, 0x5040, 64)
    d.check("given back", d.cmd(0x4A) == free, True)
    errors(d, "no errors")


@scenario()
def registers_of_music_are_not_checked(d):
    """0x29 for no music does nothing, whatever the register, and tells nothing."""
    d.start()
    catch_errors(d)
    for number in 15, 16, -1:
        d.cmd(0x29, 0, number, 5)
    errors(d, "no errors")
