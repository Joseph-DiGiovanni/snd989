# SPDX-License-Identifier: MIT
"""A deterministic simulator of the PlayStation 2's IOP that runs a sound module and shows what it does.

    from iopsim import Sim
    sim = Sim(iso="game.iso")
    module = sim.load("driver.irx")
    reply = sim.rpc(0x123456, 0, [0x100000], reply_size=12)
    sim.run(5)
    for record in sim.trace(): print(record)

See README.md. Times are in seconds unless a name says clocks, of which there are 36,864,000 a second.
"""
import collections
import ctypes
import fcntl
import os
import struct
import subprocess
import wave

CLOCKS_PER_SECOND = 36864000
CLOCKS_PER_SAMPLE = 768
HERE = os.path.dirname(os.path.abspath(__file__))
LIBRARY = os.path.join(HERE, "..", "..", "build", "iopsim", "libiopsim.so")

VOICE_REGISTERS = ["VOLL", "VOLR", "PITCH", "ADSR1", "ADSR2", "ENVX", "VOLXL", "VOLXR"]
CORE_REGISTERS = ["MMIX", "MVOLL", "MVOLR", "EVOLL", "EVOLR", "AVOLL", "AVOLR", "BVOLL", "BVOLR", "MVOLXL",
                  "MVOLXR",
                  "PMON", "NON", "KON", "KOFF", "ENDX", "VMIXL", "VMIXEL", "VMIXR", "VMIXER", "ESA", "EEA",
                  "TSA", "IRQA"]
VOICE_ADDRESSES = ["SSA", "LSAX", "NAX"]
CORE_ATTRIBUTES = {2: "EFFECT_ENABLE", 4: "IRQ_ENABLE", 6: "MUTE_ENABLE", 8: "NOISE_CLOCK", 10: "SPDIF_MODE"}
REGISTERS = VOICE_REGISTERS + CORE_REGISTERS + VOICE_ADDRESSES
SWITCHES = ("PMON", "NON", "KON", "KOFF", "ENDX", "VMIXL", "VMIXEL", "VMIXR", "VMIXER")
PHASES = ["off", "attack", "decay", "sustain", "release"]

# kind: the names of the arguments a record of it holds
KINDS = {
    "sd_init": "flag", "set_param": "entry value", "set_switch": "entry value", "set_addr": "entry value",
    "core_attr": "entry value", "effect": "core mode depth_left depth_right delay feedback",
    "clear_effect": "core channel mode", "clean_effect": "core channel mode",
    "voice_trans": "channel mode spu size iop result",
    "block_trans": "channel mode size skip iop result", "voice_end": "voice reason",
    "cd_read": "sector count buffer tries mode result", "cd_command": "function result",
    "cd_done": "function error",
    "sif_dma": "ee iop size attr", "rpc_call": "service function size call",
    "rpc_reply": "service function size call",
    "printf": "", "callback": "id a0 a1 a2 a3", "hook": "pc a0 a1 a2 a3 ra",
    "low_memory": "address size write pc",
    "other_data": "ee iop size mode", "handler": "which channel set", "timer": "on source prescale compare",
    "file": "what argument file result", "race": "what to iop size", "dma_done": "channel what",
    "sif_command": "command size ee iop more",
}
KIND_NAMES = [None] + list(KINDS)
KIND_FIELDS = {k: v.split() for k, v in KINDS.items()}
# Addresses in the IOP's memory, and numbers of the simulator's, that differ between two modules that do the
# same.
PRIVATE = {"iop", "buffer", "call", "pc", "ra", "file", "set"}
SIGNED = {"depth_left", "depth_right", "result", "delay", "feedback", "channel"}
# What compare_traces looks at unless told otherwise.
OBSERVABLE = ("sd_init", "set_param", "set_switch", "set_addr", "core_attr", "effect", "clear_effect",
              "clean_effect",
              "voice_trans",
              "block_trans", "cd_read", "cd_command", "sif_dma", "rpc_reply", "printf", "callback",
              "other_data", "sif_command")
