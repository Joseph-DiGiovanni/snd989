# The ring

This page was confirmed by running the original in the simulator, except where a statement is
marked *(read, not run)*. What the game sends is known from its own code.

The *ring* is one sound that the main processor produces while it plays, in the game the sound of the movies.
The driver only gives a buffer, starts the sound chip on it and says how far the chip is. It never looks at
the data, does not know what has been written, and does not notice when the writer is late: the chip then
plays the old data again.

There is one ring, with no handle. It is not one of the sounds of [30-sounds.md](30-sounds.md): the commands
to stop, pause or continue sounds do not touch it. Its data is 16-bit PCM, 48,000 Hz, stereo, and it is played by the
chip's block input of one core, fed by DMA from IOP memory in a loop.

## Commands

All have words of 32 bits. "None" means that there is no result.

| Command | Words | Result | Does |
|---|---|---|---|
| 0x3B | size, volume, pan, volume channel | IOP address of the ring, 0 = failed | opens the ring |
| 0x3C | | none | stops and closes it |
| 0x3D | | none | stops it |
| 0x3E | three (below) | none | starts it |
| 0x3F | | position | stops it, keeping the position |
| 0x40 | | position in IOP memory | |

None has an export, and none checks that the ring is open; without an open ring only 0x3B, 0x3D and a first 0x3C
may be sent.

## Opening: 0x3B

*size* is the size of the IOP buffer in bytes. Volume is in 1024ths, pan in degrees; they are stored and used
at the start. In this order:

1. A size that is not a multiple of 4 reports error 0x1E; the result is 0.
2. The buffer is allocated (purpose 6, [40-banks.md](40-banks.md)). Failure: error 0x1F with the size, result
   0.
3. A DMA channel of the chip is taken for as long as the ring is open: channel 0, or 1 if 0 is taken. If both
   are taken, the command waits in a loop without sleeping. *The channel is also the core whose block input
   plays the ring.* Its interrupt handler is set to none (`sceSdSetTransIntrHandler(channel, 0, 0)`).
4. `sceSdBlockTrans(channel, 0, buffer, 0x400)` is called, one write of 0x400 bytes that does not repeat, whatever
   the size.

The buffer is not cleared, so the bytes that are sent then are what the memory had. They are not heard, as the block
input is silent until 0x3E. A replacement may clear the buffer.

An open ring is not closed by another 0x3B: its memory and DMA channel are lost, and a third one waits
forever for a channel *(the third: read, not run)*. A new driver should close the old ring first. While the
ring is open, bank loads, streams and reverb have only the other DMA channel.

## Playing

**Data.** The chip takes blocks of 0x400 bytes: 256 samples of the left channel, then 256 of the right, s16.
So the size should be a multiple of 0x400. 0x6000 bytes, which the game uses, last 128 ms.

**Writing.** The main processor writes into the ring by its own SIF DMA; no command is needed. The game fills
all of the ring before the start. Then it asks for the position with 0x40 and keeps 0x400 bytes free between
its write position and it:

    free = (position - ring address - write position - 0x400) mod size

**Start, 0x3E.** Words: 0 address of the ring, 1 its size, 2 address to begin at. The driver
does not compare them with those of 0x3B. In this order:

1. `sceSdBlockTrans(channel, 0x13, word 0, word 1, word 2)`: a write that loops over the ring and begins at
   the given address.
2. `BVOLL`, then `BVOLR` of the core: the volumes (below).
3. `MMIX` of the core: read, bits 0xC0 set, written. They let the block input into the dry sound, left and
   right. It does not go to the reverb.

The sound begins at once, not at the next tick.

**Position, 0x40.** The result of `sceSdBlockTransStatus(channel, 0)`, unchanged. The low 24 bits are the IOP
address that the DMA has reached; the high 8 bits are libsd's own. The game masks with 0xFFFFFF.

**Stop, 0x3D.** `BVOLL` = 0, `BVOLR` = 0, `MMIX` without the bits 0xC0, then `sceSdBlockTrans(channel, 2, 0,
0)`. The ring stays open, its data as it is. A new start is possible.

**Stop with position, 0x3F.** `BVOLL` = 0, `BVOLR` = 0, then `sceSdBlockTrans(channel, 2, 0, 0)`, whose
result, the address reached, is the command's, low 24 bits only. `MMIX` is not changed. A game goes on with
0x3E and this address in word 2.

## Volume and pan

