# Streams from the disc

This page has been checked by running the originals in the simulator, each section with the builds it speaks of,
except for what is marked *(read, not run)*. The checks are kept as scenarios in `tests/conformance/sc_streams.py`
and, for single versions, `sc_streams28.py`, `sc_streams3.py` and `sc_streams13.py`.

A *stream* is a sound of type 4 ([30-sounds.md](30-sounds.md)). It plays an ADPCM file that is too large for
the sound chip's memory by reading it from the disc in pieces. While streaming is set up, the driver owns the
drive: the main processor and the bank loader read through the driver too, in the gaps the streams leave.

Command numbers are those of the remote service; "word 0" is a command's first 32-bit argument. A command
without a result leaves its reply word as [10-module.md](10-module.md) says. Error codes ("cause n") go
through the module's error report; all of them are in a table below. Sound chip registers have the names of
ps2sdk's libsd header.

| Command | Export | Words | Result | What |
|---|---|---|---|---|
| 0x2A | 48 | 4 | 1 or 0 | set up streaming |
| 0x2B | - | - | none | nothing at all |
| 0x2C | 49 | 7 | handle, 1 or 0 | start a stream, or queue a file behind one |
| 0x2D | 50 | handle | none | pause |
| 0x2E | 52 | handle | none | continue, or let a cued stream play |
| 0x2F | 55 | handle | none | stop |
| 0x30 | 53 | handle | count | how many files have yet to play |
| 0x31 | 58 | handle | time | position |
| 0x32 | 59 | handle | time | time left |
| 0x33 | 60 | handle | time | length |
| 0x34 | 57 | - | none | stop all streams and wait |
| 0x35 | 56 | - | none | close streaming |
| 0x36 | 61 | 1 | 1 or 0 | wait for the drive, or ask if it is idle |
| 0x37 | 65 | - | 1 | break off a data read |
| 0x38 | 63 | 3 | none | read sectors into the main processor's memory |
| 0x4F | 99 | handle | 1, 0 or -1 | has the stream been loaded and started? |

Without a command: export 51 (no arguments) pauses all streams; 54 (handle, volume, pan) sets a stream's
volume and pan as 0x1B does; 62 (sector, count, IOP address) reads sectors into IOP memory; 64 (mode) waits
for a data read; 66 returns the last data read's error. An exported function takes a command's words as its
arguments, except 49, whose arguments are listed with 0x2C. Commands 0x22 to 0x25 (ramps) are on
[30-sounds.md](30-sounds.md).

## Setting up: 0x2A

| Word | Meaning |
|---|---|
| 0 | N, the number of stream buffers, at least 1 |
| 1 | buffer size in bytes, s32 |
| 2 | how the drive turns: the low byte is `spindlctrl` in the read mode of every later read |
| 3 | not 0: also allocate the buffer that 0x38 needs. With 0, 0x38 always fails |

The buffer size is rounded down to a multiple of 4096 and is at least 8192. Half of the result is called **H**
here, the size of a *half*: a multiple of 2048, at least 4096.

A *stream buffer* serves one channel of audio. A stereo stream takes two, a file with n channels takes n, and
a queued file takes its own while the one before it still plays. There are also N stream slots (sounds of type
4).

The command waits for the drive to be idle and then allocates:

- IOP memory: 2H bytes for each of the N buffers, in one piece; H bytes more if word 3 is not 0; and small
  records;
- sound chip memory: 2H bytes for each of the N buffers, in one piece, from the driver's allocator.

It starts four threads. With p the module's stream priority ([10-module.md](10-module.md)) they are: p, starts
transfers to the sound chip; p+1, follows up on finished transfers; p+2, starts disc reads; p+3, follows up on
finished reads.

The result is 1. It is 0 if streaming is already set up (cause 0x25, nothing changes) or if something cannot
be allocated (causes 0x26 to 0x2E); then what was allocated is given back, and 0x2A works again when there is
room. The threads are made first: with no IOP memory at all the cause is 0x26. The order is free.

The game sends N = 1, size 0x2000, word 2 = 1, word 3 = 1: one mono stream, H = 4096, two sectors per read.

## The files

### VAG: one channel

The file starts at a byte offset (0 to 65535) from the start of a sector. The offset is part of 0x2C. The
header is 48 bytes, and the offset must be a multiple of 16 (one that is not a multiple of 4 stops the IOP
with an address error):

| Offset | Contents |
|---|---|
| 0x00 | bytes `VAGp`: the two numbers below are big-endian; bytes `pGAV`: they are little-endian |
| 0x0C | u32, size in bytes of the audio data behind the header |
| 0x10 | u32, sample rate in Hz |

Nothing else in the header is looked at. The data follows it: ADPCM blocks of 16 bytes, 28 samples each (for other
sizes see [below](#sizes-that-are-not-a-multiple-of-16)). If the offset is over 2000, the header is looked for in
the first two sectors, otherwise in the first one. The offset plus 48 must be less than H.

A stereo stream is two such files, left and right, with a sector and an offset each. **Only the first file's
header is read.** The second file must have the same size and rate; its 48 header bytes are skipped unseen.

### VPK: several channels

One file with its channels interleaved. The header is at the given offset, little-endian:

| Offset | Contents |
|---|---|
| 0x00 | bytes ` KPV` (first a space) |
| 0x04 | u32, bytes of audio data per channel, S |
| 0x08 | not looked at |
| 0x0C | u32, must be 2H, the buffer size of 0x2A after rounding |
| 0x10 | u32, sample rate in Hz |
| 0x14 | u32, number of channels, n |
| 0x18 + 4i | for channel i: u8 volume (0 to 127), u8 part (0 to 15), s16 pan in degrees |

The audio starts in the next sector after the file's first sector, whatever the offset. It is a row of groups
of n * H bytes; each has H bytes for channel 0, then H bytes for channel 1, and so on. The last group has this
form too, also if less of it is used. The first 48 bytes of each channel are not played.

The part has no effect in US (it chooses one of 16 volumes that are always 127); PAL can set them.

A VPK takes n stream buffers that are neighbors in the order they were allocated in; the one the header was
read into may be one of them. Without them the stream ends (cause 0x44). It ends too if the size at 0x0C
differs (cause 0x43).

Anything else at the header's place ends the stream (cause 0x45).

## Starting: 0x2C

| Word | Bits | Meaning | Argument of export 49 |
|---|---|---|---|
| 0 | all | sector of the first file | 1 |
| 1 | all | sector of the second (right) file; 0 = there is none | 2 |
| 2 | 0-15 | byte offset of the first file's header from its sector | 3 |
| 2 | 16-31 | volume, unsigned, 1024 = full | 5 |
| 3 | 0-15 | byte offset of the second file's header from its sector | 4 |
| 3 | 16-31 | pan in degrees; 0xFFFF works as -1 degree | 6 |
| 4 | all | volume channel ([20-voices.md](20-voices.md)) | 7 |
| 5 | all | handle of a stream to queue behind, or 0 | 8 |
| 6 | all | flags | 9 |

| Flag | Meaning |
|---|---|
| 1 | cued: load, but stay silent until 0x2E |
| 2 | the voices also go to the reverb |
| 4 | loop the file until it is stopped |

For the export, a pan of -1 or -2 means 0.

If streaming is not set up the result is 0 (cause 0x2F).

**A new stream** (word 5 is 0 or a handle that is no longer good; 0xFFFFFFFF also reports cause 0x64,
[30-sounds.md](30-sounds.md)):

1. One stream buffer is taken, or two if word 1 is not 0. If there are not enough free, the result is 0,
   without a message.
2. A voice is taken for each, with priority 127 from the volume channel's range
   ([20-voices.md](20-voices.md)). If there is none, everything is given back and the result is 0, without a
   message. Voices of streams cannot be taken away by other sounds.
3. The stream's volume v becomes floor(volume * 127 / 1024), without an upper limit (so more than 1024 must
   not be sent), and the pan is kept as given.
4. The read of the header is queued, and the result is the handle.

The result comes before anything is read. A file that turns out to be bad ends the stream later: the handle
goes stale, and nothing but the message says why. That happens in the tick after the header has been looked
at; until then the handle is good and the stream has its voices.

After cause 0x45, and only that one, a cued stream does not count as paused any more until that tick. A
command that sets its volume or stops it, 0x18 too, then writes VOLL and VOLR at once, as for a stream that is
not cued. The voice is not keyed on, so nothing is heard, and a new driver need not do this.

**Queueing** (word 5 is a good handle): the file is put at the end of that stream's list and starts when all
before it have ended. The result is 1, not a handle: the stream keeps its handle for all its files. Of the
other words only the sectors, the offsets and flag 2 are used. Volume, pan and voices are the stream's, and
**a queued file never loops in US**. See "Queued files" below. A stereo pair takes two of the 64 list entries
that all streams share; without a free entry the result is 0, without a message.

If the stream has one channel and word 1 is given, word 1 is ignored.

## How a file plays

### Buffers and reads

Each channel has two halves in sound chip memory, 0 and 1, that the voice plays in turn, and two halves of the
same size in IOP memory. While the voice plays one half, the other gets its next piece, and the piece after
that is read from the disc into the IOP. So up to three pieces are ahead of the ear.

For a VAG, let T = offset + 48 + size: the bytes from the start of the file's sector to the end of its data.
The file is loaded from the start of that sector, header included, so the first half of the chip's memory
begins with whatever is in front of the data.

Disc reads for one VAG that does not loop, from its sector s, with h = H / 2048:

1. sector s, 1 sector (2 if the offset is over 2000): the header;
2. sector s again, h sectors: the first piece;
3. then h sectors each from s + h, s + 2h, ...

The read that reaches the end of the data (already the second one if T <= H) has only the sectors that hold
data: the bytes left, divided by 2048 and rounded up.

Each piece is sent to the chip as H bytes, also the last one, whose rest is what the buffer had before.

For a stereo stream in steady state each read is followed by the same one for the other channel. The start is:
first file's header; first file's piece 1; second file's piece 1; second's piece 2; first's piece 2; first's
piece 3; second's piece 3; second's piece 4; first's piece 4. For a VPK every read is for all channels at
once: one read of n * h sectors from s + 1 + k * n * h, always full, also the last one.

### When it starts to sound

| Data | The voices are keyed on when |
|---|---|
| T <= H | the first piece is in the chip |
| H < T <= 2H | the second piece is in the chip |
| T > 2H | the first piece is in the chip, the second has been read and its transfer asked for, and the third has been read into the IOP |

"Keyed on" here means that the registers are written and the key-on is due with the next key-on write of the
tick ([20-voices.md](20-voices.md)). For a stereo stream the first file's pieces decide, for both voices at
once; the right one's third piece may still be on its way. For a VPK, S takes the place of T; if the first of
its n buffers is not the one the header was read into, the last row does not occur, and files over 2H start by
the second row.

### What the voices get

In this order, for each channel:

| Register | Value |
|---|---|
| VOLL, VOLR | the volume pair, see below; 0 if cued or paused |
| VMIXL, VMIXR | the voice's bit is set |
| PITCH | floor(rate * 4096 / 48000), low 16 bits; 0 if cued or paused |
| SSA | address of half 0 + offset + 48 (VPK: + 48) |
| ADSR1, ADSR2 | 0x000F, 0x1FC0: full level at once, no decay; silent at once when keyed off |

The key-on follows with the tick's others; the voice's bits in VMIXEL and VMIXER are set at that moment if
flag 2 was given, and cleared if not.

The volume pair is made as for any voice ([20-voices.md](20-voices.md)) with:

- volume V = floor(floor(v * 258 * c / 127) * p / 127), with c the channel's own volume (VAG 127, VPK from the
  header) and p the part's volume (127). [20-voices.md](20-voices.md) calls c the *part* and p the *group*;
- pan = the stream's pan + the channel's own pan. That is 0 for a mono VAG, 270 (left) for the first and 90
  (right) for the second file of a stereo pair, and the header's for a VPK.

So the stream's pan turns a stereo pair as a whole: with pan 180 left and right are exchanged.

### Loop flags

The driver writes the flag byte (byte 1) of some ADPCM blocks of each piece before it sends it, so that the
voice never leaves the buffers:

| Piece | Block 0 | Block 1 | Next to last | Last |
|---|---|---|---|---|
| not the last | 6 | 2 | | 3 |
| the last, 48 bytes or more | 4 | | 1 | 7 |
| the last, 32 bytes | 1 | | | |
| the last, 16 bytes | the block is moved to place 1 and gets flag 7; place 0 becomes 16 zero bytes with flag 1 | | | |

Bits: 1 = end, 2 = repeat, 4 = loop start. Positions count from the start of the piece, so in the first piece
blocks 0 and 1 are in front of the data or in the header (with offset 0). All other flags go to the chip as
they are in the file. **The last block of a VAG or VPK is never heard**: the voice ends with the block before
it.

LSAX is written with the address of half 1 in the first tick that watches the voice, and after that with a
half's address each time new data for it has arrived in the chip (not for the first load of each half).

### Watching the voice

In every tick, for each stream that is not paused, from the tick after the key-on was written:

- NAX tells which half is playing. When it has moved to the other half, the piece waiting in the IOP for the
  half just left is sent to the chip, and when that is done, the read of the next piece for it is queued.
  (After a change of halves the next one is only acted on when more than 10 ticks have passed.)
- **If that piece has not been read yet, the stream ends** (cause 0x48). There is no waiting and no repeat of
  old data. A read thus has the time in which one half plays, less the transfer: H / 16 * 28 samples, 149 ms
  for H = 4096 at 48000 Hz.
- Once the last piece is in the chip, the voice is watched for the end: when ENVX reads 0, the file has ended.
  Of several channels the first one to end ends the file.
- If NAX is outside both halves, cause 0x35 is reported and the file counts as ended. If nothing has been
  counted as played yet, the position is taken as the start of half 0 instead, once or more.

## Looping: flag 4

**VAG with T > H**: the end is joined to the start without a gap. The first time, all blocks but the last
play; from then on each round plays the blocks from the second to the next to last. So a round is size - 32
bytes, that is (size / 16 - 2) * 28 samples. In detail:

- in the last piece, the last block and the one before it get flag 0, and the last block is then overwritten
  by the file's second block or left out. The chip gets the whole half all the same, with the block that was left
  out and its flag 0, and what was read behind it. This is so for both sides of a pair, also where the right file is
  shorter than the left one and that place lies behind its own end;