RECORD = struct.Struct("<QIHh6I3I4x")


class SimFault(Exception):
    """The module did something the console would not survive, or that the simulator does not have."""


def register_name(entry):
    """The register of a libsd entry number: (name, core or voice number), voices counted 0 to 47."""
    core, voice, index = entry & 1, entry >> 1 & 31, entry >> 8
    name = REGISTERS[index] if index < len(REGISTERS) else f"?{entry:04x}"
    return name, core * 24 + voice if index < 8 or index >= 0x20 else core


def voice_entry(name, voice):
    """The libsd entry number of a voice's register, by its name in VOICE_REGISTERS or VOICE_ADDRESSES."""
    return REGISTERS.index(name) << 8 | (voice % 24) << 1 | voice // 24


def core_entry(name, core):
    """The libsd entry number of a core's register, by its name in CORE_REGISTERS."""
    index = REGISTERS.index(name)
    return index << 8 | (0x80 if 9 <= index <= 0x12 else 0) | core


class Record:
    """An event of the trace. Arguments are attributes by their names in KINDS, and `register` and `where` for
    a write to a register. `context` is the thread, 0 for an interrupt or -1 for the hardware."""
    __slots__ = ("time_clocks", "tick", "kind", "context", "args", "crc", "data", "register", "where")

    def __init__(self, time, tick, kind, context, args, crc, data):
        self.time_clocks, self.tick, self.kind, self.context = time, tick, kind, context
        names = KIND_FIELDS[kind]
        self.args = {n: v - (1 << 32) if n in SIGNED and v >> 31 else v for n, v in zip(names, args)}
        self.crc, self.data = crc, data
        self.register = self.where = None
        if kind in ("set_param", "set_switch", "set_addr"):
            self.register, self.where = register_name(self.args["entry"])
        elif kind == "core_attr":
            self.register = CORE_ATTRIBUTES.get(self.args["entry"] & ~1, "?")
            self.where = self.args["entry"] & 1

    def __getattr__(self, name):
        if name in Record.__slots__ or name not in self.args:
            raise AttributeError(name)
        return self.args[name]

    @property
    def time(self):
        return self.time_clocks / CLOCKS_PER_SECOND

    @property
    def text(self):
        return self.data.decode("latin-1")

    def key(self):
        """What the record writes to: the order of records of one key counts, of different ones it may not."""
        if self.register:
            return self.register, self.where
        if self.kind in ("voice_trans", "block_trans"):
            return self.kind, self.args["channel"]
        return (self.kind,)

    def content(self):
        """What it writes, without what may differ between two modules that do the same."""
        if self.register:
            return self.args["value"]
        values = tuple(v for n, v in self.args.items() if n not in PRIVATE)
        return values + (self.crc,) if self.crc else values

    def __repr__(self):
        head = f"{self.time:10.6f} {self.tick:6} {self.context:3} {self.kind:11}"
        if self.register:
            value = self.args["value"]
            if self.register in SWITCHES:
                value = f"{value:#08x} {bits(value)}"
            else:
                value = f"{value:#x}"
            return f"{head} {self.register}[{self.where}] = {value}"
        if self.kind in ("printf", "file") and self.data:
            return f"{head} {self.text!r} " + " ".join(f"{n}={v}" for n, v in self.args.items())
        tail = " ".join(f"{n}={v}" if isinstance(v, int) and abs(v) < 4096 else f"{n}={v:#x}" for n,
                        v in self.args.items())
        if self.data:
            tail += " data=" + self.data[:32].hex(" ", 4) + ("..." if len(self.data) > 32 else "")
        elif self.crc:
            tail += f" crc={self.crc:08x}"
        return f"{head} {tail}"


