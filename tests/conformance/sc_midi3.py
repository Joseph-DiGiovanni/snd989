# SPDX-License-Identifier: MIT
"""What is left of music and tone sounds from 2.9.13 on in builds without music (50-midi.md, "2.9.13")."""
import makebank as mb
from grains import bank, play, sound, tone, wait
from sc_grains3 import FROM_13, NEW, errors, errors_so_far, scenario


def music(records=None, **more):
    """A music bank with sequences, or with `records` and without them."""
    events = mb.track((0, mb.note_on(0, 60)), (4800, mb.end()))
    return mb.music_bank([mb.program([mb.tone()])], None if records else [events], records, **more)


def version_1(data):
    """The same with version 1 in the group block, which those of the older games have."""
    at = data.find(b"MMID") + 4
    return data[:at] + b"\1" + data[at + 1:]


@scenario(FROM_13, music=False)
def music_banks_load(d):
    """Without sequences they do. With them 2.9.13 loads the banks of the older games; 3.1.3 refuses the whole bank if the group is of version 1, as those of the older
    games are; the later ones report error 130 for any and load the bank without them."""
    d.start()
    errors(d)
    later = [130] if d.version >= "3.1.4" else []
    for source in "ee", "iop":
        for name, data, loads, codes in (("records", music(tone_records()), True, []), ("group 1", version_1(music()), d.version != "3.1.3", [121, 19] if d.version == "3.1.3" else later),
                                         ("group 2", music(), True, later)):
            b = d.bank(data, source, link=False)
            d.check(f"{name} from {source}", (b != 0, [c for c, _ in errors_so_far(d)]), (loads, codes))
            if b:
                d.cmd(6, b)
                d.check("unloaded", errors_so_far(d), [])
    b = d.bank(bank(sound([tone(), wait()])))
    play(d, b, 0)
    d.ticks()
    d.check("a block bank plays afterwards", d.playing(), [0])


@scenario(NEW, music=False)
def sequence_commands_are_gone(d):
    """4 and 5 give 0 and read nothing; 7 does nothing."""
    d.start()
    errors(d)
    d.cmd(0x19, -1)
    errors_so_far(d)
    before = len(d.sim.trace())
    d.check("results", [d.cmd(4, 0, b"cdrom0:\\MUSIC.BNK;1\0"), d.cmd(5, 1000, 0), d.load(4, 0, b"cdrom0:\\MUSIC.BNK;1\0"), d.load(5, 1000, 0)], [0] * 4)
    d.cmd(7, 0x12345678)
    d.check("nothing", [r.kind for r in d.sim.trace()[before:] if r.kind not in ("rpc_call", "rpc_reply", "sif_dma")], [])


def tone_records():
    return [mb.tone_record(0, 64, 5, kind=1), mb.tone_record(0, 1, 127, kind=2), mb.tone_record(0, 127, 1, kind=3),
            mb.music_record(4, "NONE"), mb.music_record(4, "NONE", repeat=1), mb.music_record(5, "NONE")]


@scenario(FROM_13, music=False)
def records_answer_but_do_not_play(d):
    """A music bank from the IOP's memory, 0x59, still loads. 0x1A and 0x1C answer for its records; starting one gives 0."""
    d.start()
    errors(d)
    b = d.bank(music(tone_records()), "iop")
    d.check("loaded", b != 0, True)
    d.check("loops", [d.cmd(0x1A, b, i) for i in range(-1, 7)], [0, 0, 0, 1, 1, 0, 1, 0])
    d.check("note", [d.cmd(0x1C, b, i) for i in range(-1, 7)], [0, 8197, 255, 16257, 0, 0, 0, 0])
    errors_so_far(d)
    d.check("starts", [d.cmd(0x11, b, i, 1024, 0, 0, 0) for i in range(-1, 7)], [0] * 8)
    d.check("starts from a packet", d.cmd(0x5C, b, 0, 1024, 0, 0, 0, 0, 0, 0, 0, 3), 0)
    d.check("the first of block banks", d.cmd(0x11, -1, 0, 1024, 0, 0, 0), 0)
    d.ticks(5)
    d.check("nothing", (errors_so_far(d), d.playing()), ([], []))
    d.cmd(6, b)
    d.ticks(2)


