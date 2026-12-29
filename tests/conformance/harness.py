# SPDX-License-Identifier: MIT
"""Runs scenarios on two builds of the sound driver in tools/iopsim and compares what they do. See run.py.

A scenario is a function in a file sc_*.py of this folder:

    from harness import scenario

    @scenario()
    def one_sound(d):
        d.start()
        bank = d.bank(makebank.block_bank([...]))
        h = d.cmd(0x11, bank, 0, 0x400, 0, 0, 0)
        d.check("sound", d.handle(h))
        d.ticks(100)

What it records with d.check, and what the driver writes to the sound chip, reads from the disc and sends to
the main processor in each tick, must be the same for both. Texts and addresses in the IOP's memory are not
compared.
"""
import collections
import fnmatch
import glob
import importlib
import os
import struct
import tempfile
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
for _path in (HERE, os.path.join(HERE, "..", "..", "tools", "iopsim")):
    if _path not in sys.path:
        sys.path.insert(0, _path)
import makebank  # noqa: E402
from iopsim import Sim, SimFault, compare_traces  # noqa: E402

COMMANDS, LOADS = 0x123456, 0x123457
KINDS = ("sd_init", "set_param", "set_switch", "set_addr", "core_attr", "effect", "clear_effect",
         "clean_effect",
         "voice_trans", "block_trans",
         "cd_read", "cd_command", "sif_dma", "sif_command", "other_data", "callback")
PACKET = 0x100000           # where the main processor's memory has the status packet
EE_DATA = 0x400000          # and the data of scenarios, from here up
SCENARIOS = {}


class Version(str):
    """The name of a build, which compares by its numbers, also with a plain string: "2.9.13" comes after "2.9.8".
    An "m" at the end is a second build of the same version, with music, which comes after the first. "3.1.4p24" is a
    later pre-release of 3.1.4, a version of its own."""

    def _key(self):
        number, _, release = self.rstrip("m").partition("p")
        return [int(n) for n in number.split(".")], int(release or 0), self.endswith("m")

    def __lt__(self, other):
        return self._key() < Version(other)._key()

    def __le__(self, other):
        return self._key() <= Version(other)._key()

    def __gt__(self, other):
        return self._key() > Version(other)._key()

    def __ge__(self, other):
        return self._key() >= Version(other)._key()

    @property
    def number(self):
        """The version of which it is a build, a plain string."""
        return self.rstrip("m")

    @property
    def music(self):
        """Whether the build has music."""
        return self in MUSIC

    @property
    def streams(self):
        """Whether the build has streams."""
        return self not in NO_STREAMS


MUSIC = ("2.6.8", "2.8.2", "2.9.3", "2.9.8", "3.0.0", "3.0.1", "3.1.7m")
NO_STREAMS = ("3.0.1", "3.1.4p24")
NO_REVERB = ("3.1.4p24",)
VERSIONS = tuple(map(Version, ("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4",
                               "3.1.4p24", "3.1.7", "3.1.7m")))
SINCE_282 = VERSIONS[1:]        # what 2.6.8 does not have
SINCE_293 = VERSIONS[2:]        # nor 2.8.2
Scenario = collections.namedtuple("Scenario", "id function iso versions args options skip")
Check = collections.namedtuple("Check", "tick name value")
# low: uses of low memory, which are not compared.
Run = collections.namedtuple("Run", "checks notes trace error seconds low", defaults=((),))


def scenario(name=None, iso=False, versions=VERSIONS, args=(), options=None, skip=(), music=None, streams=None):
    """Makes a function a scenario, known as file.name: name is the function's unless given.

    iso: whether it needs the game's disc (then it is left out without --iso), or the path of an image, or a
    function that returns one. versions: those it is for; "3.1.7" stands for both its builds. music: True or
    False if it is only for builds with music, or without; streams the same for streams. args: the module's load arguments. options: those of iopsim.Sim, such as
    cd_seek. skip: kinds of trace records that are not to be compared."""
    def add(function):
        file = function.__module__.removeprefix("sc_")
        builds = tuple(v for v in VERSIONS if (v in versions or v.number in versions) and music in (None, v.music)
                       and streams in (None, v.streams))
        entry = Scenario(f"{file}.{name or function.__name__}", function, iso, builds, tuple(args),
                         dict(options or {}),
                         tuple(skip))
        if entry.id in SCENARIOS and SCENARIOS[entry.id].function.__code__ is not function.__code__:
            raise ValueError(f"two scenarios {entry.id}")
        SCENARIOS[entry.id] = entry
        return function
    return add


