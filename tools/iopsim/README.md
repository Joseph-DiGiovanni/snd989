# iopsim

A simulator of the PlayStation 2's IOP for testing a sound module: it loads an IRX file, lets Python play the
main processor, and records what the module does to the sound chip, the disc and the main processor's memory.
It is deterministic, and fast enough to run a minute of music in under a second.

It is written from public interfaces only: names, ordinals and structures of the headers of
[ps2sdk](https://github.com/ps2dev/ps2sdk), and public descriptions of the SPU2. It holds nothing of any
module that it runs.

## Use

It needs Linux, a C compiler, make and Python 3. `iopsim.py` builds the C part into `build/iopsim/` when it
is first imported, or `make -C tools/iopsim` does.

```python
from iopsim import Sim, compare_traces

sim = Sim(iso="game.iso", audio=True)
module = sim.load("989SND.IRX", args=["tick_priority=10"])
reply = sim.rpc(0x123456, 0, [0x100000], reply_size=12)     # service, function, words or bytes
sim.run(5)                                                  # seconds
for record in sim.trace("set_param", "set_switch"):
    print(record)                                           # time, tick, thread, what
sim.wav("out.wav")
```

| | |
|---|---|
| `Sim(iso, root, audio, strict, pal, **options)` | a console; the options are in the class's text |
| `load(path or bytes, args, base)` | links a module and runs its start function |
| `rpc`, `rpc_start`, `rpc_poll`, `rpc_result` | remote calls, with or without waiting |
| `call(library, ordinal, ...)`, `call_address`, `start_call`, `finish_call` | functions, a module's or the simulator's own, each in a thread |
| `run`, `run_ticks`, `run_until`; `time`, `tick`, `clocks` | time |
| `trace(kinds)`, `printed()`, `compare_traces`, `without_repeats` | what has happened |
| `voice(n)`, `voices()`, `core(n)`, `threads()` | what goes on now |
| `ram`, `ee`, `spu`; `read`, `write`, `words`, `alloc`, `free` | the three memories |
| `callback(id, result)` | a function for the module to call, which is recorded |
| `hook(address)` | records the registers each time an instruction is reached |
| `reached()` | which instructions have run, for measuring what tests cover |
| `cd_fault(sector, count, error, times)` | disc errors |
| `audio()`, `wav(path)` | the sound, with the option `audio` |

The kinds of records and their fields are `KINDS` in `iopsim.py`. A record's `tick` is the number of times a
hardware timer's handler had been called. `compare_traces` compares tick by tick: by default the order of
writes to different registers within a tick does not count, with `exact=True` it does. Addresses in the
IOP's memory are never compared; memory that is sent somewhere is compared by its contents.

A fault raises `SimFault` with a register dump: an access outside the memory or not aligned, an instruction
that is not of MIPS I, an overflow or division by zero, a stack overflow, a call the simulator does not have,
200 million instructions at one instant, or a wait with interrupts off that nothing can end. With `strict`,
also a register read in the delay slot of its load, HI or LO written within two instructions after a read of
either, a jump in a delay slot, and any use of the first 4096 bytes; and calls of the kernel then leave
rubbish in all registers that a call may change. Without `strict`, accesses to low memory are recorded as
`low_memory`.

`tests/test_iopsim.py` shows how to put a small module together for a test.

## Time

Code takes no time. Time goes on when all threads wait, up to the next thing that happens, so what a module
does falls into the same tick whatever its compiler made of it. Four things move time while code runs:

- calls that ask how something is getting on (disc, transfer and DMA status, the clock, a failed poll of a
  semaphore) take 10 µs each (`poll_step`), so that loops around them end;
- after 20000 other calls in a row by a thread that does not wait, each further one takes as long, so that a
  loop that tries for a lock ends too;
- a loop that comes back to the same state without writing anything waits until the next event;
- `sim.option("tick_after", n)` lets 1/240 s go by at the n-th call from then on, once. So a tick can fall into a
  function. Where the calls are differs from module to module, so a test tries one n after another. `tick_at` does the
  same before the n-th instruction.

Threads have the kernel's rules: the ready thread of the highest priority runs, a wakeup gives way at once
to a higher priority, and equal ones wait for their turn. Timer, transfer, disc and DMA handlers and alarms
are interrupts, one at a time, held back while the interrupted thread has interrupts off.

## What is there

| Library | Functions |
|---|---|
| `sysmem`, `loadcore`, `intrman`, `thbase`, `thsemap`, `thevent`, `timrman`, `vblank` (one) | those a driver uses. Memory comes in units of 256 bytes from 0x40000 up. No message boxes, memory pools, or handlers for interrupt lines |
| `stdio`, `sysclib` | `printf` (recorded), string and memory functions |
| `ioman` | reading files: of the disc for `cdrom0:`, of the folder `root` for others |
| `sifman`, `sifcmd` | DMA to the main processor's 32 MB, the server side of remote calls, reads of the main processor's memory. No client side |
| `cdvdman` | reading, stop, pause, seek, break, callback, status, file search. No streaming functions |
| `libsd` | registers, transfers, block transfers, effects, batches, pitch conversion |

The sound chip has 48 voices with ADPCM, pitch, modulation, noise, envelopes, volume ramps, loops, the end
flags and the play position, the mixer of both cores and the input of block transfers.

## Limits

- **Reverb is not made**: its settings are kept and recorded, its work area is cleared, and the WAV is dry.
- Samples between two samples are interpolated in a straight line, where the chip has a filter of its own.
- Key-on and other writes to the chip work at once and in the order written. The console takes a key-on
  a few samples later, and can lose a key-off that follows it too soon.
- A voice whose `NAX` is written goes on with the frame at that address, from its first sample. This was not
  measured on a console.
- The mute bit of a core and the digital output's mode are only recorded.
- The chip's own interrupt is found within 32 samples.
- A block transfer takes a block of 1024 bytes each 256 samples and has two in the chip at first. The
  console may be a block off.
- These speeds are guesses, and options: SIF DMA 100 MB/s after 10 µs, transfers to the sound chip 18 MB/s,
  disc 5.54 MB/s after 50 ms, or 0.1 ms if a read goes on where the last one ended. A real drive varies
  much more.
- Data of a DMA is taken when it is started and arrives when it is over. If the memory has changed by then,
  a `race` is recorded, for on the console either could arrive.
- The pitch conversion was compared with the results of a retail `LIBSD.IRX` and gives the same, but for fine
  values below -128, where that one reads outside its tables.
- Thread identifiers are small numbers, not the kernel's.