@scenario(FROM_13, music=False)
def sequences_do_not_play(d):
    """Also when they are loaded: records of kind 4 and 5 give 0 without an error."""
    d.start()
    errors(d)
    b = d.bank(music())
    d.check("loaded", b != 0, True)
    errors_so_far(d)
    d.check("start", d.cmd(0x11, b, 0, 1024, 0, 0, 0), 0)
    d.ticks(5)
    d.check("nothing", (errors_so_far(d), d.playing()), ([], []))
    d.cmd(6, b)
    d.check("unloaded", errors_so_far(d), [])


@scenario(FROM_13, music=False)
def registers_of_music_are_gone(d):
    """0x28 gives 0 and 0x29 does nothing, without an error for any number; 0x5D to 0x5F know block sounds only."""
    d.start()
    errors(d)
    h = play(d, d.bank(bank(sound([tone(), wait()]))), 0)
    for handle in h, 0x82000001, 0, -1:
        d.cmd(0x19, h)
        d.cmd(0x29, handle, 3, 5)
        d.cmd(0x29, handle, 99, 5)
        d.check("0x28", [d.cmd(0x28, handle, n) for n in (0, 3, 99)], [0] * 3)
    d.check("0x5D", d.cmd(0x5D, 0x82000001, 0), 0)
    d.cmd(0x5F, 0x82000001, bytes(16))
    d.check("exports", [d.sim.call("snd989", 45, h, 3), errors_so_far(d)], [0, []])
    d.sim.call("snd989", 44, h, 3, 5)
    d.check("the sound's own", d.cmd(0x5D, h, 3), 0)


@scenario()
def the_level_is_kept(d):
    """0x26 and 0x27 work as before, though nothing reads the number; it is none of the 32 global registers."""
    d.start()
    seen = []
    for v in 5, 127, 128, -1, 100:
        d.cmd(0x27, v)
        seen.append(d.cmd(0x26))
    d.check("level", seen, [5, 127, 127, 0, 100])
    d.sim.call("snd989", 46, 77)
    d.check("exports", d.sim.call("snd989", 47), 77)
    d.check("global registers", [d.cmd(0x66, n) & 0xFF for n in range(1, 33)], [0] * 32)


@scenario(FROM_13, music=False)
def functions_for_music_by_hand_do_nothing(d):
    """Exports 81 to 83, 85 and 86; 84 still gives a MIDI pan in degrees."""
    d.start()
    at = d.sim.alloc(256)
    d.sim.write(at, b"\x5A" * 256)
    before = len(d.sim.trace("set_param", "set_switch"))
    for n in 81, 82, 83, 85, 86:
        d.sim.call("snd989", n, at)
    d.check("nothing", (len(d.sim.trace("set_param", "set_switch")) - before, d.sim.ram[at:at + 256].tobytes()), (0, b"\x5A" * 256))
    d.check("degrees", [d.sim.call("snd989", 84, v) for v in (0, 63, 64, 127)], [270, 358, 0, 90])


@scenario(NEW, music=False)
def exports_for_sequences_are_gone(d):
    """12 and 13 give 0 and read nothing; 14 does nothing."""
    d.start()
    name = d.sim.alloc(16)
    d.sim.write(name, b"cdrom0:\\X;1\0")
    before = len(d.sim.trace())
    d.check("results", [d.sim.call("snd989", 12, name, 0), d.sim.call("snd989", 13, 1000, 0)], [0, 0])
    d.sim.call("snd989", 14, 0x12345678)
    d.check("nothing", [r.kind for r in d.sim.trace()[before:] if r.kind in ("cd_read", "cd_command", "file", "printf")], [])