def find_scenarios():
    for path in sorted(glob.glob(os.path.join(HERE, "sc_*.py"))):
        importlib.import_module(os.path.basename(path)[:-3])
    return SCENARIOS


def select(patterns):
    """The scenarios whose id is, or matches, one of the patterns; a file's name alone stands for all of its
    own."""
    found = find_scenarios()
    if not patterns:
        return list(found.values())
    def named(s, p):
        return p in (s.id, s.id.split(".")[0]) or fnmatch.fnmatchcase(s.id, p)
    out = [s for s in found.values() if any(named(s, p) for p in patterns)]
    if not out:
        raise SystemExit(f"no scenario matches {' '.join(patterns)}")
    return out


def signed(word):
    return (word & 0xFFFFFFFF ^ 0x80000000) - 0x80000000


def _payload(words):
    """The bytes of a call: words, and bytes that go in as they are."""
    return b"".join(w if isinstance(w, (bytes, bytearray)) else struct.pack("<I", w & 0xFFFFFFFF)
                    for w in words)


def set_formats(version):
    """Lets makebank make the banks that a version takes."""
    makebank.driver = version
    makebank.block_version = 1 if version < "3.0.0" else 3
    makebank.music_version = 1 if version < "3.1.3" else 2


class Driver:
    """The module of a scenario, loaded and not started. `sim` is the simulator, `packet` the address of the
    status packet in sim.ee, `version` one of VERSIONS, and `reply` the words of the last reply of the command
    service."""

    def __init__(self, module, version, iso=None, args=(), options=None, strict=False):
        self.version, self.packet, self.reply = Version(version), PACKET, []
        set_formats(self.version)
        self.checks, self.notes = [], []
        self._labels, self._ee = {}, EE_DATA
        if self.version < "2.9.3":
            options = {"root": tempfile.gettempdir(), **(options or {})}        # for bank()
        self.sim = Sim(iso=iso, **{"strict": strict, **(options or {})})
        self.failures = []
        self._module, self._args = module, args

    def _load(self):
        self.module = self.sim.load(self._module, self._args, name="989SND.IRX")

    # ---- calls ----

    def start(self, *extra):
        """Command 0, with the status packet's address and extra words (PAL's flags, 0 unless given), and a
        tick."""
        self.cmd(0, self.packet, *(extra or ([0] if self.version >= "2.9.8" else [])))
        self.ticks(1)

    def cmd(self, number, *words, reply=3):
        """A command of service 0x123456; its result, signed. Words may be negative, and bytes stand for a
        last part that is not words. `reply` is how many words of the reply are asked for, all of which are
        then in d.reply."""
        payload = _payload(words)
        raw = self.sim.rpc(COMMANDS, number, payload, 4 * max(reply, 3))
        self.reply = [signed(w) for w in struct.unpack(f"<{len(raw) // 4}I", raw)]
        return self.reply[1] if len(self.reply) > 1 else None

    def batch(self, *commands):
        """Commands sent in one call, each a tuple of its number and words; their results."""
        body = struct.pack("<I", len(commands))
        for number, *words in commands:
            if self.version < "2.9.3":      # 28 bytes of arguments, and the number behind them
                body += struct.pack("<28sI", _payload(words), number)
            else:
                body += struct.pack("<hh", number, 4 * len(words)) + _payload(words)
        self.cmd(0x4D, body, reply=len(commands) + 2)
        return self.reply[1:-1]

    def load(self, number, *words):
        """A call of the loading service, 0x123457; its result, signed."""
        payload = _payload(words)
        return signed(struct.unpack("<I", self.sim.rpc(LOADS, number, payload, 4))[0])

    def bank(self, data, source="ee", link=True):
        """Loads the bytes of a bank from the main processor's memory ("ee", command 0x57) or the IOP's
        ("iop", 0x59), and connects the banks (command 8). 2.8.2 has neither and gets them from a file, 0x02. The
        bank's handle, or 0."""
        if self.version < "2.9.3":
            handle = self.file_load(2, data)
        elif source == "ee":
            handle = self.load(0x57, self.ee_data(data))
        else:
            at = self.sim.alloc(len(data))
            self.sim.write(at, data)
            handle = self.load(0x59, at)
            self.sim.free(at)
        if link:
            self.cmd(8)
        return handle

    def file_load(self, number, data, offset=0):
        """Command 0x02 or 0x04 of the loading service, with a file that has these bytes and is gone afterwards."""
        with tempfile.NamedTemporaryFile(prefix="bank-") as f:
            f.write(data)
            f.flush()
            return self.load(number, offset, f"host:{os.path.basename(f.name)}".encode() + b"\0")

    def ee_data(self, data):
        """Puts bytes into the main processor's memory, at a new place each time; the address."""
        at = self._ee
        self.sim.ee[at:at + len(data)] = bytes(data)
        self._ee += len(data) + 4095 & ~4095
        return at

    def leave(self, size):
        """Takes the IOP's memory behind the module but for `size` bytes, so that two drivers of different sizes
        have the same left: the pieces in which a bank is read go by it."""
        most = self.sim.call("sysmem", 7)
        if most > size and not self.sim.call("sysmem", 4, 0, most - size, 0):
            raise MemoryError("the padding")

    # ---- time ----

    def with_a_tick_in(self, call, n, count="tick_after"):
        """Does call() and lets a tick come due at the n-th call of a library's function in it, by any thread. (its
        result, whether the tick came in it). A call by sim.call needs priority=100, or the driver's thread has to wait
        for its end. Which n is where differs from driver to driver: a scenario tries as many for each, lets the same
        time go by for each, and checks which orders of writes occur, not for which n; and the writes are not compared
        otherwise (skip). With count="tick_at" n counts instructions, for places with no call of a library."""
        tick = self.sim.tick
        self.sim.option(count, n)
        result = call()
        self.sim.option(count, 0)
        return result, self.sim.tick > tick

    def ticks(self, count=1):
        """Goes on until the driver's timer has fired `count` more times and it has done its work."""
        goal = self.sim.tick + count
        deadline = self.sim.time + count / 100 + 1
        while self.sim.tick < goal:
            if self.sim.time > deadline:
                raise TimeoutError(f"the timer has not fired {count} times")
            self.sim.run(1 / 2400)

    def run(self, seconds):
        self.sim.run(seconds)

    # ---- records ----

    def handle(self, value):
        """A stand-in for an address or handle that may differ between modules: "#1" for the first one seen,
        and so on. 0 and -1 stay."""
        value &= 0xFFFFFFFF
        if value in (0, 0xFFFFFFFF):
            return signed(value)
        return self._labels.setdefault(value, f"#{len(self._labels) + 1}")

    def check(self, name, value, expected=None):
        """Records a value that must be the same for both modules, and, if given, the expected one."""
        self.checks.append(Check(self.sim.tick, name, value))
        if expected is not None and value != expected:
            got, wanted = _first_difference(value, expected)
            self.failures.append(f"tick {self.sim.tick}: {name} is {got}, expected {wanted}")
        return value

    def voice(self, number, *more):
        """The registers of a voice, 0 to 47, and what it does, as a dictionary to check. `more` names other
        fields of iopsim.VoiceState, such as envx and nax, which move with every sample."""
        v = self.sim.voice(number)
        names = "volume_left volume_right pitch adsr1 adsr2 ssa lsa phase dry_left dry_right "
        names = (names + "wet_left wet_right starts").split()
        return {n: getattr(v, n) for n in [*names, *more]}

    def playing(self):
        """The numbers of the voices that sound."""
        return [v.number for v in self.sim.voices()]

    def core(self, number):
        """The registers of a core, 0 or 1, as a dictionary to check."""
        c = self.sim.core(number)._asdict()
        for name in "number now_left now_right endx tsa voice_transfer block_transfer".split():
            del c[name]
        return c

    def packet_words(self, count=8):
        """The words of the status packet in the main processor's memory. 2.6.8 has none: see status()."""
        return self.sim.words(self.packet, count, self.sim.ee)

    def status(self):
        """What the driver last told the main processor of a data read: its state and its error. They are words 0 and 4 of
        the packet; 2.6.8 sends them as commands that set the software registers 8 and 9 there."""
        if self.version >= "2.8.2":
            words = self.packet_words(5)
            return words[0], words[4]
        registers = {8: 0, 9: 0}
        for r in self.sim.trace("sif_command"):
            if r.command == 0x80000001:
                registers.update([struct.unpack("<II", r.data[:8])])
        return registers[8], registers[9]

    def note(self, text):
        """Something to print with the result; not compared."""
        self.notes.append(f"tick {self.sim.tick}: {text}")


