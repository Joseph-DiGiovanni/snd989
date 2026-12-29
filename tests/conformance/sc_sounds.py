# SPDX-License-Identifier: MIT
"""Sounds and handles, docs/spec/30-sounds.md: starting by index and name, limits, stale handles, volume, pan and pitch,
ramps, families, pause, stop. What the page gives by a rule is also compared with that rule (`expected`)."""
import math
import struct

import makebank as mb
from harness import SINCE_282, scenario

KEEP = 0x7FFFFFFF
STOP = -4               # the volume of a ramp that ends the sound
FULL = 1024
LOOPS, SINGLE = 1, 2    # flags of a block sound
ERROR = 7               # the number of the error callback


# ---- banks ----

LOOP, SHOT = 0, 1                               # makebank's samples


def tone(volume=127, pan=0, low=0, high=127, bend=2, release=0x1FC0, sample=LOOP, priority=64):
    return mb.tone(sample, volume, pan, priority, bend_down=bend, bend_up=bend, adsr1=0x000F, adsr2=release, low=low, high=high)


def play(**options):
    return mb.play(tone(**options))


def later(delay, **options):
    return mb.play(tone(**options), delay)


def pause(delay=0):
    return mb.grain(0x14, delay)


WAIT = [pause(), pause(20000)]                  # a sound without a voice, for a long time


def words(text, size):
    return struct.unpack(f"<{size // 4}i", text.encode().ljust(size, b"\0"))


def block_bank(*sounds, **options):
    """Sounds are (grains, volume, channel, pan, flags), the last four optional."""
    return mb.block_bank([mb.sound(*(*s, *(127, 0, 0, LOOPS)[len(s) - 1:])) for s in sounds], **options)


def tone_bank(records, *programs):
    """Records are (kind, program, note, fine), and then volume and pan if not full and center."""
    return mb.music_bank([mb.program(p) for p in programs],
                         records=[mb.tone_record(program, note, fine, *(more[:1] or (127,)), 0, *(more[1:] or (0,)), kind=kind)
                                  for kind, program, note, fine, *more in records])


LONG = mb.track((0, mb.note_on(0, 60)), (7936, mb.end()))
NOTE = mb.track((0, mb.note_on(0, 60)), (480, mb.end()))


def sequences_bank(*volumes, events=LONG, repeats=0):
    return mb.music_bank([mb.program([tone()])], records=[mb.music_record(4, "SEQ", v, repeat=repeats) for v in volumes],
                         music=mb.sequence(events, "SEQB", mb._id("SEQ")), id="SEQB")


def group_bank(*tracks, id="GRP"):
    return mb.music_bank([mb.program([tone()])], list(tracks), id=id)


# ---- helpers ----

def start(d, bank, index=0, volume=FULL, pan=-1, pitch=0, bend=0):
    return d.cmd(0x11, bank, index, volume, pan, pitch, bend)


def catch_errors(d):
    d.sim.call("snd989", 100, d.sim.callback(ERROR))


def registers(d):
    """Number, volumes and pitch of each voice that sounds."""
    return [(v.number, v.volume_left, v.volume_right, v.pitch) for v in d.sim.voices()]


def follow(d, name, ticks):
    """The registers of all voices after each tick, kept where they change."""
    out, last = [], None
    for i in range(ticks):
        d.ticks()
        now = registers(d)
        if now != last:
            out.append((i, now))
            last = now
    d.check(name, out)


def busy(d, name, *handles, expected=None):
    d.check(name, [int(d.cmd(0x19, h) == h) for h in handles], expected)


# ---- handles ----

@scenario(music=True)
def handle_layout(d):
    d.start()
    block = d.bank(block_bank([[play()]]))
    tunes = d.bank(sequences_bank(127))
    groups = d.bank(group_bank(LONG, id="GRP2"))
    d.check("block sounds", [start(d, block) & 0xFFFFFFFF for _ in range(3)], [0x85000002, 0x85010002, 0x85020002])
    d.check("sequences", [start(d, tunes) & 0xFFFFFFFF for _ in range(2)], [0x81000002, 0x81010002])
    d.check("group", start(d, groups) & 0xFFFFFFFF, 0x82000002)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def slot_and_serial_are_used_again(d):
    d.start()
    bank = d.bank(block_bank([[play()]]))
    first, second = start(d, bank), start(d, bank)
    d.cmd(0x15, first)
    d.check("lowest free slot", start(d, bank) & 0xFFFFFFFF, 0x85000003)
    d.check("third slot", start(d, bank) & 0xFFFFFFFF, 0x85020002)
    d.cmd(0x15, second)
    d.check("second slot", start(d, bank) & 0xFFFFFFFF, 0x85010003)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "3.0.1"))
def tone_sound_handles(d):
    d.start()
    bank = d.bank(tone_bank([(k, 0, 60, 0) for k in (1, 2, 3)], [tone()]))
    d.check("handles", [start(d, bank, i) & 0xFFFFFFFF for i in range(3)], [0x80000002, 0x80010002, 0x80020002])


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def is_playing(d):
    d.start()
    bank = d.bank(block_bank([[play()]]))
    h = start(d, bank)
    d.check("playing", d.cmd(0x19, h), h)
    d.check("0 and -1", [d.cmd(0x19, 0), d.cmd(0x19, -1)], [0, -1 if d.version >= "2.8.2" else 0])
    d.cmd(0x13, h)
    d.check("paused", d.cmd(0x19, h), h)
    d.cmd(0x15, h)
    d.check("stopped", d.cmd(0x19, h), 0)
    again = start(d, bank)
    d.check("old handle of a slot in use", [d.cmd(0x19, h), d.cmd(0x19, again)], [0, again])


@scenario()
def stale_handles_change_nothing(d):
    d.start()
    catch_errors(d)
    bank = d.bank(block_bank([[play()]]))
    old = start(d, bank)
    d.cmd(0x15, old)
    start(d, bank)
    d.ticks(2)
    before = registers(d)
    for command in ((0x13,), (0x15,), (0x1B, 100, 90), (0x1E, 9000), (0x1F, 5000), (0x20, 700), (0x22, STOP, 0, 0), (0x22, 0, 9, 0),
                    (0x23, 90, 0, 9, 0), (0x24, 9000, 9, 0), (0x25, 5000, 9, 0)):
        d.cmd(command[0], old, *command[1:])
    d.ticks(12)
    d.check("registers", registers(d), before)
    d.check("results", [d.cmd(0x1D, old), d.cmd(0x21, old, 31, 0, 0, 0, 0)], [0, 0])


@scenario(music=True)
def impossible_handles(d):
    d.start()
    catch_errors(d)
    for handle in (0x81200001, 0x82040001, 0x84000001, 0x85400001, -1, 0x83000001, 0x86000001, 0x85000001, 0, 5):
        d.cmd(0x15, handle)
    got = [(r.a0, r.a1) for r in d.sim.trace("callback")]
    d.check("errors", got, [] if d.version < "2.9.3" else [(101, 0x81200001), (101, 0x82040001), *[(101, 0x84000001)] * d.version.streams,
                                                            (101, 0x85400001), (100, 0)])