def bits(mask):
    """The numbers of the bits set, as "0,3-5"."""
    out, i = [], 0
    while mask >> i:
        if mask >> i & 1:
            j = i
            while mask >> j + 1 & 1:
                j += 1
            out.append(str(i) if i == j else f"{i}-{j}")
            i = j
        i += 1
    return "{" + ",".join(out) + "}"


def without_repeats(trace):
    """The trace without the writes to registers that change nothing: key-ons and key-offs of no voice, and
    values a register already has from an earlier write in the trace."""
    held, out = {}, []
    for r in trace:
        if r.register in ("KON", "KOFF"):
            if not r.value:
                continue
        elif r.register and r.register != "ENDX" and not (r.register in ("VOLL", "VOLR", "MVOLL",
                                                                         "MVOLR") and r.value & 0x8000):
            if held.get(r.key()) == r.value:
                continue
            held[r.key()] = r.value
        elif r.kind == "sd_init":
            held.clear()
        out.append(r)
        if r.kind == "set_switch" and r.register == "KON":      # which moves the loop address
            for v in range(24):
                if r.value >> v & 1:
                    held.pop(("LSAX", r.where * 24 + v), None)
    return out


Difference = collections.namedtuple("Difference", "tick key a b")


def compare_traces(a, b, kinds=OBSERVABLE, exact=False, ticks=True, limit=None):
    """The differences between two traces (lists of Record), each (tick, key, values in a, values in b).

    Within a tick, records that write to different things may come in any order, and those that write to the
    same thing must be the same and in the same order. With `exact`, the order of all of them counts, and the
    key is the place in the tick. Without `ticks`, the traces are taken as a single tick. Addresses in the
    IOP's memory are left out."""
    def group(trace):
        out = {}
        for r in trace:
            if r.kind not in kinds:
                continue
            tick = out.setdefault(r.tick if ticks else 0, {})
            if exact:
                tick[len(tick)] = [(r.key(), r.content())]
            else:
                tick.setdefault(r.key(), []).append(r.content())
        return out
    left, right, out = group(a), group(b), []
    for tick in sorted(left.keys() | right.keys()):
        x, y = left.get(tick, {}), right.get(tick, {})
        for key in list(x) + [k for k in y if k not in x]:
            if x.get(key) != y.get(key):
                out.append(Difference(tick, key, x.get(key), y.get(key)))
                if limit and len(out) >= limit:
                    return out
    return out


Module = collections.namedtuple("Module", "name version base size text_size entry gp result")
Call = collections.namedtuple("Call", "number reply_size")
_VOICE = ("volume_left volume_right now_left now_right pitch adsr1 adsr2 ssa lsa nax phase envx endx "
          "dry_left dry_right "
          "wet_left wet_right noise modulated starts start_time end_time output").split()
_CORE = ("volume_left volume_right now_left now_right effect_left effect_right input_left "
         "input_right block_left block_right "
         "mmix attr esa eea tsa irqa endx effect_mode effect_depth_left effect_depth_right "
         "effect_delay effect_feedback "
         "voice_transfer block_transfer").split()
VoiceState = collections.namedtuple("VoiceState", ["number"] + _VOICE)
CoreState = collections.namedtuple("CoreState", ["number"] + _CORE)
ThreadState = collections.namedtuple("ThreadState",
                                     "id priority status wait_type wait_id pc entry stack stack_size wakeups")
_THREAD_STATUS = {1: "run", 2: "ready", 4: "wait", 16: "dormant"}
_WAIT = {1: "sleep", 2: "delay", 3: "semaphore", 4: "event flag", 100: "disc", 101: "sif", 102: "vblank"}


class _Module(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char * 64)]
    _fields_ += [(n, ctypes.c_uint32) for n in "version base size text_size entry gp".split()]


_library = None