def run_scenario(entry, module, version, iso, strict=False):
    d = Driver(module, version, iso, entry.args, entry.options, strict)
    error = None
    try:
        d._load()
        entry.function(d)
    except SimFault as e:
        error = f"fault: {e}"
    except Exception as e:
        stack = traceback.extract_tb(e.__traceback__)
        lines = [f.lineno for f in stack if os.path.basename(f.filename).startswith("sc_")]
        place = f" (line {lines[-1]})" if lines else "\n" + traceback.format_exc()
        error = f"{type(e).__name__}: {e}{place}"
    if d.failures and not error:
        error = "\n".join(d.failures)
    out = Run(d.checks, d.notes, [r for r in d.sim.trace() if r.kind in KINDS and r.kind not in entry.skip],
              error, d.sim.time, d.sim.trace("low_memory"))
    d.sim.close()
    return out


def show(value):
    if isinstance(value, bool) or not isinstance(value, int):
        if isinstance(value, (list, tuple)) and not hasattr(value, "_fields"):
            return "[" + ", ".join(map(show, value)) + "]"
        if isinstance(value, dict):
            return "{" + ", ".join(f"{k}: {show(v)}" for k, v in value.items()) + "}"
        return repr(value)
    return str(value) if -10 < value < 10 else f"{value} ({value & 0xFFFFFFFF:#x})"