@scenario(music=True)
def handles_are_looked_up_only_for_types_with_a_use(d):
    d.start()
    catch_errors(d)
    d.cmd(0x1D, 0x82040001)
    d.cmd(0x1E, 0x81200001, 7680)
    d.cmd(0x1F, 0x82040001, 0)
    d.cmd(0x13, -1)
    d.cmd(0x14, 0x83000001)
    d.cmd(0x1B, -1, 0, 0)
    d.check("errors", len(d.sim.trace("callback")), 0)
    d.cmd(0x24, 0x82040001, 1, 1, 0)
    d.check("a ramp looks", len(d.sim.trace("callback")), int(d.version >= "2.9.3"))


# ---- starting ----

@scenario(music=True)
def starts_that_fail(d):
    d.start()
    catch_errors(d)
    d.check("no bank", [start(d, 0), start(d, -1)], [0, 0])
    bank = d.bank(block_bank([[play()]], [[]], [[pause()]]))
    d.check("index and contents", [start(d, bank, i) for i in (-1, 1, 2, 3, 1000)], [0, 0, 0, 0, 0])
    music = d.bank(mb.music_bank([], records=[mb.music_record(4, "NONE"), mb.music_record(5, "NONE"), mb.tone_record(kind=13)]))
    d.check("music", [start(d, music, i) for i in (0, 1, 3, -1)], [0, 0, 0, 0])
    d.check("errors", [r.a0 for r in d.sim.trace("callback") if r.a0 != 90], [28, 89])
    d.ticks(2)
    d.check("voices", d.playing(), [])


@scenario()
def bank_minus_one_is_the_first_block_bank(d):
    d.start()
    d.bank(sequences_bank(127))
    d.bank(block_bank([[play(pan=90)]]))
    d.bank(block_bank([[play(pan=270)]]))
    d.check("handle", d.handle(start(d, -1)), "#1")
    d.ticks(2)
    d.check("voice", d.voice(0))


@scenario()
def start_without_a_result(d):
    d.start()
    bank = d.bank(block_bank([[play()]]))
    d.cmd(0x12, bank, 0, 512, 45, 300, 1000)
    d.ticks(2)
    d.check("voices", registers(d))


@scenario()
def start_values(d):
    d.start()
    bank = d.bank(block_bank([[play()], 100, 0, 60], [[play()], 127, 0, 0]))
    for index in (0, 1):
        for volume in (0, 1, 500, 1023, FULL, 1300, 5000, KEEP, -1, -FULL):
            h = start(d, bank, index, volume)
            d.ticks()
            d.check(f"volume {volume} of sound {index}", registers(d))
            d.cmd(0x15, h)
            d.ticks()
    for pan in (-1, -2, -3, 0, 90, 359, 360, 800, -90):
        h = start(d, bank, 0, FULL, pan)
        d.ticks()
        d.check(f"pan {pan}", registers(d))
        d.cmd(0x15, h)
        d.ticks()
    for pitch, bend in ((0, 0), (128, 0), (-129, 0), (1536, 0), (0x10080, 0), (0, 32767), (0, -32768), (0, 100), (0, 0x18000)):
        h = start(d, bank, 0, FULL, -1, pitch, bend)
        d.ticks()
        d.check(f"pitch {pitch}, bend {bend}", registers(d))
        d.cmd(0x15, h)
        d.ticks()


@scenario()
def music_started_with_a_negative_volume(d):
    d.start()
    bank = d.bank(sequences_bank(127, 60))
    for index, volume in ((0, -FULL), (0, -300), (1, -FULL), (0, FULL)):
        h = start(d, bank, index, volume)
        d.ticks(2)
        d.check(f"{volume} of sound {index}", registers(d))
        d.cmd(0x15, h)
        d.ticks(2)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def handles_begin_again_after_a_shutdown(d):
    for _ in range(2):
        d.start()
        bank = d.bank(block_bank([[play()]]))
        d.cmd(0x15, start(d, bank))
        d.check("second handle", start(d, bank) & 0xFFFFFFFF, 0x85000003)
        d.ticks(2)
        d.cmd(1)
        d.run(0.1)


@scenario()
def block_sounds_limit(d):
    d.start()
    bank = d.bank(block_bank([WAIT]))
    d.check("started", [int(start(d, bank) != 0) for _ in range(66)], [1] * 64 + [0, 0])


@scenario(versions=SINCE_282)
def block_sounds_limit_counts_children(d):
    d.start()
    bank = d.bank(block_bank([[mb.child(1), mb.child(1), mb.child(1), *WAIT]], [WAIT]))
    d.check("started", [int(start(d, bank) != 0) for _ in range(17)], [1] * 16 + [0])


@scenario(music=True)
def sequence_33_gives_minus_one(d):
    d.start()
    bank = d.bank(sequences_bank(127))
    results = d.batch(*[(0x11, bank, 0, FULL, -1, 0, 0)] * 34)
    d.check("started", [r if r == -1 else int(r != 0) for r in results], [1] * 32 + [-1, -1])
    d.check("is it playing", d.cmd(0x19, results[32]), -1 if d.version >= "2.8.2" else 0)
    d.cmd(0x15, results[3])
    d.check("the free slot", start(d, bank) & 0xFFFFFFFF, 0x81030003)


@scenario(music=True)
def four_groups(d):
    d.start()
    banks = [d.bank(group_bank(LONG, id=f"GR{i}")) for i in range(5)]
    first = start(d, banks[0])
    d.check("the same group again", start(d, banks[0]), 0)
    d.check("others", [int(start(d, b) != 0) for b in banks[1:]], [1, 1, 1, 0])
    d.cmd(0x15, first)
    d.check("after one is stopped", int(start(d, banks[4]) != 0), 1)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def single_block_sound(d):
    d.start()
    bank = d.bank(block_bank([[play(release=0x1FD0)], 127, 0, 0, LOOPS | SINGLE], [[play()]]))
    first, other = start(d, bank), start(d, bank, 1)
    d.ticks(3)
    second = start(d, bank)
    busy(d, "playing", first, second, other, expected=[0, 1, 1])
    follow(d, "the first is released", 20)


@scenario()
def single_block_sound_without_a_free_slot(d):
    d.start()
    bank = d.bank(block_bank([WAIT], [WAIT, 127, 0, 0, SINGLE]))
    one = start(d, bank, 1)
    for _ in range(63):
        start(d, bank)
    d.check("slot of the one stopped", start(d, bank, 1) & 0xFFFFFFFF, (one & 0xFFFFFFFF) + 1)


@scenario()
def one_shot_ends(d):
    d.start()
    bank = d.bank(block_bank([[play(sample=SHOT)], 127, 0, 0, 0]))
    h = start(d, bank)
    out = []
    for _ in range(30):
        d.ticks()
        out.append(int(d.cmd(0x19, h) == h))
    d.check("playing", out)
    d.check("ends", out[-1], 0)