def _load_library():
    global _library
    if _library is None:
        os.makedirs(os.path.dirname(LIBRARY), exist_ok=True)
        with open(LIBRARY + ".lock", "w") as lock:      # several processes may want to build it
            fcntl.flock(lock, fcntl.LOCK_EX)
            subprocess.run(["make", "-s", "-C", HERE], check=True)
            lib = ctypes.CDLL(LIBRARY)
        p, u32, u64, i, s = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint64, ctypes.c_int, ctypes.c_char_p
        for name, result, args in (
                ("new", p, []), ("free", None, [p]), ("option", i, [p, s, u64]), ("message", s, [p]),
                ("clear_fault", None, [p]),
                ("time", u64, [p]), ("tick", u32, [p]), ("instructions", u64, [p]), ("memory", p, [p, i]),
                ("set_disc", i, [p, s]),
                ("set_root", None, [p, s]), ("alloc", u32, [p, u32, u32]), ("release", i, [p, u32]),
                ("run", i, [p, u64]),
                ("load", i, [p, s, u32, s, u32]), ("module", ctypes.POINTER(_Module), [p, i]),
                ("call", i, [p, u32, p, i, i, u32]), ("result", i, [p, i, p]), ("function", u32, [p, s, i]),
                ("library", i, [p, i, p, p, p]), ("callback", u32, [p, i, u32, i]),
                ("hook", None, [p, u32, i]), ("reached", p, [p]),
                ("trace", u32, [p, p, p, p]), ("trace_clear", None, [p]),
                ("cd_fault", i, [p, u32, u32, u32, i]),
                ("voice_state", None, [p, i, p]), ("core_state", None, [p, i, p]), ("wav", u64, [p, p]),
                ("wav_clear", None, [p]),
                ("thread_state", i, [p, i, p]), ("rpc", i, [p, u32, u32, s, u32, u32, u32]),
                ("rpc_result", i, [p, i, p])):
            f = getattr(lib, "iopsim_" + name)
            f.restype, f.argtypes = result, args
            setattr(lib, name, f)
        _library = lib
    return _library


def _bytes(payload):
    """Bytes of a payload given as bytes, or as a list of 32-bit words."""
    if isinstance(payload, (bytes, bytearray, memoryview)):
        return bytes(payload)
    return b"".join(struct.pack("<I", v & 0xFFFFFFFF) for v in payload)


