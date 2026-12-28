# SPDX-License-Identifier: MIT
"""What versions 3.0.0 and 3.0.1 do otherwise than 2.9.13: duckers, channel volumes, the writes of a tone, tone sounds and stops by
channel (sections "3.0.0" and "3.0.1" of docs/spec/20-voices.md and 30-sounds.md)."""
from grains import bank, child, play, sound, tone, wait
from harness import scenario
import sc_sounds as sounds

BOTH = ("3.0.0", "3.0.1")
FULL = 0x1FFE


def left(d, voice=0):
    return d.voice(voice)["volume_left"]


def two(d):
    """A bank with a sound for channel 0 and one for channel 1, and a ducker that turns 0 down to a quarter while 1 is heard."""
    b = d.bank(bank(sound([tone(), wait()], channel=0), sound([tone(), wait()], channel=1)))
    d.cmd(0x60, 0, 1, 1, 0x4000, 0x10000, 0x10000, 0)
    return b


@scenario(versions=BOTH)
def a_paused_sound_triggers(d):
    d.start()
    b = two(d)
    play(d, b, 0)
    h = play(d, b, 1)
    d.ticks(4)
    d.cmd(0x13, h)
    d.ticks(200)
    d.check("turned down", left(d), FULL // 16)
    d.cmd(0x15, h)
    d.ticks(200)
    d.check("and back", left(d), FULL)


@scenario(versions=BOTH)
def duckers_rest_without_voices(d):
    """While no voice at all is taken no ducker moves, so a sound that starts later begins quietly."""
    d.start()
    b = two(d)
    h = play(d, b, 1)
    d.ticks(200)
    d.cmd(0x15, h)
    d.ticks(4)
    d.check("silence", d.playing(), [])
    d.ticks(400)
    play(d, b, 0)
    d.ticks(1)
    d.check("quiet still", left(d) < FULL // 4, True)
    d.ticks(200)
    d.check("and back", left(d), FULL)


@scenario(versions=BOTH)
def paused_sounds_are_not_written(d):
    """Neither by a ducker nor by 0x09. The volume counts when the sound goes on."""
    d.start()
    b = two(d)
    a = play(d, b, 0)
    d.ticks(4)
    d.cmd(0x13, a)
    since = d.sim.time + 1e-6
    d.cmd(9, 0, 0x200)
    h = play(d, b, 1)
    d.ticks(200)
    written = [(r.register, r.where) for r in d.sim.trace("set_param") if r.time >= since and r.where == 0]
    d.check("nothing", written, [])
    d.cmd(0x14, a)
    d.check("goes on", left(d), FULL // 64)
    d.cmd(0x15, h)


@scenario(versions=BOTH)
def a_channel_volume_that_is_no_change_is_written(d):
    d.start()
    b = d.bank(bank(sound([tone(), wait()])))
    play(d, b, 0)
    d.ticks(4)
    since = d.sim.time + 1e-6
    d.cmd(9, 0, 0x400)
    d.check("writes", [(r.register, r.value) for r in d.sim.trace("set_param") if r.time >= since], [("VOLL", FULL), ("VOLR", FULL)])
    d.check("channel 15", d.cmd(0x0A, 15), 0x400)


@scenario(versions=BOTH)
def writes_of_a_tone(d):
    """The voice is silenced when it is taken; 3.0.0 alone writes LSAX."""
    d.start()
    b = d.bank(bank(sound([tone(), wait()])))
    since = d.sim.time + 1e-6
    play(d, b, 0)
    names = [r.register for r in d.sim.trace("set_param", "set_switch", "set_addr") if r.time >= since]
    loop = ["LSAX"] if d.version == "3.0.0" else []
    d.check("writes", names[:12 + len(loop)], ["VOLL", "VOLR", "NON", "VOLL", "VOLR", "VMIXL", "VMIXR", "NON", "PITCH", *loop, "SSA", "ADSR1", "ADSR2"])
    d.check("LSAX", [r.value for r in d.sim.trace("set_addr") if r.register == "LSAX"], [0x5000] * len(loop))


@scenario(versions=BOTH)
def a_family_on_the_channels_that_are_stopped(d):
    """0x61 passes over a child that has gone with its parent."""
    d.start()
    b = d.bank(bank(sound([tone(), child(1, delay=2), wait()]), sound([tone(), wait()])))
    h = play(d, b, 0)
    d.ticks(4)
    d.check("both", d.playing(), [0, 1])
    d.cmd(0x61, 1)
    d.check("stopped", d.cmd(0x19, h), 0)
    d.ticks(3)
    d.check("silence", d.playing(), [])


@scenario(versions=BOTH)
def which_records_of_a_music_bank_play(d):
    """3.0.1 plays tone sounds, 3.0.0 does not."""
    d.start()
    b = d.bank(sounds.tone_bank([(k, 0, 60, 0) for k in (1, 2, 3)], [sounds.tone()]))
    tones = d.version == "3.0.1"
    d.check("handles", [sounds.start(d, b, i) & 0xFFFFFFFF for i in range(3)], [0x80000002, 0x80010002, 0x80020002] if tones else [0] * 3)
    sounds.catch_errors(d)
    for handle in (0x80300001, 0x83000001, 0x86000001):
        d.cmd(0x15, handle)
    d.check("errors", [(r.a0, r.a1) for r in d.sim.trace("callback")], [(101, 0x80300001)] * tones)


@scenario(versions=BOTH)
def a_ducker_at_rest_writes_nothing(d):
    """Not while it is not triggered, nor when it has come to its level, nor when it is back."""
    d.start()
    b = two(d)
    d.cmd(0x60, 0, 1, 1, 0x4000, 0, 0, 0)

    def written(ticks):
        start = len(d.sim.trace())
        d.ticks(ticks)
        return [r.value for r in d.sim.trace()[start:] if r.register == "VOLL" and r.where == 0]
    play(d, b, 0)
    d.ticks(4)
    d.check("not triggered", written(40), [])
    h = play(d, b, 1)
    d.check("goes down", written(8), [FULL // 16])
    d.check("at its level", written(40), [])
    d.cmd(0x15, h)
    d.check("comes back", written(100), [FULL])
    d.check("is back", written(40), [])