@scenario()
def refused_by_voices(d):
    """A sound whose only voice is refused does not start."""
    d.start()
    bank = d.bank(block_bank([[play(priority=100)]], [[play(priority=1)]], [[play(priority=1), *WAIT[1:]]]))
    d.cmd(0x4E, 0, 0, 1)
    held = [start(d, bank), start(d, bank)]
    d.check("refused", start(d, bank, 1), 0)
    waiting = start(d, bank, 2)
    busy(d, "still active without a voice", *held, waiting, expected=[1, 1, 1])


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "3.0.1"))
def tone_sounds(d):
    d.start()
    catch_errors(d)
    tones = [tone(), tone(low=60, high=60), tone(volume=60, pan=90, high=59), tone(volume=50, pan=270, low=61)]
    bank = d.bank(tone_bank([(1, 0, 60, 5, 100, 30), (1, 0, 59, 0), (1, 0, 61, 127), (1, 1, 60, 0), (1, 2, 60, 0)], tones,
                            [tone(high=10)]))
    for i in range(3):
        h = start(d, bank, i)
        d.ticks()
        d.check(f"voices {i}", registers(d))
        d.cmd(0x1B, h, 512, 45)
        d.check(f"volume and pan {i}", registers(d))
        d.cmd(0x1E, h, 8000)
        d.cmd(0x1F, h, -5000)
        d.cmd(0x20, h, 77)
        d.check(f"pitch {i}", [registers(d), d.cmd(0x1D, h)])
        d.cmd(0x15, h)
        d.ticks()
        busy(d, f"stopped {i}", h, expected=[0])
    d.check("no tone, no program", [start(d, bank, 3), start(d, bank, 4)], [0, 0])
    d.check("errors", [r.a0 for r in d.sim.trace("callback")], [78])


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "3.0.1"))
def tone_sound_of_33_tones(d):
    d.start()
    bank = d.bank(tone_bank([(1, 0, 60, 0)], [tone() for _ in range(33)]))
    start(d, bank)
    d.ticks()
    d.check("voices", len(d.playing()), 32)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "3.0.1"))
def single_tone_sound(d):
    d.start()
    bank = d.bank(tone_bank([(k, 0, 60, 0) for k in (1, 2, 3)], [tone()]))
    for i, both in ((0, 1), (1, 0), (2, 1)):
        first, second = start(d, bank, i), start(d, bank, i)
        busy(d, f"kind {i + 1}", first, second, expected=[both, 1])


@scenario(versions=("2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.1.3", "3.1.4", "3.1.4p24"))
def tone_sounds_are_gone(d):
    d.start()
    bank = d.bank(tone_bank([(k, 0, 64, 5) for k in (1, 2, 3)], [tone()]))
    d.check("started", [start(d, bank, i) for i in range(3)], [0, 0, 0])
    d.check("loops", [d.cmd(0x1A, bank, i) for i in range(3)], [0, 0, 1])
    d.check("note", d.cmd(0x1C, bank, 0), 64 * 128 + 5)


@scenario()
def questions_about_a_bank(d):
    d.start()
    block = d.bank(block_bank([[play()], 127, 0, 0, 0], [[play()]], [[], 127, 0, 0, 5]))
    d.check("block: loops", [d.cmd(0x1A, block, i) for i in range(3)], [0, 1, 1])
    d.check("block: note", [d.cmd(0x1C, block, i) for i in (0, -1, 500)], [7680] * 3)
    records = [mb.tone_record(0, 64, 5, kind=1), mb.tone_record(0, 1, 127, kind=2), mb.tone_record(0, 127, 1, kind=3),
               mb.music_record(4, "NONE"), mb.music_record(4, "NONE", repeat=1), mb.music_record(5, "NONE")]
    music = d.bank(mb.music_bank([mb.program([tone()])], records=records))
    d.check("music: loops", [d.cmd(0x1A, music, i) for i in range(-1, 7)], [0, 0, 0, 1, 1, 0, 1, 0])
    d.check("music: note", [d.cmd(0x1C, music, i) for i in range(-1, 7)], [0, 8197, 255, 16257, 0, 0, 0, 0])
    d.check("no bank", [d.cmd(0x1A, 0, 0), d.cmd(0x1C, 0, 0)], [0, 0])


# ---- names ----

def named(d):
    return (d.bank(block_bank([[play(pan=90)]], name="FIRST", names=[("same", 0)])),
            d.bank(block_bank([[play(pan=180)]], [[play(pan=270)]], name="SECOND", names=[("same", 1), ("other", 0), ("cther", 1)],
                              user=[bytes(range(16)), bytes(range(16, 32))])),
            d.bank(block_bank([[play()]])))


NAME_CASES = (("any bank", 0, "", "same"), ("any bank, second", 0, "", "other"), ("one hash", 0, "", "cther"),
              ("bank by name", 0, "SECOND", "same"), ("no such bank", 0, "THIRD", "same"), ("handle before name", 2, "FIRST", "same"),
              ("not in this bank", 1, "", "other"), ("bank without names", 3, "", "same"), ("no such sound", 0, "", "none"),
              ("a longer name", 0, "", "same2"), ("music bank", 4, "", "same"))


@scenario(versions=("2.9.3",))
def play_by_name(d):
    d.start()
    banks = (0, *named(d), d.bank(sequences_bank(127)))
    for name, bank, bank_name, sound in NAME_CASES:
        h = d.cmd(0x54, banks[bank], 0, *words(bank_name, 8), *words(sound, 16), 900, -1, 50, 0)
        d.ticks()
        d.check(name, [int(h != 0), registers(d)])
        d.cmd(0x15, h)
        d.ticks()
    d.cmd(0x55, 0, 0, 0, 0, *words("other", 16), 900, -1, 50, 0)
    d.ticks()
    d.check("without a result", registers(d))