class Sim:
    """The IOP with its kernel, sound chip and disc drive, and the main processor's memory.

    Options: iso, an image of the disc; root, a folder for files of other devices; audio, whether to keep the
    sound for wav(); strict, whether to fault on what a MIPS I processor does not define; pal, for 50 Hz
    pictures; and any of cd_seek, cd_stop, sif_latency, poll_step (seconds), cd_rate, sif_rate, spu_rate
    (bytes a second), guard (instructions at one instant before a fault), low_memory (bytes at 0 whose use is
    recorded), ram_fill (a byte), clear_memory (1: AllocSysMemory gives out zeros), crc_to_end (1: the crc of a
    piece of a stream leaves out what is behind the end of its sound), clear_filler (1: the bytes that a
    transfer to the sound chip takes along to fill 64 are zeros there), other_fault (an address of the main
    processor's memory that sceSifGetOtherData refuses to read), mix (0 leaves the sound out, for speed),
    tick_after (after so many more calls of the kernel or another library by threads 1/240 s goes by, once: so a
    tick can fall into a function; set it again with option() before the call), tick_at (the same after so many
    instructions)."""

    def __init__(self, iso=None, root=None, audio=False, strict=False, pal=False, **options):
        self._lib = _load_library()
        self._sim = self._lib.new()
        if not self._sim:
            raise MemoryError
        self.ram = self._view(0, 0x200000)
        self.ee = self._view(1, 0x2000000)
        self.spu = self._view(2, 0x200000)
        self.modules = []
        self._trace, self._seen = [], 0
        if iso and self._lib.set_disc(self._sim, os.fsencode(iso)):
            raise FileNotFoundError(iso)
        if root:
            self._lib.set_root(self._sim, os.fsencode(root))
        self.option("strict", strict)
        self.option("pal", pal)
        self.option("audio", audio)
        for name, value in options.items():
            self.option(name, value)

    def close(self):
        if self._sim:
            for view in (self.ram, self.ee, self.spu):
                view.release()
            self._lib.free(self._sim)
            self._sim = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def __del__(self):
        if getattr(self, "_sim", None):
            self._lib.free(self._sim)
            self._sim = None

    def _view(self, which, size):
        address = self._lib.memory(self._sim, which)
        return memoryview((ctypes.c_uint8 * size).from_address(address)).cast("B")

    def _check(self):
        message = self._lib.message(self._sim)
        if message:
            raise SimFault(message.decode("latin-1"))

    def option(self, name, value):
        """Sets an option by its name; see the class."""
        if name in ("cd_seek", "cd_stop", "sif_latency", "poll_step"):
            value = round(value * CLOCKS_PER_SECOND)
        if self._lib.option(self._sim, name.encode(), int(value)):
            raise ValueError(f"no option {name}, or not with {value}")

    # ---- time ----

    @property
    def time(self):
        return self._lib.time(self._sim) / CLOCKS_PER_SECOND

    @property
    def clocks(self):
        return self._lib.time(self._sim)

    @property
    def tick(self):
        """How many times a hardware timer's handler has been called."""
        return self._lib.tick(self._sim)

    @property
    def instructions(self):
        return self._lib.instructions(self._sim)

    def _run(self, until):
        result = self._lib.run(self._sim, until)
        if result < 0:
            self._check()
        return result

    def run(self, seconds):
        """Goes on for a time."""
        self.run_clocks(round(seconds * CLOCKS_PER_SECOND))

    def run_clocks(self, clocks):
        until = self.clocks + clocks
        while self._run(until):
            pass

    def run_ticks(self, count):
        """Goes on until the timer has ticked `count` more times and what each tick does is done."""
        goal = self.tick + count
        self.run_until(lambda: self.tick >= goal, timeout=count / 20 + 1, step=1 / 4800)

    def run_until(self, condition, timeout=10, step=1 / 240):
        """Goes on a step at a time until condition() is true; its value then. TimeoutError after `timeout`
        seconds."""
        end = self.clocks + round(timeout * CLOCKS_PER_SECOND)
        while not (value := condition()):
            if self.clocks >= end:
                raise TimeoutError(f"nothing after {timeout} s")
            self.run(step)
        return value

    # ---- modules and calls ----

    def load(self, module, args=(), name=None, base=0, start=True, timeout=30):
        """Loads a module, from a path or bytes, and runs its start function with arguments after its name.
        The result is a Module; its `result` is the start's: 0 when the module stays."""
        if not isinstance(module, (bytes, bytearray)):
            name = name or os.path.basename(module)
            with open(module, "rb") as f:
                module = f.read()
        name = name or "module"
        number = self._lib.load(self._sim, bytes(module), len(module), name.encode(), base)
        self._check()
        info = self._lib.module(self._sim, number).contents
        result = None
        if start:
            words = [w.encode() + b"\0" for w in (name, *args)]
            at = self.alloc(4 * len(words) + 4 + sum(map(len, words)))
            place, table = at + 4 * len(words) + 4, []
            for w in words:
                table.append(place)
                self.write(place, w)
                place += len(w)
            self.write(at, table + [0])
            result = self.call_address(info.entry, len(words), at, priority=8, gp=info.gp, timeout=timeout)
            self.free(at)
            self.run(0)     # lets the threads it has started get to where they wait
        out = Module(name, info.version, info.base, info.size, info.text_size, info.entry, info.gp, result)
        self.modules.append(out)
        return out

    def start_call(self, address, *args, priority=8, gp=0):
        """Starts a thread that calls a function; finish_call waits for its result."""
        words = (ctypes.c_uint32 * max(len(args), 1))(*(a & 0xFFFFFFFF for a in args))
        thread = self._lib.call(self._sim, address, words, len(args), priority, gp)
        self._check()
        return thread

    def finish_call(self, thread, timeout=30):
        value = ctypes.c_uint32()
        end = self.clocks + round(timeout * CLOCKS_PER_SECOND)
        while not self._lib.result(self._sim, thread, ctypes.byref(value)):
            if self.clocks >= end:
                raise TimeoutError(f"the call has not returned after {timeout} s")
            self._run(end)
        return value.value

    def call_address(self, address, *args, priority=8, gp=0, timeout=30):
        """Calls a function in a thread of its own; returns v0."""
        return self.finish_call(self.start_call(address, *args, priority=priority, gp=gp), timeout)

    def function(self, library, ordinal):
        """The address of a function of a library, a module's or the simulator's own; 0 if there is none."""
        return self._lib.function(self._sim, library.encode(), ordinal)

    def call(self, library, ordinal, *args, **options):
        """Calls a function of a library by its ordinal. The first 4 words and more go where C puts them."""
        address = self.function(library, ordinal)
        if not address:
            raise KeyError(f"{library} has no function {ordinal}")
        return self.call_address(address, *args, **options)

    def exports(self, library):
        """The addresses of the functions a module has registered under a library's name, by ordinal."""
        name, version, functions = ctypes.c_char_p(), ctypes.c_uint32(), ctypes.POINTER(ctypes.c_uint32)()
        i = 0
        while (n := self._lib.library(self._sim, i, ctypes.byref(name), ctypes.byref(version),
                                      ctypes.byref(functions))) >= 0:
            if name.value.decode() == library:
                return functions[:n]
            i += 1
        raise KeyError(library)

    def callback(self, id, result=0, args=4):
        """The address of a function that puts a "callback" record into the trace and returns `result`. id is
        below 65536. args is how many arguments, up to 4, the module passes: the others are recorded as 0."""
        if not 0 <= id < 1 << 16 or not 0 <= args <= 4:
            raise ValueError("a callback's id or number of arguments")
        return self._lib.callback(self._sim, id, result & 0xFFFFFFFF, args)

    def hook(self, address, on=True):
        """Puts a "hook" record into the trace each time the instruction at an address is about to run."""
        self._lib.hook(self._sim, address, on)

    # ---- the main processor's side ----

    def reached(self):
        """The instructions that have run since the first call of this, as 64 KB with a bit for each word of
        the memory, the lowest bit of a byte first."""
        at = self._lib.reached(self._sim)
        return bytes((ctypes.c_uint8 * 0x10000).from_address(at))

    def rpc_start(self, service, function, payload=b"", reply_size=0, reply_ee=0):
        """Sends a remote call, with a payload of bytes or a list of words. rpc_result waits for the reply,
        which also goes to reply_ee in the main processor's memory if that is not 0."""
        data = _bytes(payload)
        number = self._lib.rpc(self._sim, service, function, data, len(data), reply_size, reply_ee)
        self._check()
        if number < 0:
            raise RuntimeError({-1: f"no module serves {service:#x}", -2: "too many calls",
                                -3: "a reply outside the memory",
                                -4: f"service {service:#x} has a call already"}[number])
        return Call(number, reply_size)

    def rpc_poll(self, call):
        """The reply's bytes, or None while the call is under way. Ask once more never."""
        room = ctypes.create_string_buffer(call.reply_size + 1)
        got = self._lib.rpc_result(self._sim, call.number, room)
        return None if got < 0 else room.raw[:got]

    def rpc_result(self, call, timeout=30):
        end = self.clocks + round(timeout * CLOCKS_PER_SECOND)
        while (reply := self.rpc_poll(call)) is None:
            if self.clocks >= end:
                raise TimeoutError(f"no reply after {timeout} s")
            self._run(end)
        return reply

    def rpc(self, service, function, payload=b"", reply_size=0, reply_ee=0, timeout=30):
        """A remote call and its reply."""
        return self.rpc_result(self.rpc_start(service, function, payload, reply_size, reply_ee), timeout)

    # ---- memory ----

    def alloc(self, size, at=0):
        """Memory for a test, at a given address if there is one."""
        address = self._lib.alloc(self._sim, size, at)
        if not address:
            raise MemoryError(f"no {size} bytes free in the IOP's memory")
        return address

    def free(self, address):
        self._lib.release(self._sim, address)

    def write(self, address, data, memory=None):
        """Writes bytes or 32-bit words into the IOP's memory, or another (sim.ee, sim.spu)."""
        data = _bytes(data)
        (self.ram if memory is None else memory)[address:address + len(data)] = data

    def read(self, address, size, memory=None):
        return bytes((self.ram if memory is None else memory)[address:address + size])

    def words(self, address, count, memory=None):
        return list(struct.unpack(f"<{count}I", self.read(address, 4 * count, memory)))

    # ---- disc ----

    def cd_fault(self, sector, count=1, error=0x30, times=-1):
        """Makes reads of these sectors fail with an error, `times` times or always."""
        if self._lib.cd_fault(self._sim, sector, count, error, times):
            raise RuntimeError("too many disc faults")

    # ---- what can be seen ----

    def trace(self, *kinds):
        """The records so far, of all kinds or the ones named."""
        records, data, size = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_uint32()
        count = self._lib.trace(self._sim, ctypes.byref(records), ctypes.byref(data), ctypes.byref(size))
        if count > self._seen:
            raw = ctypes.string_at(records.value + self._seen * RECORD.size,
                                   (count - self._seen) * RECORD.size)
            for time, tick, kind, context, *rest in RECORD.iter_unpack(raw):
                at, n = rest[7], rest[8]
                blob = ctypes.string_at(data.value + at, n) if n else b""
                self._trace.append(Record(time, tick, KIND_NAMES[kind], context, rest[:6], rest[6], blob))
            self._seen = count
        return [r for r in self._trace if r.kind in kinds] if kinds else list(self._trace)

    def clear_trace(self):
        self._lib.trace_clear(self._sim)
        self._trace, self._seen = [], 0

    def printed(self):
        """All that was printed."""
        return "".join(r.text for r in self.trace("printf"))

    def voice(self, number):
        """What a voice, 0 to 47, does now; addresses are in bytes, starts counts its key-ons."""
        out = (ctypes.c_int64 * len(_VOICE))()
        self._lib.voice_state(self._sim, number, out)
        state = VoiceState(number, *out)
        return state._replace(phase=PHASES[state.phase], start_time=state.start_time / CLOCKS_PER_SECOND,
                              end_time=state.end_time / CLOCKS_PER_SECOND)

    def voices(self, playing=True):
        """The voices that sound, or all."""
        return [v for v in map(self.voice, range(48)) if not playing or v.phase != "off"]

    def core(self, number):
        out = (ctypes.c_int64 * len(_CORE))()
        self._lib.core_state(self._sim, number, out)
        return CoreState(number, *out)

    def threads(self):
        out = []
        for i in range(64):
            words = (ctypes.c_uint32 * 9)()
            if self._lib.thread_state(self._sim, i, words):
                t = ThreadState(i + 1, *words)
                waits = t.status == 4
                out.append(t._replace(status=_THREAD_STATUS[t.status],
                                      wait_type=_WAIT[t.wait_type] if waits else None))
        return out

    def audio(self):
        """The sound kept so far, 48,000 pairs of 16-bit samples a second, as bytes. Needs the option
        audio."""
        samples = ctypes.c_void_p()
        count = self._lib.wav(self._sim, ctypes.byref(samples))
        return ctypes.string_at(samples, count * 4) if count else b""

    def clear_audio(self):
        self._lib.wav_clear(self._sim)

    def wav(self, path):
        """Writes the sound kept so far to a WAV file."""
        with wave.open(os.fspath(path), "wb") as f:
            f.setnchannels(2)
            f.setsampwidth(2)
            f.setframerate(48000)
            f.writeframes(self.audio())