- let n be the bytes of the last piece. If H - n + 16 > 2048, the start of the file is read behind it into the
  same half (a read of floor((H - n + 16) / 2048) sectors from the file's first sector), and offset + 64 bytes
  of it, the header and the first block, are cut out. Otherwise that is done with the next piece, for the
  other half.
- a piece can therefore be shorter than H. Its last block is flagged as above, and the voice goes on to the
  other half from there.

**VAG with T <= H**: nothing is read again. The data gets flag 6 in its first block, 2 in the second and 3 in
the block before the last, and the voice loops alone, over size - 16 bytes, until it is stopped. LSAX is not
written.

**VPK**: not joined. When the voices have ended, all is loaded again from the first sector after the header,
and the same voices are keyed on again. In between there is silence for two or three reads. The position
starts from 0 again.

A looping stream never ends by itself, so files queued behind it never play.

## Sizes that are not a multiple of 16

The size in a header may be any number, and there are such files on a game's disc: one of *Ratchet:
Deadlocked* has 0x5151 bytes. **Such a file has no end mark, and as a rule it plays on until it is stopped.**
All of this is the same in all versions, unless a version is named, and for every kind of file. A replacement
has to do the same but for what is said below.

T, the number of pieces, the reads, the length and the times are as above, with one exception. *0x31 and 0x32
before 2.9.13:* of a file that loops they are not checked from the first seam on, and of a VPK, or a VAG without
a loop, not from the end of its data on. A new driver counts there as under "Position after a very short piece".
From 2.9.13 on "The position in detail" holds here too.

Let n be the bytes of the last piece, T (for a VPK S) less H for each piece before it, 1 to H. The driver puts
the flags of the last piece at places counted from *n* as it is, not from a whole block:

| Byte of the piece | Value |
|---|---|
| 1 | 4 |
| n - 31 | 1 |
| n - 15 | 7 |

With n a multiple of 16 these are the flag bytes of block 0, the next to last and the last, as in "Loop
flags". With any other n no flag is set, and the last two change a byte of sound data each, or with n mod 16 = 15
byte 0 of a block, its shift and filter. The cases of 32 and 16 bytes are for exactly these numbers.

**What is heard then.** The voice goes on behind the data with what the rest of the H bytes holds, until a
block there stops it or takes it elsewhere. That is, in this order:

1. what the read has brought behind the end of the file: from the disc the rest of the sector; from a ring and
   from the main processor's memory nothing, as just n bytes are taken; for a VPK the rest of the channel's H
   bytes in the last group; and for a file played from the IOP's memory (0x800 without 4) what lies behind the
   file there, up to H bytes from the start of the piece;
2. what the half held before. The look at the header puts the first 2048 bytes (or 4096) into half 0. All else
   is the last piece that was there, with the flags the driver had set in it, of this file or of an earlier
   one in the same buffer.

- *T > 2H, and the end of the half has not been overwritten* (from the disc n <= H - 2048, from a ring or the
  main processor's memory n <= H - 15): the piece before the last but one is a whole one of the same file, and
  its last block has flag 3. It leads back to block 0 of the last piece, which has flag 4. So **the last half
  repeats itself, with the old end of that piece behind the data, until the stream is stopped**. Files queued
  behind it never play. 0x31 goes on by its rule, and 0x32 falls below 0.
- *T > 2H, and it has been overwritten:* no flag 3 is left there, and the voice goes on behind the half. From
  half 1 it is outside: cause 0x35, which ends the file, and from 3.1.3 on the stream. From half 0 it runs
  through the halves 0 of the buffers that follow and on into the halves 1. That is heard, whatever they hold.
  The first block with flag 3 on the way takes it back to block 0 of the last piece, and so on, until the stream
  is stopped. A block with flag 1 alone that it meets first, there or in its own half, ends the file. With one
  buffer the way is half 0, half 1 and back; also with more, if the others are empty and the file is in the
  first.
- *The file has a flag 1 of its own* in the last piece, not in its block 0: it ends there, like any file. A
  mark in block 0 of the last piece is lost, because the driver overwrites that flag. (The file of Deadlocked
  has its only marks in that block and so never ends, with H = 4096.)
- *T <= 2H:* what is heard behind the data depends on the file that had the buffer before. If that one ended
  with this half, its end mark ends this file, too, if it lies behind the new data. If nobody has used the half
  since 0x2A, the driver plays memory that nobody has set. What a replacement does then is free, and nothing is
  checked.
- *A VPK* finds no flag 3, since its groups are read whole. If the last group is in half 1, the voices leave
  their buffers at its end: cause 0x35, which ends the file, and from 3.1.3 on the stream. If it is in half 0,
  they go on through the halves 0 of the buffers that follow; from 3.1.3 on the stream can end with 0x37 as soon
  as a later channel's address goes back ("Marks in the data").
- *A VPK that is all in the chip when it starts* (S <= 2H). For a file or first channel of which no piece is to
  come the driver never reports 0x35 (see "Ends" under 3.1.3). A VPK notes that all has come for its first
  channel only. So with two channels or more and S over H it ends with 0x35 as soon as the voices leave half 1,
  and with one channel its voice goes on and the file does not end. The voice then plays what lies behind half
  1: the halves 1 of the buffers that follow, and memory that is not the stream's. What is heard there is free.
  A mark with flag 1 alone ends the file, one with 3 or 7 takes the voice back into the file, and without any it
  goes on.
- *Very small sizes.* 0 to 15 bytes in a VAG follow the same rules, with T the header's 48 bytes and them; there
  is no end. A VPK with S = 0 plays one group of whatever lies behind its header. A replacement may end it at once.

**Bytes in front of the piece.** With n < 31 the place n - 31, and with n < 15 also n - 15, lie in front of
the piece, and the driver writes there all the same. In front of a buffer's half in the IOP's memory lies the
same half of the buffer before it, in the order of 0x2A, and in front of half 1 of the first buffer half 0 of
the last one. If a piece waits there to be sent, of the same file or of another stream, one or two bytes of
its last two blocks change. A replacement has to do the same. In front of half 0 of the *first* buffer is
memory that is not the stream's: a replacement writes nothing there. For a file in the IOP's memory the bytes
in front belong to the piece before, or to whoever has the memory; the marks there are made as soon as the last
piece is due, so the piece before is sent with them if it still waits. A replacement leaves that memory as it was
when it is done.

**Loops** (flag 4). All places are again counted from n as it is.

- *T > H.* The bytes n - 15 and, if n > 16, n - 31 of the last piece become 0. The start of the file, from its
  byte offset + 64 on, goes to byte n - 16 of the piece, or to the next piece if H - n + 16 <= 2048, as above.
  So in this piece the blocks behind the seam do not begin at multiples of 16, and what the voice plays there
  is noise, in which any byte can count as a flag. The piece then has n - 16 bytes, or with the start of the
  file behind it n - 16 + 2048 k - 64 - offset, k the sectors read; call this m. The flags of a piece that is
  not the last go to the bytes 1 (6), 17 (2) and m - 15 (3), and the last again misses its place. The next
  piece begins at a block again. It is a whole one, or, if the start of the file goes there, offset + 64 bytes
  shorter, with its flags where they belong. How the voice goes on from the end of the short piece is as above: mostly
  an old block with flag 3 takes it to the other half; otherwise it leaves the buffer, which is cause 0x35.
- *The table's special cases come first.* If a piece is 32 or 16 bytes long after the seam, it gets the flags of a
  last piece of that size, and with 16 the block is moved, though it is not the last piece. That takes an offset of
  1984 and n = 48 or 32, so it concerns sizes that are multiples of 16.
- *From the IOP's memory* (0x800 with 4) the last piece is copied as H bytes, with what lies behind the file, as it
  is sent without 4. Only if the start of the file is read behind the end (n <= H - 2048) it is just n bytes.
- With n < 16 the seam begins in front of the piece, by 16 - n bytes. The rule above holds for these too.
- *T <= H.* Flags 6 and 2 are where they belong, in the first two blocks of the data; the 3 goes to byte T -
  31 and is lost. The voice goes on as above and comes back to the first block only if there is an old block
  with flag 3.
- *After cause 0x35* in a loop, the versions before 3.1.3 start the file again as they do with a VPK, from 2048 bytes
  behind its first sector's start. A replacement starts it again from its beginning. No check goes that far.
  From 3.1.3 on the stream ends.
- The start of the file is read to an address that need not be a multiple of 4. What a drive's DMA does with
  one was not examined; in the simulator the bytes go where they are told. A replacement may read it
  elsewhere and copy it.

## Queued files

When a stream has a list and none of it is loaded yet, each tick tries to take the buffers for the next file,
as many as the stream has channels (2 for a stereo pair, else 1). If they are free, the file is loaded as at
the start, up to the point where the voices would be keyed on. This does not wait for the present file: a file
queued at once is read in turns with the present file's first pieces, and the sound starts later for it (with
the order of reads as in a stereo pair, by the queue under "Reading data").

A queued file that cannot be read or has no known header ends the whole stream, the file that plays included.

When the file that plays ends:

- if the next one is loaded, it takes over the voices, which are keyed on again in the same tick. Between the
  two is a gap of up to one tick (4 ms). It is not seamless.
- if it is not loaded, because it is still being read or because no buffer was free (always so with N = 1),
  the buffers of the old file are free now, and it starts when enough of it is loaded.
- the stream ends when there is no next file.

The handle, volume, pan and volume channel stay. 0x31 to 0x33 change to the new file. A pause between two
files holds.

**0x30** returns the sum of: 1 if the present file is not yet playing (being loaded, cued) or is paused; 1 if
a next file has been given its buffers; the entries still in the list, where a stereo pair counts 2. It
returns 0 for a stale handle. A game can queue the next file when this falls to 0.

## Pausing, stopping, changing

**0x2D** writes 0 to VOLL, VOLR and PITCH of each voice, in this order. It does nothing if the stream is
paused. Reads that are under way or queued go on; the position stands still. The voice stays keyed on.

**0x2E** ends a pause: PITCH for all voices, then VOLL and VOLR for each, from the present volume and pan. It
does nothing if the stream is not paused, so a game can send it again and again. A cued stream is a paused
one. If its data has not arrived, 0x2E only takes the pause away, and the stream will sound as soon as it is
loaded.

0x13 and 0x14 do the same for a stream's handle, and 0x16 and 0x17 do it by volume channel.

**0x2F** sets volume and pan to 0 at once and marks the stream. In the next tick in which no read and no
transfer for its present file is under way, the voices are keyed off, the buffers and the rest of the list are
given back, and the handle goes stale. A piece that only waits for one of the chip's transfer channels is not
under way: it is dropped, and the stream ends in the next tick. With reads this can take the time of one read.
0x15 does the same. A new 0x2C before that finds no free buffer if N is 1.

*A volume ramp* (0x22) is not ended by 0x2F, 0x15 or 0x34 before 3.1.3. It goes on from the 0 that the stop has
set, and each step that falls between the stop and the end of the stream is written to VOLL and VOLR and heard.
That can be many while a read holds up the end. So a ramp that was falling comes to its goal at once, with one
step, and one that was rising climbs from 0 by its usual steps. A replacement has to do the same.

In detail, for a stop at any time, by 0x2F, 0x34 or 0x18: reads of the stream that wait in the queue are
dropped without touching the drive. A stream without a read or transfer under way ends in the next tick. The
one whose read the drive is at ends in the first tick after that read is done, and the read that waits next,
of another stream or of data, starts at once when it is done, not at the tick. What has been read is not
looked at: a stream stopped before its header has arrived reports no cause 0x43, 0x44 or 0x45. Only a failed
read is still reported (0x40). A data read is not stopped by any of these commands.

So with three streams being loaded and a data read waiting, 0x34 mutes all voices at once; in the next tick
the voices of the streams that wait are keyed off; when the drive is done, the data read begins, and in the
tick after that the last stream's voices are keyed off and 0x34 returns. 0x18 does the same, but it also
writes 0 to the volumes of all 48 voices, keys off all of them in the next tick (the last stream's a second
time when it ends), and looks only every 33 ms whether all is over. The 33 ms count from
the moment 0x18 has muted the voices, not from a tick: a delay of a few microseconds before can bring its
answer into the next tick.

**0x34** stops all streams as 0x2F and waits until all are gone, holding up the commands behind it. It tries 5
times 480 ticks (2 seconds each), and marks all again each time. After the 4th time it breaks off the drive's
work (`sceCdBreak`). After the 5th it gives up without a message. While it waits, the tick
runs and other threads of the IOP go on: a stream that one of them starts then plays until 0x34 marks all again, and is
stopped with that.

**Volume and pan** (0x1B, export 54): v is limited to 127 here. A pan of -1 means 0, and -2 leaves the pan.
Volume 0x7FFFFFFF leaves the volume, but limits it to 127 too, so that a stream started over 1024 becomes as
loud as 1024; a negative one, -127 to 0, sets v itself. The registers are written at once, or if the stream is
paused, when it goes on. The volume of the channel (0x09) works on a stream as on other voices.

*While the first file's header has not been read*, 0x1B, export 54 and each step of a ramp (0x22) write VOLL and VOLR
already, with the stream's new volume and pan. What the file adds is still that of the file whose header was last read
into the same buffer: full volume and pan 0 for a mono file, 270 or 90 for a side of a pair, volume and pan of the
channel for a VPK. The voice has no sound yet, and the start writes the right values. If no header has been read into
the buffer since 0x2A, both are 0: from 2.9.8 on 0x2A sees to that, before the original takes what the memory it was
given holds, which can be a value of streams before the last 0x35. A replacement takes 0. With volume 0x400 after a
mono file 0x1B writes 0x1FFE, 0x1FFE (0x1FBE in 2.6.8 and 2.8.2). A stop writes 0. 0x09 writes what the voice
remembers ([20-voices.md](20-voices.md), "Volume"): in every version the pair of the sound that had the voice before,
if that ended by itself or was an effect; 0, 0 if there was none or it was a stream that was stopped; after a 0x1B or
a step of 0x22 the pair of that, where they write; and after a stop 0, 0. It does not write a voice that is passed
over for a pause (3.0.0 and from 3.1.3 on). A replacement does the same. In 2.9.13 and from 3.1.3 on 0x1B, 0x22 and
0x2F write nothing here, see there, and so do not change what 0x09 writes.

**Handles of other sounds.** 0x2D to 0x33, 0x4F and word 5 of 0x2C are only for handles of streams. The
original does not check this: with the handle of a sound that plays but is no stream, it takes that sound's
record for a stream's. 0x30 and 0x4F then return nonsense, 0x31 to 0x33 can stop the IOP by a division by
zero, 0x2D to 0x2F can write to wrong places, and 0x2C may return 1 and lose the file. A new driver should
treat such a handle as a stale one: 0x2D to 0x2F do nothing, 0x30 to 0x33 return 0, 0x4F returns -1, and 0x2C
starts a new stream (with PAL's flag 0x10, nothing and 0).

Pitch commands (0x1E, 0x1F, 0x20) and note and bend ramps have no effect on streams.

## Times: 0x31, 0x32, 0x33

Times are in 1/1024 of a second. With r the first file's rate and n a count of samples:

    time(n) = floor(n / r) * 1024 + floor((n mod r) * 1024 / r)

- **Length** (0x33): n = floor(size / 16) * 28; for a VPK, S in place of size.
- **Position** (0x31): with b the bytes that the first channel's voice has moved on by in all since it
  started, and d = b mod 16: n = floor(b / 16) * 28, plus (d - 4) * 2 if d is more than 4. It changes once a
  tick, and not while paused. It counts on through the rounds of a loop that is joined. At each change of
  halves the half that was left counts as H bytes in full, also when its piece was shorter, as one at the seam
  of a loop can be; so the position of such a loop runs ahead of what was heard, by the missing bytes at each
  short piece. For a file that loops within one half it goes back at each round.
- **Time left** (0x32): length minus position; 0 for a stream started with flag 4.

All three are 0 for a stale handle and until the header has been read. A rate of 0 in the file stops the IOP
with a division trap when one of them is asked for.

**0x4F** returns 0 while the stream's first file is being loaded, 1 from the moment its voices are keyed on
(for a cued stream too, so this is how a game learns that 0x2E will sound at once), and -1 for a stale handle.
It does not go back to 0 for queued files.

It also becomes 1, while the first file is still being loaded, as soon as a *queued* file that fits in one half
(T <= H) is in the chip. That can happen when a file is queued at once and there are buffers for it. A longer
queued file does not do that. The same goes for a VPK of that size (S <= H) behind a VPK, with its silent key-on
("Queues" under 3.1.3); it was seen in 3.1.7 only, where the queued file was read before the third piece of the
first one. Of a pair up to PAL the left file counts; from 2.9.13 on a queued pair does not do it. A replacement
has to do the same.

## Reading data

The drive serves one read at a time, streams and data together.

**Order.** Reads for streams wait in one queue, first come, first served, whatever stream they are for. Two
reads do not wait in it but follow at once on the one before: a file's first piece after its header, and the
read of a loop's start behind the last piece, into the same half. A read enters the queue:

- for a header, when the stream is started or a queued file is given its buffers;
- for the second piece, when the header has been read. For a pair these are three reads: the second file's
  first piece, its second piece, the first file's second piece. Second pieces are left out if T <= H;
- for each later piece, when the piece before it in the same half has been sent to the chip, unless the whole
  file has been read.

 A data read is cut into pieces of at most h sectors, and a piece is started only when no stream read is
 waiting. So a data read is held up by streams, and a stream waits at most for one piece of h sectors. Data
 reads get no guarantee: enough streams stop them for good.

**Reads.** Before each, the driver waits for the drive (`sceCdSync(0x10)`) and sets its own callback
(`sceCdCallback`). The mode is 50 tries, `spindlctrl` from 0x2A, 2048 bytes a sector. There are no other
retries: a stream read that fails ends the stream (cause 0x3E when it cannot be started, 0x40 when it ends
with an error), and a data read that fails ends with the error (0x3D, 0x41). A callback with any reason but 1
(read) counts as error -1.

If a read is not done after 2400 ticks (10 seconds), a message is printed, the drive is told to break off, and
the time starts again. The tick does this ([10-module.md](10-module.md)).

### 0x38: into the main processor's memory

Words: first sector, number of sectors, address. The driver reads pieces of h sectors into the buffer from
0x2A's word 3 and sends each to the address by DMA, one behind the other. When the last has arrived, it writes
to the status packet, whose address command 0x00 gave: first the error (0 = none) at +16, then 0 at +0, each
as a DMA of 16 bytes of which only the first word has a meaning. The main processor sets the word at +0 itself
before it sends the command.

The last piece is read from the disc with h sectors as well, also if fewer are wanted; only those wanted are
sent. A read of the last sectors of the disc can fail for that reason.

Refused at once, with the status packet written in the same way:

| Reason | Error in the packet | Cause |
|---|---|---|
| streaming is not set up | -1 | 0x39 |
| 0x2A's word 3 was 0 | -1 | 0x3A |
| a data read is under way | 0x13 | 0x3B |
| 0 sectors | 0x22 | 0x5E |

If the drive reports the error 0 for a read it refused, the error is -1.

### 0x37: break off

The result is always 1. If no data read is under way, nothing happens. Otherwise the read ends after the piece
the drive is at. That piece still goes to its address. The packet then gets the error of that piece, normally
0: the main processor cannot see that the read is incomplete. Streams are not touched.

**A read that waits.** If the drive is at a read for a stream when 0x37 comes, no more pieces are read, and the
data read ends without waiting for the other reads in the queue: at the first moment at which the driver looks for the
next read to start. That is whichever of these comes first, and all but the first can come while the drive is still
at work:

- when the read that the drive is at has ended, before the next one is started. A header's read counts as one of its
  own, though the first piece follows it at once;
- at once when a stream is started with 0x2C, or in the tick in which a queued file is given its buffers;
- in the tick in which a stream ends, such as one that is stopped and has no read or transfer of its own under way;
- when the transfer of a stream's piece to the chip is done.

A pause, volumes and the like do not count. The packet, or the return of export 64 and its 0, comes then, with the error
of the read's last piece. If there was none yet it is the error that export 66 had, so 0 if no read has failed or been
refused. A second 0x37 before that changes nothing. A new data read is refused until then. 0x35 after 0x37 does not
hold it up: the packet comes at the first of these moments as well, and before 0x35 has ended.

Before 0x2A the command calls `sceCdBreak` and returns its result.

### 0x36: is the drive idle?

With word 0 = 0 the result is 1 if no read is under way, for a stream or for data, and no data is still to be
read, otherwise 0. With another word it waits until that is so and returns 1; the commands behind it wait too.
Streams that play need reads again and again, so this says nothing about the time after it. When the result is
1, the driver has also taken its callback off the drive (it sets it again at its next read).

If streaming is not set up the result is 1, with cause 0x4A.

### Reads for the IOP: exports 62, 64, 66

- **62** (sector, count, address): 1 if the read was accepted, 0 if a data read is under way (then 66 gives
  0x13). Pieces go straight to the address, with exact sector counts. No status packet. With 0 sectors, while
  streaming is set up, the result is 1, and nothing is read.
- **64** (mode): 0 if no data read is under way. With mode 1 or 0x11, 1 if one is. With 0 or 0x10 it sleeps
  until the read has ended, then 0. Only one thread can wait: a second one gets 1 at once, with cause 0x3C.
- **66**: the error of the last data read.

While streaming is not set up these go straight to the drive: `sceCdRead` with 100 tries, `sceCdSync(mode)` and
`sceCdGetError`, a read of 0 sectors too (before 3.1.4). `spindlctrl` is then 1 at first, and after a 0x2A what
its word 2 was: neither 0x35 nor a shutdown sets it back. The bank loader ([40-banks.md](40-banks.md)) uses
these three.

## Closing: 0x35

In this order: data reads are refused from now on; the running one is waited for; all streams are stopped as
with 0x34; the callback is taken off the drive, the drive is stopped (`sceCdStop`) and waited for; threads and
memory are given back; the transfer handlers of the chip's two DMA channels are cleared. After that 0x2A can
set up streaming again; the serial numbers in the handles then start anew, so that a handle from before can be
good again and mean another stream. It prints a line at each step, and a line saying that streaming was not
set up if it was not. The module's shutdown does the same.

## Error reports

With the four values that follow the cause; unused ones are 0. "Handle" is the stream's. Causes 0x26 to 0x29,
0x2D, 0x30, 0x38, 0x3F, 0x42, 0x46, 0x47, 0x4B to 0x4D and 0x66 are
*(read, not run)*.

| Cause | Values | When |
|---|---|---|
| 0x25 | | 0x2A while streaming is set up |
| 0x26 - 0x29 | | a thread cannot be made (in the order p, p+2, p+1, p+3) |
| 0x2A | N, record size | no IOP memory for the stream slots |
| 0x2B | 2H, N | no IOP memory for the buffers |
| 0x2C | | no sound chip memory |
| 0x2D | | no IOP memory for a buffer's record |
| 0x2E | | no IOP memory for the buffer of 0x38 |
| 0x2F | | 0x2C while streaming is not set up |
| 0x30 | | no stream slot free; cannot happen, as a stream has at least one buffer |
| 0x34 | handle | the address of the right voice of a pair, or from 2.9.13 on of a VPK's channel after the first, was outside its buffer in more than 8 ticks without a 0x35: the stream ends, with its queue. Never for the left voice or a mono stream. Before 2.9.13 such a channel of a VPK gives 0x35, in the second tick if it is outside from the key-on |
| 0x35 | handle | the voice's address left its buffer: the file ends |
| 0x36 | handle | the right voice of a pair or a VPK's channel after the first changed halves too fast more than 8 times, see "Defects"; never for the left or first voice or a mono stream |
| 0x38, 0x3F, 0x46, 0x47 | the kernel's error | waiting for a semaphore failed |
| 0x39, 0x3A, 0x3B, 0x5E | | 0x38 refused, see there |
| 0x3C | | a second thread waits for a data read |
| 0x3D | error, sector, count, address | a data read cannot be started |
| 0x3E | error, sector, count, address | a stream read cannot be started |
| 0x40 | error, sector, count, address | a stream read ended with an error |
| 0x41 | error, sector, count, address | a data read ended with an error |
| 0x42 | | the DMA to the main processor cannot be started |
| 0x43 | 2H, the file's value | a VPK for another buffer size |
| 0x44 | | not enough neighboring buffers for a VPK |
| 0x45 | sector, offset | no known header |
| 0x48 | | a piece was needed before it was read: the stream ends |
| 0x49 | | a read is asked for that is on the list of reads already: the stream ends. Only after "Fast reuse" ("Defects"), so never with a new driver |
| 0x4B, 0x4C | | inner checks that must not fail |
| 0x4A | | 0x36 while streaming is not set up |
| 0x4D | | volume or pan set on a stream without buffers |
| 0x66 | sectors | a read of more than one sector into the bank loader's sector buffer |

## Defects of the original

A game cannot rely on these, and a new driver should not have them.

- **Break while a stream plays.** The thread that starts reads also looks at the break-off request, whenever
  it is woken, even while the drive is still at a piece. It then reports the read as ended too early, and when
  the piece is done, the count of sectors left goes below 0 and is taken as a huge number: the driver goes on
  reading the disc into ever higher addresses of the main processor, until a read fails. A stream's transfer
  that ends at the wrong moment after 0x37 is enough. The same happens after cause 0x42 *(that one read, not
  run)*.
- **Short stereo files.** With T <= H the voices start when the left data is there, and the right voice plays
  what was in the chip's memory until its data has arrived. A new driver starts them when both pieces are there. No
  check goes into this.
- **Loops with a late header.** At the seam of a loop, offset + 64 bytes are cut out of what was read into the
  rest of the last half. If that is less than offset + 64 bytes, the seam is wrong. With R the bytes read
  there (floor((H - n + 16) / 2048) * 2048, see "Looping"), it happens for offsets over R - 64, so never up to
  1984. Then (offset + 64 - R) / 16 blocks more are missing at the end, and the round starts as many blocks
  too early, with the end of the header if the offset is over 2000. If in addition H - n is less than offset +
  48, the driver copies a negative number of bytes and the IOP crashes. A new driver should join the loop as
  for any other offset.
- **Position after a very short piece.** A change of halves that comes 10 ticks or less after the last one, as
  after a short piece at the seam of a loop, is only acted on later (see "Watching the voice"). In the ticks
  until then 0x31 counts the distance between the two halves in the chip's memory, once or more: the position
  jumps ahead by several H, the more the more stream buffers there are, or falls back by as much if the change
  is from half 1 to half 0. It keeps that error until a change the other way that also comes too early takes
  it back. 0x32 is wrong with it for a file that does not loop. A new driver should count such a change like
  any other: H for the half that was left, once, whether at the change or when it is acted on.
- **A pair with a short piece at the seam of its loop.** For the right voice the driver counts the ticks in
  which a change of halves is seen but not acted on, because the last one was 10 ticks or less ago, and does
  not begin again with 0 at the next change. When the count passes 8, which with such a loop takes a few
  rounds, the stream ends with cause 0x36. For the left voice and for mono the count begins again in every
  tick, so that they play on without a report. A new driver should do the same for a pair.
- **The same without a loop.** The two defects before this one also come when all halves are short, because the voices
  are fast: with less than 11 ticks for a half, that is at H = 4096 over some 156 kHz, changes come too early: all of
  them with 10 ticks or less for a half, and between 10 and 11 after the first few.
  The voices after the first of a VPK are counted like the right one of a pair. So a pair and a VPK end with cause
  0x36, at 180 kHz 48 ticks after the key-on, while a mono file plays to its end. 0x31 jumps in all of them. A new
  driver should play on.
- **Another module at the drive.** The driver's callback stays on the drive after a read, until 0x36 takes it
  off, and so hears when a command of another module is done. If one of the driver's reads waits for the drive
  just then, that counts as its end with error -1 (0x40, 0x41), although it is started afterwards. If none
  does, US may report cause 0x40 for nothing, and PAL, after a read that the drive refused (0x3D, 0x3E), takes
  the next read for a failed one. A new driver should ignore every signal that is not for a read it started.
- **One file behind a pair.** If a single file (word 1 = 0) is queued behind a stream with two channels, the
  driver takes the next entry of the list for its right channel. If there is none, it reads one from address 0
  of the IOP, writes there, and reads sectors from wherever that points. A new driver should play such a file
  on the left voice and leave the right one silent.
- **VPK in a queue.** A VPK queued behind something replaces the file that plays as soon as its header is
  read. The old voice repeats what is in its buffers for good, the VPK is not heard, the handle stays good and
  the buffers are lost. With no room for the VPK the whole stream ends (cause 0x44). A new driver should load
  and play it in its turn, or refuse it by ending the stream.
- **A file of one block.** A VAG with 16 bytes of data never ends: the block flagged as the end lies in the
  header, and the voice runs on through the chip's memory. A new driver should end it at once.
- **VPK voices.** The voices for channels from the second on are not checked: if none is free, memory outside
  the voice table is written. And if a VPK plays in its turn behind a VPK (flag 8), the first one's voices from
  the second channel on are never given back: 0x42 goes on showing them, after 0x34 and 0x35 too. The stream
  buffers of these channels are lost with them, until streaming is set up anew. This was seen in 2.9.5, PAL and
  2.9.13. A new driver must free both.
- **Fast reuse.** If a stream is stopped while its *queued* file is being read, the buffer is given back at
  once. A stream started into it before the read is done takes the old data for its own header: it ends with
  cause 0x45, or plays with the other file's rate and length. The same happens to a file queued behind another
  stream, if it waits for a buffer and gets this one; that stream can end with cause 0x49. A new driver gives the
  buffer away when the read is done.
- **Failed set-up.** After cause 0x2D memory is given back twice *(read, not run)*.

## What a new driver must keep

| Must be the same | Free |
|---|---|
| commands, results, units, flags, handles | number and priority of threads |
| N buffers of 2H in chip memory, as banks have to fit beside them | how much is held in the IOP, if it does not take more memory |
| what is played of a file: start, end, loop points, pitch, volume, pan, envelope | how the play position is found, and the loop flags, as long as the sound is the same |
| keyed on only when the data is there; 0x4F becomes 1 then; a cued stream stays silent | exact tick of the key-on, and order of first reads |
| 0x2F mutes at once, and the handle goes stale after that | the exact number of ticks until then |
| streams go before data; data is cut so that streams do not starve | size of the pieces of a data read |
| the status packet: data first, then the error, then the word at +0 | reading more sectors than wanted |
| a data read that waits when 0x37 comes ends at the moments named there, not behind the other reads in the queue | a few microseconds |
| the read mode of the drive | `sceCdSync` and callback use between reads |
| a stream that cannot be read or is no stream ends, and its handle goes stale | messages about it |
| a stream whose next piece comes too late ends (cause 0x48) | |
| 0x34 and 0x36 return only when they are true | texts of messages |

The handle must go stale at the end in every case: games wait for that.

## 2.6.8

The oldest version described, older than 2.8.2. This section gives its differences from "2.8.2" below; what is not named here
is as there. Nearly all of the scenarios of 2.8.2 hold for it, those of `sc_streams28.py` included.

**0x2A has no result.** The reply keeps what it had ([10-module.md](10-module.md)); export 48 returns nothing either. A main
processor sees only by the error report, or by 0x2C, that streaming could not be set up. The causes 0x25 to 0x2E are the same.
And it does not wait for the drive: a read of another module goes on, and is the end of a stream's first read if it still
does then ("The drive is not waited for").

**The status of data reads** goes to the main processor in another way, see [10-module.md](10-module.md). The error comes
before the state, as in 2.8.2.

**0x38 without an answer.** If streaming is not set up (0x39), or without the buffer of word 3 (0x3A), only the cause is
reported; the status stays as it was. A read of 0 sectors is taken for a read (there is no cause 0x5E) and never answered:
nothing is read, export 64 says at once that no read is under way, and later reads are done as usual. Only a read that comes
while another is under way is answered, with 0x13 (0x3B). A main processor must not wait after the others.

**Volume in a pause.** 0x1B and export 54, ramps and what else sets the volume of a stream write VOLL and VOLR at once, also
if it is paused or cued. The voice keeps pitch 0. What is written before the
header has been read is in "Pausing, stopping, changing". 0x2F, 0x15, 0x34 and 0x18 write two zeros for each voice of a stream that is paused, cued or still loading as well.

**VPKs.** Two things that differ from a VAG:

- *Flags 1 and 2 of 0x2C are lost* when the header has been read. A cued VPK sounds as soon as it is loaded, and it does not
  go to the reverb. But the stream still counts as paused: 0x2D and 0x13 do nothing, until 0x2E has written pitch and volume
  once more. 0x30 does not count the file. A replacement does the same.
- *More than two channels (defect).* The channels from the third on are not played: they are read and sent to the chip,
  without the driver's flags, but their voices are never keyed on. Their voices and stream buffers are not given back when the
  stream ends. The buffers come back when streaming is set up again, the voices only with a shutdown of the module.
  0x4F, 0x31, 0x33 and the end of the stream go by the first channel, as in 2.8.2, and are the same. A replacement plays all
  channels, as 2.8.2 does. No scenario plays such a file.

**Registers** are written in groups with one call (`sceSdProcBatch`), in the same order as in 2.8.2: for each voice VOLL, VOLR
and PITCH at 0x2D; the eight of "What the voices get" at the start; VOLL and VOLR at 0x2E. How they are written is free.

*The game.* The disc of *Jak and Daxter* has 4,511 different VAGs, all of whole blocks, 3,677 with 48,000 Hz and the others
with 44,100 Hz, and no VPK.

## 2.8.2

Its differences from US, which is 2.9.3; the parts of this page that are not named here hold for
it, too. They are checked by the scenarios of the other versions and by `sc_streams28.py`.

**No loops.** Flag 4 of 0x2C does nothing, for a VAG and for a VPK, and with it goes all that this page says of
looping. Only the flags 1 and 2 have a meaning. The words of 0x2C and the arguments of export 49 are the same.

**0x4F** gives 0, not -1, for a stale handle. It is also 0 again from the moment the stream has been stopped (0x2F,
0x15) or an error ends it, though its handle may be good for some ticks more. 0x19 tells whether the
handle is good.

**Volume.** 256 takes the place of 258 in the volume V, as for all voices ([20-voices.md](20-voices.md)). A mono
stream at full volume in the middle gets 0x1FBE in VOLL and VOLR.

**0x2D and all that pauses a stream** (exports 50 and 51, 0x13, 0x16) also move its voices. After VOLL, VOLR and PITCH of
all of them `NAX` is written for each, in the order of the channels, with `sceSdSetAddr`. The first voice's `NAX`
is read, and its place within its half rounded down to a multiple of 16; every voice is put at this place in the
same half of its own buffer. So the voices of a pair or a VPK are together again. What a voice does after such a
write was not measured on a console; it is to be taken to begin the block there once more. The position (0x31) does
not move while the stream is paused. At the next look after 0x2E it is counted on from the look before the pause (see
"The bytes played"), so what was rounded off is missing from it, and at low rates it can be a little lower than before.

- This is done before the first key-on, too, while the file is still being loaded: with whatever address the voice
  has from the sound before. The key-on sets a new address, but **the last address of "Goes back" stays**. If it is
  higher than the voice's address at the first look, and the file has pieces to come (T or S > 2H), the stream ends with
  cause 0x37 in the first tick after the key-on. So it is by chance whether a stream survives a pause while it loads: it
  depends on where the voice was last. A replacement does the same. It needs only the voice's `NAX` at the pause.
- A stream that is started cued is not moved: nothing is written until 0x2E.
- `NAX` is read three times, and once more three times if no two of them that follow one another are equal. If that
  fails as well, cause 0x31 is reported and the address of the last tick is used *(read, not run)*.

**0x2F** forgets a pause. 0x1B after it, while the stream still waits for its read, writes VOLL and VOLR and can be
heard; in US it was silent if the stream had been paused.

For 0x30 the pause is not forgotten: the present file goes on being counted, and a stop never changes what 0x30
answers. After it 0x2E does nothing, so 0x30 stays at that value until the stream is gone, where in US 0x2E brings it
down.

*Stopped on the way to its start.* If a stream is stopped by any command while the piece it waits for is on its way
to the chip, the first file is still started when that transfer is done: the registers of "What the voices get" are
written for each channel, in the same order, with 0 in VOLL and VOLR, the usual PITCH, or 0 if the stream was cued.
US writes nothing. The next tick writes key-offs only, unless another transfer of the stream is still under way, as
for the second file of a short pair: then the key-on is sent, and the key-off in the first tick after that transfer.
Nothing is heard. A replacement does the same, but for the short pair: it waits for the right file's piece ("Short
stereo files" under "Defects of the original"), so it sends no key-on there. If it is stopped before that piece is in
the chip, it need not write the registers either.

**0x34** makes 3 rounds of 480 ticks, not 5, and does not break off the drive's work. After the third it prints a
message and returns. The stream whose read is not done keeps its handle, and ends when the read does.

**0x18** looks every 8 ms, not every 33, whether the streams are gone.

**No watch on the drive.** A read that is never done is not broken off after 2400 ticks: the stream or the data read
stays, 0x36 gives 0, or waits for good if it is to wait, and 0x35 never returns, as it waits for the drive to stop.
A replacement may break such a read off as US does. No check goes that far.

**The drive is not waited for.** There is no `sceCdSync` before a read. If the drive is still busy for another module
when the driver wants to read, `sceCdRead` refuses, and that is the end of the stream (cause 0x3E) or of the data read
(0x3D, with -1 in the packet if the drive reports no error). There is no second try. With cause 0x3E only the first
value, the error, is right. The original takes sector and address from the first bytes of the memory; a replacement
gives them as US does, or 0.

**Data reads.** A 0x38 that is refused (causes 0x39, 0x3A, 0x3B, 0x5E) puts its error only into the packet. Export 66
keeps the value it had, where US gives the error of the refused read. So a later read that 0x37 ends before its first
piece leaves 0 in the packet and in 66, and in US the old error.

Export 62 while one is under way gives 0 as in US, but 66 keeps the error it had and does not become
0x13. There is no cause 0x66. The next piece of a 0x38 is asked for some 9 µs later than in US, because the end of
each DMA is waited for by asking its state without a pause (`sceSifSetDma`, `sceSifDmaStat`); this is free.

### Watching the voices

The voices are looked at in every tick as "Watching the voice" says, with more reasons to end a stream. Causes 0x32
to 0x37 have **no handle** with them: all their values are 0. 0x35 ends the file; all others end the stream with its
queue, and a line is printed (free).

- *Goes back.* If a voice's address is in the half of its last change that was acted on, and lower than its *last
  address*, the stream ends with cause 0x37. The last address is that of the last look, in whichever half, or, if a
  pause came after it, the one the pause has written to NAX. So a pause itself does not count as going back. But a
  voice that was in its other half, because the voices were apart, is moved by the pause; when it then comes back to
  the half that it still counts as in, that is 0x37.

  The last address belongs to the file and not to the voice. There is none, and so no 0x37, when a file is given its
  buffers, and again for all channels of a VPK when its header has been read. From then on only looks and pauses set
  it: neither the key-on does, nor the taking over of the voices from the file before. A pause sets that of the
  present file only. So one while file 1 plays does not reach file 2, though that may be loaded. But if file 1 has
  ended and file 2 is still being loaded, as always with one buffer, file 2 is the present one, and a pause does what
  one before the first key-on does (0x2D, above). Nothing is carried over to a later file or stream in the same
  buffer.
- *Changes of halves that come too early* (10 ticks or less after the last one, see "Watching the voice") are counted
  for every voice, also for the first one and for mono. The count is not set back before the file ends, and with the
  **fifth** such tick the stream ends with cause 0x36. So a file whose half lasts less than 11 ticks, at H = 4096
  one above some 156 kHz, is cut off if it is long enough: at 162 kHz 64 ticks after the key-on, at 180 kHz 39.
- *Outside both halves.* An address counts as in half 0 from the start of half 0 up to that of half 1, so also in the
  halves 0 of other buffers that lie between them, and as in half 1 for the H bytes from there on. A tick with any
  other address is counted in the same count, and the fifth is cause 0x34, for every voice. Before that it is cause
  0x35, if the voice has been looked at in a half since the file began and is counted as having moved.
  Otherwise the voice counts as being at the start of half 0.
- *Apart.* When all voices of a stream that is not paused have been looked at without an error, the bytes they have
  moved on by since the start are compared, each as "The bytes played" counts them, as numbers from 0 to 2^32 - 1: if
  any differs from the first one's by more than 2048, the stream ends with cause 0x32. That holds for pairs and for VPKs, up to the end of the file.
- *Too far ahead.* For a voice of a pair: if the sectors read of its file, less floor(its bytes played / 2048), are
  more than H / 512 + 1, the stream ends with cause 0x33. The driver reads at most three halves ahead, which are fewer.
  But the numbers are again from 0 to 2^32 - 1. So this cause comes when the counts of both voices have fallen below 0
  together, as with changes of halves that both files make too early in the same tick: a pair at 180 kHz ends with it
  20 ticks after the key-on.

*The bytes played.* 0x31, 0x32 and the causes 0x32 and 0x33 all go by one count for each voice, in 32 bits that may
wrap. The times are made from it as in "Times", with n and the products by 1024 cut to 32 bits without a sign, too. It
is 0 at the key-on, with the address of the start as the *last look*. This is not the last address of "Goes back": **a
pause leaves it as it is**, so the count takes in whatever way the pause has moved the voice, also for a later voice that
is put at the place of the first. In every look of a tick, with a the
voice's address, but at most the end of half 1, and D the distance from its half 0 to its half 1, which is N * H, the
count grows by (a - last look), and then

- by H - D more if the last look was in half 0 and the voice now counts as in half 1;
- by H + D more if the last look was in half 1 and the voice now counts as in half 0.

The *last look* is in half 0 if it lies in the H bytes of half 0, and otherwise in half 1, so also if it lies in the
halves 0 of other buffers. The half the voice *now counts as in* is not always the one its address is in:

- it is the half of its last change that was acted on. So in a tick whose change comes too early it is the old one, and
  in the next such tick the last look is already in the new one: the count then jumps by about D, down or up, and goes
  on doing so until the change is acted on;
- when its last piece is in the chip, it is the half the address is in, and half 0 if it is outside both;
- if it is outside both before that and the tick reports nothing, a is the start of half 0, and it counts as in half 0.

US counts in the same way, and is asked to do better ("Position after a very short piece"). Here a replacement keeps
the count as it is, because cause 0x32 comes from it: a voice whose change comes too early is D or more apart from the
first one at once. The count can fall below 0 and is then a number near 2^32, which is apart from any other: so a later
voice that is outside both halves in its first tick is taken for the start of half 0, 48 bytes or more in front of
where it began, and the stream ends with 0x32 in this tick. This rule was compared with the original in every tick of
32 runs with 1 to 4 buffers, 13 of them with pauses, single files, pairs and VPKs: all counts and all ticks of 0x32
were the same.

*The last piece.* As in US the halves of a voice are not looked at any more when its last piece is in the chip,
only its envelope and whether it is outside. If all of the file was in the chip at the start (T or S <= 2H), the
voice has never been looked at in a half: outside is then cause 0x34, with the fifth tick.

In numbers, for files of 60000 bytes with a mark (flag 3) in a block that the driver does not write, H = 4096, 48000
Hz, in ticks after the key-on, four buffers:

| The mark is in | mono | the right file of a pair |
|---|---|---|
| block 10 of the second piece | 0x36, 42 | 0x32, 38 |
| block 60 of the second piece | plays on | 0x32, 45 |
| block 60 of the third piece | plays on | 0x32, 81 |
| block 128 of the fourth piece | plays on | plays on |

In the second channel of a VPK: block 40 of the third piece 0x32 after 77 ticks, block 128 of the fourth 0x37 after
507.

### Files without an end

The files of "Sizes that are not a multiple of 16" and the file of one block that never end in US can end here, as
the voice's way through the chip's memory is one of the errors above:

- one that is all in the chip when it starts ends with cause 0x34 in the fifth tick in which it is outside its buffer.
  **A file of one block** goes to half 1 at once, by its flags, and from there on behind it: with H = 4096 and 48000 Hz
  it ends 41 ticks after the key-on, with any number of buffers. So it does end here, and a replacement does the same,
  not what "Defects" asks for the later versions;
- any other such file first goes through half 0, and through the halves 0 of the buffers that follow, up to half 1 of
  its own: with memory without marks it ends after 76 ticks with one buffer, after 183 with four. That is not checked,
  as the memory is not set by anybody;
- a VPK of one channel whose voice leaves half 1 does not go on, but ends in the same way;
- a VPK whose later channel is taken back by an old mark ends with 0x37 or 0x32;
- a longer mono file whose last half repeats itself plays on until it is stopped, as in US.

### Closing during a data read (defect)

0x35 and the shutdown do not wait for a data read. They take the callback off the drive, so the read is never
followed up: the status packet is not written, and the main processor waits for good. And when streaming is set up
again, the driver still takes the data read for unfinished: **no read is started any more**, streams never load,
0x38 is refused with 0x13 (cause 0x3B), 0x36 gives 0. Only loading the module anew helps. A replacement waits for the
data read first, as US does. Scenarios close streaming only when no data read is under way.
After 0x37 a read that only waits is not lost: the streams that 0x35 stops bring its end. A replacement that waits
first gives the packet at the end of the drive's present read; both are right.

0x35 prints nothing.

### Defects

Of "Defects of the original" those of loops cannot occur. The others are the same, and as little to be copied. "Short
stereo files" is one of them: with a pair of T <= H the original keys both voices on when the left piece is in the
chip, before the right one is even read, and the right voice plays what half 0 of its buffer held. A replacement keys
both on when both pieces are there, as 2.9.13 does.

## 2.9.5

Between US and PAL. The parts of this page and of "PAL" that are not named here are as in US.

- **0x2C still has 7 words**, with the flags in word 6, and export 49 its 9 arguments. There is no tag.
- **New flags**, as in PAL: 8 (do not load queued files ahead), 0x10 (only behind a stream that plays), 0x20 (a mono
  file on two voices, with cause 0x6A for a VPK), and 4 for queued files too. The flags 0x40, 0x800, 0x1000 and
  0x2000 do not exist: there are no files in memory and no own volumes.
- **0x37** as in PAL: the piece that was being read is not sent to the main processor, and the defect with the
  endless read is gone.
- **0x38** refused because a data read is under way: the packet gets the word 1, as in PAL.
- **0x35** prints one line, when it has ended, and none if streaming was not set up.
- As in US: 0x20 does nothing, 0x1B keeps the pan as it is given, a signal of the drive that belongs to no read may
  report cause 0x40, and 0x2B, 0x62 and 0x63 are not there. The two defects that come with files in the IOP's memory
  cannot happen. A meeting like that of the first "defect only seen in PAL" was not seen *(read, not run)*.

## PAL

The parts of this page that are not named here are the same. New are:

**0x2C has 8 words.** Word 6 is a *tag* (8 bits), a number the game gives to a file; the flags are word 7.
Export 49 has the tag as its 9th argument and the flags as its 10th.

| Flag | Meaning |
|---|---|
| 1, 2, 4 | as in US; 4 now works for queued files too |
| 8 | do not load queued files ahead: the next one takes buffers and is read only when the present one has ended. Holds for the whole stream; also given by a queued file, and never taken back |
| 0x10 | if word 5 is not 0 and not the handle of a stream that plays, do nothing and return 0 (0xFFFFFFFF also reports cause 0x64). Without the flag a new stream starts, as in US. With word 5 = 0 the flag has no effect: a new stream starts |
| 0x20 | play a mono file on two voices, see below. Only for a new stream with word 1 = 0 |
| 0x40 | this file has its own volume and pan, see below |
| 0x800 | the file is in IOP memory: words 0 and 1 are byte addresses |
| 0x1000 | a disc file whose read errors are not looked at, except a callback with a wrong reason |
| 0x2000 | the file is in the main processor's memory: words 0 and 1 are byte addresses |

- **Files in memory** play as those from the disc, in the same pieces and with the same queue, without the
  drive. Their turn comes in the queue like that of a disc read, so they wait while the drive is at a read,
  also at a piece of a data read; then all that can be loaded is loaded at once, before the next piece of
  data. Of the header 2048 bytes are fetched (4096 if the offset is over 2000), and of the last piece just the
  bytes that hold data. A sector counts as 2048 bytes from the address. From IOP memory a file without a loop
  is sent to the chip directly from where it is: the driver changes loop flags in it and puts the bytes back
  after the transfer (the first 80 and the last 32 bytes of each piece; the last 32 are not always put back,
  because the size of another piece is looked at). With flag 4, VAG pieces are copied first. From the main
  processor's memory they are fetched with `sceSifGetOtherData`; if that fails the stream ends (cause 0x6E).
  *Queued files are read from where the present one comes from*; their own flags 0x800 to 0x2000 are ignored.
- **A VPK from the main processor's memory holds up commands.** When its header has arrived, the driver
  fetches the first piece (all channels, H bytes each) without giving up the locks on the tick and the voices.
  Commands that need them, as 0x15, 0x18, 0x1B and 0x2F do, wait until that DMA has ended, 0.18 ms for two
  channels with H = 4096. Later pieces, VAGs, and files from the disc or IOP memory do not do this. A new
  driver need not wait.
- **Two voices** (0x20): the file's voice gets the pan of the stream + 270, and a second voice plays the same
  data with the left and right volumes exchanged, in all commands. At the start the second voice's registers
  are written first, later the file's own voice's. A VPK gives the second voice up (cause 0x6A). If there is
  no second voice, one plays alone with the stream's own pan.
- **Own volume and pan** (0x40): the volume and pan words count for a queued file, and are set when it starts.
  The first use of the flag in a stream makes this so for all its later files: one queued without the flag
  then gets volume -1 and pan -1, practically silence. So give it to all or none.

**New commands:**

| Command | Export | Words | What |
|---|---|---|---|
| 0x2B | 120 | - | cause 0x6C, result 0: something not built in |
| 0x62 | 121 | volume channel (0 to 15), first, last | the stream buffers (from 0, s16) that streams on this volume channel may use. 0x2A resets all to 0 to N-1. A VPK's run of buffers does not keep to it |
| 0x63 | 122 | handle, tag, volume, pan | volume and pan by tag, see below |

0x63, for a VPK: the tag is a part (0 to 15) of the header, and its volume becomes floor(volume * 127 / 1024),
low 8 bits, at once; the pan is ignored. For a stream with flag 0x40: volume and pan are set, by the rules of
0x1B, for each of its files whose tag matches: the one that plays, the one loaded and those in the list. A tag
of -1 matches all. For other streams it does nothing. No result.

**0x20, the pitch modifier, works on streams.** With m the modifier (1/128 of a semitone) and P the pitch of
the file: let k = floor(|m| / 128) and f = |m| mod 128.

- m > 0: P becomes floor(P * 69432 / 65536), k times over. Then P becomes P + floor((U - P) * f / 128), with U
  = floor(P * 69432 / 65536).
- m < 0: P becomes floor(P * 65536 / 69432), k times over. Then P becomes P - floor((P - L) * f / 128), with L
  = floor(P * 65536 / 69432).

The products are 32 bits unsigned and wrap: P * 69432 does so from P = 61859 on. The result is cut to 16 bits,
not limited. It is written at once, or if the stream is paused, when it goes on. A new stream starts with 0.

**Changed:**

- The pan of 0x1B is brought to 0 to 359 when it is set.
- 0x20 can make a stream so fast that all its changes of halves come too early ("The same without a loop", under
  "Defects of the original"): a pair or a VPK of 48000 Hz ends with 0x36 after 85 ticks with a bend of 2700, after 39
  with 3000.
- 0x37: the piece that was being read is not sent to the main processor any more, and the defect with the
  endless read is gone (the one after cause 0x42 is not).
- 0x38 refused because a data read is under way: the packet gets the word 1, not 0, at +0, and that is sent
  before the error 0x13. The main processor goes on waiting until the running read ends.
- 0x35 prints nothing, and other messages are printed only when messages are switched on
  ([10-module.md](10-module.md)).
- A signal of the drive that belongs to no read is ignored, but see "Another module at the drive"; US asks
  the drive for its error and may report cause 0x40.

**A defect only seen in PAL.** All streams, and with them all data reads, can stop for good when another part
of the driver takes a transfer channel of the sound chip. Seen with 0x3B, the ring, sent directly after a
stereo pair from IOP memory (flag 0x800, T > H) was started:

- both channels are sending pieces of streams, and at least one more piece waits to be sent;
- 0x3B waits for a channel without sleeping, so that the threads of the streams do not run until both
  transfers are done;
- the ring takes channel 0. The thread that starts the transfers then finds a piece waiting and channel 1 done
  but not yet followed up, and goes round without sleeping. The other three threads have lower priority and
  never run again.

If the ring is opened before the stream, or a tick or more after its start, all is well; so it is with files
from the disc and from the main processor's memory, where the third piece comes later. The same meeting with a
bank load or reverb as the one that takes the channel, and in US, looks possible but was not seen *(read, not
run)*.

While it lasts, commands still work, but streams do not start or end, 0x38 is taken and never answered (0x36
with a wait would then not return *(read, not run)*), and 0x34 gives up after its 10 seconds. Closing the ring
(0x3C) sets the streams going again. A new driver must not have this: a channel is free for the next piece as
soon as its transfer is done, whoever had it.

**A second one: loop flags in the wrong memory.** For a file played directly from IOP memory (flag 0x800,
without 4) the driver notes in the stream buffer where each piece lies. The note is cleared when a buffer is
given to a VAG, or takes in the header of a VPK, but not when it becomes one of the other channels of a VPK.
If such a buffer last played a file from IOP memory, a VAG or a VPK, then for a VPK from the disc, also one that
was queued before that file and gets its buffers after it:

- the loop flags of all that channel's pieces are written to where the old file had its last piece for the
  same half, although that memory may long have another use: three bytes per piece, in block 0 (6), block 1
  (2) and the last block (3);
- the pieces sent to the chip keep the flags they have in the file, so that this channel's voice does not loop
  at the end of the buffer.

It lasts until the buffer is used for something else or streaming is set up again. Nothing relies on it. A new
driver must set the flags in every piece it sends, and must not write to a file's memory after the file has
ended. This is so in every version from PAL to 3.1.7.

**A third, from the same note: 0x35 frees the wrong memory.** The driver has the address of all stream
buffers in the IOP (N * 2H bytes, one block) only in the first buffer, in the place where the note is kept.
If that buffer last played a file directly from IOP memory, 0x35, and so the module's shutdown, frees the
noted address instead, however long the stream has ended:

- the N * 2H bytes are never given back, again with each 0x2A and 0x35 that goes like this;
- if the file starts at the beginning of a block of the IOP's memory and the last piece noted for the first
  half is the file's first one, the game's block is freed, although the game still uses it. That is so for
  files of up to 2H, header included, and for longer ones stopped before the third piece is read.

It does not happen if the first buffer got another file later that is not of this kind, or with flag 4 for a
VAG. A new driver must free its own blocks and nothing else.

## 2.9.13

This version stands between PAL and 3.1.3. Its volumes, its queues and its data reads are PAL's; the way it
watches a file and ends it is mostly that of 3.1.3. The section "3.1.3" below gives all differences from PAL, so
this one says which of them hold here, by the names of its parts; what is not named is as in PAL. The checks are
the scenarios of `sc_streams.py` and `sc_streams3.py` that name the version, and `sc_streams13.py`.

**As in 3.1.3:**

- *Voices and registers.* LSAX = 0x5000 at the start; half 1's address only if there is a second half, and when
  it comes, and that it is written when a new piece has been sent, but once for each voice, also of a VPK; ADSR1 =
  0x080F; a VPK is played from its first byte; VOLL, VOLR and PITCH = 0 before the key-off of a stream that is
  stopped or fails.
- *While the first file does not play yet*: all of that paragraph.
- *0x63 for a VPK* also does what 0x1B does with volume and pan kept. So the stream's volume is limited to 127,
  as it is by 0x1B with 0x7FFFFFFF. The part's volume is a signed byte. But its pan is not set, see below.
- *The own volume of a file* (flag 0x40) is the signed low byte.
- *Ends*: a pair with T <= H starts when both sides are in the chip; a pair with T <= H on the left and T > H on
  the right; the end after 121 ticks of a file of which 32 bytes or less have been played, with its queue, its
  count for loops, and that a VPK of up to two halves plays 121 times with flag 4; the last piece of 16 bytes in
  a VPK; no 0x35 for a voice that has never been looked at.
- *Marks in the data*, but for all that is said of cause 0x37, see below. The rule of 0x36 is the same.
- *The position in detail*, with 0x31 and 0x32.
- *Queues*: "A round of a VPK while other reads wait", with the voice as the value of 0x49. "A short pair that
  is loaded ahead", with one difference, see below. A pair behind a pair needs two free places in the list. The
  second voice of a stream with flag 0x20 is given back when it gets a VPK. 0x30 of a cued file. A stream that
  has ended while a piece is read. "A read for the next file that outlasts its stream". "Volume and pan stay in
  a buffer", all of it, with the count of ticks. "A file that is no stream" (cause 0x45): 0x4F gives 0 from the
  report on.
- *Who does what, and when*, with "Many pieces at once" as in 3.1.3 and "A piece that is put on the list twice".
  *Others that want a channel*: a bank load sleeps 33,000 µs between two tries here. 0x3B and the command that
  sets a reverb type try again and again without sleeping, as in PAL.

**As in PAL**, though 3.1.3 differs:

- There are no files from a ring: the flags 0x4000, 0x8000 and 0x10000 are not looked at. Nor are there a search
  for files (0x69) and exports 126 and 127.
- *Volumes* are made and squared as in PAL: 1024 with pan 0 gives 0x1FFE. A voice that is taken is not cleared.
  0x1B, and a pan ramp, do not end a volume ramp. 0x63 does not set the pan of a part.
- *Volume ramps* (0x22): the goal goes by the volume the stream was started with, so that a stream started with
  300 comes to 3 with the goal 100. A stop does not end the ramp ("Pausing, stopping, changing"). After the steps
  that come in between, VOLL and VOLR are written with 0 once more, with PITCH, before the key-off.
- *Queues with a VPK* follow PAL: a VAG behind a VPK plays on the VPK's voices, and a single file behind a VPK
  of two channels is the case "One file behind a pair". With flag 0x40, too, the values of a queued file are
  PAL's. A VPK's buffers may lie outside the range that 0x62 has set.
- Voices that die away can be taken at once.
- *Data reads*: the last piece is read in whole pieces, a read that 0x37 has broken off leaves the error 0, and
  the packet is sent before the waiting thread goes on. 0x35 waits for a data read under way, and export 62 with
  0 sectors, while streaming is set up, reads nothing; both are so in every version.
- *Loops started again after 0x35* go wrong as before.

**Only here:**

- *There is no cause 0x37.* If a voice goes back within its half, the file goes on. A mark that takes it back
  has it play the half once more. A VPK with S of 16 to 48 bytes and two channels or more ends after 121 ticks,
  without a cause, as with one channel.
- *Cause 0x35* has the voice's address as its second value, but it ends only the file, as in PAL, and the next
  one has its turn. If the address can not be read twice the same, some lines are printed *(read, not run)*.
- *A short pair that is loaded ahead* while the voices are in half 0 with pieces to come: there is no 0x37, but
  the present pair does not go on either. No more pieces are sent, and the two halves in the chip are played
  round and round until the stream is stopped. A replacement has to do the same.
- *A piece that waits for a bank load*, and one that was lost by being put on the list twice: the voice plays
  the old half again, and the stream does not end for it.

***Defect: a VPK that finds no voices hangs the driver.*** That is a VPK when all voices its channel may use are
taken by sounds that do not give way, and every VPK that is *loaded ahead* behind a VAG or a VPK, since it has no
first voice yet. When its header has been read, a line is printed, and the thread stands still with the tick and
the voice lock held: no tick is run any more, and every command that needs either does not return. *A
replacement must not do this.* It ends the stream with cause 0x7A, and the number of channels as the value, mutes
and frees what the stream has, and goes on, as 3.1.3 does behind a VAG. No check expects it. A VPK that is not
loaded ahead (flag 8) plays well in its turn, behind a VAG and behind a VPK. Behind a VPK the present file's
voices from the second channel on are lost, see "VPK voices".

*The game.* Both editions of *Going Commando* have only VAGs on the disc, 1,471 and 1,604 different ones, with
44,100 or 44,056 Hz and whole blocks.

## 3.0.0

The differences from 2.9.13; what is not named here is as in "2.9.13", so partly as in PAL and partly as "3.1.3" describes it.
The checks are the scenarios of `sc_streams.py`, `sc_streams3.py` and `sc_streams13.py` that name the version, and
`sc_streams30.py`. No command or export has been removed; 0x69 and the exports 126 and 127 do not exist yet.

**Files from a ring** are new, in a first form. Flag 0x4000 of 0x2C means that the file comes from a ring in the main processor's
memory, and words 0 and 1 are the addresses of control blocks there. All that "Files from a ring" under 3.1.3 says of this flag
holds: the block, its places, what is taken and when, pairs, queues, VPKs and loops. But:

- The flags 0x8000 and 0x10000 are not looked at. Without 0x4000 such a file comes from the disc.
- So there are no functions and no semaphore. The words from 0x10 on mean nothing: the driver fetches them with the block and
  writes zeros back.
- What is passed over, up to a multiple of H and a VPK's sector with the header, shows in the block only when the next piece has
  been taken, and never in the word at 0x0C.
- *Errors.* If the block cannot be fetched: cause 0x72, then 0x6E when the header's turn comes, and the stream ends. If a part of
  the ring cannot be fetched: cause 0x6E, and the stream ends; the block then says what had been taken before. Neither has a value.
- *Defect, as under 3.1.3:* a VPK whose run of buffers does not begin with the one of its header forgets the ring *(read, not
  run)*. A replacement must not do this.

**As in 3.1.3:** when a voice is taken, VOLL, VOLR and the voice's bit in NON are written with 0 at once. That is with 0x2C, and
when a VPK's header or a queued file is read.

**As in PAL**, where 2.9.13 is as 3.1.3 already:

- *A VPK is played from 48 bytes behind the beginning of its buffers*: SSA is the beginning of half 0 + 0x30 for each channel. All
  else follows from that. 0x31 goes as before. A VPK that is stopped with 0x36 gets it a tick earlier than with the rule
  under "Marks in the data" from its first byte: after 117 ticks in place of 118 in the scenarios with marks, and with the bends of
  3000 and 2700 of 0x20 after 39 and 85, as a pair. And a voice of a later channel that is outside its buffer from its key-on has
  been "looked at" before, so that cause 0x35 comes in the second tick, not 0x34 in the ninth.
- *LSAX after the start* is written in the first tick in which the file plays and is not paused; the tick of the key-on does not
  count. So it comes one tick after the key-on, as in 2.9.13, but of a file that was cued already in the first tick after 0x2E.
- *A cued file and 0x30:* 0x2E takes it off the count at once, not in the next tick.
- *While the first file does not play yet*, 0x1B and the steps of 0x22 write VOLL and VOLR, with the values that "Pausing,
  stopping, changing" gives: 0, or what follows from the file that was in the buffer before. 0x2F writes them with 0, and
  0x20 PITCH with 0. 0x2E and 0x63 write nothing.
- *There is no end after 121 ticks.* The envelope is looked at from the second tick on, however little has been played. So a VAG with
  32 bytes of data or more, or a VPK with S of 80 or more, ends as soon as it is played, and its queue goes on. A VPK with two
  channels and S of 16 to 48 bytes ends 36 ticks after its key-on, without a cause (H = 4096, 48000 Hz). A VPK that fits in its
  halves loops with flag 4 for ever, not 121 times. No count of ticks stays in a buffer; the volume and pan of flag 0x40 do, as
  in 2.9.13.
- *Defect: files that never end.* A VAG with 16 bytes of data, a VPK with one channel and S of 16 to 64 bytes and one with two
  channels and S of 64 play on until they are stopped, partly through memory that is not theirs. That is "A file of one
  block" under "Defects of the original", and holds for a replacement here too: it ends such a file at once, as one of 32 bytes,
  and its queue goes on. No check expects anything.

**Only here:**

- *A piece that waits for a bank load* goes as soon as the bank's transfer is done: the driver follows up on the end of that transfer
  as on one of its own, and starts what waits. The other cases under "A piece that waits for a bank load" remain, export 88 and
  the ring: a piece waits until such a channel is given back with export 89, or something else of the streams happens.
- *Others that want a channel:* a bank load, 0x3B and the command that sets a reverb type all try again and again without sleeping.

As in 2.9.13, not as in 3.1.3, are the volumes and their ramps, 0x63 for a part's pan, the queues with a VPK, data reads, that there
is no cause 0x37 and what happens in its place, and that 0x35 ends only the file. ***The defect that a VPK without voices hangs
the driver is there too***, and what a replacement does is the same: cause 0x7A and the end of the stream.

*The game.* The disc of *Jak II* has 18,530 different VAGs, all of whole blocks and all but 48 with
44,100 Hz, and no VPK.

## 3.0.1

**This build has no streams.** Nothing of this page is there but what follows. It loads banks without the threads and
the queue of streams ([40-banks.md](40-banks.md)), and does not use the drive but for that.

The commands are still there and do nothing, whatever their words:

| Command | Result |
|---|---|
| 0x2A | 0, so streaming cannot be set up; no cause is reported |
| 0x2B | 0, with cause 0x6C and four values of 0 |
| 0x2C, 0x30, 0x31, 0x32, 0x33 | 0 |
| 0x4F | 0, not -1 |
| 0x36 | 0 for word 0 and for any other, at once: the drive never counts as idle |
| 0x37 | 0, not 1, and the drive's work is not broken off |
| 0x2D, 0x2E, 0x2F, 0x34, 0x35, 0x62, 0x63 | none |
| 0x38 | none. **The status packet is not written**, so a main processor that waits for it waits for ever |

The exported functions are there as well. 48, 49, 53, 58, 59, 60, 99 and 120 return 0 and do nothing; 50, 51, 52, 54, 55, 56,
57, 121 and 122 do nothing. **61 to 66** return 0 and print one line, that the function is not in this
build. The text is free. So 62 does not read, 64 says that no read is under way, and 65 does not call
`sceCdBreak`. The commands 0x36 to 0x38 print nothing.

No sound is of type 4, so no handle of one is ever good.

**Exports 88 and 89** give out the transfer channels of the sound chip as before: 88 returns channel 0, then 1, then -1,
and takes the channel's interrupt handler off; 89 gives one back, without waking anybody.

A new driver leaves the whole of streams out here and answers as above.

## 3.1.3

This section gives the differences from PAL; which of them 2.9.13 has already is said there. What is not named
here is as in PAL, flags and new commands of PAL included. No command or export of this page has been removed. The checks are in `tests/conformance/sc_streams3.py`; those in `sc_streams.py` hold too, but
for the queue of pairs. What is not marked was run on the originals of 3.1.3 and 3.1.7. Where the original does
something wrong, the text says whether a replacement has to do the same; what it must not do has no check.

New are:

| Command | Export | Words | Result | What |
|---|---|---|---|---|
| 0x69 | 127 | address, path (bytes, ends with 0) | 1 or 0 | find a file of the disc, see "Finding a file" |

| Flag of 0x2C | Meaning |
|---|---|
| 0x4000 | the file comes from a ring in the main processor's memory: words 0 and 1 are addresses of control blocks there. 3.0.0 has this one |
| 0x8000 | the same, but the ring is in IOP memory, and only the control block in the main processor's |
| 0x10000 | ring and control block are in IOP memory |

### Files from a ring

A program can hand over a file piece by piece: it writes the file into a ring in memory, and the driver takes
from there what it would otherwise read from the disc. This is how both games play all their music and speech:
they read the disc themselves and use none of the driver's disc reads.

The *control block* has these words. A pair has two blocks and two rings, a VPK one.

| Offset | Contents | Who writes it |
|---|---|---|
| 0x00 | size of the ring in bytes | the program, before the start |
| 0x04 | address of the ring | the same |
| 0x08 | address of the next byte the driver will take | the program before the start; then the driver, each time |
| 0x0C | bytes the driver has taken since the start | the driver, each time; it begins with 0, whatever is there |
| 0x10 | function to call before bytes are taken, or 0 | the program; only looked at with flag 0x10000 |
| 0x14 | function to call after bytes have been taken, or 0 | the same |
| 0x18 | semaphore to signal after bytes have been taken, or -1 for none | the same |

The first three words are read once, when the file is given its buffers. For a queued file that is later than
the command. The word at 0x0C keeps what the program has put there until the first bytes have been taken.

**Places.** With flag 0x10000 the block must be at a multiple of 4, as any words on the IOP; the ring, its size
and the third word may be odd. With 0x4000 and 0x8000 the block must be at a multiple of 16: other places cannot
be sent to. Let it have 64 bytes at a multiple of 64 to itself, since the driver overwrites all of them behind
the main processor's data cache. With 0x4000 the ring, its size and the third word must be multiples of 16 as
well, and so all pieces are, but for the last one: the driver passes places and sizes to `sceSifGetOtherData` as
they are, and that copies units of 16 bytes *(read, not run: the simulator copies from any place)*. A
replacement need not make up for other places.

**What is taken.** The file begins with its header (VAG or VPK, at the offset given in 0x2C) at the address in
the block's third word. The driver first copies 2048 bytes from there (4096 if the offset is over 2000) to look
at the header; these do not count as taken. Then it takes the same pieces as from the disc, header included: H
bytes each, of the last one only the bytes up to the end of the data. A VPK's pieces are n * H bytes, the last
one too. At the end of the ring it goes on at its beginning. The size of the ring need not be a multiple of H.

At the start up to four pieces of each file are taken at once, two for the chip and two that wait. After that
one is taken each time a half has been played. The driver does not know how much has been written, and takes
what is in the ring: the program must keep ahead, by comparing its own count with the word at 0x0C.

**Each time bytes are taken**, in this order:

1. The function at 0x10 is called with (address of the block, handle, number of bytes). This happens before the
   look at the header as well, with 2048 or 4096.
2. The bytes are copied into the driver's buffer.
3. The words at 0x08 and 0x0C are written.
4. The semaphore is signalled, then the function at 0x14 is called with the same three arguments. Neither
   happens after the look at the header.

The functions run in one of the driver's threads with the tick held off, so they have to be short *(read, not
run)*. If one returns anything but 0, the stream ends (cause 0x7D with the result). For a negative result of the
function at 0x10 the cause is reported twice.

With flags 0x4000 and 0x8000 the driver fetches 64 bytes from the address of the block at the start, and after
each piece it sends 64 bytes back: the four words, then 48 bytes of zeros. So nothing else may be in these 64
bytes. It waits for this DMA to end before it goes on *(read, not run)*. Functions and semaphore are not used.

Nothing is read from the disc, but the turn of a piece comes in the queue like that of a disc read (see "Files
in memory" under PAL). Give only one of the flags for the source. As with other files in memory, a queued file
comes from the same kind of source as the present one, whatever its own flags say; its words 0 and 1 are
addresses of control blocks.

**A VPK's header** must be at a multiple of H from the beginning of the ring. After the look at it the driver
goes on to the next such multiple (nowhere, if it is at one) and 2048 bytes further. These bytes are passed
over, see below.

**Loops** (flag 4) from a ring: after the last piece the driver goes on to the next multiple of H from the
beginning of the ring. It passes over the bytes in between. There the file must stand again from the beginning
of its header, so the program writes it again and again, each time at a multiple of H. The seam is then made as
for the disc, and a VPK's sector with the header is passed over at each round.

*A VAG with T <= H* loops within its half: it is taken once, and nothing after that, not even the bytes up to
the next multiple of H. The same goes for a pair. A VPK is taken again at each round, also if S <= H.

*Bytes that are passed over* move the address at 0x08, but are not added to the word at 0x0C, which counts only
the bytes of the pieces. The semaphore is signalled and the function at 0x14 is called with their number, the
one at 0x10 is not called. A block in the main processor's memory is not sent after them: the new address gets
there with the next piece. So with a loop, or a VPK, a program must go by the address at 0x08, or add these
bytes itself.

*When.* A VAG's bytes up to the next multiple of H are passed over at once after its last piece. If there are
none, nothing is called or signalled. For a VPK they are passed over when the next round is read, that is when
its voices have ended, together with the 2048 bytes of the header: one call for both. That is in the tick in
which the voices end, though the drive may be busy; the first piece of the round is taken when its turn comes.

**What the games do.** *Sly 2* sets up 10 buffers of 0x2000 bytes and none for 0x38 (export 48 with 10, 0x2000,
0, 0), and gives volume channel 0 the buffers 0 to 3, channel 1 buffers 4 to 8 and channel 2 buffer 9 (export
121). Every channel of a VPK on the disc becomes a VAG in a ring of 0xC000 bytes; two neighboring channels of
the same part are started as a pair. Flag 0x10000 is always given, no functions and no semaphore. For music that
loops the header tells of 0x7FFFFFFF bytes, and the game goes on writing from the loop's start. The exports used
on these streams are 25, 27, 28, 29, 32, 49, 99 and 126.

### Voices and registers

- When a voice is taken, VOLL, VOLR and the voice's bit in NON are written with 0 at once
  ([20-voices.md](20-voices.md)). That is with 0x2C, and when a VPK's header or a queued file is read.
- At the start LSAX is written with 0x5000, a place below the driver's sound memory, between PITCH and SSA. The
  address of half 1 follows as before, but only if the file has a second half: T > H, for a VPK S > H.
- ADSR1 is 0x080F: an attack of some samples in place of none.
- **A VPK is played from its first byte.** SSA is the beginning of half 0; the 48 bytes that were passed over
  before are heard.
- When a stream ends because it was stopped or for an error, VOLL, VOLR and PITCH of its voices are written with
  0 just before the key-off, also those of voices a queued file has been given. When a file ends by itself they
  are not.
- The volume: each of the three volumes is squared by itself, and the product is not. With q(x) = floor(x * x /
  127): V = floor(floor(258 * q(v) * q(c) / 127) * q(p) / 127). It is not limited, so that a volume over 1024
  overflows: do not send any, but a replacement has to do the same. The pan and the volume channel follow as on
  [20-voices.md](20-voices.md). Examples with a VAG, volume channel at 1024: volume 1024, pan 0 gives 0x2D40,
  0x2D40; volume 512, pan 90 gives 0, 0x0F9F.
- A second voice (flag 0x20), pause, continue and the pitch modifier are as in PAL.
- After the start LSAX is written once for each voice, when the driver first watches it. The first tick in which
  the file plays and is not paused is left out, and it comes in the one after. The tick of the key-on counts as
  the first, so that LSAX normally comes one tick after the key-on. A file that was cued is keyed on while
  paused, and gets it in the second tick after 0x2E.
- When a new piece has been sent, LSAX is written once for each voice of a VAG or a pair, and twice in a row
  with the same value for each voice of a VPK.

**While the first file does not play yet**, 0x1B, 0x20, 0x22, 0x2E, 0x2F and 0x63 write nothing to the voices.
0x09 on its volume channel writes VOLL and VOLR with what the voice remembers of the sound before (0, 0 if there was
none), unless the stream is cued or paused, and 0x2D VOLL, VOLR and PITCH with 0. When a stream that
was stopped so early ends, its voices are muted and keyed off like others.

**0x1B and export 54** with a volume of 0 or more, 0x7FFFFFFF included, end a volume ramp (0x22) of the stream.
With a negative one the ramp goes on from the new volume. The goal of a volume ramp (0x22) is min(floor(volume *
127 / 1024), 127), whatever volume the stream was started with; in PAL it depends on that. 0x2F, 0x34 and 0x15
end a ramp at once. A volume that is kept (0x7FFFFFFF) is limited to 127 as well, so that a stream started over
1024 becomes as loud as 1024. (In 3.1.3 a side whose value has overflowed into the sign bit of VOLL or VOLR,
0x4000, keeps that sign through later commands: 0x4001 in place of 0x3FFF, as loud.) Each step of a pan ramp
(0x23, or export 126) ends a volume ramp as well. If both run, whichever was started first, the volume takes one
step and then stays where it is, while the pan goes on to its end.

**0x63 for a VPK** now sets the pan of the part too. It is added to those of the stream and the channel, as it
is given: -1 and -2 have no meaning of their own here. All parts start with 127 and 0. The volume floor(volume *
127 / 1024) is kept as a signed byte and squared, so over 1024 it becomes small again; 2000 is silent. On a VPK
the command also does what 0x1B does with volume and pan kept: a volume ramp ends, the stream's volume is
limited to 127, and VOLL and VOLR of all its voices are written.

**The own volume of a file** (flag 0x40) is floor(volume * 127 / 1024) of the whole number, 16 bits without a
sign in the word of 0x2C, 32 bits with a sign in export 49, of which the low 8 bits are kept, with a sign. So
1100 gives -120 and sounds like 120, 2000 gives -8, which is silent. A replacement has to do the same.

**Export 126** (handle, mask, volume, pan, pitch modifier, pitch bend) sets several values of any sound at once.
On a stream, by the bits of the mask: 1 the volume and 2 the pan, both as with 0x1B; 4 the pan by a ramp of 30
ticks, and then bit 2 is not looked at; 8 the pitch modifier; 16 has no effect. The result is the handle, or 0
for a stale one.

### Ends

- **A pair that fits in one half** (T <= H) starts when the pieces of both files are in the chip, so that both
  sides are right from the beginning. A longer pair goes by the left file only, as before.
- *A pair with T <= H on the left and T > H on the right.* The size is that of the left header for both, so this
  takes a larger offset on the right. The pair starts as one that fits in one half, with the first piece of each file
  in the chip. The right file's second piece is read then, as soon as the drive is free, but it is not sent. The right
  voice gets LSAX for half 1 one tick after the key-on and goes on into half 1, where it plays what was there before.
  In the tick that acts on this change the second piece is sent, into half 0, and LSAX of the right voice becomes half
  0. The end of the left file ends the pair. A replacement has to do the same. So it is in PAL too. The other way
  round all is well.
- The envelope is only looked at when more than 32 bytes have been counted as played. Until then the driver
  counts ticks once the last piece is in the chip, and after 120 it prints a line, in every setting of the
  messages, and ends the stream. So a file with 16 to 48 bytes of data ends 121 ticks after its key-on, together
  with what is queued. A file with 0 bytes never ends, and its voice runs on through the chip's memory; a new
  driver must end it at once.
- The ticks need not be in a row, and *b* goes back at each round of a loop within one half. So such a loop is not
  endless: each look that finds it in the first two blocks counts, and with the 121st it ends. A loop of 3200 samples at
  48000 Hz was gone after 49.8 s. A replacement has to do the same.
- *Loops of a VPK.* These ticks are not counted anew at each round, and each round of a VPK with S <= 2H, whose
  pieces are all in the chip when it starts, adds one. So with flag 4 such a VPK plays 121 times, and then the
  stream ends in the same way. A replacement has to do the same. With S > 2H the loop goes on.
- A VPK with S of 16 to 48 bytes and two channels or more ends within 10 ticks, with cause 0x37: the voices of
  the channels after the first may not go back within a half (see below) even when all pieces are in the chip.
  With one channel it ends after 121 ticks, as a VAG does. A replacement has to do the same.
- *0x37 for a longer VPK.* In random runs a VPK ends with 0x37 now and then, always at the same tick. A later channel's
  voice has got ahead of the first one's and reaches its end first; then its address goes back while the first voice
  still sounds. It gets ahead at a mark ("Marks in the data"), and marks there are where the data are not the file's: a
  ring that the program had not filled yet when the driver took the piece, where the old bytes or the header still
  stand, or a file with flag 0x40000 read beyond its end. It is what "Marks in the data" says, nothing more, and a
  replacement has to do the same.
- *A last piece of 16 bytes in a VPK.* The block is moved to place 1 for the first channel only. For the others
  it stays in place 0 and gets flag 1, so that it is heard, and nothing else in the piece is changed. A
  replacement has to do the same.
- If a voice's address is outside both halves, the whole stream ends, not only the file: cause 0x35 now has the
  address as its second value. "Outside" is below the start of its half 0, or at or past the end of its half 1.
  All that lies between the starts of its two halves counts as half 0, though there lie halves 0 of other stream
  buffers as well: the chip's memory holds the halves 0 of all buffers, then the halves 1 of all. This holds for
  every channel, and in PAL too.
- *There is no 0x35* for a voice that has played nothing yet (*b* = 0 in "The position in detail"), nor for one
  that has never been looked at while pieces of its file were still to come. The latter are the files that are
  all in the chip before their first look: those that fit in one half, looped or not, and some of up to two
  halves. The voice then counts as being in half 0 and plays on. It can get there when the voices are started
  again ("A short pair that is loaded ahead"): LSAX is 0x5000 by then, and if the old sound comes to its end
  before the new key-on, it goes there. For the right voice of a pair and a VPK's channels after the first these
  ticks are counted together with those for 0x36, and with the ninth the stream ends with cause 0x34. A
  replacement has to do the same.
- If a voice's address falls within the same half while there are pieces to come, the stream ends with cause
  0x37 and the handle. It does not for a loop within one half. More under "Marks in the data".

### Marks in the data

If a block that the driver leaves as it is (see "Loop flags") has bit 0 of its flags set, the voice goes to LSAX
behind that block, and without bit 1 it is silent from there on. LSAX is the start of the half that got new data
last, so the voice comes into the other half too early, or back to the start of its own. What the driver does
then depends only on the data. In 34 runs of each of five files, at different moments of the start and with and
without another stream, it came at the same tick after the key-on every time. (The simulator's ticks and samples
run exactly together, and no transfer was held up. On a console a mark at the edge of a tick may count for the
tick before or after.) Buffers and voices are given back as after any error. A replacement has to do the same.

In each tick from the first after the key-on's, the voices are looked at in the order of the channels, the right
one of a pair as the second. A voice is either in the half of its last change that was acted on (at the start
half 0) or in the other one:

- *In the same half:* if its address is lower than at the last look, the stream ends with cause 0x37.
  Exceptions are a loop within one half and what follows under "The last piece". Neither a pause nor a new start of
  the voices sets the address of the last look back, however long ago it was. It is not the "last place" of "The
  position in detail", which a new start does set.
- *In the other half, more than 10 ticks after its last change that was acted on, or for the first time:* this
  change is acted on. For the first channel, and for each file of a pair, the next piece is sent. For the later
  channels of a VPK it is only noted: all channels are sent when the first one changes.
- *In the other half, 10 ticks or less after that:* nothing is done but to count this tick. For the first
  channel the count is set to 0 in every tick. For each other voice it is kept until its file ends, and with the
  ninth such tick the stream ends with cause 0x36. They need not be in a row.

*The last piece.* Once the last piece of a file is in the chip, the halves of its voice are not looked at any
more, only its envelope and whether it is outside: there is no 0x37 and no counting. That holds for the first
channel of a VPK, a mono file, and each of the two files of a pair for itself; the end of either ends the pair,
also at a mark without bit 1. For the later channels of a VPK it does not hold: they are looked at as before
until the first channel ends.

*A voice that runs out of its half.* The last piece has no jump at the end of the half. If the first channel
comes too early into the other half, the last piece may be sent into a half that a later channel is still
playing. That voice then runs on behind the half. From half 0 it runs through the halves 0 of the buffers that
follow, which is heard, and still counts as in half 0, so that nothing happens unless a mark takes it back. From
half 1 it is outside at once: cause 0x35.

A VPK ends by itself only with its first channel; one that a mark has silenced before does not end it. So with H
= 4096 at 48000 Hz (35.84 ticks for a half) and a mark in the second channel of a long VPK: behind the 11th
block of the fourth piece the voice is back in the old half while that change is 1 tick old, and 0x36 comes 118
ticks after the key-on. Behind a block further on, the voice comes too early into the other half, which is acted
on. From then on it runs ahead of the first channel, and sooner or later it goes back within a half: 0x37.

In PAL the count and 0x36 are the same, for pairs and for VPKs, but there is no 0x37: with fewer than nine such
ticks the file plays on to the end of its first channel.

*Loops with a mark without bit 1.* A loop with T > H goes on in silence. One within one half (T <= H) ends at
the mark, and the original then starts the file again as it does with a VPK: from 2048 bytes behind its first
sector's start, H bytes, with the driver's flags in the blocks where they belong at the start of the file. This
is read and flagged over the end of a short file, in memory that is not the file's. It is so in PAL as well,
from the disc and from memory. A replacement must not do this. It starts the file again from its beginning, as
it did the first time, so that the stream stays and is silent from the mark on in each round. No check expects
it.

*The games' files of several channels have no such marks* (100 on Sly 2's disc, 184 on Sly 3's). Right behind
the end of each of them its header stands once more, and what follows that copy is something else. A search for
headers takes the copy for a file, often one with marks everywhere. Do not test with those.

### The position in detail

0x31 is what "Times" says as long as a half lasts more than 10 ticks and a file's voices are started once. In the
other cases the count *b* of the bytes played goes wrong, by a fixed rule, and *a replacement has to do the same*.
"Position after a very short piece" is one of them. All of the following is about the first channel of a file.

There are three values for each file: *b*, 32 bits without a sign, in which every overflow is dropped; the *last
place*, an address in the sound chip; and the *half acted on*, 0 or 1.

- When a header has been read, and at each round of a VPK that loops: *b* = 0, half 0.
- When the voice is set up, that is when its registers are written before the key-on, the last place becomes the
  address written as SSA. *b* and the half acted on stay as they are. This matters when the voices of a file that
  plays are started once more ("A short pair that is loaded ahead").
- In each tick in which the voice is looked at (the stream not paused, from the second tick of the file on), and in
  which the stream does not end:
  1. The half acted on is brought up to date: at once if the file's last piece is in the chip, else as under
     "Marks in the data", so not if the last change was 10 ticks ago or less.
  2. *a* is the voice's address, but at most the end of half 1. If the address is outside both halves and there is no
     0x35 for it ("Ends"), the half acted on becomes 0, and *a* is the start of half 0; but if the file's last piece is
     in the chip and *b* is over 32, *a* is the address as it is, so that *b* can go back.
  3. Let *g* be the half in which the last place lies: 0 from the start of half 0 to before its end, 1 for all else.
     If *g* is the half acted on, *b* grows by *a* - last place. If not, *b* grows by (end of half *g* - last place)
     + (*a* - start of the half acted on).
  4. The last place becomes *a*.

Half 1 of a buffer begins N * H bytes behind its half 0, with N the number of stream buffers. So while a
change is seen but not acted on yet, the distance between the halves gets into *b*, forwards or, as a very large
number, backwards. For example with H = 4096, N = 4 and a rate of 190000 Hz, where a half lasts 9.05 ticks, the
position reads 17360606 in some ticks and is right again later.

The time comes from *b* as in "Times", all of it with 32 bits without a sign: n = (floor(*b* / 16) * 28 + ...) mod
2^32, and the products by 1024 are cut in the same way. 0x32 is the length less this position, cut to 32 bits. The
same *b* decides whether more than 32 bytes have been played ("Ends").

*Started once more.* The new start puts the last place back to the block behind the header, but not the half acted
on. If that was half 0, *b* grows by the way that the voice had come in this half, once more. If it was half 1, the
voice is now in half 0 with half 1 acted on: until the change is acted on, each tick adds or takes N * H and more,
and what is left over depends on when that is. If several short pairs start the voices again and again, the same
happens each time.

### Queues

**A VPK has its place in a queue.** If the present file is a VPK, the next one, of whatever kind, gets voices of
its own when it is given its buffers. As soon as it is loaded they are keyed on with volume and pitch 0. In the
tick in which the present file ends they get pitch and volume, and the present file's voices are keyed off and
free. So the sound goes on in the same tick. If the next file is not loaded then, it is loaded and starts with
its own voices.

That is so if the next file is given its buffers after the VPK's header has been read. If it is queued before
that and there are buffers for it, it gets none of its own. A VPK then ends the stream with cause 0x7A before
anything is heard. A VAG is loaded, but does not start in its turn: the stream is silent and does not end until
it is stopped. A replacement has to do the same.

A pair behind a VPK does not play as a pair: with two channels or more its files are two entries of the list,
which play one after the other, each on one voice. Behind a VPK with one channel the second file is ignored, as
behind any stream with one channel. Flags, volume and pan of the command hold for both files of such a pair. How
many channels the stream has is asked when the pair is queued: while the VPK plays it is the VPK's number, also
if other files wait between them. Once a file with a voice of its own plays, a pair queued then is mono: its
second file is ignored, and 0x30 counts one more. A single file behind a real pair does not make the stream mono
(see "One file behind a pair").

*When a voice is asked for, and which one.* The next file behind a VPK needs one voice, and gets it together
with its buffers, or neither. It is asked for with the command, or when the header of the file in front has been
read. If there is no voice or no buffer then, it is asked for again in every tick while the VPK plays, and for
the last time in the tick in which the VPK ends; so a voice that becomes free meanwhile is taken, and the file
is loaded ahead from then on. With flag 8 it is asked for only in the tick in which the VPK ends. A VPK asks for
the voices of its other channels when its header has been read. The range is that of the stream's volume channel
at that moment, so 0x0D and 0x4E sent after the start of the stream count, too, and the choice is that of
[20-voices.md](20-voices.md) with priority 127: a free voice, else one taken from a sound, also a tone, with a
priority below 126. When the VPK has just ended, its own voices do not help. They are still dying away, are not
free and are passed over, and *if one of them is the first voice of the range, and no voice is free, none is
taken at all*, whatever tones there are.

If there is no voice for the next file up to the end, the stream ends when the VPK ends, without an error
report. A replacement has to do the same, and reads nothing of that file.

*Defect: a file for a stream that has ended.* Without flag 8 the original asks once more, right after it has
ended the stream, and works with low memory then. The file gets buffers, though no voice, and is read or taken
from its ring: a function of the control block is called with a handle whose highest bit is 0. A VAG is loaded
and never heard. A VPK reports cause 0x7A with its number of channels when its header has been read. The buffers
are lost until streaming is set up again. A new driver must not do this: after the end of the stream it reads
nothing, calls nothing and reports nothing. No check expects it.

*Lost buffers.* The original also loses one stream buffer, until streaming is set up again, for each VPK that
ends the stream with cause 0x7A because it had no voice at all, loaded ahead behind a VAG or, in 3.1.3, queued
before the header of the VPK in front of it had come. A new driver must give it back.

A VPK behind a VAG takes over the voice, and gets the others when its header is read. That works if it is loaded
after the VAG has ended, for want of buffers or with flag 8. *Loaded ahead, it ends the whole stream with cause
0x7A*, since it has no first voice yet. A replacement has to do the same. The VAG's voice is muted and keyed off
like that of a stopped stream. If the 0x7A comes in the VPK's own turn, when the VAG has ended by itself, the
voices are only given back, without a key-off, as for a first file.

With flag 0x40, a queued file whose pan is -1 or -2 gets the pan that the stream has when the file is queued,
and one with volume 0x7FFFFFFF (only by export 49) its volume; changes after that do not reach it. The volume v
takes two steps, floor(v * 1024 / 127) and then floor(x * 127 / 1024), so that it can become smaller by 1: 86
becomes 85. This is so in PAL as well.

*When a stream gets flag 0x40 late*, with a queued file that has it: whether the stream has the flag is asked
when a file starts, but a file's own volume and pan are noted when it is given its buffers, flag or not. So a
file that had its buffers before the flag came starts with the stream's volume and pan of the moment it got
them; what 0x1B has changed since is lost. That holds for the first file too, if the flag comes before it
starts. A file that was still in the list, queued without the flag, gets -1 and -1.

*Values of the next file behind a VPK.* Its volume and pan are worked out when it is keyed on silently. After
that 0x1B and 0x63 do not reach it, but 0x09 does: it writes the new VOLL and VOLR at once, in spite of the
silence, which the pitch 0 still keeps. A change of the pitch modifier (0x20) counts when its turn comes. With
flag 0x40 the stream's volume and pan are the next file's from the silent key-on on. So the present VPK gets
that volume with the next 0x09, or with a 0x1B that changes only the pan.

**Files in IOP memory** (flag 0x800): the original does not always put back all the flag bytes it has changed in
the game's file, as in PAL. A new driver must leave the file as it was when it has been sent.

**The buffers of a VPK** are looked for only in the range that 0x62 has set for its volume channel. If they are
not to be had there, cause 0x44.

*Volume and pan stay in a buffer.* The volume and pan that a stream with flag 0x40 gives to a file when it starts are
kept with the buffer, not with the file. They are written when the buffer is given to a file by a command or in its
turn. If a VPK's run of buffers does not begin with the one its header was read into, and the stream has flag 0x40
when it starts, the VPK gets the volume and pan of the file that was last given the first buffer of the run: 0 and 0
if there was none since 0x2A. That holds until the next 0x1B. A replacement has to do the same. The count of ticks
with 32 bytes or less played ("Ends") stays in the buffer in the same way. It is set to 0 only when the buffer is given
to a file by a command or in its turn, and by 0x2A, not when a VPK's header has been read, and not at a stop. So a
VPK whose run begins with a buffer in which a tiny file played for 118 ticks can end at once, without an error. For the
other buffers of the run the count does not matter, as only the first channel of a VPK is counted; what is in them
stays for the next file. All else goes with the file.

**A round of a VPK while other reads wait.** With flag 4 the driver asks for the next piece of a half after each piece
that it has sent, also when all of the file has been read. Such a request goes into the list of reads like any other
and is dropped when its turn comes. If other streams' reads are in front of it, it can still be there when the file has
ended and is to be read again from its start. The new round asks for half 0, and if S > H for half 1. A request for a
half that already has one on the list is refused, with cause 0x49 and the first channel's voice:

- For half 0 nothing else happens. The old request stays in its place and becomes the new one, so that the piece is
  read earlier than others that came before the new round.
- For half 1 the stream ends.

A replacement has to do the same.

**A VPK without enough voices** ends with cause 0x7A, and gives back what it took.

*Pausing a stream whose present file has no voice.* That is so until the stream is gone after cause 0x7A, and for a file
that came into its turn without a voice (above). A pause of the stream, also by channels, writes VOLL, VOLR and PITCH
for the voice number -1. The library makes an address out of that which belongs to no register of a voice, and what is
written there on the console is not known. A new driver must not do that: it writes nothing for a voice that is not
there, and pauses the stream as usual.

**A file that is no stream** (cause 0x45), also in a queue: from the report on 0x4F returns 0 again, also if
files before it have been heard, and the stream ends in the next tick. For a file from a ring the first value of
the report is the ring's address.

**A function of a control block that refuses** drops the pieces of the stream that wait for a transfer channel;
they are not sent any more.

**Voices that die away** after the end or a stop of a stream can not be taken by any sound until they are silent
and free ([20-voices.md](20-voices.md)). In PAL a new stream gets them at once. What 0x09 and the ducking do with them is there, too.

**A VPK for a stream on two voices** (flag 0x20; cause 0x6A): the second voice is given back as soon as the
header is read, without a key-off, and the VPK can take it for one of its channels.

**0x30** counts a cued file as not playing until the first tick after 0x2E.

**A stream that has ended while a piece is read**, by 0x2F or with an error, is there until the read is done:
0x4F returns 1, 0x33 the length, 0x30 still counts, and 0x31 stands still. That holds for reads and transfers of
the *present* file, of either side and either half. In the first tick without one the stream is gone, and the
buffers of its present and its next file are free, whatever is being read for the next one. Its reads and transfers
that wait are taken off the lists.

Until then all commands treat it as before, with one exception: 0x18 passes over every stream that has been stopped
or failed already. It writes no volume for it but the row of all voices. 0x15, 0x2F, 0x34 and 0x61 write VOLL and
VOLR with 0 for it, once more if it was stopped before, and 0x09, 0x1B, 0x20, 0x22, 0x2D, 0x2E and 0x63 what they
write for others.

**A read for the next file that outlasts its stream.** When it is done and its buffer is still free, its data
are dropped, but *the stream that has the place of the old one in the driver's table by then is ended*, as by an
error but without a report. The place is what bits 16 to 23 of the handle tell; a new stream gets the lowest
that is free. So a stream that is started right after the stop of one with a queue can end after some ticks
without an error report. It does not matter what was read, and whether the new stream plays already. A
replacement has to do the same. If the buffer has a new owner, see "Defects", "Fast reuse".

### Who does what, and when

The order of reads, copies and register writes within a tick follows from this *(read; run only in random plans)*:

- Thread p+2 takes the first read that waits and starts it. A copy from memory it does itself, with the tick going
  on, from a ring too. Only during each call of a ring's function the tick is held.
- Thread p+3 deals with a read that is done. The first piece behind a header and the joined read at a loop's seam do
  not wait in the list: p+3 starts them itself at once, and does the copy if the file is in memory.
- The tick and the lock of the voices are held while the header of a *VPK* is dealt with, from the search for its
  buffers to the start of its first read, that included. They are not for a VAG, a pair or a joined read.
- *3.1.7 only:* the pause of 1 ms before a read, see its section, comes before disc reads only, not before copies. For
  a VPK's first piece it falls into that time, so that a tick can come late.
- After each part of the status packet of a data read or a bank load the thread asks whether its DMA is done, and
  sleeps only if it is not. If it sleeps, a piece whose read is done at the same time takes a free transfer channel
  before the bank's samples; if not, after them. With a DMA time of 0 the bank was first, with 1 µs and more the piece.
  When it wakes it asks again. The same holds for the control block of a ring in the main processor's memory, which p+2
  or p+3 sends back after each piece: one question if the DMA is done by then, else two, and between them and while the
  second is answered pieces go to the chip.
- When a data read is done, the thread that waits for it in export 64 or with a bank load goes on before the packet is
  sent. *This can stop the driver for good:* both threads then send a packet and sleep on the same semaphore
  ([10-module.md](10-module.md), "Data to the main processor"). If the wrong one is woken, the thread that follows up
  on reads sleeps on, no read is ever finished again, and the load does not return. It depends on the time that a DMA
  takes: with 10 µs a bank load during a data read hung, with 0 to 3 µs no packet was sent for the data read, and with
  30 µs all were. A replacement sends the packets of both, one after the other, and never hangs.
  No check expects anything here; a game waits for the 0 in the packet before it loads a bank.

**Many pieces at once, before 3.1.7.** When both channels end at the same moment while more pieces wait, only one
piece goes at a time from then on, by turns on the two channels, until none waits. The reads that should follow are
not started before that. In 3.1.7 both channels go on together, and the reads with them. The rule of 3.1.3 and
3.1.4, which a replacement has to follow but for the last paragraph:

- A channel is *busy* from the moment it is taken, by anyone, until its transfer is done. It is *held* by a stream's
  piece from the start of its transfer until p+1 has followed up on it, so for a while after it is done. Only a channel
  that is neither busy nor held can get a piece.
- Two flags wake the threads, each at most once: a second signal before the first is used up is lost. The interrupt at
  the end of a stream's transfer ends "busy" and wakes p+1. Thread p is woken by the end of each follow-up; by p+1 when
  it has nothing more to do and a piece waits; by p+3 when it has put pieces on the list; by a tick with a change of
  halves; and by export 89 from a thread, if a piece waits. A piece that is only put on the list wakes nobody. The end
  of a bank's transfer frees the channel in the interrupt, and that wakes nobody.
- *Thread p* goes round like this. If no piece waits, or both channels are busy, it sleeps. Then, or at once if not: if
  both channels are held and neither is busy, it sleeps (once more). Then it gives channel 0 the first piece that waits
  if it can, and after that channel 1; pieces of a stream that has ended are dropped. If no piece waits by then while
  channel 1 is free, it sleeps, else it begins again.
- So with a piece waiting, one channel done but still held and the other one busy, p goes round without sleeping until
  the busy one is done. No thread below it runs in that time: not p+1, p+2 or p+3. Ticks, commands and loads do. A piece
  put on the list meanwhile changes nothing but the length of the list.
- The pieces of a stream that has been stopped or has failed stay on the list and *count as waiting*. They go only
  when p would give a channel the first piece: then it drops all of them that stand in front of the first good one. Or
  they go with their stream, in a tick. So they can keep p going round though nothing will be sent.
- *Thread p+1*, once woken, looks at channel 0, then at channel 1, and follows up on each that is done; then it looks
  again, and sleeps when there is none. A follow-up writes LSAX or starts the voices, queues the read of the next piece,
  lets the channel go, wakes p and then p+2. Since p is more urgent it runs right after the first of them, before p+1
  gets to the other channel.

*Others that want a channel* try in the same way as export 88: channel 0 if it is not busy, else channel 1;
"held" does not count for them, so they can take a channel whose piece has not been followed up. Before 3.1.7
0x3B, and but for 2.9.13 a bank load, try again and again without sleeping, and up to 3.0.0 the command that sets a
reverb type too, so that no thread below them runs, the four of the streams among them, until an interrupt has ended
a transfer. In 3.1.3 and 3.1.4 the command that
sets a reverb type sleeps 33 ms between two tries. In 3.1.7 that command does not wait, and the others sleep: a
bank load 33 ms, 0x3B 3.3 ms *(read, not run)*.

*A piece that is put on the list twice.* This holds for all versions from 2.9.13 on. Each piece knows only the one that
comes behind it. Putting a piece on makes it the follower of the last one, takes its own follower away and makes it
the last, whether it was on the list already or not. In the tick with a change of halves each file puts the piece of
the half that was left on, if it has been read. (If not: cause 0x48.) If it still waits there from before, then:

- If it is the last one or the only one, nothing changes.
- Else it keeps its place, but all that stood behind it is off the list, pieces of other streams too, and new ones come
  behind it.

There can be no circle. What was lost is not sent, unless a later change of halves puts it on again: a stream that
plays ends with 0x37 when its voice goes back, one that waits for its first piece stays silent until it is stopped.
Voices and buffers come back as ever. A replacement has to do the same. The list of reads uses the same followers, so
that a piece that gets onto it while it is still on the other list takes its follower away there; but a piece that is
on the list of reads already is refused (0x49).

*What must not be copied:* the busy channel may belong to the ring or to export 88, which keep it for as long as they
like. Then p goes round for good, and all streams and data reads stop. See "A defect only seen in PAL". A replacement
lets p sleep if the busy channel is not a stream's.

### Data reads

- 0x35 waits for a data read that is under way until it is done. If another thread already waits for that read
  with export 64, 0x35 reports cause 0x3C and looks again every 33 ms. There is no other fixed wait in 0x35 or
  0x34. The drive's time for `sceCdStop` comes on top.
- The last piece of 0x38 is read with as many sectors as are wanted.
- A read that 0x37 has broken off ends with the error 1, in the packet and in export 66.
- *A read that waits* when 0x37 comes ("0x37: break off") ends only when the drive is free: when the present read has
  ended, before the next in the queue is started. A stream that starts or ends and a transfer that is done do not
  bring it on. And the reads that follow at once on another count as one with it: with a header, it is the end of the
  first piece, and with the last piece of a loop the end of the read of the file's start. So with a header's read at the drive the packet comes one read later than before.
- The thread that waits in export 64 is woken before the packet is sent. A thread more urgent than the driver's
  goes on at once and sees the old packet.

**Finding a file: 0x69, export 127.** The path is that of `sceCdSearchFile`, such as `\DIR\NAME.EXT;1`. The
driver calls that function when the drive is free: a stream's or data read under way is waited for, and streams
go first. The command sends what was found, 0x24 bytes that begin with the first sector and the size in bytes,
as the drive's library gives them, to the address in the main processor's memory by DMA, waits for its end and
returns 1. If the file is not there nothing is sent and the result is 0. The export takes (address, path), both
in IOP memory, and copies nothing.

It is refused with 0 and the status packet written as for 0x38, for the first three reasons in the table there,
with the same causes and errors: streaming not set up, no buffer for data, a data read under way.

### Error reports

| Cause | Values | When |
|---|---|---|
| 0x37 | handle | the voice's address went back within a half: the stream ends |
| 0x49 | the first channel's voice | a read is already in the queue, see "A round of a VPK while other reads wait" |
| 0x72 | | a control block cannot be fetched from the main processor; then 0x6E, and the stream ends |
| 0x7A | number of channels | a VPK does not get its voices: the stream ends |
| 0x7D | result | a function of a control block has refused; or the ring's data cannot be fetched |

### Defects

Gone are "Short stereo files", "VPK voices" and, but for the cases under "Queues", "VPK in a queue". "A file of
one block" is now ended after 121 ticks. All the others of US and PAL remain, those of the last three paragraphs
of PAL among them. With the second one, loop flags in the wrong memory, the stream now ends with cause 0x37.
"Another module at the drive" and "Failed set-up" were only compared by reading. For these old defects a new
driver should do what the text there says, and no check expects them, with two exceptions, in which a replacement has
to do the same. *Cause 0x36:* "A pair with a short piece at the seam of its loop" is stopped with it here too, always
at the same tick, and so is a pair or a VPK that is too fast ("The same without a loop"). The rule is under "Marks in
the data". And *"Position after a very short piece"*, whose rule is
under "The position in detail".

**A piece that waits for a bank load** is in 2.9.13 too, but not in 3.0.0. If a piece of a stream is due while no transfer channel of the
chip is free, and a bank load has one of them, the end of the bank's transfer does not make the piece go. It is
sent only when another piece of a stream is to be sent, a stream's transfer ends, a stream changes halves or export
89 gives a channel back. Without that the voice runs back to the start of its half, and the stream ends with cause
0x37. Seen with the other channel taken by export 88. A replacement has to do the same.

**Fast reuse**, more exactly than in the text for US. If the buffer of a read that outlasts its stream has a new
owner when it is done, the data are taken for the new file's header, whatever they are, at the new file's offset. That
gives cause 0x45 with the new file's sector and offset, or the new file plays with the old one's rate and length. In
the second case its own request for a header still waits: half 1 and the right side are never loaded, waiting reads of
*other* streams are dropped, and the stream ends with cause 0x49 or runs out of its buffers, through memory that
nobody has set. A new driver must not do this. It drops the old read's data and reads the new header. No check
expects it.

**More, which a new driver must not have.** No check expects them.

- *Before 3.1.7, 3.0.0 included:* a VPK from a ring whose run of buffers does not begin with the one of its header forgets the ring. It
  goes on with what the first buffer of the run knows of an older ring, or with address 0. Seen after 0x2A: it took its
  pieces from the IOP's addresses 0x800 and up, which is the kernel's memory, and played that as sound. The control
  block is not written any more. A new driver must not do this; 3.1.7 does it right. It takes no more than a file
  queued behind the VPK before its header has been read, if that gets the next buffer.
- *3.1.3 only:* a VPK loaded ahead behind a VPK is lost if its run of buffers does not begin with the one its
  header was read into. That takes a gap in the free buffers, or for one channel a buffer before it that becomes
  free while the header waits to be read. Its voices are keyed on silently, but it never sounds: in its turn the
  stream stands still until it is stopped. Its voices are never given back, whether the stream is stopped before or
  in that turn: no 0, no key-off, and 0x42 goes on showing the voices as taken, after 0x18, 0x34, 0x35 and a new 0x2A
  too. The buffers come back with 0x35. Because voices are lost for good, a new driver must not do the same: it plays
  the VPK, and mutes, keys off and frees all of it on a stop. With flag 8 it does not happen.
- A VPK behind a VPK with another number of channels, loaded ahead, is read and sent in groups of the present
  one's number: the sectors of each read and the bytes of each transfer go by it, in 3.1.3, 3.1.4 and 3.1.7,
  also for the groups that follow in its own turn. With fewer channels of its own its pieces go over buffers
  that are not its own; with more, some of its channels are not loaded, and the stream may never end. Each VPK
  must be read by its own header. No check queues VPKs of different numbers loaded ahead.
- If a stream on two voices gets a VPK loaded ahead that has no voices (causes 0x6A and 0x7A), only its first
  voice is keyed off. The second one counts as free and sounds on. Both must be keyed off.

**A short pair that is loaded ahead** is new. If a pair with T <= H waits in the queue behind a pair and is
loaded while that one plays, the voices of the present pair are started again: when the second file's piece is
in the chip, their volumes, PITCH, LSAX, SSA and envelope are written as at the start, and they are keyed on in
the next tick. They play half 0 from the block behind its header's place, whatever piece is there by then. The
queued pair is never heard. What follows depends on where the voices were:

- All pieces of the present pair are in the chip: half 0 is repeated until the stream is stopped.
- There are pieces to come, and the voices were in half 0: the address goes back, and the stream ends with cause
  0x37.
- There are pieces to come, and the voices were in half 1: the rest of that half is left out, and the present
  pair goes on to its end with half 0. Then the short pair has its turn, so that 0x33 gives its length, but it
  does not start: the last half in the chip is repeated until the stream is stopped.

The present pair is started with its own volume and pan, also with flag 0x40. *0x31* is wrong from then on, see "The
position in detail". If all pieces are in the chip, it grows by the way the voice had come if that was in half 0, and
by two halves in all, less a tick, from half 1.

*LSAX* of the second voice is not written in the tick of the new key-on if that tick finds the first voice at
its file's end or gone back.

*The old sound is over in the tick of the new key-on.* That tick then takes the present pair for ended, although
its voices have just been keyed on again. The short pair has its turn: 0x33 gives its length, and 0x30 still
counts it. But it does not start, and half 0 of the present pair is repeated until the stream is stopped; what
is queued behind does not play either. A pair "H + 16" (T = H + 64) at 48000 Hz with a short pair queued at once
behind it comes to this, 36 ticks after its key-on. In 3.1.7 the new key-on comes a tick later there, the
present pair has ended by then, and the short pair starts as it should.

*A second short pair* behind the one that is not heard is loaded when that one has its turn. It starts that
pair's voices "again", and so that pair plays after all, as it should. The second one is then the one that does
not start.

A replacement has to do the same. With flag 8 the pair is not loaded ahead, and all is well.

### What a new driver must keep

For rings: the word at 0x0C and the address at 0x08 must be right when semaphore, function or DMA tell of them,
and what has been counted must not be read again; a function's result must be obeyed. The sizes of the pieces
are free if no more than four pieces of H bytes for each channel are taken ahead of the ear, since the program
gives a ring of a certain size. The rest of the table under "What a new driver must keep" holds.

## 3.1.4

What is not named here is as in 3.1.3, the order and number of register writes and calls included. No command or
export has been removed. The words of 0x2C are the same.

**Flag 0x40000, a file without an end.** The size in the header does not count: the driver takes piece after
piece until the stream is stopped, from the disc sector after sector, from a ring as it stands there. It never
goes back to the beginning. For a VPK it works in the same way. 0x32 and 0x33 return -1 for such a file, and 0
before the header has been read or if it is no file's (cause 0x45). Flag 4 has only one effect beside this one:
0x32 returns -1 before the header has been read too. This also holds for a file that would fit in one half. It
holds only for the first file of a stream: a queued file ends as its header says, whatever its flags.

Flag 0x20000 does what 0x1000 does: a piece that could not be read does not end the stream.

**Times.** 0x32 returns -1, not 0, for a stream whose present file has flag 4, also while it loads. A stale
handle still gives 0. Export 59 and 60 are the same.

**Volume.** V, the product of the volumes, is limited to 32766, so that a volume over 1024 is as loud as 1024.

**Queues.** A queued file is given its buffers only when the present file's header has been read, in the next
tick or later. So the present file's second piece comes before the next file's header, and a VPK that is started
and queued behind at once gets its buffers first, and then the next file its own voices: this fault of 3.1.3 is
gone. So is that of a VPK loaded ahead behind a VPK whose buffers do not begin with the one of its header: it plays
in its turn. The other two of queues, a VPK loaded ahead behind a VAG and a short pair loaded ahead, are still
there, and a replacement has to do the same.

**A read of 0 sectors** with export 62 prints a line and returns 0 while streaming is not set up. While it is, it
returns 1 and nothing is read, as before.

**0x34** prints a line when it gives up after its fifth round *(read, not run)*.

**Defects.** All others of 3.1.3 are still there, the streams that stop for good when the ring takes a channel
and the VPK that forgets its ring among them.

## 3.1.4, pre-release 24

**This build has no streams**, and what "3.0.1" says holds here too, but for this:

- 0x69 does nothing and has no result. Export 127 returns 0 and prints a line like 61 to 66.

## 3.1.7

What is not named here is as in 3.1.4, the order and number of register writes and calls included. No command or
export has been removed. The words of 0x2C are the same.

*Sly 3* gives flag 0x40000, with 4 and 0x10000, for music that loops, and leaves the header's size as it is.
Otherwise it does the same as *Sly 2*.

**Registers.** ADSR1 is 0x88FF and ADSR2 0x9FC6: an exponential attack over some samples, full level kept, and a
short release after the key-off in place of a cut.

**The drive.**

- If the last read from the disc was of a single sector, a stream or data read that follows in the same tick as
  the end of any read (that is, before the next tick counts up) is started 1 ms later. "Any read" includes
  pieces taken from memory. Before the first read the last one counts as one of a single sector. Neither is
  forgotten with 0x35. It seems meant for the drive; a replacement has to do the same.
- `spindlctrl` for exports 62 and 64 before the first 0x2A is 0, not 1.

**Defects.** The first one only seen in PAL, streams that stop for good when the ring takes a channel, is gone, and
so is the VPK that forgets its ring. All others of 3.1.4 are still there, a piece that waits for a bank load among
them.