@scenario(versions=("2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def play_by_name_commands_do_nothing(d):
    d.start()
    named(d)
    d.check("result", d.cmd(0x54, 0, 0, 0, 0, *words("same", 16), 900, -1, 0, 0), 0)
    d.cmd(0x55, 0, 0, 0, 0, *words("same", 16), 900, -1, 0, 0)
    d.ticks()
    d.check("voices", d.playing(), [])


@scenario(versions=("2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def play_by_name_export(d):
    d.start()
    banks = (0, *named(d), d.bank(sequences_bank(127)))
    at = d.sim.alloc(32)
    for name, bank, bank_name, sound in NAME_CASES:
        d.sim.write(at, sound.encode().ljust(16, b"\0") + bank_name.encode().ljust(8, b"\0"))
        h = d.sim.call("snd989", 105, banks[bank], at + 16 if bank_name else 0, at, 900, -1 & 0xFFFFFFFF, 50, 0)
        d.ticks()
        d.check(name, [int(h != 0), registers(d)])
        d.cmd(0x15, h)
        d.ticks()


@scenario(versions=("2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def sound_data(d):
    d.start()
    banks = (0, *named(d), d.bank(sequences_bank(127)))
    at = d.ee_data(b"\xEE" * 32)
    cases = (("by index", 2, 1, "", ""), ("by name", 2, -1, "", "other"), ("bank by name", 0, -1, "SECOND", "same"),
             ("no bank name", 0, -1, "", "other"), ("no such sound", 2, -1, "", "none"), ("music bank", 4, 0, "", ""))
    for name, bank, index, bank_name, sound in cases:
        result = d.cmd(0x56, banks[bank], index, *words(bank_name, 8), *words(sound, 16), at)
        d.check(name, [result, d.sim.ee[at:at + 32].tobytes()])
    d.check("the last found", d.sim.ee[at:at + 32].tobytes(), bytes(range(16, 32)) + b"\xEE" * 16)


@scenario(versions=("2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def play_from_a_packet(d):
    d.start()
    first, second, _ = named(d)

    def packet(bank, sound, flags, volume=700, pan=45, pitch=200, bend=3000, registers=b"\1\2\3\4"):
        bank = struct.pack("<i4x", bank) if isinstance(bank, int) else bank.ljust(8, b"\0")
        sound = struct.pack("<h", sound) if isinstance(sound, int) else sound
        return bank + struct.pack("<ii16shh", volume, pan, sound, pitch, bend) + registers + struct.pack("<I", flags)

    cases = [("all options", packet(second, 1, 0x7F))] + [(f"flag {f}", packet(second, 1, 3 | f)) for f in (0, 4, 8, 16, 32, 64)]
    cases += [("by names", packet(b"SECOND", b"same", 0)), ("any bank", packet(b"", b"other", 0)), ("no such bank", packet(b"X", b"same", 0)),
              ("handle and name", packet(first, b"same", 1)), ("no such sound", packet(first, b"other", 1)), ("bad index", packet(first, 7, 3))]
    for name, data in cases:
        h = d.cmd(0x5C, data)
        d.ticks()
        d.check(name, [int(h != 0), registers(d), [d.cmd(0x5D, h, i) for i in range(4)] if h else 0])
        d.cmd(0x15, h)
        d.ticks()


@scenario(versions=("2.9.8", "3.0.0", "3.0.1"))
def registers_from_outside(d):
    d.start()
    bank = d.bank(block_bank([[play()]]))
    h = start(d, bank)
    d.cmd(0x5E, h, 1, 200)
    d.cmd(0x5E, h, 2, -1)
    d.cmd(0x5E, h, 4, 9)
    d.check("block", [d.cmd(0x5D, h, i) for i in range(6)], [0, -56, -1, 0, 0, 0])
    d.cmd(0x5F, h, b"\x01\x02\xFF\x80")
    d.check("all of a block", [d.cmd(0x5D, h, i) for i in range(4)], [1, 2, -1, -128])
    g = start(d, d.bank(group_bank(LONG, id="GRP2")))
    d.cmd(0x5E, g, 0, 100)
    d.cmd(0x5E, g, 15, -5)
    d.check("group", [d.cmd(0x5D, g, i) for i in (0, 15)], [100, 0])
    d.cmd(0x5F, g, bytes(range(240, 256)))
    d.check("all of a group", [d.cmd(0x5D, g, i) for i in range(16)], list(range(-16, 0)))
    d.check("stale", [d.cmd(0x5D, h + 1, 0), d.cmd(0x5D, 0, 0)], [0, 0])


# ---- volume, pan, pitch ----

@scenario()
def set_volume_and_pan(d):
    d.start()
    bank = d.bank(block_bank([[play()], 100, 0, 60]))
    h = start(d, bank, 0, FULL, 20)
    d.ticks()
    for volume, pan in ((512, -2), (KEEP, 100), (0, -2), (2000, -1), (-127, 0), (-64, 0), (-1, 0), (-200, 0), (KEEP, -2), (300, 360),
                        (300, 1000), (300, -90), (1, 45)):
        d.cmd(0x1B, h, volume, pan)
        d.check(f"{volume}, {pan}", registers(d))


@scenario()
def set_volume_of_music(d):
    d.start()
    one = start(d, d.bank(sequences_bank(80)))
    two = start(d, d.bank(group_bank(LONG, id="GRP2")))
    d.ticks(2)
    for volume, pan in ((512, 90), (-100, -2), (-300, -1), (KEEP, 200), (4000, -2), (0, 0)):
        d.cmd(0x1B, one, volume, pan)
        d.cmd(0x1B, two, volume, pan)
        d.check(f"{volume}, {pan}", registers(d))
    for pitch in (128, -1000):
        d.cmd(0x20, one, pitch)
        d.cmd(0x20, two, pitch)
        d.check(f"pitch {pitch}", registers(d))
    for h in (one, two):
        d.cmd(0x1E, h, 9000)
        d.cmd(0x1F, h, 9000)
    d.check("no note or bend", [registers(d), d.cmd(0x1D, one), d.cmd(0x1D, two)])


@scenario()
def notes(d):
    d.start()
    bank = d.bank(block_bank([[play()]]))
    h = start(d, bank)
    d.ticks()
    d.check("at the start", d.cmd(0x1D, h), 7680)
    for value, wanted in ((7685, 7685), (0, 0), (-1, -1), (-129, -129), (16383, 16383), (16384, -16384), (32767, -1), (-32768, 0),
                          (-16384, -16384), (100000, 1696), (7680, 7680)):
        d.cmd(0x1E, h, value)
        d.check(f"note {value}", d.cmd(0x1D, h), wanted)
        d.check(f"pitch of {value}", registers(d))


@scenario()
def pitch_modifier_and_bend(d):
    d.start()
    bank = d.bank(block_bank([[play(), play(bend=12)]]))
    h = start(d, bank)
    d.ticks()
    for command, value in ((0x20, 128), (0x20, -1536), (0x20, 0x10000 + 5), (0x1F, 32767), (0x1F, -32768), (0x1F, 1), (0x1F, -1), (0x1F, 0x18000)):
        d.cmd(command, h, value)
        d.check(f"{command:#x} {value}", registers(d))


@scenario()
def set_several(d):
    d.start()
    bank = d.bank(block_bank([[play()], 100, 0, 60]))
    h = start(d, bank, 0, FULL, 10)
    d.ticks()
    for flags in (0, 1, 2, 3, 8, 16, 31, 4, 6, 32):
        d.check(f"result of {flags}", d.cmd(0x21, h, flags, 100 * flags, 10 * flags, 30 * flags, 700 * flags), h)
        follow(d, f"flags {flags}", 40 if flags & 4 else 2)
    d.cmd(0x21, h, 4, 0, 65, 0, 0)
    d.check("5 degrees at once", registers(d))
    d.cmd(0x21, h, 4, 0, 71, 0, 0)
    d.check("6 degrees in a tick", registers(d))
    d.ticks(2)
    d.check("and arrived", registers(d))


@scenario()
def changes_to_a_paused_sound(d):
    d.start()
    bank = d.bank(block_bank([[play()]]))
    h = start(d, bank)
    d.ticks()
    d.cmd(0x13, h)
    d.cmd(0x1B, h, 300, 90)
    d.cmd(0x1E, h, 8000)
    d.cmd(0x20, h, 64)
    d.cmd(0x1F, h, 9999)
    d.check("paused", registers(d), [(0, 0, 0, 0)] if d.version >= "2.8.2" else None)       # 2.6.8 writes at once
    d.cmd(0x14, h)
    d.check("continued", registers(d))


# ---- ramps ----

def toward_zero(a, b):
    return math.trunc(a / b) if abs(a) < 1 << 50 else 0


def block_volume(n, base):
    return min(127, max(0, (n * 1024 // 127 if n > 0 else 0) * base >> 10))


def ramp(present, target, ticks, keep=lambda n: n, scale=32):
    """The value after each tick, by the page, for ever; `keep` is what the driver makes of the value set."""
    distance = target - present
    if ticks == 0 or distance == 0:
        present = keep(target) if ticks == 0 else present
        while True:
            yield present
    slow = abs(distance) < ticks
    period = ticks // abs(distance) if slow else 1
    step = (1 if distance > 0 else -1) if slow else toward_zero(distance * scale, ticks)
    tick = 0
    while True:
        tick += 1
        if tick % period == 0:
            new = present + step if slow else (present * scale + step) // scale
            new = min(new, target) if step > 0 else max(new, target)
            present = keep(new)
            if new == target:
                while True:
                    yield present
        yield present


def left_volumes(d, bank, index):
    """The left volume that each sound volume from 0 to 127 gives, with a sound of volume 127 in the middle."""
    h = start(d, bank, index)
    d.ticks()
    voice, out = d.playing()[-1], []
    for volume in range(128):
        d.cmd(0x1B, h, -(-volume * 1024 // 127), 0)
        out.append(d.voice(voice)["volume_left"])
    d.cmd(0x15, h)
    d.ticks(3)
    return out


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def block_volume_ramps(d):
    """Fades that are too fast, rises that never arrive (but not in 2.8.2): every step's volume by the page's formula."""
    d.start()
    bases = (127, 100, 64)
    bank = d.bank(block_bank(*([[play()], base] for base in bases)))
    volumes = left_volumes(d, bank, 0)
    for index, base in enumerate(bases):
        for first, goal, ticks in ((FULL, 0, 240), (FULL, 0, 60), (FULL, 0, 30), (FULL, 512, 60), (0, FULL, 240), (0, FULL, 60), (0, FULL, 30),
                                   (0, FULL, 8), (700, 4000, 20), (FULL, 0, 1)):
            h = start(d, bank, index, first)
            d.ticks()
            d.cmd(0x22, h, goal, ticks, 2)
            voice, seen = d.playing()[-1], []
            for _ in range(70):
                d.ticks()
                seen.append(d.voice(voice)["volume_left"])
            wanted = ramp(min(127, first * base >> 10), min(127, goal * base >> 10), ticks, lambda n: n if d.version < "2.9.3" else block_volume(n, base))
            d.check(f"base {base}, {first} to {goal} in {ticks}", seen, [volumes[next(wanted)] for _ in range(70)])
            d.cmd(0x18)
            d.ticks(2)


@scenario()
def fade_and_stop(d):
    d.start()
    bank = d.bank(block_bank(*([[play()], base] for base in (127, 100, 50))))
    for index, base in enumerate((127, 100, 50)):
        for ticks in (0, 1, 30, 240):
            h = start(d, bank, index)
            d.ticks()
            d.cmd(0x22, h, STOP, ticks, 2)
            life = 0
            while d.cmd(0x19, h) and life < 300:
                d.ticks()
                life += 1
            d.check(f"base {base}, {ticks} ticks", life)
            d.ticks(2)
            d.check("voices", d.playing(), [])


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def fade_and_stop_that_does_not_stop(d):
    d.start()
    bank = d.bank(block_bank([[play()]]))
    silent = start(d, bank, 0, 0)
    d.cmd(0x22, silent, STOP, 20, 2)
    fading = start(d, bank)
    d.cmd(0x22, fading, 0, 20, 2)
    d.ticks(2)
    d.cmd(0x22, fading, STOP, 20, 3)
    turned = start(d, bank)
    d.cmd(0x22, turned, STOP, 100, 2)
    d.ticks(2)
    d.cmd(0x22, turned, FULL, 0, 2)
    d.ticks(120)
    busy(d, "playing", silent, fading, turned, expected=[1, 1, 1])
    d.cmd(0x22, silent, STOP, 0, 2)
    busy(d, "at once", silent, expected=[0])


@scenario(music=True)
def sequence_volume_ramps(d):
    """Without the loss of block sounds, but with steps rounded down."""
    d.start()
    bank = d.bank(sequences_bank(127, 80))
    for index in (0, 1):
        for first, goal, ticks in ((FULL, 0, 120), (FULL, 512, 20), (100, FULL, 60), (100, 3000, 200), (FULL, STOP, 50)):
            h = start(d, bank, index, first)
            d.ticks(2)
            d.cmd(0x22, h, goal, ticks, 2)
            follow(d, f"sound {index}, {first} to {goal} in {ticks}", 130)
            busy(d, "playing", h, expected=[int(goal != STOP)])
            d.cmd(0x18)


@scenario(music=True)
def group_volume_ramps_go_to_silence(d):
    d.start()
    bank = d.bank(group_bank(LONG))
    h = start(d, bank)
    d.ticks(2)
    d.cmd(0x22, h, 900, 40, 2)
    follow(d, "to 900", 60)
    d.check("silent", [r[1:3] for r in registers(d)], [(0, 0)])
    busy(d, "playing", h, expected=[1])
    d.cmd(0x1B, h, FULL, -2)
    d.check("set again", registers(d))
    d.cmd(0x22, h, STOP, 0, 2)
    busy(d, "stopped at once", h, expected=[0])
    d.ticks(2)
    d.check("voices", d.playing(), [])
    d.check("starts again", int(start(d, bank) != 0), 1)


@scenario()
def note_and_bend_ramps(d):
    d.start()
    bank = d.bank(block_bank([[play()]]))
    for goal, ticks in ((8680, 100), (8680, 99), (7000, 30), (7690, 45), (7670, 45), (7681, 1), (9000, 0), (7680, 30), (-300, 60), (16383, 7)):
        h = start(d, bank)
        d.cmd(0x24, h, goal, ticks, 2)
        seen = [d.cmd(0x1D, h)]
        for _ in range(60):
            d.ticks()
            seen.append(d.cmd(0x1D, h))
        wanted = ramp(7680, goal, ticks, scale=1)
        first = goal if ticks == 0 else 7680
        d.check(f"note {goal} in {ticks}", seen, [first] + [next(wanted) for _ in range(60)])
        d.cmd(0x15, h)
        d.ticks()
    for goal, ticks in ((32767, 50), (-32768, 33), (20, 50), (-5000, 0)):
        h = start(d, bank)
        d.cmd(0x25, h, goal, ticks, 2)
        wanted = ramp(0, goal, ticks, scale=1)
        seen = []
        for _ in range(55):
            d.ticks()
            seen.append(d.sim.call("snd989", 37, h))
        d.check(f"bend {goal} in {ticks}", [v - (1 << 32) if v >> 31 else v for v in seen], [next(wanted) for _ in range(55)])
        d.check(f"pitch after bend {goal}", registers(d))
        d.cmd(0x15, h)
        d.ticks()


@scenario()
def note_ramp_needs_a_note(d):
    d.start()
    bank = d.bank(block_bank([[play()]]))
    h = start(d, bank)
    d.cmd(0x1E, h, 0)
    d.cmd(0x24, h, 5000, 10, 2)
    d.cmd(0x24, h, 5000, 0, 2)
    d.ticks(12)
    d.check("note", d.cmd(0x1D, h), 0)


@scenario()
def pan_ramps(d):
    d.start()
    bank = d.bank(block_bank([[play()]]))
    for first, goal, way, ticks, mode in ((350, 10, 0, 10, 2), (10, 350, 0, 10, 2), (350, 10, -1, 20, 2), (10, 350, 1, 20, 2), (0, 180, 0, 20, 2),
                                          (180, 0, 0, 20, 2), (0, 180, -1, 20, 2), (90, 95, 0, 30, 2), (95, 90, 0, 30, 2), (0, 90, 0, 60, 4),
                                          (0, 90, -5, 40, 4), (0, 3, 0, 30, 4), (0, 6, 0, 30, 4), (40, 200, 7, 0, 2), (40, 40, 0, 9, 2),
                                          (40, 40, 0, 9, 4), (300, -1, 0, 0, 2), (359, 0, 1, 5, 2)):
        h = start(d, bank, 0, FULL, first)
        d.ticks()
        d.cmd(0x23, h, goal, way, ticks, mode)
        d.check("at once", registers(d))
        follow(d, f"{first} to {goal}, way {way}, {ticks} ticks, mode {mode}", 45)
        d.cmd(0x18)


@scenario()
def ramps_that_replace_ramps(d):
    d.start()
    bank = d.bank(block_bank([[play()]]))
    h = start(d, bank)
    d.cmd(0x24, h, 8680, 100, 2)
    d.ticks(10)
    d.check("before", d.cmd(0x1D, h), 7780)

    def seen(ticks):
        out = []
        for _ in range(ticks):
            d.ticks()
            out.append(d.cmd(0x1D, h))
        return out

    d.cmd(0x24, h, 8780, 10, 3)             # 100 in 10 ticks between the targets, so 10 a tick
    d.check("mode 3", seen(5), [7790, 7800, 7810, 7820, 7830])
    d.cmd(0x24, h, 7000, 20, 2)             # 830 in 20 ticks
    d.check("mode 2", seen(3), [7789, 7748, 7707])
    d.cmd(0x24, h, 7000, 50, 3)
    d.check("mode 3, same target", d.cmd(0x1D, h), 7000)
    d.cmd(0x24, h, 7500, 50, 3)
    d.check("mode 3 without a ramp", seen(3), [7010, 7020, 7030])
    d.cmd(0x24, h, 7400, 0, 3)
    d.check("no ticks", [d.cmd(0x1D, h), *seen(2)], [7400] * 3)
    d.cmd(0x23, h, 90, 0, 30, 2)
    d.ticks(5)
    d.cmd(0x23, h, 30, 0, 30, 3)
    follow(d, "pan, mode 3", 40)
    d.cmd(0x23, h, 200, 0, 60, 2)
    d.ticks(5)
    d.cmd(0x23, h, 100, 0, 60, 4)
    follow(d, "pan, mode 4", 40)
    d.cmd(0x22, h, 0, 60, 2)
    d.ticks(5)
    d.cmd(0x22, h, 512, 60, 3)
    follow(d, "volume, mode 3", 40)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "3.0.0", "3.0.1"))
def mode_3_after_a_fade_to_minus_4(d):
    """The old target counts as -4, the new one as 0: 100 * 80 / 4 = 2000 ticks, so a step every 20 ticks."""
    d.start()
    music, block = d.bank(sequences_bank(100)), d.bank(block_bank([[play()], 100]))
    for bank in music, block:
        for goal in STOP, 0:
            h = start(d, bank)
            d.ticks(2)
            d.cmd(0x22, h, STOP, 80, 2)
            d.cmd(0x22, h, goal, 80, 3)
            last, changes = registers(d), []
            for tick in range(1, 2101):
                d.ticks()
                if (now := registers(d)) != last:
                    changes.append((tick, now))
                    last = now
            d.check("changes", changes)
            if bank == music:
                d.check("the first steps", [tick for tick, _ in changes[:3]], [20, 40, 60])
            busy(d, f"after a ramp to {goal}", h, expected=[int(goal == 0)])
            d.cmd(0x18)
            d.ticks(2)


@scenario()
def setting_does_not_end_a_ramp(d):
    d.start()
    bank = d.bank(block_bank([[play()]]))
    h = start(d, bank)
    d.cmd(0x24, h, 8680, 100, 2)
    d.ticks(5)
    d.cmd(0x1E, h, 8000)
    d.ticks(3)
    d.check("goes on from the value set", d.cmd(0x1D, h), 8030)
    d.cmd(0x1E, h, 9000)
    d.ticks()
    d.check("from beyond the target", d.cmd(0x1D, h), 8680)
    d.cmd(0x1E, h, 7000)
    d.ticks(5)
    d.check("then it is over", d.cmd(0x1D, h), 7000)
    d.cmd(0x23, h, 90, 0, 45, 2)
    d.ticks(5)
    d.cmd(0x1B, h, KEEP, 40)
    follow(d, "pan", 40)


@scenario()
def ramps_at_the_same_time(d):
    d.start()
    bank = d.bank(block_bank([[play()]]))
    h = start(d, bank)
    d.ticks()
    d.cmd(0x22, h, 300, 50, 2)
    d.cmd(0x23, h, 100, 1, 50, 2)
    d.cmd(0x24, h, 9000, 50, 2)
    d.cmd(0x25, h, 20000, 50, 2)
    follow(d, "all four", 80)


@scenario()
def ramps_64_at_a_time(d):
    d.start()
    bank = d.bank(block_bank([WAIT]))
    sounds = [start(d, bank) for _ in range(17)]
    for h in sounds:
        d.cmd(0x22, h, 0, 1000, 2)
        d.cmd(0x23, h, 90, 0, 1000, 2)
        d.cmd(0x25, h, 100, 1000, 2)
        d.cmd(0x24, h, 100, 1000, 2)
    d.check("notes", [d.cmd(0x1D, h) for h in sounds[15:]], [7680, 100])
    d.cmd(0x22, sounds[16], STOP, 60, 2)
    d.ticks(70)
    busy(d, "a fade without a ramp does not end the sound", sounds[16], expected=[1])
    d.cmd(0x24, sounds[0], 100, 0, 2)       # ends its ramp, which another sound can have
    d.cmd(0x24, sounds[16], 1100, 1000, 2)
    d.ticks(5)
    d.check("a ramp is free again", d.cmd(0x1D, sounds[16]), 105)


@scenario()
def paused_sounds_do_not_ramp(d):
    d.start()
    bank = d.bank(block_bank([[play()]]))
    h = start(d, bank)
    d.cmd(0x24, h, 8680, 100, 2)
    d.ticks(5)
    d.cmd(0x13, h)
    d.ticks(20)
    d.check("paused", d.cmd(0x1D, h), 7730)
    d.cmd(0x14, h)
    d.ticks(5)
    d.check("continued", d.cmd(0x1D, h), 7780)


# ---- families ----

def family(d):
    """A sound with two children, the first of which has a child of its own; in the order head, 1, 2, 3 of the row."""
    bank = d.bank(block_bank([[mb.child(1, 100, 20), mb.child(3, 50, 90), play()], 100, 1, 60], [[mb.child(2, 90, 300), play()], 80, 2, 30],
                             [[play()], 127, 2, 0], [[play()], 127, 3, 0]))
    h = start(d, bank)
    d.ticks(2)
    return bank, h


@scenario(versions=SINCE_282)
def family_volume_pan_pitch(d):
    d.start()
    _, h = family(d)
    d.check("start", registers(d))
    for volume, pan in ((512, 10), (512, 10), (-127, -1), (KEEP, 200), (300, -2), (0, 0), (FULL, 0)):
        d.cmd(0x1B, h, volume, pan)
        d.check(f"{volume}, {pan}", registers(d))
    for command, value in ((0x20, 128), (0x1F, 9000), (0x1E, 8000)):
        d.cmd(command, h, value)
        d.check(f"{command:#x} {value}", registers(d))


@scenario(versions=SINCE_282)
def family_pause_and_stop(d):
    d.start()
    _, h = family(d)
    d.cmd(0x13, h)
    d.check("paused", [r[1:] for r in registers(d)], [(0, 0, 0)] * 4)
    d.cmd(0x14, h)
    d.check("continued", registers(d))
    d.cmd(0x15, h)
    d.ticks(2)
    d.check("stopped", d.playing(), [])


@scenario(versions=("2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def family_left_behind_by_a_fade(d):
    d.start()
    bank, h = family(d)
    d.cmd(0x22, h, STOP, 60, 2)
    follow(d, "fade", 100)
    busy(d, "head", h, expected=[0])
    d.check("the others are silent and go on", [r[1:3] for r in registers(d)], [(0, 0)] * 3)
    d.check("they hold their slots", start(d, bank, 2) & 0xFFFF0000, 0x85000000)
    d.cmd(0x18)
    d.ticks(2)
    d.check("until all is stopped", d.playing(), [])


@scenario(versions=SINCE_282)
def family_faded_at_once(d):
    d.start()
    _, h = family(d)
    d.cmd(0x22, h, STOP, 0, 2)
    d.ticks(2)
    d.check("voices", d.playing(), [])


# ---- pause ----

@scenario()
def pause_does_not_count(d):
    d.start()
    bank = d.bank(block_bank([[play()]]))
    h = start(d, bank)
    d.ticks()
    before = registers(d)
    d.cmd(0x14, h)
    d.check("continue without pause", registers(d), before)
    d.cmd(0x13, h)
    d.cmd(0x13, h)
    d.ticks(3)
    d.cmd(0x14, h)
    d.check("one continue", registers(d), before)


@scenario()
def pause_stops_grains_and_events(d):
    d.start()
    block = d.bank(block_bank([[pause(), play(), pause(20), play(), pause(20)]]))
    music = d.bank(sequences_bank(127, events=NOTE, repeats=1))
    sounds = [start(d, block), start(d, music)]
    d.ticks(10)
    for h in sounds:
        d.cmd(0x13, h)
    d.ticks(200)
    busy(d, "after a long pause", *sounds, expected=[1, 1])
    for h in sounds:
        d.cmd(0x14, h)
    out = []
    for _ in range(130):
        d.ticks()
        out.append((d.playing(), [int(d.cmd(0x19, h) == h) for h in sounds]))
    d.check("goes on where it was", out)


@scenario()
def pause_by_channel(d):
    d.start()
    bank = d.bank(block_bank(*([[play()], 127, channel] for channel in (0, 1, 2, 3))))
    sounds = [start(d, bank, i) for i in range(4)]
    d.ticks()
    paused = lambda: [int(v.pitch == 0) for v in d.sim.voices()]
    d.cmd(0x13, sounds[3])
    d.cmd(0x16, 0b0110)
    d.check("1 and 2, and 3 by itself", paused(), [0, 1, 1, 1])
    late = start(d, bank, 1)
    d.ticks()
    d.check("a later sound is not paused", paused(), [0, 1, 1, 1, 0])
    d.cmd(0x17, 0b0001)
    d.check("nothing to continue in 0", paused(), [0, 1, 1, 1, 0])
    d.cmd(0x17, 0b1010)
    d.check("1 and 3", paused(), [0, 0, 1, 0, 0])
    d.cmd(0x16, -1)
    d.check("all", paused(), [1] * 5)
    d.cmd(0x17, -1)
    d.check("none", paused(), [0] * 5)
    busy(d, "all play", *sounds, late, expected=[1] * 5)


@scenario(versions=SINCE_282)
def pause_by_channel_takes_followers_along(d):
    d.start()
    _, h = family(d)
    pitches = lambda: [int(v.pitch != 0) for v in d.sim.voices()]
    d.cmd(0x16, 1 << 1)
    d.check("the head's channel", pitches(), [0, 0, 0, 0])
    d.cmd(0x17, 1 << 3)
    d.check("a member's channel", pitches())
    d.cmd(0x17, 1 << 2)
    d.check("two members' channel", pitches())
    d.cmd(0x14, h)
    d.check("the head", pitches(), [1, 1, 1, 1])


@scenario()
def channel_volume_while_paused(d):
    d.start()
    bank = d.bank(block_bank([[play()], 127, 1]))
    h = start(d, bank)
    d.ticks()
    d.cmd(0x13, h)
    d.cmd(9, 1, 300)
    d.cmd(0x14, h)
    d.check("continued", registers(d))
    d.cmd(9, 1, FULL)


# ---- stop ----

@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def stop_releases(d):
    d.start()
    bank = d.bank(block_bank([[play(release=0x1FD2)]]))
    released, paused = start(d, bank), start(d, bank)
    d.ticks(3)
    d.cmd(0x15, released)
    d.cmd(0x13, paused)
    d.cmd(0x15, paused)
    busy(d, "handles", released, paused, expected=[0, 0])
    out = []
    for _ in range(100):
        d.ticks()
        out.append(d.playing())
    d.check("voices", out)


@scenario(music=True)
def stop_music(d):
    d.start()
    bank = d.bank(group_bank(LONG))
    one = start(d, bank)
    d.ticks(3)
    d.cmd(0x15, one)
    busy(d, "stopped", one, expected=[0])
    d.ticks(2)
    d.check("voices", d.playing(), [])
    two = start(d, bank)
    d.check("again", two & 0xFFFFFFFF, 0x82000003)
    d.ticks(3)
    d.check("voices again", registers(d))


@scenario(versions=SINCE_282, music=True)
def stop_everything(d):
    d.start()
    block = d.bank(block_bank([[play(release=0x1FDF)]], [[mb.child(0), play(release=0x1FDF)]]))
    sounds = [start(d, block), start(d, block, 1), start(d, d.bank(sequences_bank(127))), start(d, d.bank(group_bank(LONG, id="GRP2")))]
    d.ticks(5)
    d.check("voices before", len(d.playing()), 5)
    d.cmd(0x13, sounds[0])
    d.cmd(0x18)
    busy(d, "handles", *sounds, expected=[0, 0, 0, 0])
    d.ticks(2)
    d.check("silent, though the release is slow", [r[1:3] for r in registers(d)], [(0, 0)] * 3)
    d.cmd(0x18)
    d.check("can start again", int(start(d, block) != 0), 1)


@scenario()
def one_shot_music(d):
    d.start()
    bank = d.bank(sequences_bank(127, events=NOTE, repeats=2))
    h = start(d, bank)
    life = 0
    while d.cmd(0x19, h) and life < 1000:
        d.ticks()
        life += 1
    d.check("ticks", life)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def stop_sounds_of_a_bank(d):
    d.start()
    banks = [d.bank(block_bank([[play(release=0x1FDF)]], [[play(), play()]])) for _ in range(2)]
    for silence in (0, 1):
        sounds = [start(d, b, i) for b in banks for i in (0, 1)]
        d.ticks(2)
        d.sim.call("snd989", 30, banks[0], silence)
        busy(d, f"silence {silence}", *sounds, expected=[0, 0, 1, 1])
        follow(d, "voices", 20)
        d.cmd(0x18)


@scenario()
def unload_stops_and_silences(d):
    d.start()
    first, second = (d.bank(block_bank([[play(release=0x1FDF)]])) for _ in range(2))
    sounds = [start(d, first), start(d, second)]
    d.ticks(2)
    d.cmd(6, first)
    busy(d, "handles", *sounds, expected=[int(d.version == "3.1.4"), 1])
    d.check("voices", registers(d))
    d.ticks(2)
    d.check("after", registers(d))


# ---- the tick ----

@scenario(versions=SINCE_282)
def order_in_a_tick(d):
    """Voices keyed on in one tick are taken in the order in which the sounds joined."""
    d.start()
    bank = d.bank(block_bank([[pause(), later(5, pan=90)]], [[pause(), later(5, pan=270), mb.child(0), play()]],
                             [[mb.child(0), pause(), later(5, pan=180)]]))
    d.batch(*[(0x12, bank, i, FULL, -1, 0, 0) for i in (1, 2, 0, 0)])
    out = []
    for _ in range(12):
        d.ticks()
        out.append(registers(d))
    d.check("voices", out)


@scenario()
def commands_in_one_call(d):
    """Start, change and stop between two ticks."""
    d.start()
    bank = d.bank(block_bank([[play()]]))
    h = start(d, bank)
    d.batch((0x1B, h, 400, 90), (0x20, h, 100), (0x15, h), (0x12, bank, 0, 600, 0, 0, 0))
    d.ticks(3)
    d.check("voices", registers(d))


# ---- exported functions ----

@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def exported_functions(d):
    d.start()
    bank = d.bank(block_bank([[play()], 100, 1, 60]))
    call = lambda number, *arguments: d.sim.call("snd989", number, *(a & 0xFFFFFFFF for a in arguments))
    h = call(24, bank, 0, FULL, -1, 0, 500)
    d.ticks()
    d.check("start and questions", [call(25, h) == h, call(26, bank, 0), call(34, bank, 0), call(35, h), call(37, h), call(39, h)],
            [True, 1, 7680, 7680, 500, 0])
    for number, *arguments in ((32, 512, 20), (33, 8000), (36, -900), (38, 64), (27,), (28,), (40, 100, 10, 2), (41, 200, 0, 10, 2),
                               (42, 7000, 10, 2), (43, 0, 10, 2)):
        call(number, h, *arguments)
        follow(d, f"function {number}", 12)
    call(67, 2)
    d.check("paused by channel", [r[3] for r in registers(d)], [0])
    call(68, 2)
    d.check("continued by channel", registers(d))
    call(29, h)
    d.check("stopped", call(25, h), 0)
    d.check("bend of a stale handle", call(37, h), 0)


# ---- with the disc ----

SECTORS = {"2.6.8": (123171, 126459, 186638), "2.8.2": (38210, 6863, 37923), "2.9.3": (771966, 774816, 12345), "2.9.8": (417181, 392302, 12345), "3.0.0": (683717, 694514, 19353)}         # effects, music, a voice stream


def stream(d, sector, volume=FULL, cued=0):
    return d.cmd(0x2C, sector, 0, volume << 16, 0, 2, 0, *([0] if d.version >= "2.9.8" else []), cued)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "3.0.0"), iso=True)
def disc_effects(d):
    """Every sound of a bank of the game, one after another, some changed, faded or stopped."""
    d.start()
    bank = d.load(3, SECTORS[d.version][0], 0)
    d.cmd(8)
    for index in range(0, 142 if d.version < "2.9.3" else 200):
        h = start(d, bank, index, 900, 30)
        d.check(f"sound {index}", [d.handle(h), d.cmd(0x1A, bank, index) if h else 0])
        d.ticks(6)
        if index % 4 == 0:
            d.cmd(0x22, h, STOP, 40, 2)
        elif index % 4 == 1:
            d.cmd(0x21, h, 15, 400, 200, 300, 0)
        elif index % 4 == 2:
            d.cmd(0x15, h)
        if index % 50 == 49:
            d.cmd(0x18)
            d.check("nothing left", d.cmd(0x19, h), 0)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "3.0.0"), iso=True)
def disc_music(d):
    d.start()
    bank = d.load(3, SECTORS[d.version][1], 0)
    d.cmd(8)
    h = start(d, bank)
    d.ticks(400)
    d.cmd(0x13, h)
    d.ticks(50)
    d.cmd(0x14, h)
    d.ticks(100)
    d.cmd(0x1B, h, 500, 40)
    d.ticks(50)
    d.cmd(0x22, h, 300, 100, 2)
    d.ticks(120)
    d.check("silent", {r[1:3] for r in registers(d)} <= {(0, 0)}, True)
    d.cmd(0x1B, h, FULL, 0)
    d.ticks(50)
    d.cmd(0x15, h)
    d.ticks(5)
    d.check("again", d.handle(start(d, bank)))
    d.ticks(100)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "3.0.0"), iso=True)
def disc_stream(d):
    """What is particular to streams in the commands for all sounds."""
    d.start()
    d.cmd(0x2A, 1, 0x2000, 1, 1)
    h = stream(d, SECTORS[d.version][2], 512)
    d.check("handle", h & 0xFFFFFFFF, 0x84000002)
    d.ticks(200)
    level = lambda: [r[1:3] for r in registers(d)]
    first = level()
    d.cmd(0x22, h, FULL, 20, 2)
    d.ticks(30)
    d.check("a ramp to 1024 stays at the volume of the start", level(), first)
    d.cmd(0x1B, h, FULL, 90)
    d.check("but 0x1B raises it", level())
    d.cmd(0x23, h, 270, 1, 30, 2)
    d.cmd(0x22, h, 200, 30, 2)
    follow(d, "ramps", 40)
    d.check("no note, no bend", [d.cmd(0x1D, h), d.sim.call("snd989", 37, h)], [0, 0])
    d.cmd(0x20, h, 500)
    d.check("pitch modifier", registers(d))
    d.cmd(0x16, 1 << 2)
    d.check("paused", registers(d))
    d.cmd(0x17, 1 << 2)
    d.check("continued", registers(d))
    d.cmd(0x22, h, STOP, 30, 2)
    life = 0
    while d.cmd(0x19, h) and life < 500:
        d.ticks()
        life += 1
    d.check("ends after", life)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "3.0.0"), iso=True)
def disc_cued_stream_is_started_by_continue(d):
    d.start()
    d.cmd(0x2A, 1, 0x2000, 1, 1)
    h = stream(d, SECTORS[d.version][2], cued=1)
    d.ticks(200)
    d.check("cued", [int(d.cmd(0x19, h) == h), registers(d)])
    d.cmd(0x17, -1)
    d.ticks(50)
    d.check("continued", registers(d))
    d.cmd(0x18)
    d.check("stopped", [d.cmd(0x19, h), registers(d)])
