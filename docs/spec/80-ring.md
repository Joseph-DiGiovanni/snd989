# The ring

This page was confirmed by running the originals in the simulator, each section with the builds it speaks of,
except where a statement is marked *(read, not run)*. What the two games send is known from their own code.

The *ring* is one sound that the main processor produces while it plays, in the games the sound of the movies.
The driver only gives a buffer, starts the sound chip on it and says how far the chip is. It never looks at
the data, does not know what has been written, and does not notice when the writer is late: the chip then
plays the old data again.

There is one ring, with no handle. It is not one of the sounds of [30-sounds.md](30-sounds.md): the commands
to stop, pause or continue sounds do not touch it, except that command 0x18 (stop everything) silences all 48
voices, those of a ring in voice mode too. It works in one of two modes:

| Mode | Chosen by | Data | Played by |
|---|---|---|---|
| block mode | any format but 3; the games send 2 | 16-bit PCM, 48,000 Hz, stereo | the chip's block input of one core, fed by DMA from IOP memory in a loop |
| voice mode | format 3; only PAL's movies with several languages | the chip's ADPCM, any rate, one or two channels | one or two voices that loop in SPU memory |

## Commands

All have words of 32 bits. "None" means that there is no result.

| Command | Words | Result | Does |
|---|---|---|---|
| 0x3B | size, volume, pan, volume channel, format | IOP address of the ring, 0 = failed | opens the ring |
| 0x3C | | none | stops and closes it |
| 0x3D | | none | stops it |
| 0x3E | five, by mode (below) | none | starts it |
| 0x3F | | position | stops it, keeping the position |
| 0x40 | | position in IOP memory (block mode) | |
| 0x58 | volume, pan | none | sets both |
| 0x5A | size, place | none | voice mode: sends data to SPU memory |
| 0x5B | | position in SPU memory (voice mode) | |

Only 0x58 has an export ([10-module.md](10-module.md)), number 112. None of the others checks that the ring is
open; without an open ring only 0x3B, 0x3D, 0x58 and a first 0x3C may be sent.

## Opening: 0x3B

*size* is the size of the IOP buffer in bytes. Volume is in 1024ths, pan in degrees; they are stored and used
at the start. In this order:

1. A size that is not a multiple of 4 reports error 0x1E; the result is 0.
2. The buffer is allocated (purpose 6, [40-banks.md](40-banks.md)). Failure: error 0x1F with the size, result
   0.
3. Voice mode only: two voices are allocated, always two, from those the volume channel may use, with priority
   127, so that nothing steals them ([20-voices.md](20-voices.md)). If one of them is refused: error 0x68, all
   is given back, result 0. Then `8 * size` bytes of SPU memory are allocated: `4 * size` for each of two
   channels, one after the other. Failure: error 0x67 with the number of bytes, all is given back, result 0.
4. A DMA channel of the chip is taken for as long as the ring is open: channel 0, or 1 if 0 is taken. If both
   are taken, the command waits in a loop without sleeping. *The channel is also the core whose block input
   plays the ring.* Its interrupt handler is set to none (`sceSdSetTransIntrHandler(channel, 0, 0)`).
5. Block mode only: the buffer is filled with zeros and `sceSdBlockTrans(channel, 0, buffer, 0x400)` is
   called, one write of 0x400 bytes that does not repeat, whatever the size.

In voice mode neither the buffer nor the SPU memory is cleared.

An open ring is not closed by another 0x3B: its memory, voices and DMA channel are lost, and a third one waits
forever for a channel *(the third: read, not run)*. A new driver should close the old ring first. While the
ring is open, bank loads, streams and reverb have only the other DMA channel.

## Block mode

**Data.** The chip takes blocks of 0x400 bytes: 256 samples of the left channel, then 256 of the right, s16.
So the size should be a multiple of 0x400. 0x6000 bytes, which both games use, last 128 ms.

