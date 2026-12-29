# SPDX-License-Identifier: MIT
"""What pre-release 24 of version 3.1.4 leaves out, and what is only in it (docs/spec/10-module.md, 40-banks.md)."""
import grains
import harness
import sc_module3 as module
from harness import scenario
from sc_banks import effects, play
from sc_banks3 import catch_errors, disc, errors, export

ONLY = ("3.1.4p24",)
# commands of streams, data reads, the ring and reverb: those with a result, and those that leave the reply word
ANSWERED = {**dict.fromkeys((0x2A, 0x2B, 0x2C, *range(0x30, 0x34), 0x36, 0x37, 0x3B, 0x3F, 0x40, 0x4F, 0x5B), 0), 0x65: 32}
SILENT = (0x0E, 0x0F, 0x10, 0x2D, 0x2E, 0x2F, 0x34, 0x35, 0x38, 0x3C, 0x3D, 0x3E, 0x50, 0x51, 0x58, 0x5A, 0x62, 0x63, 0x64, 0x69)
QUIET_EXPORTS = (21, 22, 23, *range(48, 61), 99, 101, 102, 112, 120, 121, 122, 123)
PRINTING_EXPORTS = (61, 62, 63, 64, 65, 66, 127)


@scenario(versions=ONLY)
def commands_that_do_nothing(d):
    d.start()
    catch_errors(d)
    free, since = d.cmd(0x4A), d.sim.time
    d.cmd(9, 3, 0x155)
    for arguments in (0,) * 9, (3, 1, 0x400, 2, 2, 2, 2, 2, 2):
        for number in (*ANSWERED, *SILENT):
            d.cmd(0x0A, 3)              # 0x155 stays in the reply if the command has no result
            d.check(f"{number:#x}", d.cmd(number, *arguments), ANSWERED.get(number, 0x155))
    errors(d, "errors: 0x2B as before", 0x6C, 0x6C)
    d.check("sound memory", d.cmd(0x4A), free)
    d.ticks(5)
    d.check("writes", module.registers(d, since), [])


@scenario(versions=ONLY)
def exports_that_do_nothing(d):
    d.start()
    catch_errors(d)
    since = d.sim.time
    for number in (*QUIET_EXPORTS, *PRINTING_EXPORTS):
        printed = len(d.sim.printed())
        result = export(d, number, 1, 1, 1, 1)
        if number not in (21, 22, 23):
            d.check(f"result of {number}", result, 0)
        d.check(f"{number} prints", len(d.sim.printed()) > printed, number in PRINTING_EXPORTS)
    errors(d, "errors")
    d.check("writes", module.registers(d, since), [])


@scenario(versions=ONLY)
def a_data_read_that_never_ends(d):
    """0x38 leaves the status packet alone, the word that says that a read is over included."""
    d.start()
    d.sim.write(d.packet, [1, 9, 9, 9, 0, 9, 9, 9], d.sim.ee)
    d.cmd(0x38, 100, 1, 0x200000)
    d.ticks(20)
    d.check("packet", d.packet_words()[:1], [1])


@scenario(versions=ONLY)
def shutdown_without_reverb(d):
    d.start()
    h = play(d, d.bank(effects(1)))
    d.ticks(3)
    since = d.sim.time + 1e-6
    d.cmd(1)
    every = [(f"{r}[{c}]", v) for r, v in (("KOFF", 0xFFFFFF),) for c in (0, 1)]
    mixer = [(f"{r}[{c}]", 0) for c in (0, 1) for r in ("VMIXL", "VMIXR")]
    d.check("order", module.registers(d, since), [("VOLL[0]", 0), ("VOLR[0]", 0), *every, *mixer, ("MVOLL[1]", 0), ("MVOLR[1]", 0)])
    d.run(0.01)
    d.check("silence", d.playing(), [])


@scenario(versions=ONLY)
def loads_look_for_the_end_of_a_transfer(d):
    """Not woken by it, but every 1,666 microseconds: so a load of any small bank takes that long at least."""
    d.start()
    for size in 0x100, 0x1000, 0x8000:
        data = grains.makebank.block_bank([grains.sound([grains.tone()])], [bytes(range(16)) * (size // 16)])
        at = d.ee_data(data)
        since = d.sim.time
        bank = d.load(0x57, at)
        end = next(r.time for r in reversed(d.sim.trace("dma_done")))
        d.check(f"{size:#x} bytes: took 1.6 ms", d.sim.time - since > 0.0016, True)
        d.check(f"{size:#x} bytes: a while after the transfer", d.sim.time - end < 0.0018, True)
        d.cmd(6, bank)


@scenario(versions=ONLY, iso=disc)
def drive_modes_of_a_load(d):
    """Reads of a load by sector: 100 tries, the drive's own speed."""
    d.start()
    d.check("loaded", d.load(3, 20, 0) != 0, True)
    d.check("modes", sorted({(r.args["tries"], r.args["mode"]) for r in d.sim.trace("cd_read")}), [(100, 0)])
