# SPDX-License-Identifier: MIT
"""Tests of tools/iopsim: small modules put together here from machine words, and the sound chip driven
through libsd."""
import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "tools", "iopsim"), os.path.join(HERE, "conformance")]
from iopsim import Sim, SimFault, compare_traces, core_entry, voice_entry, without_repeats  # noqa: E402
import harness  # noqa: E402
import makebank  # noqa: E402

ZERO, V0, A0, A1, A2, A3, T0, T1, T2, S0, S1, SP, RA = 0, 2, 4, 5, 6, 7, 8, 9, 10, 16, 17, 29, 31


def i_type(op):
    return lambda rt, rs, value: op << 26 | rs << 21 | rt << 16 | value & 0xFFFF


def r_type(function):
    return lambda rd, rs, rt: rs << 21 | rt << 16 | rd << 11 | function


def memory(op):
    return lambda rt, value, base: op << 26 | base << 21 | rt << 16 | value & 0xFFFF


addiu, addi, ori, sltiu = i_type(9), i_type(8), i_type(13), i_type(11)
addu, add, slt, sltu = r_type(0x21), r_type(0x20), r_type(0x2A), r_type(0x2B)
lw, lwl, lwr = memory(0x23), memory(0x22), memory(0x26)
sw, swl, swr = memory(0x2B), memory(0x2A), memory(0x2E)
lb, lbu, lh, lhu, sb, sh = memory(0x20), memory(0x24), memory(0x21), memory(0x25), memory(0x28), memory(0x29)
NOP = 0


def lui(rt, value): return 15 << 26 | rt << 16 | value & 0xFFFF
def mult(rs, rt): return rs << 21 | rt << 16 | 0x18
def div(rs, rt): return rs << 21 | rt << 16 | 0x1A
def mflo(rd): return rd << 11 | 0x12
def mfhi(rd): return rd << 11 | 0x10
def jr(rs): return rs << 21 | 8
def sra(rd, rt, n): return rt << 16 | rd << 11 | n << 6 | 3