**Writing.** The main processor writes into the ring by its own SIF DMA; no command is needed. The games fill
all of the ring before the start. Then they ask for the position with 0x40 and keep 0x400 bytes free between
their write position and it:

    free = (position - ring address - write position - 0x400) mod size

**Start, 0x3E.** Words: 0 address of the ring, 1 its size, 2 address to begin at, 3 and 4 not used. The driver
does not compare them with those of 0x3B. In this order:

1. `sceSdBlockTrans(channel, 0x13, word 0, word 1, word 2)`: a write that loops over the ring and begins at
   the given address.
2. `BVOLL`, then `BVOLR` of the core: the volumes (below).
3. `MMIX` of the core: read, bits 0xC0 set, written. They let the block input into the dry sound, left and
   right. It does not go to the reverb.

The sound begins at once, not at the next tick.

**Position, 0x40.** The result of `sceSdBlockTransStatus(channel, 0)`, unchanged. The low 24 bits are the IOP
address that the DMA has reached; the high 8 bits are libsd's own. The games mask with 0xFFFFFF.

**Stop, 0x3D.** `BVOLL` = 0, `BVOLR` = 0, `MMIX` without the bits 0xC0, then `sceSdBlockTrans(channel, 2, 0,
0)`. The ring stays open, its data as it is. A new start is possible.

**Stop with position, 0x3F.** `BVOLL` = 0, `BVOLR` = 0, then `sceSdBlockTrans(channel, 2, 0, 0)`, whose
result, the address reached, is the command's, low 24 bits only. `MMIX` is not changed. A game goes on with
0x3E and this address in word 2.

## Voice mode

The two channels lie in SPU memory at place 0 and place `4 * size` of the SPU block. Each channel loops
through its `4 * size` bytes, in the games four *slots* of *size* bytes (0x400, that is 1792 samples).

**Writing.** The main processor puts one piece at the *beginning* of the IOP buffer, then sends 0x5A with the
piece's size and its place in the SPU block:

    place = slot * size + channel * 4 * size

The driver calls `sceSdVoiceTrans(channel, 0, buffer, SPU block + place, size)` and waits for its end
(`sceSdVoiceTransStatus(channel, 1)`), so the buffer is free again when the reply comes. Neither size nor
place is checked.

**The data must loop by itself**: the driver sets no loop address. The first frame of a channel's region needs
the loop start flag and the last one the loop end and repeat flags of the chip's ADPCM.

**Start, 0x3E.** Words: 0 to 2 not used, 3 the sample rate in Hz, 4 the number of channels. For the first
voice, in this order:

| Write | Value |
|---|---|
| `ADSR1` | 0x000F |
| `ADSR2` | 0x1FC0 |
| `PITCH` | rate * 4096 / 48000, unsigned, remainder dropped |
| `SSA` | SPU block + resume place |
| `VMIXL`, then `VMIXR` of its core | read, the voice's bit set, written |
| `VOLL` | left volume |
| `VOLR` | right volume with 1 channel or fewer; 0 with more |

With 2 channels or more the same follows for the second voice, with SSA = SPU block + `4 * size` + resume
place, `VOLL` = 0 and `VOLR` = right volume. Then the key-ons are queued. Both are sent in the next tick, so
the channels begin together.

The *resume place* is 0 after 0x3B. Only 0x3F changes it.

The first voice's position stands for both channels. Neither the end of the voices nor their envelopes are
watched; if the data ends them, the ring is silent but remains started.

**Position, 0x5B.** The address the first voice has reached (`sceSdGetAddr` of `NAX`) less the SPU block's:
the place in channel 0's region. In the games: position times the number of channels, against the bytes
written in all.

**Stop, 0x3D.** The key-offs of both voices are queued for the next tick. With release rate 0 they end at once
then. The resume place keeps its value.

**Stop with position, 0x3F.** Reads the position as 0x5B does, keeps it as the resume place, queues the
key-offs of both voices; the result is the position. The next 0x3E begins there.

0x40 has no meaning in voice mode; it returns the state of the DMA channel.