With the volume *w* and pan of 0x3B, the volume channel's volume *c*, and the terms of
[20-voices.md](20-voices.md):

    v = (w * 127) >> 10        (arithmetic shift)
    A = 256 * v

The pair (L, R) is made from A and the pan by the rules there, output mode and inverted rear included, with the pan
table that is in use: constant power, linear after 0x53 with 1, or the one given with export 92. So a ring in the
middle is quieter than one at the side. The pair before counts as (0, 0). Each side is scaled with *c* and squared as
there, giving r, and `BVOLL` and `BVOLR` get 2 * r, but at most 0x7FFF. There is no lower limit: of a value below
-0x8000 the low 16 bits are written. With channel 7 as the volume channel the sides are neither scaled nor squared:
`BVOLL` and `BVOLR` get 2 * the side, at most 0x7FFF.

*w* is not limited, but L and R are kept as s16: above 1024 they overflow, and 2048 is silent. A negative *w*
turns both signs. The game sends 0 to 1024.

*Defect:* a pan below -90 is not brought into the range, and the original reads in front of its table. A replacement
takes it as an angle like any other. From 360 on it is right.

Examples, with constant power, and *c* = 1024 unless it says otherwise:

| Output mode | Volume, pan | `BVOLL`, `BVOLR` |
|---|---|---|
| 0 | 1024, 0 | 0x7EFA, 0x7EFA |
| 0 | 1024, 90 | 0, 0x7FFF |
| 0 | 1024, 180 | 0x8106, 0x7EFA |
| 0 | 1024, 200 | 0x7FFF, 0xAC76 |
| 0 | 1024, -90 | 0x7FFF, 0 |
| 0 | 341, 45 | 0x0410, 0x17B4 |
| 0 | 512, 90 | 0, 0x3E80 |
| 0 | 512, 90, *c* = 512 | 0, 0x0FA0 |
| 0 | 1100, 0 | 0x7FFF, 0x7FFF |
| 0 | 1100, 180 | 0x6E62, 0x7FFF |
| 0 | 341, 45, linear table | 0x06F0, 0x1BC6 |
| 0 | 341, 45, channel 7 | 0x2024, 0x4D98 |
| 1 | 1024, any | 0x7FFF, 0x7FFF |
| 1 | 341, any | 0x1BC6, 0x1BC6 |

The registers are written at 0x3E, left first. Nothing else changes the volume while the ring plays, 0x09 for its
volume channel included: that holds from the next start on.

## Closing: 0x3C

1. Stops as 0x3D does, if the ring is open.
2. Gives the DMA channel back and frees the buffer.

*Defects.*

- The driver does not forget the address it has freed: a second 0x3C without a 0x3B in between frees it again. This is
  harmless unless the memory has gone to something else in the meantime, such as a bank, which is then freed under its
  user. A new driver should free once.
- A shutdown with an open ring does not close it and never returns, as it waits for the ring's DMA channel:
  [10-module.md](10-module.md).

## Errors

| Code | Values | When |
|---|---|---|
| 0x1E | | size not a multiple of 4 |
| 0x1F | size | no IOP memory |

The game takes the ring's address as valid unless it is negative, so it goes on after a result of 0.

## What the game sends

| When | Command | Words |
|---|---|---|
| movie start | 0x3B | 0x6000, 1024, 0, 2 |
| the ring is full | 0x3E | address, 0x6000, address |
| while it plays | 0x40 | |
| to read the sound's header again | 0x3D | |
| end | 0x3C | |

## 2.6.8

The differences from 2.8.2, which the rest of this page describes:

- **`BVOLL` and `BVOLR`.** r is taken as an unsigned number of 16 bits before it is doubled and limited to
  0x7FFF. So a side that is negative, one that "output mode 0" turns over or one that has overflowed, is always
  0x7FFF: at its loudest, and not turned over. Volume 1024 at pan 180 gives 0x7FFF, 0x7EFA; 341 at 180 gives
  0x7FFF, 0x0DE2; 341 at 200 gives 0x12A2, 0x7FFF; 2048 at 0 and -1024 at 0 both 0x7FFF, 0x7FFF. A replacement
  does the same.
- There is no 0x53, and so only the pan table of constant power; export 92 sets another, as in 2.8.2.
- **Error 0x1F does not exist.** If there is no memory for the buffer, cause 0x1E is reported with the size as
  its value; for a size that is not a multiple of 4 the value is 0.
- The registers of a start or a stop are written with one call (`sceSdProcBatch`), in the same order. That is
  free.