class Module:
    """Builds an IRX file. Code is a list of words, label names, and tuples: ("jal", name), ("j", name),
    ("beq", rs, rt, name), ("bne", rs, rt, name), and ("la", register, name) for the two instructions that
    load an address."""

    def __init__(self):
        self.code, self.imports, self.exports = [], {}, []

    def __iadd__(self, code):
        self.code += code
        return self

    def use(self, library, **functions):
        self.imports[library] = functions
        return self

    def build(self, name="test"):
        words, labels, fixes = [], {}, []
        items = list(self.code)
        for library, functions in self.imports.items():
            items += [0x41E00000, 0, 0x101] + list(struct.unpack("<2I", library.encode().ljust(8, b"\0")))
            for function, ordinal in functions.items():
                items += [function, 0x03E00008, 0x24000000 | ordinal]
            items += [0, 0]
        for item in items:
            if isinstance(item, str):
                labels[item] = 4 * len(words)
            elif isinstance(item, tuple):
                fixes.append((len(words), item))
                words += [0, 0] if item[0] == "la" else [0]
            else:
                words.append(item & 0xFFFFFFFF)
        relocations = []
        for at, (what, *args) in fixes:
            target = labels[args[-1]]
            if what in ("j", "jal"):
                words[at] = (2 if what == "j" else 3) << 26 | target >> 2
                relocations.append((4 * at, 4))
            elif what == "word":
                words[at] = target
                relocations.append((4 * at, 2))
            elif what == "la":
                words[at] = lui(args[0], target + 0x8000 >> 16)
                words[at + 1] = addiu(args[0], args[0], target)
                relocations += [(4 * at, 5), (4 * at + 4, 6)]
            else:
                words[at] = i_type(4 if what == "beq" else 5)(args[1], args[0], (target - 4 * at - 4) // 4)
        text = struct.pack(f"<{len(words)}I", *words)
        relocation = b"".join(struct.pack("<II", *r) for r in relocations)
        info = struct.pack("<6IH", 0xFFFFFFFF, labels.get("start", 0), 0, len(text), 0, 0,
                           0x102) + name.encode() + b"\0"
        header = 52 + 64
        info_at, text_at = header, header + (len(info) + 15 & ~15)
        relocation_at = text_at + len(text)
        sections_at = relocation_at + len(relocation)
        out = struct.pack("<16sHHIIIIIHHHHHH", b"\x7fELF\1\1\1", 0xFF80, 8, 1, labels.get("start", 0), 52,
                          sections_at, 1, 52, 32, 2, 40, 2, 0)
        out += struct.pack("<8I", 0x70000080, info_at, 0, 0, len(info), 0, 4, 4)
        out += struct.pack("<8I", 1, text_at, 0, 0, len(text), len(text) + 256, 7, 16)
        out = out.ljust(info_at, b"\0") + info
        out = out.ljust(text_at, b"\0") + text + relocation
        return out + bytes(40) + struct.pack("<10I", 0, 9, 0, 0, relocation_at, len(relocation), 0, 0, 4, 8)


def run_code(code, *args, strict=False, sim=None):
    """Runs a function of these words and returns its result."""
    m = Module()
    m += ["start"] + code
    s = sim or Sim(strict=strict)
    module = s.load(m.build(), start=False)
    return s.call_address(module.entry, *args)


class Processor(unittest.TestCase):
    def test_arithmetic(self):
        back = [jr(RA), NOP]
        self.assertEqual(run_code([mult(A0, A1), mfhi(V0)] + back, -3, 5), 0xFFFFFFFF)
        self.assertEqual(run_code([div(A0, A1), mflo(V0)] + back, -7, 2), 0xFFFFFFFD)
        self.assertEqual(run_code([div(A0, A1), mfhi(V0)] + back, -7, 2), 0xFFFFFFFF)
        self.assertEqual(run_code([slt(V0, A0, A1)] + back, -1, 1), 1)
        self.assertEqual(run_code([sltu(V0, A0, A1)] + back, -1, 1), 0)
        self.assertEqual(run_code([sra(V0, A0, 4)] + back, 0x80000000), 0xF8000000)
        self.assertEqual(run_code([sltiu(V0, A0, -1)] + back, 5), 1)

    def test_delay_slot_runs(self):
        self.assertEqual(run_code([addiu(V0, ZERO, 1), jr(RA), addiu(V0, V0, 2)]), 3)
        self.assertEqual(run_code([addiu(V0, ZERO, 1), ("beq", ZERO, ZERO, "to"), addiu(V0, V0, 2),
                                   addiu(V0, V0, 64), "to",
                                   jr(RA), NOP]), 3)

    def test_unaligned_words(self):
        s = Sim()
        at = s.alloc(16)
        s.write(at, bytes(range(1, 13)))
        load = [lwl(V0, 3, A0), lwr(V0, 0, A0), jr(RA), NOP]
        for i in range(4):
            self.assertEqual(run_code(load, at + i, sim=s), int.from_bytes(bytes(range(1 + i, 5 + i)),
                                                                           "little"))
            run_code([swl(A1, 3, A0), swr(A1, 0, A0), jr(RA), NOP], at + i, 0xAABBCCDD, sim=s)
            self.assertEqual(s.read(at, 12),
                             bytes(range(1, 1 + i)) + b"\xdd\xcc\xbb\xaa" + bytes(range(5 + i, 13)))
            s.write(at, bytes(range(1, 13)))

    def test_byte_and_half_loads(self):
        s = Sim()
        at = s.alloc(16)
        s.write(at, [0x8081FEFF])
        for word, value in ((lb(V0, 0, A0), 0xFFFFFFFF), (lbu(V0, 0, A0), 0xFF), (lh(V0, 2, A0), 0xFFFF8081),
                            (lhu(V0, 2, A0), 0x8081)):
            self.assertEqual(run_code([word, jr(RA), NOP], at, sim=s), value)

    def test_faults(self):
        for code, args, message in (
                ([lw(V0, 1, A0)], [0x100000], "unaligned"), ([lw(V0, 0, A0)], [0x200000],
                                                             "outside the memory"),
                ([sw(V0, 0, A0)], [0x1F801000], "outside the memory"), ([jr(A0), NOP], [0x300000], "jump"),
                ([7 << 16 | 0xD], [], "division by zero"), ([add(V0, A0, A0)], [0x7FFFFFFF], "overflow"),
                ([0x70000000], [], "not of MIPS I"), ([addiu(SP, SP, -0x7000), ("jal", "start"), NOP], [],
                                                      "")):
            with self.subTest(message=message), self.assertRaisesRegex(SimFault, message):
                run_code(code + [jr(RA), NOP], *args)

    def test_strict_finds_hazards(self):
        early = [lw(V0, 0, A0), addiu(V0, V0, 1), jr(RA), NOP]
        self.assertEqual(run_code(early, 0x1000), 1)
        with self.assertRaisesRegex(SimFault, "delay slot of its load"):
            run_code(early, 0x1000, strict=True)
        with self.assertRaisesRegex(SimFault, "HI/LO"):
            run_code([mflo(V0), mult(A0, A0), jr(RA), NOP], strict=True)
        # allowed: the pair that loads a word from any address, and a register the next instruction only
        # writes
        self.assertEqual(run_code([lwl(V0, 3, A0), lwr(V0, 0, A0), jr(RA), NOP], 0x1001, strict=True), 0)
        self.assertEqual(run_code([lw(V0, 0, A0), addiu(V0, ZERO, 1), jr(RA), NOP], 0x1000, strict=True), 1)

    def test_endless_loops_end(self):
        s = Sim(guard=100000)
        module = Module()
        module += ["start", "loop", addiu(T0, T0, 1), ("j", "loop"), NOP]
        with self.assertRaisesRegex(SimFault, "without waiting"):
            s.load(module.build())


class Kernel(unittest.TestCase):
    def test_relocation_and_exports(self):
        m = Module().use("loadcore", RegisterLibraryEntries=6)
        m += [0x41C00000, 0, 0x203] + list(struct.unpack("<2I", b"testlib\0")) + [("word", "start"),
                                                                                  ("word", "twice"), 0]
        m += ["start", addiu(SP, SP, -24), sw(RA, 20, SP), ("la", A0, "table"),
              ("jal", "RegisterLibraryEntries"), NOP,
              lw(RA, 20, SP), NOP, jr(RA), addiu(SP, SP, 24), "twice", jr(RA), addu(V0, A0, A0)]
        m.code.insert(0, "table")
        for base in (0, 0x123400):
            s = Sim(strict=True)
            module = s.load(m.build(), base=base)
            self.assertEqual(module.result, 0)
            self.assertEqual(len(s.exports("testlib")), 2)
            self.assertEqual(s.call("testlib", 1, 21), 42)
            self.assertEqual(s.load(m.build()).result, 0xFFFFFFFF & -212)      # there already

    def test_unknown_import(self):
        m = Module().use("nosuch", thing=33)
        m += ["start", ("j", "thing"), NOP]
        with self.assertRaisesRegex(SimFault, "nosuch ordinal 33"):
            Sim().load(m.build())

    def test_printf(self):
        s = Sim()
        at = s.alloc(256)
        s.write(at, b"%d|%5u|%-4x|%08X|%s|%c|%.3d|%+d|%%\0text\0")
        s.call("stdio", 4, at, -5, 42, 0xAB, 0xBEEF, at + 38 - 0, 0x41, 7, 3)
        expected = "-5|   42|ab  |0000BEEF|" + s.read(at + 38, 5).split(b"\0")[0].decode() + "|A|007|+3|%"
        self.assertEqual(s.printed(), expected)

    def test_memory_units(self):
        s = Sim()
        most = s.call("sysmem", 7)
        a, b = s.call("sysmem", 4, 0, 1, 0), s.call("sysmem", 4, 0, 257, 0)
        self.assertEqual(b - a, 256)
        self.assertEqual(s.call("sysmem", 4, 1, 256, 0) & 255, 0)
        self.assertEqual(most - s.call("sysmem", 7), 256 * 4)
        self.assertEqual(s.call("sysmem", 5, a), 0)
        self.assertEqual(s.call("sysmem", 5, a), 0xFFFFFFFF)
        self.assertEqual(s.call("sysmem", 4, 0, 0x200000, 0), 0)

    def threads(self):
        """Two threads: the start's, of priority 8, makes one of a priority given and signals it twice."""
        m = Module().use("thbase", CreateThread=4, StartThread=6).use("thsemap", CreateSema=4, SignalSema=6,
                                                                      WaitSema=8)
        m += ["start", addiu(SP, SP, -32), sw(RA, 28, SP), sw(S0, 24, SP), ("la", A0, "sema"),
              ("jal", "CreateSema"), NOP,
              addu(S0, V0, ZERO), ("la", A0, "thread"), ("jal", "CreateThread"), NOP, addu(A0, V0, ZERO),
              ("jal", "StartThread"), addu(A1, S0, ZERO), ("jal", "SignalSema"), addu(A0, S0, ZERO),
              ("la", T0, "log"),
              addiu(T1, ZERO, 100), lw(T2, 0, T0), NOP, sw(T2, 4, T0), ("jal", "SignalSema"),
              addu(A0, S0, ZERO),
              lw(RA, 28, SP), lw(S0, 24, SP), jr(RA), addiu(SP, SP, 32),
              "worker", addiu(SP, SP, -24), addu(S0, A0, ZERO), "again", ("jal", "WaitSema"),
              addu(A0, S0, ZERO), ("la", T0, "log"),
              lw(T1, 0, T0), NOP, addiu(T1, T1, 1), ("beq", ZERO, ZERO, "again"), sw(T1, 0, T0),
              "sema", 0, 0, 0, 5, "thread", 0x2000000, 0, ("word", "worker"), 0x800, "priority", 0, "log", 0,
              0]
        return m

    def test_priorities(self):
        for priority, seen in ((7, 1), (9, 0)):
            m = self.threads()
            m.code[m.code.index("priority") + 1] = priority
            s = Sim(strict=True)
            module = s.load(m.build())
            words = s.words(module.base, module.text_size // 4)
            place = next(i for i, w in enumerate(words) if w == 0x800) + 2
            self.assertEqual(s.words(module.base + 4 * place, 2), [2, seen])

    def timer_module(self, body):
        m = Module().use("timrman", AllocHardTimer=4, SetTimerHandler=20, SetupHardTimer=22,
                         StartHardTimer=23)
        m += ["start", addiu(SP, SP, -24), sw(RA, 20, SP), sw(S0, 16, SP), addiu(A0, ZERO, 1),
              addiu(A1, ZERO, 32),
              ("jal", "AllocHardTimer"), addiu(A2, ZERO, 1), addu(S0, V0, ZERO), addu(A0, S0, ZERO),
              lui(A1, 2), ori(A1, A1, 0x5800),
              ("la", A2, "handler"), ("jal", "SetTimerHandler"), addu(A3, ZERO, ZERO), addu(A0, S0, ZERO),
              addiu(A1, ZERO, 1),
              addu(A2, ZERO, ZERO), ("jal", "SetupHardTimer"), addiu(A3, ZERO, 1), ("jal", "StartHardTimer"),
              addu(A0, S0, ZERO)]
        m += body
        m += [lw(RA, 20, SP), lw(S0, 16, SP), addu(V0, ZERO, ZERO), jr(RA), addiu(SP, SP, 24),
              "handler", ("la", T0, "count"), lw(T1, 0, T0), lui(V0, 2), addiu(T1, T1, 1), sw(T1, 0, T0),
              jr(RA), ori(V0, V0, 0x5800),
              "count", 0]
        return m

    def test_timer_and_busy_waits(self):
        s = Sim(strict=True)
        # 153,600 clocks are 1/240 of a second; the start waits for the fifth without a call
        wait = [("la", T0, "count"), "wait", lw(T1, 0, T0), NOP, sltiu(T1, T1, 5), ("bne", T1, ZERO, "wait"),
                NOP]
        s.load(self.timer_module(wait).build())
        self.assertAlmostEqual(s.time, 5 / 240, places=6)
        s.run_clocks(36864000 - s.clocks)
        self.assertEqual(s.tick, 240)

    def test_time_does_not_depend_on_code(self):
        plain, slow = Sim(), Sim()
        plain.load(self.timer_module([]).build())
        slow.load(self.timer_module([addiu(T0, ZERO, 30000), "wait", addiu(T0, T0, -1),
                                     ("bne", T0, ZERO, "wait"), NOP]).build())
        for s in (plain, slow):
            s.run(1)
        self.assertGreater(slow.instructions, plain.instructions + 80000)
        self.assertEqual((plain.clocks, plain.tick), (slow.clocks, slow.tick))

    def test_loop_with_calls_and_writes(self):
        """A loop that tries for a lock, with a delay in each pass, waits for an interrupt without taking long."""
        body = ["wait", ("jal", "CpuSuspendIntr"), addiu(A0, SP, 24), lw(A0, 24, SP), ("jal", "CpuResumeIntr"), NOP,
                addiu(T0, ZERO, 1000), "delay", addiu(T0, T0, -1), ("bne", T0, ZERO, "delay"), NOP,
                ("la", T0, "count"), lw(T1, 0, T0), NOP, sltiu(T1, T1, 7), ("bne", T1, ZERO, "wait"), NOP]
        m = self.timer_module(body).use("intrman", CpuSuspendIntr=17, CpuResumeIntr=18)
        s = Sim(strict=True)
        s.load(m.build())
        self.assertAlmostEqual(s.time, 7 / 240, delta=0.0001)
        # Calls take time after the first 20,000: 10,000 passes of 3,000 instructions, then one pass for each 20 us
        self.assertLess(s.instructions, 40000000)

    def rpc_module(self):
        """A service whose function adds 1 to its first word and returns its buffer."""
        m = Module().use("sifcmd", RegisterRpc=17, SetRpcQueue=19, RpcLoop=22).use("thbase", CreateThread=4,
                                                                                   StartThread=6,
                                                                                   GetThreadId=20)
        m += ["start", addiu(SP, SP, -24), sw(RA, 20, SP), ("la", A0, "thread"), ("jal", "CreateThread"),
              NOP, addu(A0, V0, ZERO),
              ("jal", "StartThread"), NOP, lw(RA, 20, SP), addu(V0, ZERO, ZERO), jr(RA), addiu(SP, SP, 24),
              "server", addiu(SP, SP, -40), ("jal", "GetThreadId"), NOP, addu(A1, V0, ZERO),
              ("la", A0, "queue"),
              ("jal", "SetRpcQueue"), NOP, sw(ZERO, 16, SP), sw(ZERO, 20, SP), ("la", T0, "queue"),
              sw(T0, 24, SP),
              ("la", A0, "data"), addiu(A1, ZERO, 0x77), ("la", A2, "serve"), ("la", A3, "buffer"),
              ("jal", "RegisterRpc"), NOP,
              ("la", A0, "queue"), ("jal", "RpcLoop"), NOP,
              "serve", lw(T0, 0, A1), NOP, addiu(T0, T0, 1), sw(T0, 0, A1), sw(A0, 4, A1), sw(A2, 8, A1),
              jr(RA), addu(V0, A1, ZERO),
              "thread", 0x2000000, 0, ("word", "server"), 0x800, 20,
              "queue"] + [0] * 6 + ["data"] + [0] * 17 + ["buffer"] + [0] * 16
        return m.build()

    def test_remote_calls(self):
        s = Sim(strict=True)
        s.load(self.rpc_module())
        self.assertEqual(struct.unpack("<3I", s.rpc(0x77, 5, [41, 0], 12)), (42, 5, 8))
        first = s.rpc_start(0x77, 6, [1], 4, reply_ee=0x2000)
        with self.assertRaises(RuntimeError):
            s.rpc_start(0x77, 6)
        self.assertEqual(s.rpc_result(first), b"\2\0\0\0")
        self.assertEqual(s.words(0x2000, 1, s.ee), [2])
        with self.assertRaises(RuntimeError):
            s.rpc(0x78, 0)

    def test_dma_to_main_memory(self):
        s = Sim()
        at = s.alloc(256)
        s.write(at, [at + 64, 0x100000, 20, 0])
        s.write(at + 64, b"twenty bytes of data")
        n = s.call("sifman", 7, at, 1)
        self.assertEqual(s.call("sifman", 8, n), 0)
        s.run(0.001)
        self.assertEqual(s.call("sifman", 8, n), 0xFFFFFFFF)
        self.assertEqual(s.read(0x100000, 20, s.ee), b"twenty bytes of data")
        self.assertEqual(s.trace("sif_dma")[0].data, b"twenty bytes of data")


class Disc(unittest.TestCase):
    def setUp(self):
        self.file = tempfile.NamedTemporaryFile()
        self.file.write(b"".join(bytes([i]) * 2048 for i in range(64)))
        self.file.flush()
        self.addCleanup(self.file.close)
        self.sim = Sim(iso=self.file.name, cd_seek=0.02, cd_rate=2048 * 1000)
        self.at = self.sim.alloc(16 * 2048)

    def test_read_takes_its_time(self):
        s = self.sim
        s.call("cdvdman", 37, s.callback(7))
        self.assertEqual(s.call("cdvdman", 6, 5, 10, self.at, 0), 1)
        start = s.time
        self.assertEqual(s.call("cdvdman", 6, 5, 10, self.at, 0), 0)            # busy
        self.assertEqual(s.call("cdvdman", 11, 0), 0)
        self.assertAlmostEqual(s.time - start, 0.03, places=5)
        self.assertEqual(s.read(self.at, 20480), b"".join(bytes([i]) * 2048 for i in range(5, 15)))
        self.assertEqual([r.a0 for r in s.trace("callback")], [1])
        start = s.time
        s.call("cdvdman", 6, 15, 10, self.at, 0)                                # goes on: no seek
        s.call("cdvdman", 11, 0)
        self.assertLess(s.time - start, 0.011)

    def test_errors_and_break(self):
        s = self.sim
        s.cd_fault(7, error=0x30, times=1)
        for error in (0x30, 0):
            s.call("cdvdman", 6, 5, 4, self.at, 0)
            s.call("cdvdman", 11, 0)
            self.assertEqual(s.call("cdvdman", 8), error)
        s.call("cdvdman", 6, 60, 10, self.at, 0)
        s.call("cdvdman", 11, 0)
        self.assertEqual(s.call("cdvdman", 8), 0x20)                            # past the end
        s.write(self.at, bytes(20480))
        s.call("cdvdman", 6, 20, 10, self.at, 0)
        s.run(0.0255)
        s.call("cdvdman", 39)
        s.call("cdvdman", 11, 0)
        self.assertEqual(s.call("cdvdman", 8), 1)
        self.assertEqual(s.read(self.at, 20480),
                         b"".join(bytes([i]) * 2048 for i in range(20, 25)).ljust(20480, b"\0"))


def frames(count, flags=0, last=1, nibble=0x7, shift=0):
    """ADPCM frames of one value, without a filter; the last has other flags."""
    body = bytes([nibble | nibble << 4]) * 14
    return b"".join(bytes([shift, last if i == count - 1 else flags]) + body for i in range(count))


class SoundChip(unittest.TestCase):
    def setUp(self):
        self.sim = Sim(audio=True)
        self.sim.call("libsd", 4, 0)

    def set(self, name, voice, value):
        self.sim.call("libsd", 9 if name in ("SSA", "LSAX") else 5, voice_entry(name, voice), value)

    def switch(self, name, core, value):
        self.sim.call("libsd", 7, core_entry(name, core), value)

    def start(self, voice, data, pitch=0x1000, volume=0x3FFF, adsr1=0x000F, adsr2=0x1FC0, at=0x10000,
              loop=None):
        self.sim.write(at, data, self.sim.spu)
        for name, value in (("VOLL", volume), ("VOLR", volume), ("PITCH", pitch), ("ADSR1", adsr1),
                            ("ADSR2", adsr2), ("SSA", at)):
            self.set(name, voice, value)
        for core in 0, 1:
            for name in "MVOLL", "MVOLR":
                self.sim.call("libsd", 5, core_entry(name, core), 0x3FFF)
        self.switch("KON", voice // 24, 1 << voice % 24)
        if loop is not None:
            self.set("LSAX", voice, loop)

    def output(self):
        samples = struct.unpack(f"<{len(self.sim.audio()) // 2}h", self.sim.audio())
        return samples[::2], samples[1::2]

    def test_reset_state(self):
        self.assertEqual(self.sim.voices(), [])
        self.assertEqual((self.sim.core(0).mmix, self.sim.core(1).mmix), (0xFF0, 0xFFC))
        self.sim.run(0.01)
        self.assertEqual(self.sim.call("libsd", 8, core_entry("ENDX", 0)),
                         0xFFFFFF)    # all on the silent loop

    def test_one_shot(self):
        for core_voice in 3, 30:
            self.setUp()
            s = self.sim
            s.clear_audio()
            self.start(core_voice, frames(100))
            v = s.voice(core_voice)
            self.assertEqual((v.phase, v.endx, v.starts), ("attack", 0, 1))
            s.run(0.1)
            left, right = self.output()
            self.assertEqual(left, right)
            self.assertAlmostEqual(max(left), 0x7000, delta=8)
            self.assertAlmostEqual(sum(1 for n in left if n), 2800, delta=2)
            self.assertEqual((s.voice(core_voice).phase, s.voice(core_voice).endx), ("off", 1))
            end = s.trace("voice_end")
            self.assertEqual([(r.voice, r.reason) for r in end], [(core_voice, 1)])
            self.assertAlmostEqual(end[0].time - s.voice(core_voice).start_time, 2800 / 48000, places=6)

    def test_pitch(self):
        for pitch, length in (0x800, 5600), (0x2000, 1400), (0x1000, 2800):
            self.setUp()
            self.sim.clear_audio()
            self.start(0, frames(100), pitch=pitch)
            self.sim.run(0.2)
            self.assertAlmostEqual(sum(1 for n in self.output()[0] if n), length, delta=2)

    def test_volume_and_phase(self):
        self.sim.clear_audio()
        self.start(0, frames(100), volume=0x2000)
        self.set("VOLR", 0, 0x6000)
        self.sim.run(0.03)
        left, right = self.output()
        self.assertAlmostEqual(left[-1], 0x3800, delta=8)
        self.assertAlmostEqual(right[-1], -0x3800, delta=8)

    def test_loops(self):
        # flags 6 mark the second frame as the loop's start, 3 end and repeat it
        data = frames(1) + frames(1, last=6) + frames(2, last=3)
        data = bytes([0, 0]) + data[2:]
        self.start(0, data)
        self.assertEqual(self.sim.voice(0).lsa, 0x10000)
        self.sim.run(0.05)
        v = self.sim.voice(0)
        self.assertEqual((v.phase, v.lsa, v.endx), ("sustain", 0x10010, 1))
        self.assertIn(v.nax & ~15, (0x10010, 0x10020, 0x10030))

    def test_loop_address_written_after_key_on_stays(self):
        self.start(0, frames(1, last=4) + frames(1, last=3), loop=0x20000)
        self.sim.write(0x20000, frames(1, last=7), self.sim.spu)
        self.sim.run(0.01)
        self.assertEqual(self.sim.voice(0).nax & ~15, 0x20000)

    def test_position(self):
        self.start(0, frames(100))
        entry = voice_entry("NAX", 0)
        self.assertEqual(self.sim.call("libsd", 10, entry), 0x10002)
        self.sim.run((28 * 4 + 5) / 48000)
        self.assertEqual(self.sim.call("libsd", 10, entry), 0x10044)

    def test_release(self):
        self.start(0, frames(1, last=7), adsr2=0x1FC0 | 12)
        self.sim.run(0.02)
        self.assertEqual(self.sim.voice(0).envx, 0x7FFF)
        self.switch("KOFF", 0, 1)
        self.assertEqual(self.sim.voice(0).phase, "release")
        # a linear fall by 8 every other sample
        self.sim.run(2 * 0x7FFF / 8 / 48000 / 2)
        self.assertAlmostEqual(self.sim.voice(0).envx, 0x4000, delta=16)
        self.sim.run(0.1)
        self.assertEqual([(r.voice, r.reason) for r in self.sim.trace("voice_end")], [(0, 2)])

    def test_transfer(self):
        s = self.sim
        at = s.alloc(4096)
        s.write(at, bytes(range(256)) * 16)
        s.call("libsd", 26, 1, s.callback(3), 0x55)
        self.assertEqual(s.call("libsd", 17, 1, 0, at, 0x30000, 4096), 4096)
        self.assertEqual(s.call("libsd", 17, 1, 0, at, 0x30000, 4096), 0xFFFFFFFF)
        self.assertEqual(s.call("libsd", 19, 1, 1), 1)
        self.assertEqual(s.read(0x30000, 4096, s.spu), bytes(range(256)) * 16)
        self.assertEqual([(r.id, r.a0, r.a1, r.context) for r in s.trace("callback")], [(3, 1, 0x55, 0)])

    def test_block_transfer(self):
        s = self.sim
        at = s.alloc(0x2000)
        left, right = struct.pack("<h", 1000) * 256, struct.pack("<h", -2000) * 256
        s.write(at, (left + right) * 8)
        for core in 0, 1:
            for name in "MVOLL", "MVOLR":
                s.call("libsd", 5, core_entry(name, core), 0x3FFF)
        for name in "BVOLL", "BVOLR":
            s.call("libsd", 5, core_entry(name, 0), 0x7FFF)
        s.call("libsd", 21, 0, s.callback(1))
        s.clear_audio()
        self.assertEqual(s.call("libsd", 18, 0, 0x10, at, 0x2000), 0)
        s.run(0.001)
        self.assertEqual(s.call("libsd", 20, 0, 0), at + 0x800)
        s.run(0.05)
        a, b = self.output()
        self.assertAlmostEqual(a[-1], 1000, delta=5)
        self.assertAlmostEqual(b[-1], -2000, delta=5)
        # each half is 4 blocks of 256 samples, 5.33 ms each
        self.assertEqual(len(s.trace("callback")), (int(0.051 * 48000 / 256) + 2) // 4)
        s.call("libsd", 18, 0, 2, 0, 0)
        s.clear_audio()
        s.run(0.01)
        self.assertEqual(set(self.output()[0]), {0})

    def test_note_to_pitch(self):
        for args, pitch in (((60, 0, 60, 0), 0x1000), ((60, 0, 72, 0), 0x2000), ((60, 0, 48, 0), 0x800),
                            ((60, 64, 59, 64), 0x1000),
                            ((60, 0, 84, 0), 0x4000)):
            self.assertEqual(self.sim.call("libsd", 13, *args), pitch)
        self.assertEqual(self.sim.call("libsd", 14, 60, 0, 0x2000) >> 8, 72)


class Traces(unittest.TestCase):
    def trace(self, *writes):
        s = Sim()
        for name, voice, value in writes:
            s.call("libsd", 5, voice_entry(name, voice), value)
        return s.trace()

    def test_order_within_a_tick(self):
        a = self.trace(("VOLL", 0, 1), ("VOLR", 0, 2), ("VOLL", 0, 3))
        b = self.trace(("VOLR", 0, 2), ("VOLL", 0, 1), ("VOLL", 0, 3))
        c = self.trace(("VOLR", 0, 2), ("VOLL", 0, 3), ("VOLL", 0, 1))
        self.assertEqual(compare_traces(a, b), [])
        self.assertEqual(len(compare_traces(a, b, exact=True)), 2)
        self.assertEqual(compare_traces(a, c), [(0, ("VOLL", 0), [1, 3], [3, 1])])

    def test_repeats(self):
        trace = self.trace(("PITCH", 5, 7), ("PITCH", 5, 7), ("PITCH", 5, 8), ("PITCH", 5, 7))
        self.assertEqual([r.value for r in without_repeats(trace)], [7, 8, 7])


class Conformance(unittest.TestCase):
    def result(self, *writes, checks=()):
        s = Sim()
        for name, voice, value in writes:
            s.call("libsd", 5, voice_entry(name, voice), value)
        return harness.Run([harness.Check(0, *c) for c in checks], [], s.trace(), None, 0)

    def test_differences_are_seen(self):
        a = self.result(("VOLL", 0, 1), ("PITCH", 3, 2), checks=[("sound", "#1"), ("free", 5)])
        self.assertEqual(harness.compare(a, a), [])
        self.assertEqual(harness.compare(a, self.result(("PITCH", 3, 2), ("VOLL", 0, 1),
                                                        checks=[("sound", "#1"), ("free", 5)])), [])
        for b in (self.result(("VOLL", 0, 1), ("PITCH", 3, 3), checks=[("sound", "#1"), ("free", 5)]),
                  self.result(("VOLL", 0, 1), checks=[("sound", "#1"), ("free", 5)]),
                  self.result(("VOLL", 0, 1), ("PITCH", 3, 2), checks=[("sound", "#1"), ("free", 6)]),
                  self.result(("VOLL", 0, 1), ("PITCH", 3, 2), checks=[("sound", "#1")])):
            for exact in False, True:
                self.assertNotEqual(harness.compare(a, b, exact), [])
                self.assertNotEqual(harness.compare(b, a, exact), [])

    def test_adpcm(self):
        wave = [0x3000, -0x3000] * 28 + [i * 100 for i in range(28)]
        s = Sim(audio=True)
        s.write(0x10000, makebank.adpcm(wave), s.spu)
        for name, value in (("VOLL", 0x3FFF), ("PITCH", 0x1000), ("ADSR1", 0x000F), ("ADSR2", 0x1FC0)):
            s.call("libsd", 5, voice_entry(name, 0), value)
        for core in 0, 1:
            s.call("libsd", 5, core_entry("MVOLL", core), 0x3FFF)
        s.call("libsd", 9, voice_entry("SSA", 0), 0x10000)
        s.clear_audio()
        s.call("libsd", 7, core_entry("KON", 0), 1)
        s.run(0.01)
        out = struct.unpack(f"<{len(s.audio()) // 2}h", s.audio())[1 + 2 * 28 - 1::2]
        for i in range(28, 83):         # past the attack
            self.assertAlmostEqual(out[i + 1 - 28], wave[i], delta=260)     # half a step of the ramp


if __name__ == "__main__":
    unittest.main()