*Reverb (defect).* The driver does not set or clear the reverb switch of the ring's voices. They keep that of
the last sound that used the same voice, so the ring can come out with reverb by chance.

## Volume and pan

With the volume *w* and pan of 0x3B or 0x58, the volume channel's volume *c*, and the terms of
[20-voices.md](20-voices.md):

    v = (w * 127) >> 10        (arithmetic shift)
    A = 258 * v

The pair (L, R) is made from A and the pan by the rules there, output mode and inverted rear included, always
with the *linear* pan table, whatever command 0x53 chose. Then each side is scaled with *c* and squared as
there, giving r. Block mode writes r to `BVOLL` and `BVOLR` as 16 bits. Voice mode writes `(r & 0xFFFF) >> 1`
to `VOLL` and `VOLR` as above.

*w* is not limited, but L and R are kept as s16: above 1024 they overflow, and 2048 is silent. A negative *w*
turns both signs. The games send 0 to 1024.

Examples in block mode, *c* = 1024, output mode 0, given one after the other to 0x58 while the ring plays,
after a start with volume 1024 and pan 180:

| Volume, pan | `BVOLL`, `BVOLR` |
|---|---|
| 1024, 200 | 0x8002, 0x4D66 |
| 1024, -90 | 0x8002, 0x0000 |
| 341, 45 | 0xFC81, 0xF201 |
| 7, 0 | 0, 0 |
| 1024, 180 | 0x8002, 0x7FFE |

Newly started, volume 1024, pan 0: 0x7FFE, 0x7FFE in block mode, 0x3FFF, 0x3FFF in voice mode with one
channel. Volume 512, pan 90: 0, 0x1F7F; with *c* = 512 also: 0, 0x07DF.

The registers are written, left first (in voice mode with 2 channels: `VOLL` and `VOLR` of the first voice,
then of the second):

- at 0x3E, where the pair before counts as (0, 0) for the choice of signs;
- by 0x58, if the ring is started; else it only stores the values for the next start;
- by command 0x09 for the ring's volume channel, if the ring is started. The master volume does not concern
  the ring's registers, and a change of the output mode is not applied before the next of these events.

*Started* is the time from 0x3E to 0x3D or 0x3C. After 0x3F the ring still counts as started: a volume change
writes the registers again, though nothing plays.

## Closing: 0x3C

1. Stops as 0x3D does, if the ring is open.
2. Gives the DMA channel back, frees the buffer, the SPU memory and the two voices.

In voice mode the voices are free at once, while their key-offs wait for the next tick.

*Defects.* The driver does not forget the addresses it has freed:

- A second 0x3C without a 0x3B in between, or the shutdown (which closes the ring always) after a 0x3C, frees
  the buffer's address again. This is harmless unless the memory has gone to something else in the meantime,
  such as a bank, which is then freed under its user.
- The same goes for an open that failed in step 3.
- **Once a ring in voice mode has been open, every later close frees its SPU memory again**, that of a ring in
  block mode too. The memory list then holds the same bytes twice, and two later users can get the same SPU
  memory. US plays only in block mode; PAL's movies use both.

A new driver should free once.

## Errors

| Code | Values | When |
|---|---|---|
| 0x1E | | size not a multiple of 4 |
| 0x1F | size | no IOP memory |
| 0x67 | bytes asked | no SPU memory |
| 0x68 | | fewer than two voices to be had |

The US game takes the ring's address as valid unless it is negative, so it goes on after a result of 0.

## What the games send

| | US | PAL, movies with one sound track | PAL, movies with five languages |
|---|---|---|---|
| when | movie start | header of the sound read | the same |
| 0x3B | 0x6000, 1024, 0, 2, 2 | 0x6000, 0, 1024, 0, 2, 2 | 0x400, 0x1000, 1024, 0, 2, 3 |
| 0x3E, when the ring is full | address, 0x6000, address, 0, 0 | the same | address, 0x1000, 0, 44100, 2 |
| while it plays | 0x40 | 0x40 | 0x5A for each 0x400 bytes, 0x5B |
| to read the sound's header again | 0x3D | 0x3D | 0x3D |
| end | 0x3C | 0x3C | 0x3C |

