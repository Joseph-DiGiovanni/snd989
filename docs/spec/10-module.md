# The module: loading, threads, ticks, memory, remote calls

This page is confirmed by running the originals, each section with the builds it speaks of, except statements
marked *(read, not run)* and what the tables of commands, exports and errors say of functions described on other
pages: for that, those pages count. The checks are in `tests/conformance/sc_module.py`, `sc_library.py` and, for
later versions, `sc_v295.py`, `sc_module13.py` and `sc_module3.py`.

Words used here: the *main processor* (EE) runs the game and the *IOP* runs this module. A *command* is one
of the numbered remote calls. A *voice* is one of the sound chip's 48, numbered 0 to 47 (core = voice / 24).
A *volume channel* is one of the groups whose volume a game sets as a whole. SPU register and switch names
are those of ps2sdk's `libsd-common.h`; `[0]` and `[1]` after a name is the core. All numbers with `0x` are
hexadecimal.

*(read, not run)* also holds for: what happens when a thread can not be created at load; the figure of 4170
microseconds; the exports 62 to 66, 87, 98, 109 and 111 to 113; and of PAL flag bit 0 of startup and the
exports 114 to 119 and 121 to 123.

## The module file

The IRX's module name is `989snd_Library` and its version 2.9 (`0x0209`). It exports the library `snd989`,
version 1.8 (`0x0108`); the export table is [below](#the-exported-library).

It needs these libraries, and the versions it asks for are:

| Library | Version | What it takes from it |
|---|---|---|
| sysmem | 1.1 | AllocSysMemory, FreeSysMemory, QueryMaxFreeMemSize |
| intrman | 1.2 | CpuDisableIntr, CpuEnableIntr, CpuSuspendIntr, CpuResumeIntr |
| ioman | 1.4 | open, close, read, lseek (only for banks loaded by file name) |
| loadcore | 1.3 | RegisterLibraryEntries |
| sifman | 1.1 | sceSifInit, sceSifCheckInit, sceSifDmaStat, sceSifSetDmaIntr (ordinal 32) |
| sifcmd | 1.1 | sceSifInitRpc, sceSifRegisterRpc, sceSifSetRpcQueue, sceSifRpcLoop, sceSifGetOtherData |
| stdio | 1.3 | printf |
| sysclib | 1.3 | memcpy, memmove, memset, strncmp, strtol |
| thbase | 1.1 | threads, sleep and wakeup, DelayThread, USec2SysClock |
| thsemap | 1.1 | semaphores |
| timrman | 1.2 | AllocHardTimer, SetTimerHandler, SetupHardTimer, StartHardTimer, StopHardTimer, FreeHardTimer |
| libsd | 1.5 | the sound chip; must be loaded before this module |
| cdvdman | 1.1 | sceCdRead, sceCdGetError, sceCdSync, sceCdStop, sceCdCallback, sceCdBreak |

It never initializes the disc drive (no sceCdInit): the game has done that.

## Arguments

The game passes arguments with the module load as usual (separate strings; the first string, the module's
path, is skipped). Each is compared by its beginning only, with case, against these, in this order:

| Argument begins with | Meaning | Default |
|---|---|---|
| `tick_priority` | priority of the tick thread | 9 |
| `rpc_priority` | priority *p* of the command thread; the bank load thread gets *p* + 1 | 58 (`0x3A`) |
| `stream_priority` | priority *s* of the first streaming thread; the others get *s* + 1 to *s* + 3 | 60 (`0x3C`) |
| `do_rpc` | whether the module serves remote calls: a value of exactly 1 is yes, any other no | 1 |
| `limit_2meg` | leave a console with more memory looking like one with 2 MB ([below](#the-drivers-memory-on-the-iop)); takes no value, so `limit_2meg=0` sets it too | not set |

The value is found by skipping characters after the name up to the first `-` or decimal digit, then reading
a decimal number with strtol. So `tick_priority=9`, `tick_priority 9` and `tick_priority9` are the same, the
`=` is not required, and an argument without a number gives 0. Values are not checked. An argument that
begins with none of the names reports error `0x07` with the string's address and is ignored.

The retail game passes no arguments.

## Loading

In order, at load:

1. The arguments are read.
2. The library `snd989` is registered. Failure is ignored.
3. A banner is printed: a frame of `=` characters, the product name and copyright, the version (2.9.3),
   build date and time, a prerelease number, the SDK version (2.4.3), and the priorities chosen: the tick's,
   the command thread's, the bank load thread's and the four streaming threads'. Nothing depends on its
   text.
4. sceSifInit if sceSifCheckInit says it is needed, then sceSifInitRpc(0).
5. With `do_rpc` off, loading ends here with result 0: another module then drives the library.
6. The buffer for incoming commands (4096 bytes) is allocated and filled with `0xAB`, then the reply buffer
   (1056 bytes), both from the low end of memory. If either fails, error `0x05` or `0x06` is reported and
   the module's result is 1.
7. The command thread and then the bank load thread are created and started. If one can not be created the
   result is 1.

The result is 0 (stay resident) otherwise. No sound chip access, no timer and no tick happens at load: that
is command `0x00`'s work.

*Defect:* after a failed allocation of step 6 interrupts are left disabled in the thread that
loads the module, and the library stays registered although the module asks to be unloaded. A
replacement gives back what it has taken and enables interrupts.

## Threads

| Thread | Priority (default) | Lives | Work |
|---|---|---|---|
| tick | `tick_priority` (9) | from startup to shutdown | [the tick](#the-tick) |
| commands | *p* (58) | from load | service `0x123456` |
| bank loads | *p* + 1 (59) | from load | service `0x123457` |
| transfer queue | *s* (60) | from command `0x2A` to `0x35` | [streams](70-streams.md): sends stream data to the sound chip |
| transfer done | *s* + 1 (61) | same | streams: after a transfer |
| disc queue | *s* + 2 (62) | same | streams: starts disc reads |
| disc done | *s* + 3 (63) | same | streams: after a disc read |

Smaller numbers run first. Each has a stack of 2048 bytes. The order of the priorities matters: the tick
interrupts a command at any point, so commands hold the tick off while they change shared state (next
section), and a command that waits in a loop without sleeping keeps bank loads and streaming threads from
running, but not the tick nor interrupts.

## The tick

### Rate

A hardware timer runs from startup to shutdown: AllocHardTimer(source 1 = system clock, 32 bits, prescale
1), whichever such timer the kernel gives. Its compare value is the kernel's clock count for 1,000,000
microseconds (USec2SysClock) divided by 240, dropping the remainder; at the IOP's 36.864 MHz that is 153,600
cycles, so a tick is 1/240 s and exactly 200 samples at 48 kHz. The timer interrupt only wakes the tick
thread (iWakeupThread) and returns the same compare value again. Wakeups count: if the thread is late, it
runs once for each interrupt it missed.

Where time per tick is needed in microseconds (music tempo), the driver uses 4170, not 4166.67. It comes
from the integer arithmetic 100,000,000 / (240 × 999 / 10).

### What holds it

Two things make the tick thread do nothing but remember that it owes a tick:

- the *hold count*. Commands and library functions that change or read sounds raise it on entry and lower it
  before they return, and shutdown raises it for its whole length. A lowering that would take it below zero
  reports error `0x24` (it can not happen: at zero nothing is done);
- the *voice lock*, taken by commands that touch voices, or by the game with command `0x43` until `0x46`
  ([voices](20-voices.md)).

After every wakeup, held or not, the thread signals a semaphore of its own (at most 1); command `0x34`
counts waits on it as ticks.

### Which functions let go of the tick

This section holds for all versions, from 2.6.8 on; where they differ it says so. Most functions hold the tick once,
over all that they do, so no tick can run in the middle. Those in the table let go of it in between. A tick that
comes due there runs there, with all that it does, and the function goes on after it.

| Command (exports) | Versions | The parts, each held by itself |
|---|---|---|
| `21` (126) | all | volume and pan; the smooth pan (flag 4); the pitch modifier; the bend. Volume and pan are one part, the smooth pan comes after the volume |
| `11`, `12`, `54`, `55`, `5C` (24, 105, 114) for a block sound | all | with flag 2 of the record: the stop of the sounds of this record; then the start |
| the same | up to 3.0.1 | the stop of a sound that gives way to a limit (from 2.9.13 on); each tone, those of children as well |
| `5C`, `56` (114, 105, 106) by name | from 3.1.4 pre-release 6 on | the search for the bank by its name; the search for the sound by its name; then the start as above. The copy of `56` is not held |
| `4D`, several commands in one call | all | each command, as it does alone; a tick can run between any two |
| `06` (11) for a block bank | all | the stop of all its sounds; then the bank is taken out |
| `06` (11) for a bank of music that plays | 2.9.3 | the stop of each piece. The other versions with music stop all in one |
| `32` (59), a stream's time left | all | the length of the file; its position. From 2.9.3 on the check of the stream comes before, by itself |
| `34` (57), stopping all streams | all | each stream is muted and marked; then the wait for their end, without a hold |
| 51, pausing all streams | all | each stream |
| `35` (56), the end of streaming | all | the stops, as in `34`. The waits and the taking down are not held |
| `18` (31) with streams | all | muting and marking all of them; then the key-offs and the wait, without a hold |

**From 3.1.3 on a replacement lets go where the original does**, but for what is said of streams below. Up to 3.0.1
**it may hold the tick over the whole** of each command, but not while `34`, `35` or `18` wait: the hold keeps off
only the tick there, and if no tick happens to come due in between, the original does the same. Between two commands
of a `4D` it lets go in all versions.

**A start up to 3.0.1** can thus be torn: if a tick runs between two tones, the first is keyed on in that tick and
the second in the next. With a child, the tones of the family can be split in the same way. From 3.1.3 on all tones
of a start are keyed on in one tick, and a sound that gives way to a limit is keyed off in that tick, too. Only the
stop because of flag 2 can still come a tick earlier than the new sound.

**If the sound ends between two parts of `21`**, the parts that are left do nothing, as for a stale handle. The
result is the handle all the same. Where a stopped sound can still be changed, from 3.1.4 on, they are done.

**All commands and exports.** Each was run in every version that has it. "Held" is over the whole, once. An export
stands behind the command that does the same.

| Command (export) | The tick |
|---|---|
| `00` (4) | does not run before the driver has started |
| `01` (5) | up to 3.0.1 held to the end; from 3.1.3 on held only while sounds are stopped, and the tick goes on until the timer is ended |
| `02` to `05`, `57`, `59`, `6A` (9, 10, 12, 13, 111, 113, 129), loads; `07`, `08`, `52` (14, 15, 103); 98, 118, 133 | not held |
| `06` (11) | see the table above |
| `09` (16) | held, once for all voices of the channel |
| `0A` to `0F`, `10`, `4E`, `50`, `51`, `53`, `60`, `64` (17 to 23, 96, 101, 102, 119, 123); 84, 92, 130, 131, 132 | not held |
| `11`, `12`, `54`, `55`, `5C` (24, 105, 114) | a block sound: see the table above, and below for names. A tone sound: held. A piece of music: not held, and nothing of it is heard before the end of the start |
| `13`, `14`, `15`, `1B`, `1D`, `1E`, `1F`, `20`, `22` to `25` (27, 28, 29, 32, 35, 33, 36, 38, 40 to 43); 37, 39 | held, once for the sound with its family, all parts of a piece of music, or a stream; `22` to `25` with ticks and without; `15` with the release part |
| `16`, `17`, `61` (67, 68); 30 | held, once for all sounds |
| `18` (31) | held, once for all sounds; with streams see the table above |
| `19`, `1A`, `1C` (25, 26, 34); `41`, `42` (70); 69 | not held |
| `21` (126) | see the table above |
| `26`, `27`, `28` (47, 46, 45) | not held |
| `29` (44) | held, for a piece of music |
| 81, 82, 83, 85; 86 | held; not held |
| `2A`, `36`, `37`, `38`, `4F`, `62`, `65`, `69` (48, 61, 65, 63, 99, 121, 127); 62, 64, 66 | not held |
| `2C` to `2F`, `30`, `31`, `33`, `63` (49, 50, 52, 55, 53, 58, 60, 122); 54 | held; `2C` with a pair and a VPK, too |
| 51 | see the table above |
| `32`, `34`, `35` (59, 57, 56) | see the table above |
| `3B` | held only while voices are taken, for a ring that has some |
| `3C` to `40`, `58`, `5A`, `5B` (112) | not held |
| `39`, `3A`, `47` to `4B` (75 to 79); 97, 104, 108 | not held |
| `43`, `46` (71, 74) | not held, but between them the voice lock does the same |
| `44`, `45` (72, 73); 88 to 91 | not held |
| `4C`, `68` (93, 94, 95) | not held; what the extension does is its own matter |
| `4D` | see the table above |
| `56` (106) | not held; by name from 3.1.4 pre-release 6 on see the table above |
| `5D`, `5E`, `5F` (115, 116, 117); 87, 109, 128 | held; 109 once for all sounds that play the record |
| `66`, `67` (124, 125); 0, 1, 2, 3, 6, 7, 80, 100, 107, 110, 120; `2B` | not held |
| 8 | not held; from 3.1.3 on the ticks stand still after it, see "Holding the tick" there |

**Names, from 3.1.4 pre-release 6 on.** The search for a bank by its name holds the tick, and the search for a sound
by its name does, once for all the banks that it looks through. Each is a hold of its own, before the start of 105,
114 and `5C` and before the 16 bytes of `56` are copied, and a tick can run between them. With the bank's handle and
the sound's index nothing is held for it. Up to 3.1.3 the searches do not hold the tick. What is found is the same
in all versions ([30-sounds.md](30-sounds.md)).

**Streams.** A replacement may hold the tick over the whole of `32`, over all the marks of `34` and over all of 51,
as no result is known that a game relies on. **It must not hold it while `34`, `35` or `18` wait**, since the
streams end in the tick.

**Other threads.** Up to 3.0.1 the hold keeps off the tick alone: another thread on the IOP is not kept out by it,
and can have its turn within a function that holds the tick. Only what takes the voice lock waits for it. From 3.1.3
on another thread waits, too, see "Holding the tick" under "3.1.3"; between two parts it gets its turn, if it is of
higher priority.

What a function does that has to wait for the voice lock, and in which order such functions go on:
[20-voices.md](20-voices.md). `sc_holds.py` lets a tick come due at one point after another of `1B`, `13`, `09` and
`15` in all versions, and in some versions of `11`, `21`, `61` and 106, too. For the others the holds themselves
were watched.

### One run

When the thread wakes and nothing holds it, it does this, in order:

1. The ticks owed go up by one, so they are the held ones plus this one.
2. **Ended voices.** For each voice in use by a sound, in the order they were put in use (the list of
   [voices](20-voices.md)), except those with a key-on still waiting: ENVX is read. Zero after a key-off
   means the voice has ended and its owner is told. Zero without a key-off counts down from 4, and the
   fourth reading of zero in a row queues a key-off. A nonzero reading sets the count back to 4.
3. For each tick owed, one after another without a pause:
   1. the tick counter (command `0x41`) goes up by one;
   2. **sounds**: every active sound's step, in the order they were started: music events, block sound
      grains, stream buffers; then the sound's volume, pan and pitch ramps; sounds that have ended are
      stopped ([sounds](30-sounds.md));
   3. **key-offs**: if any voice of either core is waiting for one, KOFF[0] and then KOFF[1] are written
      with the waiting voices, both even if one is 0;
   4. **key-ons**: if any voice of either core is waiting for one, these are written: VMIXEL[0], VMIXER[0]
      with core 0's reverb voices, VMIXEL[1], VMIXER[1] with core 1's, then KON[0] and KON[1] with the
      waiting voices, both even if one is 0;
   5. **reverb**: the end of a change of reverb type (10 ticks after it) and reverb depth fades, core 0
      before core 1 ([voices](20-voices.md));
   6. **oscillators**: the LFOs of [block sounds](60-blocks.md), only when the tick counter is even.
4. **Disc watchdog.** While a disc read of the driver's is under way (a stream's, or data for command `0x38`
   or a bank), a counter goes up by one a run (not per tick owed). It starts at 0 with each read. When it
   exceeds 2400, about 10 seconds, a message that names the kind of read is printed, sceCdBreak is called
   and the count starts again at 0. Reads are watched only while streaming is set up (command `0x2A`).

So a voice that a command starts sounds from the next tick on, never at once, and a key-off and a key-on
queued in the same tick are written in that order in the same run. If a command holds the tick over an
interrupt, that tick is not lost but runs together with the next: the steps of 3 twice, back to back, with
step 2 done once.

## Remote calls

Two services are registered, each with a thread of its own. Each runs one call at a time, start to end; a
command that waits keeps later commands waiting. The two services do not wait for each other.

### Commands: service 0x123456

The function number of the call is the command, `0x00` to `0x5B`. The bytes sent are its argument words,
32-bit little-endian, as in the [table](#the-commands); the call's size is not looked at. At most 4096 bytes
may be sent. Neither the size nor the function number is checked: a number above `0x5B` is undefined.

The reply is an array of words that the caller takes as much of as it wants:

| Word | Value |
|---|---|
| 0 | `0xFFFFFFFF`, always |
| 1 | the command's result |
| 2 | `0xFFFFFFFF` |

Games clear words 0 and 2 on their side and wait to see both set. A command that has no result leaves word 1
as it was, that is, with a result of some earlier call: the reply buffer is one for all calls and is never
cleared.

### Many commands in one call: command 0x4D

The argument is a count and then that many commands packed one after another:

| Type | Field |
|---|---|
| s32 | number of commands *n* |
| | then for each: |
| s16 | the command |
| s16 | *b*, the bytes of its arguments, without this head |
| *b* bytes | its arguments |
| 0 to 3 bytes | padding: the next head begins *b* rounded up to a multiple of 4 after the arguments' beginning |

They are run in order, in the command thread, and each command's arguments are read as if it had been sent
alone, whatever *b* says. The reply is sent when all have run:

| Word | Value |
|---|---|
| 0 | `0xFFFFFFFF` |
| 1 to *n* | the result of each command; unchanged for those without a result |
| *n* + 1 | `0xFFFFFFFF` |

With *n* of 0 or less, words 0 and 1 are `0xFFFFFFFF`. A whole call is limited to 4096 bytes, and the reply
buffer has room for 262 results (1056 bytes with the marks); games send at most 256 commands. Nothing is
checked. A `0x4D` inside a `0x4D` works, and its results take their places in the outer reply as if its
commands had been written out there.

### Bank loads: service 0x123457

The same arguments as the commands of the same numbers, but served by the bank load thread, so that the game
can go on sending commands while a bank loads. At most 256 bytes may be sent. The reply is one word, the
result, without marks. The functions are `0x02`, `0x03`, `0x04`, `0x05`, `0x57` and `0x59`; any other number
does nothing and replies 0.

### The commands

Arguments are one word each unless a type says otherwise. `s16` is the low half of its word, sign-extended
(the high half is ignored); everything else is passed on as it is. A *handle* is what a started sound
returned; volumes are 1/1024ths, pans degrees, times ticks, unless the page says otherwise. "none" means
that the reply word is left alone. **W** marks commands that may keep the command thread waiting.

| No. | What it does | Arguments | Result | Page |
|---|---|---|---|---|
| `00` | [startup](#startup-command-0x00) | main processor's address of the [status packet](#the-status-packet), or 0 | none | this |
| `01` | [shutdown](#shutdown-command-0x01) **W** | | none | this |
| `02` | load a bank from a file **W** | byte offset of the bank in the file; file name (zero-terminated, from word 1) | bank, or 0 | [40](40-banks.md) |
| `03` | load a bank from disc sectors **W** | sector; byte offset from it | bank, or 0 | 40 |
| `04` | load music sequences from a file **W** | byte offset; file name from word 1 | sequence, or 0 | 40 |
| `05` | load music sequences from disc sectors **W** | sector; byte offset | sequence, or 0 | 40 |
| `06` | unload a bank | bank | 0 | 40 |
| `07` | unload music sequences | sequence | none | 40 |
| `08` | connect loaded banks to each other | | none | 40 |
| `09` | set a volume channel | channel; volume | none | [20](20-voices.md) |
| `0A` | get a volume channel | channel | volume | 20 |
| `0B` | set the output mode | 0 stereo, 1 mono, 2 stereo without phase inversion | none | 20 |
| `0C` | get the output mode | | the mode (s16, sign-extended) | 20 |
| `0D` | divide the cores between channels; send core 0 into core 1's reverb | 1 to divide; 1 to send | none | 20 |
| `0E` | set the reverb type **W** | mask of cores (1, 2); type | none | 20 |
| `0F` | set the reverb depth | mask of cores; left; right | none | 20 |
| `10` | fade the reverb depth | mask of cores; depth to reach; ticks; 1 left, 3 both, any other right | none | 20 |
| `11` | play a sound | bank (-1: the first in the list); index; volume; pan; pitch modifier s16; pitch bend s16 | handle, or 0 (also -1: 50) | [30](30-sounds.md) |
| `12` | the same without a result | as `11` | none | 30 |
| `13` | pause a sound | handle | none | 30 |
| `14` | continue a sound | handle | none | 30 |
| `15` | stop a sound | handle | none | 30 |
| `16` | pause sounds by volume channel | mask, bit *n* = channel *n* | none | 30 |
| `17` | continue sounds by volume channel | mask | none | 30 |
| `18` | stop all sounds and wait for their end **W** | | none | 30 |
| `19` | is a sound still there | handle | the handle, or 0; -1 for handle -1 | 30 |
| `1A` | does a sound loop | bank; index | nonzero if so | 30 |
| `1B` | set volume and pan | handle; volume; pan | none | 30 |
| `1C` | a sound's own pitch | bank; index | note × 128 + fine | 30 |
| `1D` | a playing sound's pitch | handle | note × 128 + fine | 30 |
| `1E` | set the pitch | handle; note × 128 + fine | none | 30 |
| `1F` | set the pitch bend | handle; bend s16 | none | 30 |
| `20` | set the pitch modifier | handle; modifier s16 | none | 30 |
| `21` | set several at once | handle; mask; volume; pan; pitch modifier s16; pitch bend s16 | the handle, or 0 | 30 |
| `22` | ramp the volume | handle; volume s16 (-4: to silence, then stop); ticks s16; kind s16 | none | 30 |
| `23` | ramp the pan | handle; pan; direction; ticks; kind | none | 30 |
| `24` | ramp the pitch | handle; note × 128 + fine; ticks; kind | none | 30 |
| `25` | ramp the pitch bend | handle; bend; ticks; kind | none | 30 |
| `26` | get the global register | | 0 to 127 | [50](50-midi.md) |
| `27` | set the global register | value, limited to 0 to 127 | none | 50 |
| `28` | get a register of music | handle; register 0 to 15 | value, 0 if there is no such music | 50 |
| `29` | set a register of music | handle; register; value s16, limited to 0 to 127 | none | 50 |
| `2A` | set up streaming; the driver takes the disc **W** | number of streams; buffer bytes; drive speed; nonzero for a buffer for command `38` | 1, or 0 | [70](70-streams.md) |
| `2B` | nothing | | none | |
| `2C` | play a stream | see [below](#packed-arguments) | handle; 1 when queued behind another; or 0 | 70 |
| `2D` | pause a stream | handle | none | 70 |
| `2E` | continue a stream (starts a cued one) | handle | none | 70 |
| `2F` | stop a stream | handle | none | 70 |
| `30` | how many files a stream has to play | handle | count | 70 |
| `31` | how far a stream has played | handle | 1/1024 s | 70 |
| `32` | how much a stream has left | handle | 1/1024 s | 70 |
| `33` | how long a stream is | handle | 1/1024 s | 70 |
| `34` | stop all streams and wait for their end **W** | | none | 70 |
| `35` | end streaming, give the disc back **W** | | none | 70 |
| `36` | are the driver's disc reads over **W** | nonzero to wait for it | 1 if over, 0 if not | 70 |
| `37` | break off the data read | | sceCdBreak's result without streaming, else 1 | 70 |
| `38` | read disc sectors to the main processor | sector; count; address there | none | 70 |
| `39` | allocate IOP memory | bytes | address, or 0 | [this](#the-drivers-memory-on-the-iop) |
| `3A` | free IOP memory | address | none | this |
| `3B` | open the ring **W** | bytes; volume; pan; volume channel; format | address, or 0 | [80](80-ring.md) |
| `3C` | close the ring | | none | 80 |
| `3D` | stop the ring's sound | | none | 80 |
| `3E` | start the ring's sound | five words | none | 80 |
| `3F` | stop the ring's sound and keep the place | | the place | 80 |
| `40` | the ring's play position | | IOP address or status bits | 80 |
| `41` | the tick counter | | ticks since load; goes on over a shutdown | this |
| `42` | voices in use on a core | core, 0 or 1 | bit *n* set: voice *n* of the core is not free | 20 |
| `43` | take the voice lock, without waiting | | 1 if taken, 0 if it was not free | 20 |
| `44` | take a voice for the game's own use | volume channel; priority | voice 0 to 47, or -1 | 20 |
| `45` | give such a voice back | voice | none | 20 |
| `46` | release the voice lock | | none | 20 |
| `47` | allocate sound chip memory | bytes | address, or 0 | [this](#sound-chip-memory) |
| `48` | allocate sound chip memory at an address | address; bytes | the address, or 0 | this |
| `49` | free sound chip memory | address; bytes | none | this |
| `4A` | free sound chip memory in all | | bytes | this |
| `4B` | the largest free piece of it | | bytes | this |
| `4C` | call an [extension](#extensions) | extension's number; function number; five arguments | the function's result, or 0 | this |
| `4D` | run many commands | see [above](#many-commands-in-one-call-command-0x4d) | | this |
| `4E` | the voices a volume channel may use | channel; first; last (limited to 0 and 47) | none | 20 |
| `4F` | has a stream begun | handle | 1 yes, 0 not yet, -1 no such stream | 70 |
| `50` | set reverb type, depth, delay and feedback **W** | mask of cores; type; depth (both sides); delay; feedback | none | 20 |
| `51` | set memory aside for reverb | mask of cores; largest type | none | 20 |
| `52` | the last load's error | | 0, `0x100` and up: 40 | 40 |
| `53` | choose the pan table | 1 linear, any other constant power | none | 20 |
| `54` | play a sound by name | see [below](#packed-arguments) | handle, or 0 | 30 |
| `55` | the same without a result | as `54` | none | 30 |
| `56` | send a sound's data record **W** | see below | 1 if found, else 0 | 30 |
| `57` | load a bank from the main processor's memory **W** | address there | bank, or 0 | 40 |
| `58` | set the ring's volume and pan | volume; pan | none | 80 |
| `59` | load a bank from IOP memory **W** | address | bank, or 0 | 40 |
| `5A` | send the ring's data to the sound chip **W** | bytes; place | none | 80 |
| `5B` | the play position in the sound chip | | bytes from the ring's start there | 80 |

A bank or sequence is identified by its IOP address. Commands `01`, `0E`, `3B` and `50` can also wait for
one of the [transfer channels](#transfers-to-the-sound-chip) in a loop without sleeping.

#### Packed arguments

Command `2C`, seven words. The halves are **not** sign-extended, so a negative volume or pan can not be
given here (the exported function takes them):

| Word | Field |
|---|---|
| 0 | sector of the first file |
| 1 | sector of the second file, or 0 |
| 2 | low u16: byte offset of the first in its sector; high u16: volume |
| 3 | low u16: byte offset of the second; high u16: pan |
| 4 | volume channel |
| 5 | handle of the stream to queue it on, or 0 |
| 6 | flags: 1 cued, 2 reverb, 4 loop |

Commands `54` and `55`, twelve words:

| Word | Field |
|---|---|
| 0 | bank, or 0 to use the name |
| 1 | not used |
| 2, 3 | bank's name, 8 characters; both words 0: no name, look in all banks |
| 4 to 7 | sound's name, 16 characters |
| 8 | volume |
| 9 | pan |
| 10 | pitch modifier, s16 |
| 11 | pitch bend, s16 |

Command `56`, nine words. If the sound is found, the 16 bytes of data that the bank keeps for it
([banks](40-banks.md)) are written to the main processor's memory, and the reply is sent only after they
have arrived there:

| Word | Field |
|---|---|
| 0 | bank, or 0 to use the name |
| 1 | index of the sound, or -1 to look for the name |
| 2, 3 | bank's name |
| 4 to 7 | sound's name |
| 8 | address for the 16 bytes, a multiple of 16 |

If the transfer can not be queued, error `0x63` is reported and the result is 0 *(read, not run)*.

## Startup: command 0x00

The status packet's address is stored first, even if the driver has already started. If it has, nothing else
happens (the exported function returns -1). Otherwise, in this order:

1. The sound chip's memory is made all free ([below](#sound-chip-memory)); the memory functions are set back
   to the driver's own; the lists of banks are emptied; all voices are free, no channel is limited to some
   voices, the cores are not divided; no sound plays.
2. sceSdInit(0).
3. The tick timer and thread start.
4. The output mode is stereo (0).
5. These writes, in this order:

   | Register | Value |
   |---|---|
   | MMIX[0] | `0x0F00` (voices, dry and wet) |
   | MMIX[1] | `0x0F0C` (voices, dry and wet, and core 0's sound) |
   | MVOLL[0], MVOLR[0] | `0x3FFF` |
   | EVOLL[0], EVOLR[0], EVOLL[1], EVOLR[1] | 0 |
   | AVOLL[1], AVOLR[1] | `0x7FFF` |
   | core attribute SPDIF mode | 0 |
   | core attribute effect enable, core 0 (not core 1) | 0 |

6. Volume channels 0 to 6 and then 8, the master, are set to 1024. The master writes MVOLL[1] and MVOLR[1] =
   `0x3FFF`; the others write nothing, for no voice plays.

The voices' dry switches (VMIXL, VMIXR) are left as sceSdInit makes them. Kept from before a shutdown: the
error handler, the callbacks, the extensions, the pan table, the global register, the tick counter and the
state of the random numbers.

The result of the exported function is 0. The command has no result.

*Defect:* memory set aside for reverb with command `0x51` stays recorded over a shutdown, though the new
list of free memory no longer knows it, so that a reverb area then lies in memory that is given out to
others too. A replacement forgets it at shutdown.

## Shutdown: command 0x01

In this order:

1. The tick is held until the end.
2. All banks are unloaded, music banks first, then block banks, then the remaining sequences; their sounds
   stop ([banks](40-banks.md)).
3. The voice lock's semaphore is deleted.
4. The reverb depth of both cores is set to 0, then their reverb type to 0.
5. The [ring](80-ring.md) is closed, then [streaming](70-streams.md) is ended as by command `0x35`.
6. KOFF[0] and KOFF[1] are written with `0xFFFFFF`.
7. The tick thread is ended, and the timer is stopped and given back. The driver looks for the timer's end
   every 33 ms, so this takes at least that long.
8. VMIXL[0], VMIXR[0], VMIXL[1], VMIXR[1] are written with 0, in this order.
9. The master volume is set to 0: MVOLL[1], MVOLR[1].
10. It waits until both transfer channels are free.

The driver can then be started again. The remote services, the threads that serve them and the exported
library stay.

*Defects:* a shutdown when the driver has not started, or a second one, is not refused and waits forever in
step 7, for no timer runs. Since the tick is held from step 1 on, streams that still play can not end, and
step 5 gives up on them only after 5 rounds of 480 ticks, about 10 seconds, with one sceCdBreak before the
last round. A reverb type set less than 10 ticks before the shutdown keeps its transfer channel, because
only the tick gives it back, and step 10 then waits forever; so does a bank whose samples are still being
sent. A game should send `0x34`, wait, and then `0x01`. A replacement ends the streams at once, gives
reverb's channel back itself, waits for a transfer only until it is over, and returns at once if it has not
started.

## The driver's memory on the IOP

Banks, sequences, stream buffers and the ring are allocated through a pair of functions that a module on the
IOP may replace (export 97; a 0 for either gives the driver's own back). Startup puts the driver's own back,
so they are replaced after it.

    void *alloc(int bytes, int kind, int *got);    /* 0 if there is none */
    void  free(void *memory);

`got`, if not 0, gets the number of bytes allocated.

| Kind | For | End of memory |
|---|---|---|
| 1 | a bank | high |
| 2 | not used | high |
| 3 | music sequences | high |
| 4 | stream records, one allocation for the table and one for each buffer | high |
| 5 | stream buffers, and the buffer for command `0x38` | high |
| 6 | the ring | low |
| 7 | the game's own (command `0x39`) | high |
| 8 | passing a bank's samples from the disc to the sound chip; freed after the load | low |

High is AllocSysMemory's mode 1 (last fitting place), low its mode 0 (first); any other kind goes low. The
command and reply buffers and the threads' stacks do not come from here.

For kinds other than 8 the size must be had whole. For kind 8 *up to* `bytes` are given, `got` telling how
many:

1. *f* is the largest free piece (QueryMaxFreeMemSize).
2. With `limit_2meg`, and only if *f* > `0x200000`: *f* = max(*f* − `0x600000`, 0), and if that is 0, *f* =
   `0x2800` (10 KB). Three or four lines are printed about it. So on a console with 8 MB a load behaves as
   on one with 2 MB.
3. *f* is rounded down to a multiple of 16.
4. The size is the smaller of `bytes` and *f*; if it is 0 nothing is allocated and the result is 0.

What `limit_2meg` does with more than 2 MB free is read, not run; with less it does nothing. It changes
nothing else. Command `0x39` calls alloc with kind 7 and reports no error on failure.

## Sound chip memory

Addresses and sizes are in bytes. At startup one piece is free: `0x5040` to `0x200000`. What is below,
20,544 bytes, is never given out: the chip's own output areas and libsd's. Every size is rounded up to a
multiple of 64; addresses given to `0x48` and `0x49` are used as they are.

- **Allocate** (`0x47`): the smallest free piece that is large enough, and of several of the same size the
  one that has had this size for the longest. If a part taken out of the middle of a free piece, by `0x48` or for
  reverb, leaves two pieces of the same size, the lower one counts as the one that has had it longer. The
  beginning of the piece is given and the rest stays free.
  Size 0 gives 0 without an error; no piece large enough gives 0 with error `0x20` (rounded size).
- **Allocate at an address** (`0x48`): takes that part out of the free piece that contains the address,
  leaving what is before and after free. No free piece contains it: 0 with error `0x23`. *Defects:* that the
  part ends inside the piece is not checked. If the address is inside the piece, error `0x22` is reported,
  the address is returned all the same, and nothing after it is free any more. If the address is the piece's
  beginning, no error is reported and the list holds a piece of nonsensical size. If the part lies inside a
  piece and the list is full, `0x23` and 0 result, but the piece has lost its end. A replacement refuses all
  three with 0 and leaves the list as it was.
- **Free** (`0x49`): joins the part with the free pieces directly before and after it. Size 0 reports `0x5D`
  (address) and does nothing. Freeing what is already free is not noticed.
- **Free in all** (`0x4A`) and **largest piece** (`0x4B`).
- **For reverb** (no command of its own; [voices](20-voices.md)): a reverb area must end at a multiple of
  128 KB. For each free piece, let *e* be its end rounded down to such a multiple; the piece serves if *e*
  lies after its beginning and the area fits between the two. The smallest serving piece is taken, of
  several of the same size the one in the lowest place of the list (below), and the area is given just below
  *e*. If none serves, error `0x58` (rounded size) is reported, but only if the
  free memory in all would have been enough.

The list has 129 places, and export 108 shows which piece is where. A piece that gets smaller stays in its
place; if both ends of it stay free, the lower keeps the place and the upper gets the lowest empty one. A freed
part goes, with the pieces it is joined to, into the lowest place that is empty or was that of one of these pieces.

The list holds at most 129 free pieces. A freed part that would be one more reports `0x21` and is lost.
Interrupts are disabled during the commands' and the exports' work on the list.

Who takes memory: banks at load, for their samples; streams at `0x2A`, the buffer size times their number;
the ring in its format 3; and reverb. In all these a failure is reported again with the error of that part.

## Transfers to the sound chip

The chip's two transfer channels, 0 and 1, are shared by banks, streams, the ring and reverb, and each has a
lock. A bank load, a reverb type and the ring take channel 0 if it is free, else 1. If neither is, they try
again in a loop without sleeping. Taking a channel clears its transfer interrupt handler. Streams use the
channels through a queue of their own ([streams](70-streams.md)). The lock is given up:

- by a stream's or a bank's transfer when it has ended (in the interrupt);
- by reverb, whose work area the channel clears, 10 ticks after it began, without looking at the transfer;
- by the ring when it is closed. The ring keeps a channel for as long as it is open, so that streams and
  bank loads share the other.

Giving up a lock that was not taken with the streams' queue wakes that queue if something waits in it.
Exports 88 and 89 take (0, 1, or -1 if none is free) and give up a channel for other modules.

## Data to the main processor

Everything goes by sceSifSetDmaIntr, one transfer at a time per thread: it is queued with interrupts
suspended, and the thread sleeps on a semaphore, signaled when a transfer ends, until sceSifDmaStat says it
is over. Sizes are multiples of 16 and addresses on the main processor must be too.

*Defect:* one semaphore serves all threads, so that a thread can take the signal meant for another, which then
sleeps until the next transfer of anyone ends. From 3.1.3 on this can hang the driver, as was seen in 3.1.3 and
3.1.7, with a bank load that waits for a data read ([70-streams.md](70-streams.md), "Who does what, and when").

### The status packet

32 bytes in the main processor's memory, at the address command `0x00` gave (0: nothing is sent):

| Offset | Type | Meaning |
|---|---|---|
| 0 | s32 | 1 while the driver reads the disc for data or a bank; 0 when it is done |
| 4 | | 0 |
| 16 | s32 | the read's error: 0, a sceCdGetError code, -1, or one of the driver's own (`0x13` busy, `0x22` no sectors asked for, `0x30` a bank's read could not be started) |
| 20 | | 0 |

It is sent as two transfers of 16 bytes, each waited for. When the first word is not 0 it goes first and the
error second; when it is 0 the error goes first. So whoever sees the first word become 0 finds the error in
place. If a transfer can not be queued, it is not tried again *(read, not run)*. When it is sent, and with
which errors, is on the pages of [banks](40-banks.md) and [streams](70-streams.md). For command `0x38` the
game sets the first word itself before it sends the command; the driver only clears it.

## Extensions

A module on the IOP can add functions that the game calls with command `0x4C`. It registers (export 93) a
record that must stay in memory:

| Offset | Type | Field |
|---|---|---|
| 0 | s32 | number that identifies the extension |
| 4 | s32 | count of functions |
| 8 | | the driver's (link to the next); set to 0 at registration |
| 12 | | the driver's; set to 0 at registration |
| 16 | pointers | the functions, `int f(int, int, int, int, int)` |

- Export 93 (register): 1; or 0 with error `0x01` (number, number) if the number is taken.
- Export 94 (remove): 1; or 0 with error `0x02` (number, number) if there is none with that number. A
  different record with a number that is registered is undefined.
- Export 95 (find): the record of a number, or 0.
- Command `0x4C`: calls function *k* (from 0) with the five words and returns its result. Unknown extension:
  0 and error `0x03` (number, number). *k* ≥ count: 0 and error `0x04` (number, 0). A negative *k* is not
  caught.

## Callbacks

Export 107 takes the address of a table of two functions (0 removes it). A function pointer in it may be 0.

| Entry | Called | Arguments |
|---|---|---|
| 0 | after a bank has been loaded, and before it is unloaded (not for sequences alone) | bank; 1 loaded, 0 unloading |
| 1 | when a volume channel is set, before the sound chip is written | channel; the volume, limited to 0 to 1024 |

Startup's setting of the channels calls entry 1 too. Export 110 calls entry 0 with 1 for every block bank
loaded at the time.

## The exported library

Signatures are C with 32-bit words. Where a command does the same, its number is given and the arguments are
as there unless shown; a function without a result returns nothing useful. Numbers above 113 are only in
PAL.

| Ord. | Function | Page |
|---|---|---|
| 0 | register the library; 0, or 1 if it fails; does nothing the second time | this |
| 1, 2, 3 | nothing | |
| 4 | startup(), without changing the status packet's address; 0, or -1 if already started | this |
| 5 | shutdown(); 0 | this |
| 6 | has it started? 1 or 0 | this |
| 7 | start the tick timer and thread; 0 (part of 4) | this |
| 8 | stop them (part of 5) | this |
| 9 | `02`: (const char *file, int offset) | 40 |
| 10 | `03`: (sector, offset) | 40 |
| 11 | `06` | 40 |
| 12 | `04`: (const char *file, int offset) | 40 |
| 13 | `05` | 40 |
| 14 | `07` | 40 |
| 15 | `08` | 40 |
| 16 | `09` | 20 |
| 17 | `0A` | 20 |
| 18 | `0B` | 20 |
| 19 | `0C` | 20 |
| 20 | `0D` | 20 |
| 21 | `0E` | 20 |
| 22 | `0F` | 20 |
| 23 | `10` | 20 |
| 24 | `11` | 30 |
| 25 | `19` | 30 |
| 26 | `1A` | 30 |
| 27 | `13` | 30 |
| 28 | `14` | 30 |
| 29 | `15` | 30 |
| 30 | stop all sounds of a bank: (bank, int how) | 30 |
| 31 | `18` | 30 |
| 32 | `1B` | 30 |
| 33 | `1E` | 30 |
| 34 | `1C` | 30 |
| 35 | `1D` | 30 |
| 36 | `1F` | 30 |
| 37 | get the pitch bend: (handle) | 30 |
| 38 | `20` | 30 |
| 39 | (handle): always 0 | 30 |
| 40 | `22` (32-bit arguments) | 30 |
| 41 | `23` | 30 |
| 42 | `24` | 30 |
| 43 | `25` | 30 |
| 44 | `29` | 50 |
| 45 | `28` | 50 |
| 46 | `27` | 50 |
| 47 | `26` | 50 |
| 48 | `2A` | 70 |
| 49 | `2C`: (sector 1, sector 2, offset 1, offset 2, volume, pan, volume channel, queue on, flags), all 32 bits | 70 |
| 50 | `2D` | 70 |
| 51 | pause all streams | 70 |
| 52 | `2E` | 70 |
| 53 | `30` | 70 |
| 54 | set a stream's volume and pan: (handle, volume, pan) | 70 |
| 55 | `2F` | 70 |
| 56 | `35` | 70 |
| 57 | `34` | 70 |
| 58 | `31` | 70 |
| 59 | `32` | 70 |
| 60 | `33` | 70 |
| 61 | `36` | 70 |
| 62 | read disc sectors to IOP memory: (sector, count, void *to); 1 if begun, else 0 | 70 |
| 63 | `38`; 1 if begun, else 0 | 70 |
| 64 | wait or ask for the end of such a read: (mode as sceCdSync's) | 70 |
| 65 | `37` | 70 |
| 66 | the last read's error | 70 |
| 67 | `16` | 30 |
| 68 | `17` | 30 |
| 69 | a voice's state: (voice), 0 for free | 20 |
| 70 | `41` | this |
| 71 | take the voice lock: (nonzero to wait for it); 1 or 0 | 20 |
| 72 | `44` | 20 |
| 73 | `45` | 20 |
| 74 | `46` | 20 |
| 75 | `47` | this |
| 76 | `48` | this |
| 77 | `49` | this |
| 78 | `4A` | this |
| 79 | `4B` | this |
| 80 | pitch modifier for a speed in miles an hour: (speed), speed × 1524 / 741 toward 0 | this |
| 81 | do the event at a [piece of music's place](#music-by-hand), as a note-on: (music) | this |
| 82 | the same for a note-off: (music) | this |
| 83 | the same for a pitch bend: (music) | this |
| 84 | a MIDI pan's degrees: (s8 pan), result s16 | 50 |
| 85 | let the sustain pedal of the event's channel up: (music) | this |
| 86 | set a piece of music's 16 channels to their beginning state: (music) | this |
| 87 | start one grain of a block sound by itself: (bank, index, s16 grain); handle or 0 | 60 |
| 88 | take a [transfer channel](#transfers-to-the-sound-chip): (); 0, 1 or -1 | this |
| 89 | give a transfer channel up: (channel) | this |
| 90 | queue a key-on for the next tick: (core, voice of the core) | 20 |
| 91 | queue a key-off, taking back a waiting key-on: (core, voice of the core) | 20 |
| 92 | use a pan table of one's own: (table) | 20 |
| 93, 94, 95 | register, remove, find an [extension](#extensions): (record), (record), (number) | this |
| 96 | `4E` | 20 |
| 97 | replace the [memory functions](#the-drivers-memory-on-the-iop): (alloc, free) | this |
| 98 | read bytes from the disc and wait: (sector, offset, bytes, void *to); 1 or 0 | 40 |
| 99 | `4F` | 70 |
| 100 | set the [error handler](#errors): (handler, or 0) | this |
| 101 | `50` | 20 |
| 102 | `51` | 20 |
| 103 | `52` | 40 |
| 104 | print each free piece of sound chip memory: address in both bases and size | this |
| 105 | `54`: (bank, bank's name or 0, sound's name, volume, pan, s16 modifier, s16 bend) | 30 |
| 106 | `56`: (bank, bank's name or 0, index or -1, sound's name, void *record); 1 or 0, copies 16 bytes | 30 |
| 107 | set the [callbacks](#callbacks): (table, or 0) | this |
| 108 | the free pieces of sound chip memory: (int from, int *address); see below | this |
| 109 | apply changes made to a loaded block sound's record to the sounds playing it: (record) | 60 |
| 110 | call the bank callback for every loaded block bank: () | this |
| 111 | `57` | 40 |
| 112 | `58` | 80 |
| 113 | `59` | 40 |

Export 108 looks through the 129 places of the free list from place `from` (0 to 128) on, stores the first
free piece's address and returns its size; if there is none it returns 0 and stores nothing. The place found
is not told, so that it serves only to find the first; the order of the places is that of filling, lowest
empty place first.

### Music by hand

Exports 81 to 83, 85 and 86 take the address of the state of a part of playing group music. That is the word
at +0x28 of the part's [sequence block](40-banks.md) in the loaded bank, the one that says what kind of part
it is. A single sequence has its state in the driver's own memory, whose address nobody is told, so it can
not be used.

While a part waits for its next event, it knows the status byte of the last event it did, and its place is
at the first byte after the waiting time. The functions take that status' low half as the channel and read
the data at the place, which is right only if the waiting event has no status byte of its own. Nothing moves
on: the event is done once more when its time comes.

| Ord. | Does | Data read |
|---|---|---|
| 81 | the note-on, by the rules of an event, but also on a muted channel | key, velocity |
| 82 | the note-off, which the pedal can hold | key |
| 83 | the pitch bend | low 7 bits, high 7 bits |
| 85 | the pedal of that channel goes up: the notes held on it are let go, those of other channels stay | none |
| 86 | all 16 channels: program 0, volume 127, pan and bend in the middle, pedals up. Notes that sound stay as they are | none |

## Errors

The driver reports errors with a code and four numbers. Without a handler it prints one line: its name, the
code in decimal, and the four numbers as unsigned decimals. With a handler (export 100) it prints nothing
and calls `void handler(int code, u32 a, u32 b, u32 c, u32 d)`, in whatever thread the error occurred. The
numbers not listed here are 0. Reporting an error changes nothing else; the page shown says what follows.

| Code | Meaning | Numbers | Page |
|---|---|---|---|
| `01` | extension's number already registered | number, number | this |
| `02` | extension to remove is not registered | number, number | this |
| `03` | command `4C`: no such extension | number, number | this |
| `04` | command `4C`: function number too large | extension's number | this |
| `05`, `06` | no memory for the command buffer; for the reply buffer | | this |
| `07` | unknown argument at load | address of the string | this |
| `08` | loop end grain without its beginning | | 60 |
| `09` | loop exit grain without a loop end | | 60 |
| `0A` | random-play grain inside another's group | bank's number, sound's index, grain (from 1) | 60 |
| `0B` | goto grain: marker not found | | 60 |
| `0C` | goto-random grain: marker not found | marker | 60 |
| `0D` | cycle-play grain inside another's group | | 60 |
| `0E` | bank could not be read, its head or its samples | | 40 |
| `0F` | no memory for a bank | bytes | 40 |
| `10` | no memory to pass the samples through | | 40 |
| `11` | bank's body could not be read | | 40 |
| `12` | samples could not be sent to the sound chip | | 40 |
| `13` | the sequences in a bank could not be loaded | | 40 |
| `14` | unload: bank is 0 or -1 | | 40 |
| `15` | unload: no such music bank | | 40 |
| `16` | unload: no such block bank | | 40 |
| `17` | no memory for sequences | bytes | 40 |
| `19` | samples of another bank are still being sent | | 40 |
| `1A` | no sound chip memory for a bank | bytes | 40 |
| `1B` | the place a bank wants in sound chip memory is not free | bytes, address | 40 |
| `1C` | music without a sequence | | 50 |
| `1D` | no such song in the sequence | | 50 |
| `1E` | ring: size is not a multiple of 4 | | 80 |
| `1F` | ring: no memory | bytes | 80 |
| `20` | no sound chip memory | bytes | this |
| `21` | list of free sound chip memory is full | | this |
| `22` | allocation at an address goes past the free piece | | this |
| `23` | allocation at an address: not free | | this |
| `24` | tick released more often than held | | this |
| `25` | streaming is already set up | | 70 |
| `26` to `29` | a streaming thread could not be created (transfer queue, disc queue, transfer done, disc done) | | 70 |
| `2A` | no memory for the stream records | number of streams, bytes of one | 70 |
| `2B` | no memory for the stream buffers | bytes of one, number of streams | 70 |
| `2C` | no sound chip memory for the stream buffers | | 70 |
| `2D` | no memory for a buffer's record | | 70 |
| `2E` | no memory for command `38`'s buffer | | 70 |
| `2F` | stream played before streaming is set up | | 70 |
| `30` | no free stream record | | 70 |
| `34` | a stream's voice stays outside its buffer | handle | 70 |
| `35` | a stream's voice left its buffer after playing | handle | 70 |
| `36` | a stream's voice changes halves too fast | handle | 70 |
| `38` | disc queue: wait failed | kernel's code | 70 |
| `39` | command `38` before streaming is set up | | 70 |
| `3A` | command `38` without a buffer for it | | 70 |
| `3B` | command `38` while a data read is under way | | 70 |
| `3C` | wait for a data read that another thread already waits for | | 70 |
| `3D` | a data read could not be started | sceCdGetError or -1, sector, count, address | 70 |
| `3E` | a stream's read could not be started | the same four | 70 |
| `3F` | disc done: wait failed | kernel's code | 70 |
| `40` | a stream's read failed | sceCdGetError or -1, sector, count, address | 70 |
| `41` | a data read failed | the same four | 70 |
| `42` | read data could not be queued for the main processor | | 70 |
| `43` | multichannel file made for another buffer size | the driver's, the file's | 70 |
| `44` | no neighboring free buffers for a multichannel file | | 70 |
| `45` | not a stream file | sector, byte offset | 70 |
| `46` | transfer queue: wait failed | kernel's code | 70 |
| `47` | transfer done: wait failed | kernel's code | 70 |
| `48` | half of a buffer queued for the sound chip before it was read | | 70 |
| `49` | half of a buffer queued twice for the disc | | 70 |
| `4A` | command `36` before streaming is set up (its result is then 1) | | 70 |
| `4B`, `4C` | buffer given to a stream twice; to its next file | | 70 |
| `4D` | volume of a stream without buffers | | 70 |
| `4E` | no such program in a music bank | | 50 |
| `4F` | wait for the voice lock with interrupts off | | 20 |
| `50` | wait for the voice lock failed | kernel's code | 20 |
| `51` | voice lock released in an unknown interrupt state | | 20 |
| `52` | voice put in use twice | | 20 |
| `53` | volume channel 7 can not be set | | 20 |
| `54` | not a bank file | | 40 |
| `55` | no sound chip memory to set aside for reverb | | 20 |
| `56` | no sound chip memory for reverb | | 20 |
| `57` | reverb type larger than what was set aside | | 20 |
| `58` | enough sound chip memory for reverb, but not in the right place | bytes | this |
| `59` | combined music without a sequence | | 50 |
| `5A` | sequence a sound names is not loaded | its number | 40 |
| `5B` | bank a sequence names is not loaded | its number | 40 |
| `5C` | register of music above 15, whatever the handle is (if it is of music, it is written all the same; a replacement does not) | register, value | 50 |
| `5D` | sound chip memory freed with size 0 | address | this |
| `5E` | command `38` for no sectors | | 70 |
| `5F` | unknown grain | | 60 |
| `60` | unknown meta event in music | its type | 50 |
| `61` | unknown system-exclusive event in music | | 50 |
| `62` | unknown event in music | high half of the status byte | 50 |
| `63` | a sound's data record (command `56`) could not be queued for the main processor | | this |
| `64` | handle is -1 | | 30 |
| `65` | handle's place is outside its table | handle | 30 |
| `66` | more than one sector for the one-sector buffer | count | 70 |
| `67` | ring: no sound chip memory | bytes | 80 |
| `68` | ring: no voices | | 80 |

Codes `00`, `18`, `31` to `33` and `37` are not used.

## 2.6.8

The driver of *Jak and Daxter: The Precursor Legacy*, the oldest version known. It has music and streams. This
section gives the differences from 2.8.2, the section behind it: what is not named here is as said there, and
what is not named there as in US. `sc_v268.py` checks what this version alone does, `sc_v282.py` what it has in
common with 2.8.2.

**The module.** Module version 2.6 (`0x0206`); the library `snd989` still has version 1.8. The banner names the
version, 2.6.8, and the libraries' revision, 2.3.0. In memory it takes 143,232 bytes. It takes two functions
that no later version does: sceSdProcBatch from `libsd` (ordinal 15) and sceSifSendCmd from `sifcmd` (ordinal
12). It asks for the same libraries as 2.8.2.

**Registers written in one go.** Where several registers of a voice are written one after another, at a key-on,
a pause, a change of volume, or for the ring, sceSdProcBatch is called once for all of them. The registers,
their values and their order are those of 2.8.2, so a replacement may write them one by one.

**Startup.** The address that command `0x00` brings is not looked at.

**Commands.** There are 83, up to `0x52`. `53` does not exist, so constant power is always used unless export 92
gives another table. For a higher number the driver crashes, as 2.8.2 does behind `0x53`; a replacement does
nothing. These differ:

| No. | What is different | Page |
|---|---|---|
| `0D` | leaves the mixer alone: the second word does nothing | [20](20-voices.md) |
| `19` | 0 for -1, too | [30](30-sounds.md) |
| `29` | the register is not checked, and there is no error `5C` | [50](50-midi.md) |
| `2A` | no result: the reply word is left alone | [70](70-streams.md) |
| `38` | see "The status of disc reads" | [70](70-streams.md) |
| `47`, `49` | a size of 0, below | this |

**The status of disc reads** does not go to a packet. The driver sets two registers of the main processor's own
instead, the software registers of its interface to the IOP: **register 8 is the state**, the packet's first
word, and **register 9 is the error**, its word at 16. Each is set by a command of sceSifSendCmd:

| Argument | Value |
|---|---|
| command | `0x80000001`, the system's own for setting such a register |
| packet | 24 bytes; behind the 16 bytes of the header come the number of the register, 8 or 9, and its value, each a word |
| more data | none: 0, 0 and 0 |

- When and with which values is as in 2.8.2, the order included: a state that is not 0 goes first and the error
  second, else the error goes first and the state second. A bank load by sector sets the state to 1 and to 0
  again for each of its reads.
- Each command is sent with interrupts suspended, and then waited for in a loop that asks sceSifDmaStat, before
  the next one.
- A command that is refused is not sent again *(read, not run)*.
- A `38` that is refused sets nothing, unless the reason is that another data read is under way
  ([70-streams.md](70-streams.md)).

**Sound chip memory.** Allocating 0 bytes (`0x47`) is no special case: it gives the place where a small piece
would go, `0x5040` after the start, and takes nothing, so that the next call gets the same place. A replacement
does the same. Freeing with size 0 does nothing and reports nothing.

**Errors.** `5C`, `5D`, `5E` and `5F` do not exist. `1F` does not either: a ring with a size that is refused
reports `1E` ([80-ring.md](80-ring.md)). `46` is not reported. `58` comes without its size and `21` without its
address; both are 0.

**Costs.** In instructions of the simulator: 264 in a tick without sounds (2.8.2: 267), 1102 to start an effect
of one tone (1204), 186 for its `1B` (198).

## 2.8.2

The differences from US, which is 2.9.3. The version of a prototype of *Sly Cooper*, of May 19, 2002; it has music. `sc_v282.py` checks what this version alone does, and nearly all scenarios of
`sc_module.py` and `sc_library.py` hold for it too.

**The module.** Module version 2.8 (`0x0208`); the library `snd989` has version 1.8. The banner names the
version, 2.8.2, and the libraries' revision, 2.4.3, but no date and no prerelease number. In memory it takes
145,952 bytes. It takes EnableIntr from `intrman`, FlushDcache from `loadcore` and sceSifSetDma (ordinal 7) from
`sifman`; it does not take sceSifSetDmaIntr, sceSifGetOtherData, memcpy and sceSdVoiceTransStatus.

**Arguments.** There is no `limit_2meg`: it is reported as unknown, error `0x07`. The size for memory kind 8 has
no such limit.

**Loading.** The buffer for commands has 4112 bytes and is not filled, that for replies has 160 bytes.
Interrupts stay disabled in the thread that loads the module, also if all goes well *(read, not run)*. A
replacement enables them.

**Startup.** After sceSdInit EnableIntr is called for the interrupts `0x24`, `0x28` (the two transfer channels
of the sound chip) and 9 (the sound chip), in this order. libsd has them enabled already, as far as is known, so
nothing follows from it; a replacement may call it or not.

**Commands.** There are 84, up to `0x53`. A higher number calls whatever lies behind the table and crashes the
driver; a replacement does nothing for it, and the result is left alone. So there are no `54` to `5B`: no sounds
by name, no loads from memory (`57`, `59`), and nothing for the ring's voices. These differ:

| No. | What is different | Page |
|---|---|---|
| `06` | no result: the reply word is left alone | [40](40-banks.md) |
| `10` | both sides at once goes to the wrong core | [20](20-voices.md) |
| `15`, `18`, `19`, `1B`, `21`, `22` | see there | [30](30-sounds.md) |
| `2A` to `38`, `4F` | see there | [70](70-streams.md) |
| `3B` to `40` | see there; `3B` has four words, `3E` three | [80](80-ring.md) |
| `4D` | another form, below | this |

**Many commands in one call.** After the count come *n* records of 32 bytes each:

| Offset | Type | Field |
|---|---|---|
| 0 | 28 bytes | the command's arguments, from its first word on; the rest is not looked at |
| 28 | s32 | the command |

A command with more than seven words, or a file name of more than 23 characters, does not fit. The marks and
results are as in US, and each result has its own place: a command without a result leaves the word that an
earlier call left there. A call of 4096 bytes holds 127 commands, but the reply buffer only 38 results.
*Defect:* the results of longer batches are written behind the buffer, into other memory. A replacement has room
for 127. A `0x4D` in a batch with a count of 0 does nothing and takes no place among the results; what a
replacement does with another count there is free.

**Bank loads.** The service knows `0x02` to `0x05`; any other number does nothing and gives 0.

**The disc watchdog** does not exist: a read takes as long as the drive needs. A replacement may do the same, or
break the read off as US does.

**Shutdown** has fewer steps. Steps 4 and the first half of 5 are missing: nothing is written for the reverb,
and the ring is not closed. In step 7 the driver waits for the timer's end in a loop without sleeping, which
takes a tick at most.

- *Defect:* with an open ring step 10 waits for ever, for the ring keeps its transfer channel. A replacement
  closes the ring there as US does, and returns.
- *Defect:* a data read (`38`) that is under way when streaming is ended with step 5 is lost, and after the next
  startup no disc read is ever begun again ([70-streams.md](70-streams.md)). A replacement waits for the read,
  as US does.
- *Defect:* the driver goes on counting the reverb types as set, and their memory as its own, though the next
  startup makes the chip's memory all free. The same type is then not set anew, so that the effect stays off,
  and another type or type 0 frees memory that is free already, which spoils the list. A replacement forgets
  types and memory at the shutdown, without writing anything.
- The other defects named under "Shutdown" are here too, the second shutdown that never returns among them. For
  streams whose reads never end step 5 takes 3 rounds of 480 ticks, without sceCdBreak
  ([70-streams.md](70-streams.md)).

**Data to the main processor.** Each transfer is waited for in a loop that asks sceSifDmaStat, without sleeping.
So the defect with one semaphore for all threads cannot occur.

**Callbacks** and export 107 do not exist: nobody is told of banks and of volumes.

**Exports.** There are 105, 0 to 104, and all are as in US but for what the pages say of the commands behind
them. 105 to 113 do not exist.

**Errors.** `60` to `68` do not exist. So impossible handles are not reported ([30-sounds.md](30-sounds.md)),
and neither are unknown events in music ([50-midi.md](50-midi.md)).

**Costs.** In instructions of the simulator: 267 in a tick without sounds (US 272), 402 with music that waits
(407), 526 to start music (526), 606 for its `1B` (628).

## 2.9.5

Version 2.9.5, pre-release 3, built between US and PAL and without music. The banner says "NO MIDI VERSION" and
names the libraries' revision 2.5.4. Library and module have the same version numbers as US, 1.8 and 2.9, and the
module asks for the same libraries. Threads, stacks (2048 bytes), priorities, arguments, timer, tick, memory, volume
channels (0 to 6, master 8), start-up and shutdown are those of US; the module has 133,632 bytes in memory, 20,000
fewer than US. What the scenarios need that check this version alone is in `sc_v295.py`; most other scenarios hold
for it too.

**Startup** (`0x00`) takes no flags. A second word is ignored, and messages cannot be turned off.

**Commands.** There are 96, up to `0x5F`; there is nothing behind it, not even `0x60` and `0x61` of PAL, and nothing
checks the number. A replacement must not go on with a number from 0x60 on; it may ignore it. These differ from US:

| No. | What it does now | Page |
|---|---|---|
| `11`, `12` | sounds of kinds 1 to 5 of music banks do not start: 0, without an error | [50](50-midi.md) |
| `26`, `28` | 0 | 50 |
| `27`, `29` | nothing; no value is kept | 50 |
| `2C` | play a stream; seven words as in US, with new flags | [70](70-streams.md) |
| `37`, `38` | as in PAL: what comes of a read that is broken off, and the packet of one that is refused | 70 |
| `3B` | six words as in PAL, but the second one cannot be 0 in voice mode | [80](80-ring.md) |
| `54` | nothing; 0 | [30](30-sounds.md) |
| `55` | nothing | 30 |
| `5C` | new, as in PAL, but an empty bank name does not mean all banks | 30 |
| `5D`, `5E`, `5F` | new, as in PAL, for block sounds | [60](60-blocks.md) |

`2B` still does nothing and gives no result.

**Exports.** There are 119, 0 to 118. 4 takes no argument. 9, 10, 111 and 113 take the place and the size of the
samples in the sound chip at the end, and 114 to 118 are there, all as in PAL ([banks](40-banks.md)). 49 has its
nine arguments of US. Of music, 24 gives 0 for its sounds, 45 and 47 give 0, and 44, 46, 81, 82, 83, 85 and 86 do
nothing. 105 and 106 still find sounds by name.

**Errors.** `69` and `6A` are new, as in PAL. `68`, `6C`, `6E` and those of music, `1C`, `1D`, `4E`, `59`, `5C` and
`60` to `62`, do not occur; `68` for a ring without voices does.

**Costs** are those of US, in instructions of the simulator: 274 in a tick without sounds (US 272, PAL 458), about
175 more for a block sound that waits (178, 178), 1,340 to start one with command `11` (1,290, 1,370), 1,470 for
`1B`.

## PAL

Version 2.9.8; the banner has no prerelease number. The library is still version 1.8 and the module 2.9. The
same as US are: arguments and defaults, both services and their buffers, the batch command, timer and rate,
the memory kinds and `limit_2meg`, the sound chip's memory, transfer locks, the status packet, extensions
and callbacks, and the order of the shutdown. The differences:

**Stacks.** The tick and command threads have 4096 bytes.

**Volume channels.** There are 17: 0 to 14 for sounds, 15 can not be set (error `0x53`), 16 is the master.
Startup sets 0 to 14 and then 16; shutdown sets 16 to 0. The volume channel masks and ranges follow
([voices](20-voices.md)).

**Startup** (`0x00`, export 4) takes flags as a second word (the export's only argument):

| Bit | Meaning |
|---|---|
| 0 | do not print a message when a sound or bank is not found by its name |
| 1 | print nothing: no errors (a handler is still called), no message about names, the disc watchdog, `limit_2meg`, streams or reads. The banner has long been printed |

It also switches all four duckings (command `60`) off.

**Commands.** There are 101, up to `0x64`. These differ from US:

| No. | What it does | Arguments | Result | Page |
|---|---|---|---|---|
| `2B` | reports error `0x6C` | | 0 | this |
| `2C` | play a stream; eight words | words 0 to 5 as in US; word 6: a tag for the file, u8 (see `63`); word 7: flags | handle, 1 when queued, or 0 | 70 |
| `3B` | open the ring; six words **W** | bytes; bytes for each channel in the sound chip (0: four times the first); volume; pan; volume channel; format | address, or 0 | 80 |
| `54` | nothing | | 0 | |
| `55` | nothing | | none | |
| `5C` | play a sound with parameters; takes the place of `54` | below | handle, or 0 | 30 |
| `5D` | get a register of a sound | handle; register: 0 to 15 for combined music, 0 to 3 for a block sound | s8, sign-extended | 60 |
| `5E` | set a register of a sound | handle; register; value, low s8 of the word | none | 60 |
| `5F` | set all its registers | handle; 16 bytes for combined music, 4 for a block sound | none | 60 |
| `60` | set a ducking | its number, 0 to 3; six words | none | 20 |
| `61` | the same as `16` | mask | none | 30 |
| `62` | the stream buffers a volume channel may use | channel (0 to 15, others ignored); first; last, both s16 | none | 70 |
| `63` | set the volume and pan of a part of a stream | handle; tag of a file queued with flag `40` (-1 for all of them), or part 0 to 15 of a multichannel file; volume; pan. Nothing for other streams | none | 70 |
| `64` | only the second half of `0D`: core 0 into core 1's reverb | nonzero for on | none | 20 |

Command `5C`'s arguments, by byte offset:

| Offset | Type | Field |
|---|---|---|
| 0 | char[8] or s32 | bank's name, or the bank (flag 1). A name that begins with a zero looks in all banks |
| 8 | s32 | volume; without flag 4 it is 1024 |
| 12 | s32 | pan; without flag 8 it is -1, the sound's own |
| 16 | char[16] or s16 | sound's name, or its index (flag 2) |
| 32 | s16 | pitch modifier; without flag `0x10` it is 0 |
| 34 | s16 | pitch bend; without flag `0x20` it is 0 |
| 36 | s8[4] | a block sound's registers; without flag `0x40` they are 0 |
| 40 | u32 | the flags |

**Exports.** 0 to 113 are as in US, with these changes: 4 takes the flags; 9, 10, 111 and 113 (bank loads)
take two more arguments, an address and a size in the sound chip's memory for the samples, 0 for the bank's
own (the commands pass 0); 49 takes the tag before the flags. New:

| Ord. | Function | Page |
|---|---|---|
| 114 | `5C`: (pointer to its arguments) | 30 |
| 115, 116, 117 | `5D`, `5E`, `5F` (117 takes a pointer to the values) | 60 |
| 118 | bytes of a bank's samples in the sound chip: (bank) | 40 |
| 119 | `60`: (number, pointer to its six words, or 0 to switch it off) | 20 |
| 120 | reports error `0x6C`; 0 | this |
| 121 | `62` | 70 |
| 122 | `63` | 70 |
| 123 | `64` | 20 |

**Errors.** New codes:

| Code | Meaning | Numbers | Page |
|---|---|---|---|
| `68` | also: music asks for a sound bank that is not loaded | its number | 50 |
| `69` | place given for a bank's samples is too small (the load goes on) | size given, size needed | 40 |
| `6A` | multichannel file played with a voice set aside for a second one | | 70 |
| `6C` | function no longer there | | this |
| `6E` | stream data could not be fetched from the main processor | | 70 |

Error `0x5C` now also means that nothing is written.

**The tick** does the same steps in the same order, and after the oscillators, when the tick counter is a
multiple of 4, the *ducking* set by command `60`: some volume channels are lowered while another has sound
([voices](20-voices.md)).

## 2.9.13

The version of *Ratchet & Clank: Going Commando*, built September 21, 2003, between PAL and 3.1.3. The banner
gives the version, says that it is special version 13 for the studio, that it has no MIDI and is for banks and
streams only, and names the library's revision. Then two addresses in the IOP's memory are printed. All of this
is free text. What is not named here is as in PAL: arguments and defaults, services and buffers, tick and timer,
stacks, priorities, memory, status packet, extensions and callbacks. The scenarios are those of `sc_module.py`,
`sc_library.py` and `sc_module3.py` that name the version, and `sc_module13.py`.

The module's version is 2.9 (`0x0209`), the library's 1.8. It asks for thbase 1.2, sysmem 1.1, timrman 1.3 and
sysclib 1.3, and also takes sceCdStatus from cdvdman. A library function that is called with interrupts off
comes back with them off.

**Startup.** The flags have three more bits:

| Bit | Meaning |
|---|---|
| 2 (4) | leave the sound chip alone: no sceSdInit and none of the writes of step 5, only the master volume of step 6. For a game that has set up the chip itself |
| 3 (8) | the digital output says that the medium is a DVD: `0x800` in the mode below |
| 4 (`0x10`) | the digital output may be copied: `0x80` is left out of the mode below |

Step 5 writes the core attribute SPDIF mode with `0x80`, plus or minus these bits, in place of 0. Effect enable
= 0 is written for core 0 only, as in PAL.

**Shutdown.** The steps, the registers, values and their order are those of PAL: `KOFF` is written before the
timer is ended, 33 ms before `VMIXL` and the rest. The tick is held from step 1 on, so a shutdown with streams
that play takes about 10 seconds. The defects of PAL are all there, and a replacement does what is said of them.
A block sound that plays or is paused gets VOLL and VOLR = 0; one that is already being stopped does not.

**Holding the tick** is a count that belongs to no thread, as in PAL, also with exports 7 and 8. New is:

- When more than 480 ticks are owed, a message of several lines says that the tick is being held, in *every*
  tick from the 481st to the end of the hold, also when messages are off.
- When the holds are nested more than 32 deep, a line is printed for each *(read, not run)*. The count goes on.

The texts are free, and a replacement may leave both out. The voice lock: [voices](20-voices.md).

**Commands.** There are 104, up to `0x67`. As in PAL are arguments and results of `00` to `64`, with what the
pages say of what they do, but:

| No. | In 2.9.13 | Page |
|---|---|---|
| `28` | **removed**: 0, without an error | |
| `29` | **removed**: nothing, no result | |
| `11`, `12`, `5C` | for block sounds only: a record of a music bank gives 0 | 30, 50 |
| `5D` to `5F` | for block sounds only | 60 |
| `61` | **changed**: *stops* the sounds of the volume channels in the mask, no result | 30 |

New are:

| No. | What it does | Arguments | Result | Page |
|---|---|---|---|---|
| `65` | the state of the disc drive | | sceCdStatus's result | this |
| `66` | get a global register of block sounds | number, 1 to 32 | the register, s8. Only the lowest byte of the reply word is written; a replacement has to do the same | 60 |
| `67` | set a global register | number, 1 to 32; value, low s8 of the word | none | 60 |

**Exports.** There are 126, 0 to 125, as in PAL but for these:

| Ord. | Now | Page |
|---|---|---|
| 39, 45 | 0 (45 was `28`) | |
| 44 | nothing (was `29`) | |
| 81, 82, 83, 85, 86 | nothing (were for [music by hand](#music-by-hand)) | |
| 124 | `66`: (number); here the whole word is the register, sign-extended, or 0 for a number that is not 1 to 32 | 60 |
| 125 | `67`: (number, value); does nothing for other numbers | 60 |

Export 108 returns 0 for a place from 129 on.

**Errors.** `4F`, `51`, `59` and `5C` are not used any more *(read)*, nor do those of music occur: `1C`, `1D`, `4E`,
`60` to `62`, and `68` for music ([50](50-midi.md)). New:

| Code | Meaning | Page |
|---|---|---|
| `70` | ring: there is one already | 80 |
| `73` | a semaphore for loading could not be made at startup; the driver then hangs *(read, not run)*. A replacement gives up the startup with -1 | this |
| `7A` | multichannel file without voices, with the number of channels. Only a replacement reports it, where the original hangs | 70 |

Error `35` has the voice's address as a second value, and `49` the voice as its first
([streams](70-streams.md)).

## 3.0.0

The driver of *Jak II*, built July 3, 2003, with music and streams. (The disc has two modules; this one is
`989SND.IRX`, the other, "3.0.1", has no streams.) It was built before 2.9.13 but is further on. What is not
named here is as in 2.9.13: arguments and defaults, services and buffers, tick and timer, priorities, status
packet, extensions, callbacks, the messages about a tick that is held, and the shutdown with its 33 ms and its
10 seconds if streams play. The scenarios are those of `sc_module.py`, `sc_library.py`, `sc_module13.py` and
`sc_module3.py` that name the version.

**The module.** Module version 3.0 (`0x0300`), the library's still 1.8. The banner gives the version, the date
and time and the libraries' revision, 2.7.2, and then the two addresses that 2.9.13 prints. In memory it takes
166,344 bytes. After the start 21,504 bytes less are free on the IOP than with 2.9.13. It takes the functions of
the other libraries that 2.9.13 takes.

**Startup.** Effect enable = 0 is written for core 1, too, right after core 0. All else, the flags included, is
as in 2.9.13. The semaphore for loading is not made, and error `73` does not exist.

**Commands.** There are 104, up to `0x67`, as in 2.9.13, but:

| No. | In 3.0.0 | Page |
|---|---|---|
| `28`, `29` | back as in PAL: registers of combined music | 50 |
| `11`, `12`, `5C` | records of kind 4 and 5 of a music bank start again | 30, 50 |
| `5D` to `5F` | for combined music, too, as in PAL | 50, 60 |
| `02`, `03`, `57` | block banks of version 2 and up only; `59` does not check it, but a replacement does | [40](40-banks.md) |

`0x68` and above crash the driver; a replacement does nothing.

**Exports.** There are 126, 0 to 125, as in 2.9.13, but 44, 45, 81, 82, 83, 85 and 86 do again what they do in
PAL ([music by hand](#music-by-hand)).

**Transfers and the voice lock.** A load waits for the sound chip in a loop, as in PAL, and not asleep
([40-banks.md](40-banks.md)). The interrupt handler of a transfer wakes no load. Data to the main processor go
as in 2.9.13, with the defect of the one semaphore. That it hangs the driver was only seen from 3.1.3 on;
nothing in 3.0.0 rules it out *(read, not run)*.

**Errors.** `1C`, `1D`, `4E`, `59`, `5C`, `60`, `61`, `62` and `68` for music are back. New is `71`, a block
bank of version 0 or 1, as in 3.1.3. `42` for the memory of streams has the size 80 where 2.9.13 has 84
([70-streams.md](70-streams.md)).

**Costs.** In instructions of the simulator: 384 in a tick without sounds (2.9.13: 417), 1431 to start an effect
of one tone (1295), 227 for its `1B` (221), 560 in a tick with music that waits (PAL: 593).

## 3.0.1

Version 3.0.1, pre-release 1, built August 5, 2003, for *Jak II*, too: `989NOSTR.IRX`, with music and without
streams. The banner says that it is a version without streams of VAG files. What is not named here is as in
3.0.0. The module's version is still 3.0 (`0x0300`); in memory it takes 137,320 bytes, and 28,928 bytes more are
free after the start than with 3.0.0.

**No streams.** The commands `2A` to `2F`, `30` to `38`, `4F`, `62` and `63` and the exports behind them are
there and do nothing, but for `2B`, which still reports error `6C`. What they answer, that `38` never writes the
status packet and that `65` always gives 32, is said in [70-streams.md](70-streams.md) and below. Handles of
type 4 are stale. The start parameter `stream_priority` is read and not used.

| No. | Answer |
|---|---|
| `65` | 32, the drive is not asked |
| `39`, `3A` | memory of the IOP, as before |
| `3B` to `40`, `58`, `5A`, `5B` | the ring is there, as in 3.0.0 ([80-ring.md](80-ring.md)) |
| `0E`, `0F`, `10`, `50`, `51`, `64` | reverb is there, as in 3.0.0 |

**Tone sounds** play: records of the kinds 1 to 3 of a music bank start ([30-sounds.md](30-sounds.md)).

**Of the functions that 3.0.0 takes** it does not import sceCdStatus, sceCdCallback and sceCdStop from `cdvdman`
(28, 37, 15), ordinal 14 from `sysclib` and ordinal 25 from `thbase`.

**Costs.** 382 instructions in a tick without sounds, 1513 to start an effect of one tone, 226 for its `1B`.

## 3.1.3

The version of *Sly 2: Band of Thieves*, built March 22, 2004. The banner has the version as 3.1.3a and says
that there is no MIDI in it. It is without music and tone sounds, and with a new bank format. This section gives
the differences from PAL; those that 2.9.13 has already are named in both. What is not named here is as in PAL: arguments and defaults, both services and their buffers, the batch
command, tick rate, stacks, priorities, memory kinds, `limit_2meg`, the sound chip's memory with its defects,
the status packet and the extensions.

The module's version is 3.1 (`0x0301`), the library's still 1.8. It asks for thbase 1.2, sysmem 1.2, timrman
1.3 and sysclib 1.4, and also takes sceCdSearchFile and sceCdStatus from cdvdman. A library function that is
called with interrupts off comes back with them off.

**Startup** (`0x00`, export 4). The flags have three more bits. Bits 0 and 1 are as in PAL.

| Bit | Meaning |
|---|---|
| 2 (4) | leave the sound chip alone: no sceSdInit and none of the writes of step 5, only the master volume of step 6. For a game that has set up the chip itself |
| 3 (8) | the digital output says that the medium is a DVD: `0x800` in the mode below |
| 4 (`0x10`) | the digital output may be copied: `0x80` is left out of the mode below |

Step 5 of the startup now writes the core attribute SPDIF mode with `0x80`, plus or minus these bits, in place
of 0, and after it the attribute effect enable = 0 for core 0 **and core 1**. The rest is the same in value
and order. The driver's voices are silent when they are taken ([voices](20-voices.md)).

**Shutdown** (`0x01`, export 5). The tick goes on until step 7: banks, reverb, ring and streams are ended while
it runs, and only then is it held and removed. So a shutdown with streams that play does not take ten seconds
any more. Steps 6 and 7 have changed places: `KOFF` is written after the timer has ended, 33 ms after the reverb's
writes, right before `VMIXL` and the rest. The registers, values and their order are those of PAL. *Defects*
that are left: a shutdown when the driver has not started, or a second one, waits forever, as does one less
than 10 ticks after a reverb type was set. A replacement does what is said of them above.

### Holding the tick

The hold count and the voice lock belong to a **thread** now. This matters to modules on the IOP that use the
library, and to a game that uses command `0x43`.

- Only one thread at a time can be inside a function that holds the tick: those that take the handle of a sound
  or stream, those that start and stop sounds, and unloading a bank. Another one sleeps until it is done. Such a
  function may be called from within another one, in the same thread (for example in the callback of a stream).
- These functions must not be called in an interrupt handler or with interrupts off: some lines are printed, and
  the processor stops for good. A replacement does nothing but report error `0x7C` with the value 0, and returns
  0.
- While the tick is held or the voice lock taken, ticks are owed as before. After every 480 ticks owed in a row
  (2 seconds) a message of several lines says that the tick is being held, also when messages are off. Its text
  is free.
- The voice lock: [voices](20-voices.md).
- **After export 8 the ticks stand still until the driver is started again.** Export 7 makes a new timer and thread
  and returns 0, but no tick is run: in PAL it brought them back. This holds back the ticks only: commands and
  library functions go on as usual, in any thread, before export 7 and after it, and the driver can be shut down and
  started after export 7. After export 8 alone, the first function that holds the tick reports error `0xBB8`; a
  replacement does not.

### How long the tick is held

A tick that comes due while a function holds the tick is owed until the next interrupt of the timer that finds it
free: the end of the hold does not bring it on. So how long the functions hold it decides what a module on the IOP
hears that starts a sound and stops it again soon after.

In instructions of the simulator, for a sound with one voice, in 3.1.4 pre-release 24. "Held" goes from the wait for
the hold to its end. `held.py` counts them:

| Export | Instructions | Held |
|---|---:|---:|
| 24, one tone | 1595 | 1419 |
| 24, two tones, limit 1, volume 0 | 2550 | 2374 |
| 25; 26 | 52; 25 | 0 |
| 27; 28 | 817; 973 | 766; 922 |
| 29, one voice | 1666 | 1619 |
| 32 | 1628 | 1571 |
| 33; 36, 38 | 1366; 1370 | 1312; 1315 |
| 35 | 172 | 117 |
| 40, a ramp; with 0 ticks | 259; 1839 | 191; 1769 |
| 41; 42; 43, a ramp | 403; 408; 429 | 334; 343; 364 |
| 71 without a wait; 74 | 42; 18 | 0 |
| 126, volume and pan; all four | 1737; 4481 | 1598; 4228 |

- **25 and 26 do not hold the tick**, 35 does, though it only asks. 24 holds it from behind the check of its
  arguments, the others from their first instructions, all to their end.
- **The search for a sound by its name** (105, 106, 114) is held from pre-release 6 on, not in 3.1.3. A 106 by name
  takes 258 instructions, 136 of them held, by index 60 and none; 105 holds it for 107 more than 24. Each name that
  stands before the one sought, in the same entry of the bank's table, adds 10, and without a bank's handle each
  bank that is looked through adds about 151. A name that is not found is held as well.
- 126 holds it once for each part that is given ("Which functions let go of the tick"). The table has the sum of the
  holds.
- 71 and 74 do not hold it, but between them the voice lock does the same.

These are instructions of the driver itself. How long a call takes on the console is not measured by them; the
original's calls take longer there than their number of instructions suggests *(inferred, not measured)*. A
replacement has to give the same results; how long its calls take is its own choice, and it does not have to be
slowed down.

3.1.3, pre-release 6 and 3.1.7 hold it in the same places. Their numbers differ by less than 2 in 100, except: a
ramp of 41 takes 263 in 3.1.3 and pre-release 6; the first stop of a sound with a voice (29) takes 1977 in 3.1.3, as
it takes the voice lock, too; and 74 takes 30 in 3.1.7.

**The waits of 33 ms** are 33,000 µs, but for the one for a transfer channel in `0E` and `50`, which is 33,333 µs.

### Commands

There are 107, up to `0x6A`. In this table "PAL" means that arguments and result are PAL's; what the function
does may have changed on the page named.

| No. | In 3.1.3 | Page |
|---|---|---|
| `00` | the flags above | this |
| `01` | above | this |
| `02`, `03`, `06`, `08`, `52`, `57`, `59` | PAL; block banks have a new format | [40](40-banks.md) |
| `04`, `05`, `07` | PAL, but the sequences can not be played, and a group of the old format is refused | 40 |
| `09` to `0D`, `42`, `44`, `45`, `4E`, `53`, `60`, `64` | PAL | [20](20-voices.md) |
| `0E` to `10`, `50`, `51` | PAL; while no transfer channel is free, `0E` and `50` sleep and look again every 33,333 µs | 20 |
| `11`, `12`, `5C` | PAL, for block sounds only: a sound of a music bank gives 0. Bank -1 is the first *block* bank | [30](30-sounds.md) |
| `13` to `1A`, `1C` to `20`, `23` to `25` | PAL | 30 |
| `1B`, `21`, `22` | PAL; volumes of block sounds have another scale | 30 |
| `26`, `27` | PAL: the number is kept and given back, and nothing reads it | [50](50-midi.md) |
| `28` | **removed**: 0, without an error | |
| `29` | **removed**: nothing, no result | |
| `2A`, `2D` to `38`, `4F`, `62`, `63` | PAL | [70](70-streams.md) |
| `2B` | PAL: error `0x6C`; 0 | |
| `2C` | PAL; new flags for files from a ring in memory | 70 |
| `39` to `3A`, `41`, `47` to `4D` | PAL | this |
| `3B` to `40`, `58`, `5A`, `5B` | PAL; `3B` is refused while a ring is open | [80](80-ring.md) |
| `43`, `46` | PAL; `43` gives 1 again if a command has the lock already | 20 |
| `54`, `55` | PAL: 0; nothing | |
| `56` | PAL | 30 |
| `5D` to `5F` | PAL, for block sounds only | [60](60-blocks.md) |
| `61` | **changed**: *stops* the sounds of the volume channels in the mask, no result | 30 |

These are new:

| No. | What it does | Arguments | Result | Page |
|---|---|---|---|---|
| `65` | the state of the disc drive | | sceCdStatus's result | this |
| `66` | get a global register of block sounds | number, 1 to 32 | the register, s8. Only the lowest byte of the reply word is written; a replacement has to do the same | 60 |
| `67` | set a global register | number, 1 to 32; value, low s8 of the word | none | 60 |
| `68` | call an [extension](#extensions) with a block of data | extension's number; function number; one word, by custom the size of the data; the data | the function's result, or 0 | this |
| `69` | find a file of the disc | address there; path | 1, or 0 | 70 |
| `6A` | load a bank in pieces | address in IOP memory; bytes | bank, a number below 5, or 0 | 40 |

Command `68` calls `int f(int word, void *data, 0, 0, 0)`; the data is where the call has put it, so the
function has to copy what it needs later. Errors `0x03` and `0x04` are as for `4C`.

**The loading service** (`0x123457`) serves `6A` too, there with two more arguments: a place and a size in the
sound chip's memory, 0 for the bank's own.

### Exports

There are 130, 0 to 129. As in PAL are 0 to 38, 40 to 43, 46 to 80, 84, 87 to 119 and 121 to 123, with what
the table of commands says of those that do the same as a command. Differences:

| Ord. | Now | Page |
|---|---|---|
| 39 | 0, as before | |
| 44 | nothing (was `29`) | |
| 45 | 0 (was `28`) | |
| 71 | take the voice lock: (nonzero to wait for it, a number of one's own choice that error `0x7C` shows); 1 or 0 | 20 |
| 81, 82, 83, 85, 86 | nothing (were for [music by hand](#music-by-hand)) | |
| 120 | error `0x6C`; 0, as before | |

New:

| Ord. | Function | Page |
|---|---|---|
| 124 | `66`: (number); here the whole word is the register, sign-extended, or 0 for a number that is not 1 to 32 | 60 |
| 125 | `67`: (number, value); does nothing for other numbers | 60 |
| 126 | `21`: (handle, mask, volume, pan, s16 pitch modifier, s16 pitch bend) | 30 |
| 127 | `69`: (address in IOP memory for the answer, path); 1 or 0 | 70 |
| 128 | end the grains of a block sound: (handle) | 60 |
| 129 | `6A`: (address, bytes, place, size) | 40 |

Export 108 returns 0 for a place from 129 on. One below 0 reads other memory *(read, not run)*; a replacement
returns 0 for it.

### Errors

Codes that are not used any more *(read)*: `1C`, `1D`, `4E`, `4F`, `51`, `59`, `5C` and `60` to `62`. In `0E` and
`11` the first number is now the reason that command `52` gives. In `54` the numbers mean nothing; a replacement
gives 0. New:

| Code | Meaning | Numbers | Page |
|---|---|---|---|
| `37` | a stream's voice went back within its half | handle | 70 |
| `70` | ring: there is one already | | 80 |
| `71` | block bank of the old format | | 40 |
| `72` | a stream's control block could not be fetched from the main processor (then `6E`) | | 70 |
| `73` | a semaphore for loading could not be made at startup; the driver then hangs *(read, not run)*. A replacement gives up the startup with -1 | | this |
| `74` | a sound is missing from the list of its parent *(read, not run)* | | 60 |
| `75` | a sound can not become a child of itself, or of a second parent | | 60 |
| `78` | a sound that is freed still has children; they are freed too | | 60 |
| `79` | a group of sequences of the old format | | 40 |
| `7A` | multichannel file without voices | number of channels | 70 |
| `7B` | the tick is released by a thread that does not hold it *(read, not run)* | | this |
| `7C` | wait for the voice lock with interrupts off (in place of `4F`) | second argument of export 71 | 20 |
| `7D` | a stream's data function refused, or its data could not be fetched | the result | 70 |
| `3E8` to `FA3` | a wait for a semaphore failed; the number says where *(read, not run)*. A replacement needs none of them | | |

## 3.1.4

The version of a demo that is on the European disc of *Sly 2: Band of Thieves*, built June 22, 2004. It is a
pre-release: the banner gives the version as 3.1.4 and calls it pre-release 6. It is the driver of 3.1.3 without
the last of the music. What is not named here is as in 3.1.3: startup with its flags, the tick and what holds it,
threads, services, extensions, the status packet and the sound chip's memory. The voice lock differs in one point
([voices](20-voices.md)).

It asks for sysmem 1.1, as PAL does; all else that it needs is as in 3.1.3.

**Shutdown** prints one line, where 3.1.3 prints one for each step. The order of its writes is that of 3.1.3,
but the unloading of the banks does not write 0 to the volumes of the voices of block sounds that play or are
paused. It does for those that are being stopped already; 3.1.3 does so only for one that plays its release
part. Oscillators can outlive a shutdown, see [60-blocks.md](60-blocks.md).

**Commands.** There are 107 as before, with the same arguments and results, except:

| No. | In 3.1.4 | Page |
|---|---|---|
| `04`, `05` | **removed**: 0, without an error, on both services | |
| `07` | **removed**: nothing, no result | |
| `53` | error `0x83` for a number other than 0 and 1, which gives constant power | [20](20-voices.md) |

**Exports.** There are 133, 0 to 132. As in 3.1.3, except:

| Ord. | Now | Page |
|---|---|---|
| 12, 13 | 0 (were `04`, `05`) | |
| 14 | nothing (was `07`) | |
| 9, 10, 111, 113, 129 | one more argument at the end: nonzero if the place in the sound chip's memory is the caller's own | [40](40-banks.md) |

New:

| Ord. | Function | Page |
|---|---|---|
| 130 | the address of the pan table in use: () | 20 |
| 131 | make a pair of volumes: (volume 1, angle 1, volume 2, angle 2, volume 3, angle 3, s16 *pair, flags) | 20 |
| 132 | what a channel's volume makes of one value of a pair: (value, channel) | 20 |

**Errors.** `13` and `79` are not used any more. `5F` has the grain's type as its first number, and grain types
that were not caught before report it too ([60](60-blocks.md)). New:

| Code | Meaning | Numbers | Page |
|---|---|---|---|
| `82` | a bank's sequences are left out; or the data after them in a load in pieces | | 40 |
| `83` | command `53`: no such pan table | | 20 |

## 3.1.4, pre-release 24

The driver of *Jak 3*, built September 9, 2004. The banner gives the version as 3.1.4, pre-release 24, and says that it
has neither music nor streams. What is not named here is as in 3.1.4 above, which is pre-release 6: startup with
its flags and first register writes, the tick, threads and their priorities, services, extensions, the status packet,
the sound chip's memory. The sections "3.1.7" compare with pre-release 6 too; what 3.1.7 has of this version is said here.

**No streams, no ring, no reverb.** There are still 107 commands and 133 exports with the same numbers. These do
nothing at all, and nothing is kept of their words:

| | Commands | Exports |
|---|---|---|
| reverb | `0E`, `0F`, `10`, `50`, `51`, `64` | 21, 22, 23, 101, 102, 123 |
| streams | `2A`, `2C` to `34`, `4F`, `62`, `63` | 48 to 55, 57 to 60, 99, 121, 122 |
| data reads and files of the disc | `35` to `38`, `69` | 56, 61 to 66, 127 |
| the ring | `3B` to `40`, `58`, `5A`, `5B` | 112 |

- A command that has a result gives 0: `2A`, `2C`, `30` to `33`, `36`, `37`, `3B`, `3F`, `40`, `4F` and `5B`. The
  others, `69` among them, which has a result in other versions, leave the reply word as it was. No error is
  reported.
- Exports with a result give 0, 99 too, not -1. 61 to 66 and 127 also print that the function is not there. (Whether
  a replacement prints it is its own choice.)
- `38` does not touch the status packet, so a program that waits there for the end of its read waits for ever.
- `65`, the state of the drive, always gives 32. The drive is not asked.
- `2B` still reports error `0x6C`. Export 120 no longer does, and gives 0.
- `0D` still splits and joins the voices ([20-voices.md](20-voices.md)), but does not write the mixer.
- All free sound chip memory is for banks: nothing can be set aside for reverb.
- `39` and `3A`, memory on the IOP, are still there. So are the start parameter `stream_priority` and the numbers of
  threads that it sets, which no thread has.

**Handles of streams** (type 4) are stale without an error, whatever their index.

**It needs** sysmem 1.1 and sysclib 1.3. The other libraries are asked for in the versions of 3.1.3. The exports of
libsd and cdvdman that only streams, the ring and reverb use are not imported.

**Shutdown** writes 0 to the volumes of the voices of block sounds that play, are paused or are being stopped, as
3.1.7 does, and nothing for the reverb. After VOLL and VOLR come KOFF for both cores, VMIXL and VMIXR of core 0, then
of core 1, and MVOLL and MVOLR of core 1.

**The voice lock.** Export 74 is as in pre-release 6. So is the lock, but for `18` and `06` ([20-voices.md](20-voices.md)).

**Memory.** After the start 44,544 bytes more are free on the IOP than with pre-release 6.

## 3.1.7

The version of *Sly 3: Honor Among Thieves*, built January 26, 2005. What is not named here is as in 3.1.4:
startup with its flags, the tick, threads, services, extensions and the status packet.

It asks for sysmem 1.2, as 3.1.3 does. From libsd it takes sceSdCleanEffectWorkArea (ordinal 31) in place of
sceSdClearEffectWorkArea. It still asks for version 1.5 of libsd, as all versions do, so the version does not show
that a `LIBSD.IRX` is too old and lacks the function.

**Sound chip memory.** The list is guarded by a lock that belongs to a thread, not by disabled interrupts. All
results are the same, and exports 75 and 76 work in an interrupt handler too, but not while a thread is at work on
the list: the processor then stops for good *(read, not run)*. A replacement may leave the interrupts disabled for
that time, as before.

**Shutdown.** *Defect:* it waits forever if it comes while a core's reverb memory is being cleared, that is from the
tick after the type was set until the effect is switched on. In the same tick, or later, it does not. A
replacement waits for the end of the clearing.

The order of the shutdown's writes and what export 8 does are as in 3.1.3; VOLL and VOLR are written with 0 for
block sounds that play, are paused or are being stopped. All waits of 33 ms are 33,000 µs.

**Commands.** There are 107 as before, with the same arguments and results, except:

| No. | In 3.1.7 | Page |
|---|---|---|
| `0E`, `50` | do not wait: the tick clears the reverb's memory | [20](20-voices.md) |
| `46` | releases the voice lock once; it must be sent as often as `43` | 20 |
| `6A` | 1 for every piece but the last | [40](40-banks.md) |

**Exports.** There are 134, 0 to 133. As in 3.1.4, except:

| Ord. | Now | Page |
|---|---|---|
| 74 | only for the thread that has the lock; else error `0x84` | 20 |

New:

| Ord. | Function | Page |
|---|---|---|
| 133 | read from the main processor's memory and wait: (address there, void *to, bytes); the bytes, or 0 if it could not be read | this |

Export 133 takes any address and size and writes nothing outside the bytes asked for. The transfers are of whole
units of 16 bytes at multiples of 16; those that are only wanted in part, at the beginning and the end, go
through a buffer of the driver's. *Defect:* if the address is not a multiple of 16 and the bytes, none included,
end before the end of the same unit, memory is overwritten until the module crashes. From the start of a unit any
size is right. A replacement copies what was asked for.

**Errors.** One is new:

| Code | Meaning | Numbers | Page |
|---|---|---|---|
| `84` | the voice lock is released by a thread that does not have it | | 20 |

## 3.1.7 with music

Built 22 seconds before the other. The banner is the same without the lines that say that there is no music. The
module asks for the same libraries in the same versions, and module and library have the same version numbers,
threads and stacks. There are as many commands and exports, and all that 3.1.7 says holds, except that these are
there as in PAL:

| Command | Export | | Page |
|---|---|---|---|
| `04`, `05`, on both services | 12, 13 | load sequences | [40](40-banks.md) |
| `07` | 14 | unload them | 40 |
| `11`, `12`, `5C` | 24, 114 | start music, too | [50](50-midi.md) |
| `28`, `29` | 45, 44 | a register of a group | 50 |
| `5D` to `5F` | 115 to 117 | for groups, too | 50 |
| `26`, `27` | 47, 46 | the level, which scripts test | 50 |
| | 81, 82, 83, 85, 86 | [music by hand](#music-by-hand) | 50 |

**Errors.** Those of music, `1C`, `1D`, `4E`, `59`, `5C`, `60` to `62` and `68`, and `13` and `79` for banks,
are used again, `82` is not. New:

| Code | Meaning | Numbers | Page |
|---|---|---|---|
| `80` | a sequence has come to the end of its track twice in a tick; it ends | | 50 |

**Shutdown** ends music and unloads its sequences. The writes are the same: nothing is written for the voices of
music but the `KOFF` for all.

**Memory.** The module takes 179,976 bytes when loaded, against 158,472 without music, state for 32 sequences
and 4 groups included.
