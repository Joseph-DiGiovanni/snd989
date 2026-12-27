# The module: loading, threads, ticks, memory, remote calls

Words used here: the *main processor* (EE) runs the game and the *IOP* runs this module. A *command* is one
of the numbered remote calls. A *voice* is one of the sound chip's 48, numbered 0 to 47 (core = voice / 24).
A *volume channel* is one of the groups whose volume a game sets as a whole. SPU register and switch names
are those of ps2sdk's `libsd-common.h`; `[0]` and `[1]` after a name is the core. All numbers with `0x` are
hexadecimal.

*(read, not run)* also holds for: what happens when a thread can not be created at load; the figure of 4170
microseconds; and the exports 62 to 66, 87 and 98.

## The module file

The IRX's module name is `989snd_Library` and its version 2.6 (`0x0206`). It exports the library `snd989`,
version 1.8 (`0x0108`); the export table is [below](#the-exported-library).

It needs these libraries, and the versions it asks for are:

| Library | Version | What it takes from it |
|---|---|---|
| sysmem | 1.1 | AllocSysMemory, FreeSysMemory, QueryMaxFreeMemSize |
| intrman | 1.2 | CpuDisableIntr, CpuEnableIntr, CpuSuspendIntr, CpuResumeIntr, EnableIntr |
| ioman | 1.4 | open, close, read, lseek (only for banks loaded by file name) |
| loadcore | 1.3 | RegisterLibraryEntries, FlushDcache |
| sifman | 1.1 | sceSifInit, sceSifCheckInit, sceSifSetDma (ordinal 7), sceSifDmaStat |
| sifcmd | 1.1 | sceSifSendCmd (ordinal 12), sceSifInitRpc, sceSifRegisterRpc, sceSifSetRpcQueue, sceSifRpcLoop |
| stdio | 1.3 | printf |
| sysclib | 1.3 | memmove, memset, strncmp, strtol |
| thbase | 1.1 | threads, sleep and wakeup, DelayThread, USec2SysClock |
| thsemap | 1.1 | semaphores |
| timrman | 1.2 | AllocHardTimer, SetTimerHandler, SetupHardTimer, StartHardTimer, StopHardTimer, FreeHardTimer |
| libsd | 1.5 | the sound chip; must be loaded before this module. Several registers that are written one after another go in one call of sceSdProcBatch (ordinal 15) |
| cdvdman | 1.1 | sceCdRead, sceCdGetError, sceCdSync, sceCdStop, sceCdCallback, sceCdBreak |

It never initializes the disc drive (no sceCdInit): the game has done that.

## Loading

In order, at load:

1. The arguments are read.
2. The library `snd989` is registered. Failure is ignored.
3. A banner is printed: a frame of `=` characters, the product name and copyright, the version (2.6.8), the SDK
   version (2.3.0), and the priorities chosen: the tick's, the command thread's, the bank load thread's and the
   four streaming threads'. Nothing depends on its text.
4. sceSifInit if sceSifCheckInit says it is needed, then sceSifInitRpc(0).
5. With `do_rpc` off, loading ends here with result 0: another module then drives the library.
6. The buffer for incoming commands (4112 bytes) is allocated, then the reply buffer (160 bytes), both from
   the low end of memory. If either fails, error `0x05` or `0x06` is reported and the module's result is 1.
7. The command thread and then the bank load thread are created and started. If one can not be created the
   result is 1.

The result is 0 (stay resident) otherwise. No sound chip access, no timer and no tick happens at load: that
is command `0x00`'s work.

*Defects:* interrupts stay disabled in the thread that loads the module, also if all goes well *(read, not
run)*, and after a failed allocation of step 6 the library stays registered although the module asks to be
unloaded. A replacement gives back what it has taken and enables interrupts.

## The exported library

Signatures are C with 32-bit words. Where a command does the same, its number is given and the arguments are
as there unless shown; a function without a result returns nothing useful.

| Ord. | Function | Page |
|---|---|---|
| 0 | register the library; 0, or 1 if it fails; does nothing the second time | this |
| 1, 2, 3 | nothing | |