## 2.6.8

The differences from "2.8.2" below:

- **`BVOLL` and `BVOLR`.** r is taken as an unsigned number of 16 bits before it is doubled and limited to 0x7FFF. So a side
  that is negative, one that "output mode 0" turns over or one that has overflowed, is always 0x7FFF: at its loudest, and
  not turned over. Volume 1024 at pan 180 gives 0x7FFF, 0x7EFA; 341 at 180 gives 0x7FFF, 0x0DE2; 341 at 200 gives 0x12A2,
  0x7FFF; 2048 at 0 and -1024 at 0 both 0x7FFF, 0x7FFF. A replacement does the same.
- There is no 0x53, and so only the pan table of constant power; export 92 sets another, as in 2.8.2.
- **Error 0x1F does not exist.** If there is no memory for the buffer, cause 0x1E is reported with the size as its value;
  for a size that is not a multiple of 4 the value is 0.
- The registers of a start or a stop are written with one call (`sceSdProcBatch`), in the same order. That is free.

## 2.8.2

The differences from US, which is 2.9.3:

- **There is only block mode.** 0x3B has four words: size, volume, pan, volume channel. There is no format, and no
  voices or sound chip memory are taken; the errors 0x67 and 0x68 do not exist.
- **The commands end with 0x53.** 0x58, 0x5A and 0x5B do not exist, nor does export 112.
- **The volume is only set by 0x3E.** Neither 0x09 nor anything else changes it while the ring plays. It holds from
  the next start on.
- **The volume** is made with A = 256 * v and the pan table of the voices ([20-voices.md](20-voices.md)), so that a
  ring in the middle is quieter than one at the side; the pair before counts as (0, 0). Each side is scaled with
  *c* and squared as there, giving r, and `BVOLL` and `BVOLR` get 2 * r, but at most 0x7FFF. There is no lower
  limit: of a value below -0x8000 the low 16 bits are written.
- **The pan table** is the one in use when 0x3E comes: constant power, linear after 0x53 with 1, or the one given
  with export 92.
- **Channel 7** as the volume channel: neither scaled nor squared. `BVOLL` and `BVOLR` get 2 * the side, at most
  0x7FFF.
- *Pan below -90 (defect)*: with the ring such a pan is not brought into the range, and the original
  reads in front of its table. A replacement takes it as an angle like any other. From 360 on it is right.
- **The buffer is not cleared** by 0x3B, so the 0x400 bytes that are sent to the chip then are what the memory had.
  They are not heard, as the block input is silent until 0x3E. A replacement may clear the buffer.
- *A shutdown with an open ring (defect)* does not close it and never returns, as it waits for the ring's DMA channel:
  [10-module.md](10-module.md).

With table 0, and *c* = 1024 unless it says otherwise:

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

All else is the same: the errors 0x1E and 0x1F, the DMA channel, the buffer that a second 0x3C frees again, positions
and stops. `sc_streams28.py` has the scenarios.

## 2.9.5

0x3B has the six words of PAL, with the bytes for each channel in the sound chip as the second. But in voice mode a
**0 is not taken for `4 * size`**: it fails with error 0x67 and the number 0, nothing is kept, and the result is 0.
In block mode the word is not looked at. All else is as in US; the ring's voices are not taken out of the reverb.

## PAL

- 0x3B has six words: size, *SPU size for each channel*, volume, pan, volume channel, format. The second is
  used in voice mode: 0 means `4 * size`; any other value takes the place of `4 * size` everywhere on this
  page.
- The ring's voices are taken out of the reverb at each start: their bits in `VMIXEL` and `VMIXER` are 0 when
  their key-on is sent.
- Everything else is the same, the defects of closing included.

## 2.9.13

As in PAL, with these differences, which are all in 3.1.3 too. The checks are those of `sc_ring.py` and
`sc_ring3.py` that name the version.