def _first_difference(a, b):
    """The part in which two values differ, for long ones."""
    if isinstance(a, dict) and isinstance(b, dict):
        a, b = ({k: v for k, v in x.items() if y.get(k) != v} for x, y in ((a, b), (b, a)))
    elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b) and len(a) > 4:
        i = next(i for i in range(len(a)) if a[i] != b[i])
        return f"at {i}: {show(a[i])}", f"at {i}: {show(b[i])}"
    return show(a), show(b)


def _key(key):
    return f"{key[0]}[{key[1]}]" if len(key) > 1 else key[0]


def compare(reference, module, exact=False, everything=False):
    """What differs between two runs, as lines: the first check and the first record that do, or all."""
    out = []
    pairs = list(zip(reference.checks, module.checks))
    bad = [(a, b) for a, b in pairs if (a.name, a.value) != (b.name, b.value)]
    if bad or len(reference.checks) != len(module.checks):
        out.append(f"checks: {len(bad)} of {len(pairs)} differ, {len(reference.checks)} made with the "
                   f"reference and {len(module.checks)} with the module")
        for a, b in bad if everything else bad[:1]:
            x, y = _first_difference(a.value, b.value) if a.name == b.name else (a.name, b.name)
            out.append(f"  tick {a.tick}: {a.name}: reference {x}, module {y}")
    late = [(a, b) for a, b in pairs if a.tick != b.tick]
    if late:
        a, b = late[0]
        out.append(f"time: {a.name} was checked at tick {a.tick} with the reference, "
                   f"{b.tick} with the module")
    different = compare_traces(reference.trace, module.trace, KINDS, exact)
    if different:
        ticks = len({x.tick for x in different})
        out.append(f"trace: {len(different)} differences in {ticks} ticks, of {len(reference.trace)} records "
                   f"with the reference and {len(module.trace)} with the module")
        for tick, key, a, b in different if everything else different[:1]:
            if exact:
                x, y = (f"{_key(v[0][0])} {show(v[0][1])}" if v else "nothing" for v in (a, b))
                out.append(f"  tick {tick}, record {key + 1} of the tick: reference {x}, module {y}")
                continue
            a, b = a or [], b or []
            i = next((i for i in range(min(len(a), len(b))) if a[i] != b[i]), min(len(a), len(b)))
            x, y = (show(v[i]) if i < len(v) else "nothing" for v in (a, b))
            out.append(f"  tick {tick}: {_key(key)}, number {i + 1} of the tick: reference {x}, module {y}")
    return out