- **One ring only**, and **after a failed open** the next one is refused until 0x3C: both as described under
  3.1.3, with what is said there of the original's 0x3C and of a replacement.
- A second 0x3C does not free the buffer again; the sound memory of voice mode is freed at each later close, as
  there.

The volumes are PAL's: 512 at pan 90 gives 0, 0x1F7F in block mode and half of it for the voices. Nothing is
written to the voices when they are taken.

## 3.0.0

As in 2.9.13, with one difference that 3.1.3 has too: in voice mode VOLL, VOLR and the bit in NON of each voice are
written with 0 as soon as it is taken. The volumes are those of PAL.

## 3.0.1

As in 3.0.0, both modes: the ring works in this build, though it has no streams. The scenarios are the same.

## 3.1.3

As in PAL, with these differences. No command has been removed. The checks are in
`tests/conformance/sc_ring3.py`; those of `sc_ring.py` hold too, but for the one of refusals. All of this
section and those behind it was run on the originals.

- **One ring only.** 0x3B while a ring is open reports error 0x70 with no value, the result is 0, and the open
  ring is left as it is. 0x3C makes room for the next one.
- **After a failed open.** The ring counts as open from the moment its buffer has been allocated. After errors
  0x67 and 0x68 the buffer and the voices have been given back, but the next 0x3B is refused with 0x70, until
  0x3C has been sent. So after a result of 0 in voice mode, a program has to send 0x3C. A replacement has to do
  the same. The original's 0x3C then frees the buffer's address a second time; a new driver must not.
- A second 0x3C does not free the buffer again. The defect with the sound memory is still there: once a ring in
  voice mode has been open, each later close frees its place again, and 0x4A reports so much more each time. A
  new driver must free it once.
- **Volume.** v and A are made as before. The pair is scaled with the square of the channel's volume *c*, but
  not squared itself ([20-voices.md](20-voices.md)). So the ring's own volume works in a straight line: at c =
  1024, 512 and pan 90 give 0, 0x3F7E in block mode; 1024 and pan 0 give 0x7FFE, 0x7FFE, and with c = 512
  0x1FFF, 0x1FFF. In voice mode half of it, as before.
- When the two voices are taken, VOLL, VOLR and their bits in NON are written with 0
  ([20-voices.md](20-voices.md)).

What *Sly 2* and *Sly 3* send for their movies is not known.

## 3.1.4

As in 3.1.3.

## 3.1.4, pre-release 24

**There is no ring.** 0x3B gives 0, as when it fails, and takes nothing; 0x3F, 0x40 and 0x5B give 0; 0x3C, 0x3D, 0x3E, 0x58
and 0x5A and export 112 do nothing. No error is reported. A new driver leaves the ring out.

## 3.1.7

As in 3.1.3 and 3.1.4, with these differences.

- **The core follows the volume channel.** In block mode 0x3B looks at the range of voices that the volume
  channel may use ([20-voices.md](20-voices.md)): if all are of core 0, it takes DMA channel 0, if all are of
  core 1, channel 1, and so the block input of that core plays the ring. With voices of both cores, and in voice
  mode, it takes the first channel that is free, as before.
- **Waiting.** If the channel is taken, the command sleeps for 3.3 ms and tries again, so that other threads go
  on. If it needs a certain channel and gets the other one, it keeps that one as well until it has the right one,
  and gives it back then: streams, bank loads and reverb have none in that time.
- **Mono in voice mode.** With two channels and output mode 1 (0x0B), both voices play in the middle, each side
  with a quarter of the pair in place of a half, that is 0x1FFF at full volume. Before, each voice had its own
  side at full level, whatever the mode. When the volume is changed, by 0x58 or 0x09, VOLR of the first voice is
  written with the right value and then with 0, so that the right side loses the first channel until the next
  start. This is wrong, but a replacement has to do the same.
- In voice mode with two channels, 0x58 and 0x09 write VOLR of the first voice twice in the other modes too, both
  times 0.
