# Banks

This page was confirmed by running the originals in the simulator, each section with the builds it speaks of, except
where a statement is marked *(read, not run)*. The file format was also checked by parsing all 249 banks of the
discs of US and PAL (52 and 197); "on the discs" below means that check. For the banks of the other games see 2.9.5
and the sections from 2.9.13 on.

A *bank* is one file, or one run of bytes on the disc, that holds sounds and their samples. There are two
kinds, told apart by a tag:

| Tag | Name here | Holds |
|---|---|---|
| `SBlk` | block bank | block sounds: lists of grains ([60-blocks.md](60-blocks.md)) |
| `SBv2` | music bank | programs of tones, and the records of tone sounds and of music ([30-sounds.md](30-sounds.md), [50-midi.md](50-midi.md)) |

Music data proper, the *sequences*, comes with a music bank as a third part of its file, or in a file of its
own.

All offsets are in bytes, all numbers little-endian. "Not read" means that this driver never looks at the
field; a converter writes there what the discs have.

## 1. Container

| Offset | Type | Meaning |
|---|---|---|
| +0 | u32 | kind: 1 or 3. Any other value is refused. On the discs 1 for a music bank, 3 for a block bank; the driver goes by the tag and treats both the same |
| +4 | u32 | number of parts, *n*: 2, or 3 with sequences |
| +8 | u32, u32 | part 1: offset from the start of the file, size. The bank's header and tables |
| +0x10 | u32, u32 | part 2: the samples |
| +0x18 | u32, u32 | part 3, when *n* is 3: a sequence file (section 5) |

On the discs the parts follow each other without gaps, the first right after this table (at 0x18 or 0x20). The
driver uses the offsets as they are and does not check any of this. It always reads 0x20 bytes for the table.
A part count above 3 is taken as if there were no part 3.

Part 1 is copied to IOP memory as one block, and part 2 to SPU memory. Offsets inside part 1 count from the
start of part 1.

## 2. Header of part 1

0x34 bytes, or 0x3C if one of the flags 0x100 and 0x200 is set.

| Offset | Type | Block bank | Music bank |
|---|---|---|---|
| +0 | char[4] | `SBlk` | `SBv2` |
| +4 | u32 | version, 1; not read | version, 2; not read |
| +8 | u32 | flags | flags |
| +0xC | u32 | bank id: any 32 bits, 0 on the discs | bank id; on the discs four letters that name the level, such as `OMUG` |
| +0x10 | s8 | bank number, 0 on the discs | bank number, 0 on the discs |
| +0x11 | u8[3] | 0, not read | 0, not read |
| +0x14 | s16 | 0, not read | number of sound records |
| +0x16 | s16 | number of sound records | number of programs |
| +0x18 | s16 | number of grains | number of tones |
| +0x1A | s16 | number of samples, not read | number of samples, not read |
| +0x1C | u32 | offset of the sound records | offset of the sound records |
| +0x20 | u32 | offset of the grains | offset of the programs |
| +0x24 | u32 | SPU address of the samples | offset of the tones |
| +0x28 | u32 | size of the samples, not read | SPU address of the samples |
| +0x2C | u32 | SPU memory to allocate, in bytes | the same |
| +0x30 | u32 | 0; the driver's own when loaded | the same |
| +0x34 | u32 | offset of the name block, with flag 0x100 | |
| +0x38 | u32 | offset of the user data, with flag 0x200 | |

The bank id is what sequences and links between banks use to find a bank. The bank number does the same for
MIDI bank select and for some links. When several loaded banks have the same id or number, the first in this
order is taken: music banks in the order they were loaded, then block banks in the order they were loaded.

Flags:

| Bit | In the file | Meaning |
|---|---|---|
| 0x1 | 0 | the driver's own: offsets are already addresses |
| 0x2 | 0 | the driver's own: set in every bank by command 0x08; read by nothing |
| 0x4 | 1 on the discs | 1: the driver chooses the SPU address. 0: the samples go to the SPU address of the header |
| 0x8 | 0 | the driver's own: part 3 was loaded with the bank |
| 0x100 | 0 on the discs | block bank: there is a name block |
| 0x200 | 0 on the discs | block bank: there is user data |

The SPU address is 0x5040 in every bank on the discs, the first address after the SPU memory the chip
reserves. +0x2C (and +0x28 of a block bank) equals the size of part 2 there.

On the discs the tables follow the header without gaps: sound records, then grains; or sound records,
programs, tones.

## 3. Block bank

**Sound record**, 12 bytes: s8 volume, s8 volume channel, s16 pan, s8 grain count, u8 (0, not read), u16
flags, u32 offset of the first grain *from the start of the grain table*. A record with grain count 0 is a
sound that cannot be started; its offset is -40 (0xFFFFFFD8) on the discs. Every grain belongs to exactly one
record there. Command 0x1A answers flag 1.

**Grain**, 40 bytes:

| Offset | Type | Meaning |
|---|---|---|
| +0 | u32 | type, 0 to 0x2B |
| +4 | s16 | delay before the grain, in ticks |
| +6 | u16 | 0, not read |
| +8 | 32 bytes | by type; bytes not named here are 0 and not read |

| Type | Fields (offsets from the start of the grain) |
|---|---|
| 0x01, play a tone | +8: a tone record (section 4), its sample offset at +0x18 |
| 0x04, set up an oscillator | +8 u8, +9 u8, +0xA u8, +0xB u8, +0xC u16, +0xE u16, +0x10 u8, +0x12 u16, +0x14 s32 |
| 0x05, start a child sound | +8 s32, +0xC s32, +0x14 s32 index of a sound in this bank |
| 0x06, stop a child sound | +0x14 s32 index of a sound in this bank |
| 0x19, 0x27, choose among grains | +8 s16, +0xA s16, +0xC s16 which the driver rewrites (0 on the discs) |
| 0x1A to 0x25, 0x28 | up to three s16 at +8, +0xA, +0xC |
| others | none |

[60-blocks.md](60-blocks.md) gives the meaning of each, and of the types not listed. The discs use the types
0x01, 0x04, 0x05, 0x14 to 0x16, 0x18 to 0x1B, 0x1D, 0x1F and 0x26.

**Name block** (flag 0x100). Its offsets count from its own start.

| Offset | Type | Meaning |
|---|---|---|
| +0 | char[8] | name of the bank |
| +8 | u32 | offset of the sound names |
| +0xC, +0x10, +0x14 | u32 | offsets of three more tables; made into addresses at loading, then never read |
| +0x18 | s16[32] | for each hash value the index of the first entry with this hash |

An entry of the sound names is 20 bytes: char[16] name, s16 index of the sound, 2 bytes not read. The entries
of one hash value are consecutive and end with one whose first 32 bits are 0. A hash value without names must
point at such an end entry. Names are compared as 8 or 16 bytes, all of them, so the bytes after a short name
count too.

    hash = (name[0] + name[4] + name[8] + name[12]) mod 32

with the characters as signed bytes. (The remainder has the sign of the sum, so a name with characters from
0x80 up can give a negative index, which reads the halfwords before the table.) How names are looked up is in
[30-sounds.md](30-sounds.md).

**User data** (flag 0x200): 16 bytes per sound record, in order. Command 0x56 hands them to the game.

## 4. Music bank

**Sound record**, 28 bytes:

| Offset | Type | Meaning |
|---|---|---|
| +0 | u32 | kind: 1 to 3 tone sound, 4 sequence, 5 group of sequences, 6 to 12 link to another bank (section 8) |
| +4 | u32 | the bank that has the program or the record: a bank id, or for kinds 8 to 12 a bank number in the low byte (s8). For kinds 1 to 5 the bank's own id |
| +8 | u32 | the same again |
| +0xC | s8 or u32 | kinds 1 to 3 and 6 to 12: s8, the kind again. Kinds 4 and 5: u32, the id of the sequence data |
| +0xD | s8 | program. This and the next two only in tone sounds and links |
| +0xE | s8 | note |
| +0xF | s8 | fine note, 1/128 of a semitone |
| +0x10 | s16 | volume, 0 to 127 |
| +0x12 | s8 | kind 4: how often the sequence plays, 0 = without end |
| +0x13 | s8 | volume channel |
| +0x14 | s16 | pan, degrees |
| +0x16 | s8 | kind 4: which part of the group; kinds 6 to 9: index of the record in the other bank |
| +0x17 | u8 | 2 on the discs, not read |
| +0x18 | u32 | 0; the driver's own when loaded |

Every music bank on the discs has one record, of kind 5, volume 127, volume channel 1, pan 0, and its bank id
as the sequence id.

**Program**, 8 bytes: s8 number of tones, s8 volume, s16 pan, u32 offset of its first tone (from the start of
part 1). A program without tones is allowed. Every tone belongs to exactly one program on the discs.

**Tone**, 24 bytes, the same in both kinds of bank:

| Offset | Type | Meaning |
|---|---|---|
| +0 | s8 | priority, 0 to 127 |
| +1 | s8 | volume, 0 to 127 (in a block bank a negative value picks a register or chance) |
| +2 | s8 | center note; always negative on the discs |
| +3 | s8 | center fine, 1/128 of a semitone |
| +4 | s16 | pan, degrees (in a block bank negative values as for the volume) |
| +6 | s8 | lowest note |
| +7 | s8 | highest note |
| +8 | s8 | bend range down, semitones |
| +9 | s8 | bend range up, semitones |
| +0xA | u16 | the SPU's ADSR1 register |
| +0xC | u16 | the SPU's ADSR2 register |
| +0xE | u16 | flags: 1 to the reverb; 2 and 4 the priority falls with the volume, block banks only |
| +0x10 | u32 | offset of its sample from the start of part 2 |
| +0x14 | u32 | number of its sample in the bank, 0 in block banks; not read |

[20-voices.md](20-voices.md) and [60-blocks.md](60-blocks.md) say how these are used. The flags on the discs
are 0 and 1, and only block banks have the 1.

**Samples** (part 2 of both kinds): the SPU2's ADPCM, 16-byte frames of shift and filter, flags and 28 4-bit
samples. The driver never looks at them; how a sample ends or loops is decided by the chip from the flags in
its frames. Samples start at multiples of 16. On the discs a one-shot sample ends with a frame of flags 1 and
a filler frame of flags 7, a loop with a frame of flags 3; the samples fill the part exactly and their number
is that of the header, though in some banks one to three of them are used by no tone.

## 5. Sequences

A sequence file, or part 3 of a bank:

| Offset | Type | Meaning |
|---|---|---|
| +0 | u32 | kind, 2 on the discs; not read |
| +4 | u32 | number of parts, 1; not read |
| +8 | u32 | offset of the data, from the start of this file; 0x10 |
| +0xC | u32 | size of the data |

The data is one *sequence block* or one *group block* that contains sequence blocks.

**Group block**:

| Offset | Type | Meaning |
|---|---|---|
| +0 | char[4] | `MMID` |
| +4, +5 | s8, s8 | 1 and 0; not read |
| +6 | s8 | 0; bit 1 is the driver's own (the group plays) |
| +7 | s8 | number of parts |
| +8 | u32 | id of the group; sound records name it |
| +0xC | u32 | 0; the driver's own |
| +0x10 | u32 each | offset of each part from the start of the group block |

**Sequence block**:

| Offset | Type | Meaning |
|---|---|---|
| +0 | char[4] | `MID ` (with a space) |
| +4, +5 | s8, s8 | 1 and 0; not read |
| +6 | s8 | 8, or 0 in the silent parts below; not read |
| +7 | s8 | leftover of the converter; not read |
| +8 | u32 | id of the sequence; sound records can name it. 0 in the parts of a group on the discs |
| +0xC | u32 | 0; the driver's own |
| +0x10 | u32 | id of the bank with its programs |
| +0x14 | u32 | 0; the driver's own |
| +0x18 | u32 | offset of the event stream from the start of the block: 0xDC in all parts of groups on the discs; 0x28 in a sequence without a group on the disc of *Jak and Daxter* |
| +0x1C | u32 | 0; the driver's own |
| +0x20 | u32 | tempo at the start, microseconds per quarter note |
| +0x24 | s16 | pulses per quarter note; 480 on the discs |
| +0x26 | u16 | not read |
| +0x28 | u32 | handle word, in a part of a group only: bits 24 to 28 its kind, bits 16 to 23 its index in the group |
| +0x2C | 176 bytes | room for the playing part's state; what the file has there means nothing |

The event stream is described in [50-midi.md](50-midi.md). A new driver may keep a part's state elsewhere, but
three things of the original's way are to be kept:

- **A sequence without a group has no such room.** From +0x28 on there may be events already, which nobody may write to, at
  loading neither. This holds for all versions with music.
- **The kind in the handle word is data.** It is 3 in ordinary parts. In parts whose event stream is empty
  (the bytes 00 FF 2F 00) of some banks on the discs (`VHUB`, `READ`, `CRAB`) it is 0, and +6 is 0 too. Such a
  part counts as playing, but its events are never read, so it does not end; see "Silent parts" in
  [50-midi.md](50-midi.md).
- When a part of a group starts, the byte at +0xDC of its block is set to 0. With the event stream at 0xDC
  this is its first delta time; it is 0 in every part on the discs, so nothing changes.

## 6. Loading

### Commands

These six work on both remote services ([10-module.md](10-module.md)) with the same arguments. On the loading
service (0x123457) the function number is the command number, a load does not hold up other commands, and an
unknown number returns 0. The result is one word.

| Command | Export | Words | Loads |
|---|---|---|---|
| 0x02 | 9 | 0: byte offset in the file; from word 1: file name, ended by a 0 byte | a bank from a file |
| 0x03 | 10 | 0: sector; 1: byte offset | a bank from the disc by position |
| 0x04 | 12 | as 0x02 | a sequence file from a file |
| 0x05 | 13 | as 0x03 | a sequence file from the disc |
| 0x57 | 111 | 0: address in the main processor's memory | a bank from there |
| 0x59 | 113 | 0: address in IOP memory | a bank from there |

(Exports 9 and 12 take the name first, then the offset.) The byte offset may be any size: 3 sectors less and
6144 bytes more is the same place. Sector 0 cannot be used. Exports 9, 10, 111 and 113 are the functions the
commands call.

The result is a *handle*, never 0: the address in IOP memory of part 1's copy, or of the sequence data. It
stays the same until the bank is unloaded. The result 0 means failure; command 0x52 (export 103) then returns
a reason:

| 0x52 returns | Reason |
|---|---|
| 0 | no failure since the last bank load began |
| 0x30 | the disc library refused to start a read |
| other values below 0x100 | the disc library's error code after a read |
| 0x100 | the file did not open |
| 0x101 | a file or the main processor's memory gave fewer bytes than asked |
| 0x102 | no IOP memory |
| 0x103 | no SPU memory |
| 0x104 | an SPU transfer of another load is running |
| 0x105 | the SPU transfer did not start |

The value is set to 0 when a bank load begins (for 0x02 only after the file opened, but 0x100 is stored if it
did not). Commands 0x04 and 0x05 do not reset it, and do not set 0x100. Failures that are only about the
contents leave it 0: a wrong container kind for example.

Failures also call the error report with a code and up to four values ([10-module.md](10-module.md)):

| Code | Values | When |
|---|---|---|
| 0x0E | | the container table, or a piece of the samples, was not read |
| 0x54 | | container kind neither 1 nor 3 |
| 0x0F | size | no IOP memory for part 1 |
| 0x10 | | no IOP memory for the samples' buffer |
| 0x11 | | part 1 was not read |
| 0x12 | | the samples were not sent; follows one of the next four |
| 0x19 | | an SPU transfer of another load is running |
| 0x1A | size | no free SPU block of this size |
| 0x1B | size, address | the SPU memory at the header's address is not free |
| 0x13 | | part 3 of the bank failed |
| 0x17 | size | no IOP memory for the sequences |
| 0x5B | bank id | a sequence block names a bank that is not loaded (the load goes on) |

### Order of a bank load (0x02, 0x03, 0x57)

1. Read the 0x20 bytes of the container; check the kind.
2. Allocate IOP memory for part 1, purpose 1, plus 4 bytes if the part count is 3 or more. With a count of
   exactly 3 the bank begins 4 bytes into the block.
3. Allocate the samples' buffer: the size of part 2, purpose 8, which means "or as much as there is". If the
   allocator gives more than asked, only the size asked is used.
4. Read part 1.
5. Until all of part 2 is done, read the next piece, as long as the buffer (the last one shorter), and send it
   to SPU memory right after the piece before. Each transfer has ended before the next read starts. The first
   piece also allocates the SPU memory (below).
6. Make the bank ready: every sample offset (all tones of a music bank, the grains of type 1 of a block bank)
   becomes `offset + SPU address of the samples`, and the bank goes to the end of the list of its kind.
7. Free the samples' buffer.
8. With 3 parts, load the sequence file at part 3 as command 0x05 does. If this fails, the bank is unloaded
   again and the result is 0.
9. Call the game's bank hook, if there is one, with the handle and 1.

A failure frees what was allocated, with one exception: **SPU memory is lost** when it was allocated and then
a piece cannot be sent, or a piece after the first cannot be read, because nobody frees it.

A bank whose part 2 is empty cannot be loaded in US: step 3 asks for 0 bytes, gets no buffer and fails with
code 0x10. (See PAL.)

### From IOP memory (0x59)

The same, with these differences: the caller has the whole file in IOP memory; part 1 is copied into a new
block; the samples are sent from the caller's memory in one transfer, without a buffer; the sequences are
copied too. The caller may free the file when the command returns. **A failure to get SPU memory or to send is
not noticed**: the reports come and 0x52 tells the reason, but the load goes on and returns a handle. Without
SPU memory the offsets of the tables have not been made into addresses, and step 6 writes to wild addresses
*(read, not run)*. A new driver should return 0 here.

In US an empty part 2 is no error here if +0x2C is not 0: that much SPU memory is taken, and a transfer of 0
bytes is made. With +0x2C = 0 too, it is the failure just described. A new driver may load such a bank without
SPU memory.

### SPU memory

With flag 0x4 the driver allocates the number of bytes at +0x2C of the header, by its usual choice
([10-module.md](10-module.md)): blocks are multiples of 64 bytes. Without it the driver takes that many bytes
at the header's address, which must be free. The samples begin at the start of the block. The size is not
compared with the size of part 2.

Sending a piece takes a free SPU DMA channel (channel 0, else 1, else it waits, looping, until one is free),
sets the channel's interrupt handler and calls `sceSdVoiceTrans(channel, 0, buffer, SPU address, size)`: mode
0 is a write by DMA. The size is that of the piece, not rounded. A result below the size is error 0x105.

The end of the transfer is waited for in a loop, without sleeping. Threads with a lower priority stand still as
long: in the simulator 8 ms for 144 KB and 58 ms for 1 MB. While a piece is read they run. A replacement has to do
the same, because a game can notice it: what other modules answer comes later during a load. This is so up to
2.9.8.

### Reading from the disc

A read of *N* bytes at a byte position, whatever it is for, goes through one 2048-byte buffer in the driver
that remembers which sector it holds:

1. If *N* is below 2048 or the position is not the start of a sector: the sector is read into the buffer,
   unless the buffer holds it already; the bytes wanted are copied from there.
2. The whole sectors that follow are read straight to their destination in one read.
3. A rest of less than a sector goes through the buffer like the first.

So the position of the reads on the disc and their number are fixed. For the music bank at sector *s* with
parts at 0x20 (0x9E8 bytes), 0xA08 (0x5A170) and 0x5AB78 (0x9EBC), and enough IOP memory:

| Read | Sectors | For |
|---|---|---|
| 1 | *s*, 1 | container, first 2016 bytes of part 1 |
| 2 | *s* + 1, 1 | rest of part 1, first 1528 bytes of the samples |
| 3 | *s* + 2, 179 | samples |
| 4 | *s* + 181, 1 | end of the samples, sequence file header, first 1144 bytes of the sequences |
| 5 | *s* + 182, 19 | sequences |
| 6 | *s* + 201, 1 | end of the sequences |

If the samples' buffer is smaller than part 2, each piece is a read of its own by these rules.

The buffer keeps its sector between loads; a later load that starts with this sector does not read it again,
even from another disc. A failed read of one sector empties the buffer. Before each read (each *N*, also when
the buffer has all the bytes) the driver waits until the disc is idle and tells the main processor's status
words that the disc is busy, and afterwards that it is not, with the error; see [10-module.md](10-module.md).
A read is not tried again after an error by the loader itself. If the disc access of command 0x2A is on, the
reads go through its queue and are cut into its pieces ([70-streams.md](70-streams.md)), with 50 tries: with
the games' 0x2000 bytes of command 0x2A no read is longer than 2 sectors. If not, they are plain `sceCdRead`
calls with 100 tries.

Only one read is made at a time (the loads and export 98, which is this reading function: sector, byte offset,
size, destination; result 1 or 0). But the position of the load in progress is kept once for the whole driver:
two loads at the same time, one on each service, spoil each other *(read, not run)*. The game must not do
that; a new driver should let the second one wait.

Two faults in step 1 come from the sequence file's 16-byte header, which is read into the same buffer. A new
driver should read it to a place of its own.

- If the header crosses the end of a sector (it begins in its last 15 bytes), it is read wrong and the load as
  a rule fails. No bank on the discs has it there.
- The first 16 bytes of the sector in the buffer are overwritten by the header. If the next load starts with
  the same sector at a position below 16, it sees these bytes. This needs a bank smaller than a sector.

### Reading from the main processor's memory

The data must be written back from the cache before the command. The reads are SIF transfers of multiples of
16 bytes, at most 0x3FFF0 bytes each, straight to the destination, one after the other; what does not fill 16
bytes at the start or the end goes through a small buffer, so up to 15 bytes before and after the data are
read too. The bank's address should be a multiple of 4.

### Reading from a file

The file is opened for reading only with the IOP's `open`, moved to the offset, read with one `read` per read
of the list above (no sectors, no buffer), and closed.

### Sequence files (0x04, 0x05)

1. Read the 16 bytes of the header. Nothing in it is checked.
2. Allocate IOP memory for the data, purpose 3, and read the data.
3. Link it: a sequence block looks up its bank by id, once, now. If the bank is not loaded, error 0x5B is
   reported and the block can never be played; loading the bank later does not help. The block, or the group
   and then each of its blocks, goes to the end of the list of sequences.

The result is the address of the data. The bank hook is not called.

### IOP memory

All these allocations go through a pair of functions that export 97 can replace: allocate (size, purpose,
pointer for the size really given) and free (address). A 0 for either puts the driver's own back. The third
argument is 0 except for purpose 8, where the function must fill it with a size that is not 0; the driver does
not set it before, and with 0 there a load never ends. Purposes: 1 a bank, 3 sequences, 6 the ring, 7 command
0x39, 8 the samples' buffer; the others are on the pages that use them. The driver's own functions are
described in [10-module.md](10-module.md).

## 7. Unloading

**Command 0x06** (export 11): word 0 the bank's handle. The result is always 0.

| Case | Report |
|---|---|
| handle 0 or -1 | error 0x14, nothing happens |
| not a loaded bank | error 0x16 if the word at the address is `SBlk`, else 0x15; nothing happens. The address is read before it is checked |

Otherwise, in this order:

1. The bank hook is called with the handle and 0.
2. A music bank that came with sequences: these are unloaded as by command 0x07.
3. All playing sounds made from the bank's records are stopped, with their voices cut instead of released:
   their `VOLL` and `VOLR` become 0 at once, and the key-offs follow in the next tick
   ([20-voices.md](20-voices.md)).
4. The bank leaves the list; its SPU memory is freed (a size of 0 reports error 0x5D); its IOP memory is
   freed.

Consequences to know:

- Music that came with the bank is stopped in step 2, not 3, so its notes are *released*. A release longer
  than 0 goes on sounding from SPU memory that is free and may be written by the next load.
- A block sound with grains to run on a stop (type 0x2B) runs them all in step 3, and if they start a voice
  the sound stays active and plays on, from SPU memory and with a record that are both freed. A new driver
  should cut it.
- Sounds of other banks that use this bank's programs through a link (section 8), and sequences loaded
  separately that name this bank, are not stopped and keep pointing at the freed memory. The game must stop
  them first, and send command 0x08 after the unload to remove the links. Sequences cannot be linked anew;
  they must be unloaded too.
- **Memory leak.** For a bank with 3 parts the free function gets the handle, not the address the allocation
  gave: 4 bytes more. sysmem frees only an address that is a multiple of 256 (so ps2sdk's source of it says),
  so the call fails, unnoticed, and the block of part 1 is lost at each unload: 680 to 2,984 bytes, rounded up
  to 256, for a music bank of the discs. The samples' SPU memory and the sequences are freed properly. A new
  driver should free the address it was given.

**Command 0x07** (export 14): word 0 the handle of a sequence file; no result. All sounds of all music banks
whose record points at this data are stopped, with release, and the records lose the link, so that they cannot
be started until command 0x08 finds new data with their id. A record of kind 4 that names a part of a group by
the part's own id is overlooked when the group goes: its sound is not stopped and its link points at freed
memory *(read, not run)*; a new driver should treat it like the others. Then the data and all parts of a group
leave the list, and the memory is freed. A handle that is not a loaded sequence file is not detected and
crashes the driver *(read, not run)*; a new driver should ignore it. The handle of a bank's own part 3 is not
known to the game.

At shutdown ([10-module.md](10-module.md)) all music banks, then all block banks, then all sequences are
unloaded in this way, in load order.

**Hook.** Export 107 sets a pointer to a table of two functions. The first is the bank hook: called with
(handle, 1) after a bank load and (handle, 0) before an unload, in the thread that serves the command. (The
second is about volume channels.) Export 110 calls it with 1 again for every loaded block bank.

## 8. Links: command 0x08

Command 0x08 (export 15; no words, no result) connects the records of all loaded music banks. The game sends
it after loads and after unloads. Until then a record of kind 4 or 5 has no music (error 0x1C or 0x59 when
started), and **a tone sound must not be started from a bank loaded since the last command 0x08**: its bank
reference is still an id, which the driver takes for an address *(read, not run)*. A new driver should start
nothing.

It goes through the music banks in load order and through each bank's records in index order:

| Kind in the file | Afterwards |
|---|---|
| 1 to 3 | the record uses the programs of its own bank; the id at +4 is ignored |
| 4, 5 | as above, and the record is connected to the first loaded group or sequence block with the id at +0xC. If there is none, error 0x5A with the id is reported and the record cannot be started |
| 6 | becomes a copy of record +0x16 of the bank with id +4 |
| 7 | the same, but takes only the kind and the program from there |
| 8, 9 | like 6 and 7, the bank found by its number |
| 10, 11, 12 | becomes kind 0, 1 or 2 with its own program, note and so on, but the program is one of the bank with number +4. Kind 0 cannot be started |
| others | nothing; cannot be started |

For kinds 6 and 8 the fields taken are: kind, program, note, fine, volume, volume channel, pan. The other
record is taken as it is at that moment: if it is itself a link that has not been resolved yet, the copy is of
kind 6 to 12 and cannot be started. Links to a record of kind 4 or 5 do not work: starting one reads a wild
address *(read, not run)*. A new driver should start nothing.

A link that found its bank is resolved anew from the file's values (+8 and +0xC) by each later command 0x08.
If the index at +0x16 is not below the other bank's number of records, the record cannot be started, and is
tried again later. **If the bank itself was not found, the record cannot be started and the id is lost**:
later commands 0x08 look for id 0, or number 0, instead. Banks must therefore be loaded in full before the
first command 0x08.

Music that plays goes on through this command: it changes nothing in playing sounds.

The discs use none of the links; there the command only connects each level's one record to its group.

## 2.6.8

As in 2.8.2, the section behind this one, with one difference: the state and the error of the reads from the
disc go to two registers of the main processor ([10-module.md](10-module.md)). The formats are the same.

- The disc of *Jak and Daxter* has 23 different block banks with 1047 sounds, and 21 music banks with one
  sequence each. All of them play the same with a second run of the original.

## 2.8.2

The differences from US. The formats are the same, but the driver knows neither the name block nor the user data
of a block bank: flags 0x100 and 0x200 and the offsets for them are not looked at, and such a bank loads and
plays. The disc of the prototype has four different block banks, with 385 sounds, and nine music banks.

- **Loads.** Only commands 0x02 to 0x05 and exports 9, 10, 12 and 13 exist. There is no load from the main
  processor's or the IOP's memory. All that "Order of a bank load", "Reading from the disc" and "Reading from a
  file" say holds, but the bank hook does not exist.
- **Two reads at once.** The reading function, export 98, has no guard. A call while a load is under way, or two
  loads at the same time, one on each service, use the same buffer and spoil each other *(read, not run)*. A new
  driver lets the second one wait.
- **Unload: the handle.** Command 0x06 has no result, the reply word keeps what it had. -1 is not refused: the
  original reads from the address and crashes. A new driver reports error 0x14, as for 0.
- **Unload: the order.** The sounds made from the bank's records are stopped first, with their voices cut, then
  its SPU memory is freed, and only then its own sequences are unloaded. So music that came with its bank is
  *silent at once*, and is not released as in US.
- **No memory leak.** The memory of part 1 is freed with the address that the allocation gave, for banks with 3
  parts too.
- **0x07** looks at the link of every record of every music bank, whatever the record's kind. This makes no
  difference with valid banks *(read, not run)*.

## 2.9.5

The format of block banks is that of US, but grains 0x05 and 0x06 can name a sound and there is a grain 0x07
([60-blocks.md](60-blocks.md)). The disc of *Ratchet & Clank* has 21 different block banks, one by itself and 20 in
compressed files: container kind 3 with two parts, part 1 at 0x18, flags 4, up to 305 sounds and 1,807,404 bytes; no
names, user data or children. There is no music bank. The differences of the driver from US:

- **Place and size of the samples**: exports 9, 10, 111 and 113 take them, as in PAL, with error 0x69.
- **A bank with an empty part 2 loads**, as in PAL, with the same defect if +0x2C is not 0 at its unload; a new
  driver should take it as 0.
- **Export 118** gives the size of a bank's memory in the sound chip, as in PAL.
- **Music banks, sequences and their files** load, are linked by 0x08, are given back and give the errors of US.
  Nothing can play them. The links between banks (kinds 6 and up) are made as in US.
- As in US and not as in PAL: the hash of names *(read, not run)*, the flags of the records of block sounds, of
  which none is cleared, and messages, which are always printed.

## PAL

The format is the same but for the grains named below. All 44 different banks of the US disc are on the PAL
disc, byte for byte, and no others. Differences of the driver:

- Exports 9, 10, 111 and 113 take two more arguments at the end, an SPU address and a size; the commands pass
  0 for both. A size other than 0 replaces the size to allocate (+0x2C); if it is smaller than the bank asks
  (+0x2C of a music bank, +0x28 of a block bank), error 0x69 (given, needed) is reported and the load goes on.
  An address other than 0 replaces the header's address and clears flag 0x4, so the block at this address is
  taken.
- A bank with an empty part 2 loads, by 0x59 too: no buffer and no SPU memory. None is freed at its unload if
  +0x2C is 0. *Defect:* if it is not, that many bytes at the header's address are freed though they were never
  taken, and the memory list is wrong from then on; a new driver should take +0x2C as 0 in this case.
- Export 118 returns the size of a bank's SPU memory (+0x2C, or the size given to the load). It does not check
  the handle, not even for 0; a new driver should return 0 then.
- The free function gets the address the allocator gave, for banks with 3 parts too.
- Command 0x08 knows no links between banks: every record uses its own bank, whatever its kind and the id at
  +4, and kinds 4 and 5 are connected to their sequences as in US.
- Records of kinds 1 to 3 are linked but do not play ([30-sounds.md](30-sounds.md)).
- The name hash is the absolute value of the sum, mod 32.
- Grains 0x05 and 0x06 with a negative index at +0x14 have a name at +0x18, and there is a grain 0x07
  ([60-blocks.md](60-blocks.md)). No bank on the disc has them.
- Bit 0x4000 of the flags of every block sound record is cleared at loading; the driver uses it
  ([60-blocks.md](60-blocks.md)).
- The message printed when the disc library refuses the read of a single sector can be turned off with the
  driver's other messages.
- The stopping of sounds in command 0x07 holds the tick off meanwhile.

The faults named above (lost SPU memory after a failed piece, a failed 0x59 that is not noticed, the two of
the sequence file's header) are in PAL too.

## 2.9.13

Differences from PAL. The scenarios are those of `sc_banks.py` that name the version,
`banks3.waits_for_a_channel` and `banks3.tones_do_not_play`, and two in `sc_sounds13.py`.

**Block banks** have the format of section 3, whatever the number at +4 is. What is new:

- The s8 at +5 of a sound record, which was not read, is the most sounds of this record that may play at once. It
  counts if flag 8 is set, and the flags 0x10 and 0x20 say what gives way ([30-sounds.md](30-sounds.md), "Limits
  for a sound").
- Grain 0x08 has an index at +0x14 and, if that is below 0, a name at +0x18, like 0x05 and 0x06; 0x2C has two s16
  at +8 ([60-blocks.md](60-blocks.md)).

**Music banks and sequences** load by all commands, are linked by command 0x08 and unload as in PAL, with the group
blocks that PAL takes. None of their records can be started ([50-midi.md](50-midi.md)).

**Loading.** Commands, results, reads and transfers are those of PAL, but:

- After a wrong container kind (error 0x54) command 0x52 gives 0x107, which is new. It was left at 0.
- **0x59 says when it has failed.** If there is not enough SPU memory for the samples, or they can not be sent,
  error 0x12 follows the reports that PAL makes, too, the result is 0, and the bank's memory is freed. The reason,
  0x103 or 0x105, is what 0x52 gives.
- With both DMA channels taken, a load sleeps for 33,000 µs and looks again, so it gets a channel up to so much
  later than it is given back. PAL looks in a loop.
- The end of a transfer is waited for asleep, on a semaphore that the transfer's interrupt signals, and not in a
  loop: threads with a lower priority go on running.

SPU memory is still lost if a later piece of the samples can not be read or sent. A replacement gives it back.

**Unloading** a bank does not run release parts any more ([30-sounds.md](30-sounds.md)).

**On the discs** of *Going Commando* (two editions) are 124 different block banks, 91 on each: format 1, container
kind 3, two parts, part 1 at 0x18, flags 4, without names and user data. They have up to 259 sounds and 2,552 to
1,704,940 bytes. No music bank was found.

## 3.0.0

Differences from 2.9.13. The scenarios are those of `sc_banks.py` and `sc_banks3.py` that name the version.

- **Block banks** have the format of 3.1.3: the header of 0x40 bytes, grains of 8 bytes and the grain data, see
  "Block banks" there. Numbers 0 and 1 at +4 are refused with error 0x71 by commands 0x02, 0x03 and 0x57 and their
  exports; the result is 0, and command 0x52 gives 0. Command 0x59 does not check it; a replacement refuses there
  too. A sample's address is added once for each grain, a *defect* as there. The types 0x09 and 0x2C, and what they
  need, are those of 3.1.3 as well.
- **Music banks and sequences** are those of PAL, group blocks of version 1 included, and their records can be
  started, but for tone sounds.
- **Loading in pieces** (0x6A, export 129) is not there.
- **Waiting.** With both DMA channels taken a load looks for one in a loop, and gets it as soon as it is given back.
  The end of a transfer is waited for in a loop too, not asleep: threads with a lower priority than the load stand
  still until then. Both are as in PAL.
- *Defect:* **0x59 without enough SPU memory** for the samples reports its errors (0x20 and 0x1A) and command 0x52
  gives 0x103, but the result is the bank all the same, without samples. When it is unloaded, SPU memory is given
  back that it never had, and can be given out twice after that. A replacement does what 2.9.13 does: result 0 and
  error 0x12, with nothing kept.
- **Unloading** is as in 2.9.13; music goes as in PAL.

## 3.0.1

As 3.0.0. Reads from the disc, for loads by sector and export 98, are made with 100 tries and `spindlctrl` 1; there
is no queue of streams that they have to wait for.

## 3.1.3

Differences from 2.9.13. The scenarios are in `sc_banks3.py`; those of `sc_banks.py` that name the version hold too.

### Block banks

Only a new format is taken, in which the grains are smaller and share their data. The container is as before.
Part 1 begins with a header of 0x40 bytes:

| Offset | Type | Meaning |
|---|---|---|
| +0 to +0x2F | | as in section 2, but the number at +4 is 3. Any number from 2 up (unsigned) is taken, and read in the same way |
| +0x30 | u32 | 0; the driver's own when loaded |
| +0x34 | u32 | offset of the *grain data* |
| +0x38 | u32 | offset of the name block, with flag 0x100 |
| +0x3C | u32 | offset of the user data, with flag 0x200 |

Name block and user data are as in PAL.

**Sound record**, 12 bytes as in section 3, with the limit at +5 as in 2.9.13. The offset of the first grain counts
from the grain table, whose grains are 8 bytes now; a record without grains has -8 on the discs.

**Grain**, 8 bytes:

| Offset | Type | Meaning |
|---|---|---|
| +0 | u32 | bits 24 to 31 the type; bits 0 to 23 the argument |
| +4 | s16 | delay before the grain, in ticks |
| +6 | s16 | 0 on the discs, not read |

| Type | Argument |
|---|---|
| 0x01, 0x04 to 0x09 | an offset without a sign from the start of the grain data. There is what used to be at +8 of the grain |
| 0x1A | one number without a sign |
| others | three s8: the first in bits 0 to 7, the second in bits 8 to 15, the third in bits 16 to 23 |

What lies in the grain data, at multiples of 4:

| Type | Bytes | Contents |
|---|---|---|
| 0x01, 0x09 | 24 | a tone record (section 4), with new flags |
| 0x04 | 16 | an oscillator, as at +8 to +0x17 of the old grain |
| 0x05, 0x06, 0x08 | 32 | s32, s32, 4 bytes not read, s32 index of a sound, char[16] name |
| 0x07 | 32 | s32, s32, 24 bytes for the extension |

The meaning of all of it is in [60-blocks.md](60-blocks.md). Grains may share data, also those of different
sounds. At loading the address of the samples is added to the sample offset of the tone of each grain of type
0x01. *Defect:* it is added once for each grain, so if two of this type share a tone, both play from a wrong
address, outside the bank. A replacement adds it once for each tone. No bank on the discs shares one. Nothing is
added for type 0x09: such a tone without the flag for noise begins at the offset as it stands, near the start of
the sound chip's memory. A replacement has to do the same.

A bank of the old format, number 0 or 1, is refused with error 0x71 by commands 0x02, 0x03 and 0x57 and their
exports: the result is 0, command 0x52 gives 0, and nothing stays allocated. This is found out before the
samples are read. Command 0x59 and the load in pieces do not check it, and the grains are then garbage. A
replacement refuses there too, in the same way.

**On the discs** of *Sly 2* and *Sly 3* there is no file system for the banks; the games read them on their own.
There are 43 different block banks on the first and 39 on the second, all of format 3 with container kind 3, two
parts, part 1 at 0x18 and flags 4, without names and user data. No music bank was found.

### Music banks and sequences

The formats of sections 4 and 5 are unchanged but for the group block: the halfword at +4 must be 2 or above
(signed). A group with a lower one, as on the older discs, is refused after it has been read: error 0x79 is
reported, its memory is freed, and command 0x52 gives the new reason **0x107**. If it came with a bank, error 0x13
follows and the bank is unloaded again. The bank hook hears nothing of such a bank, neither of its load nor of this
unload. Data that begin with neither `MID ` nor `MMID` are taken without a word, but no record finds them:
command 0x08 reports error 0x5A.

Otherwise music banks load, are linked and are unloaded as in 2.9.13, and nothing of them can be started
([50-midi.md](50-midi.md)).

### Loading

- Commands 0x02 to 0x05, 0x57 and 0x59 have the same words, results, reads and transfers.
- The values of error 0x54, for a wrong container kind, mean nothing.
- Errors 0x0E and 0x11 now have a value: what command 0x52 gives.
- If the main processor's memory can not be fetched, 0x57 fails: error 0x0E or 0x11 with 0x101, result 0, and
  the memory in the sound chip is given back if the first piece of the samples failed.
- *Defect:* 0x59 without enough SPU memory for the samples never comes back: it waits for a transfer that was not
  begun. A replacement does what 2.9.13 does. This is so in 3.1.4 and 3.1.7, too.
- With both DMA channels taken, a load looks for one in a loop again, and gets it as soon as it is given back.
- The end of a transfer is waited for asleep, as in 2.9.13. Before each transfer to the sound chip, when the
  channel has been taken, the driver empties this semaphore: it calls PollSema until that finds nothing, as a rule
  once. The answer has no other effect. It is the same for all loads and in the later versions. On the console it
  can not be noticed; in the simulator it is a call that takes 10 µs.

*Defect:* SPU memory is lost as in US if a later piece of the samples can not be read or sent. That happens when
the buffer for them is smaller than part 2. A replacement gives it back.

### Loading in pieces: command 0x6A

The game hands over the file of a bank piece by piece, in IOP memory. The command waits until the piece has been
used, so the next one may be put in the same place.

| | Words |
|---|---|
| command 0x6A | 0: address of the piece in IOP memory; 1: its size |
| the same on the loading service | also 2: address in the sound chip's memory; 3: size there; 0 for none |
| export 129 | the same four |

Place and size are as for the other loads (see PAL). They count with the piece that brings the first bytes of the
samples; those given before are not looked at. Later pieces must bring the same ones or 0. *Defect:* if they do
not, the rest of the samples goes to the new place, which has not been allocated, and the unload frees the wrong
memory. A replacement does not look at them either.

| Result | Meaning |
|---|---|
| 0 | failed; everything is freed, and the next piece is the first of a new load |
| 1 | more is wanted |
| 2 | more is wanted, and the samples have begun |
| 3, 4 | more is wanted: the header of the sequences, their data |
| other | the handle: the bank is loaded |

- An address of 0 gives up a load that has begun and frees all of it. The result is 0.
- There is one load in pieces at a time for the whole driver. A piece is always taken for the next of the load
  that has begun, whichever service or export it comes to.
- The first piece must hold the container table and what lies between it and part 1. With less, the driver reads
  what lies behind the piece. A replacement reports error 0x54, gives 0, and command 0x52 gives 0x107.
- Bytes after the end of the file, in the last piece, are ignored.
- The samples are sent to the sound chip as they come, each piece with one transfer.
- Errors are reported as for the other loads. Command 0x52 gives the reason, but a load in pieces **does not
  set it back to 0**.
- **The bank hook is not called** when the load is complete. It is when the bank is unloaded.

**Where a piece may end.** In part 1 anywhere. Among the samples a piece whose end is not at a multiple of 16 bytes
from their start leaves a rest, which waits for the next one:

- If the next piece brings exactly the bytes that are missing to 16, all is well.
- If it brings more, it fills up the 16 bytes, and **what comes after them in the same piece is lost**. The result
  is 2. The load then wants the lost bytes once more, and is complete when they have come. A replacement has to do
  the same.
- *Defect:* if it brings fewer, the driver takes the missing bytes from the memory behind the piece. A replacement
  waits for more.

The 16 bytes that were filled up are sent from a buffer of the driver's own, in a transfer of 16 bytes. The sound
chip takes 64 at a time, so 48 more bytes behind that buffer get into its memory, which are the driver's and not
the bank's. The next piece writes over them. If a voice that dies away still plays there, from a bank unloaded
before, it plays them until then, and can end by a mark in them. This is not to be copied: what the bytes are
depends on where a driver keeps its variables. So with every transfer whose size is not a multiple of 64.

*Defect:* among the sequences of a music bank a piece must not end right after the 16 bytes of their header, or
within the 15 bytes after them: their data then come to a wrong place in memory, partly outside their own. A
replacement takes pieces that end there.

A group of sequences in the old format gives the result 0 with error 0x79 alone, without 0x13, and command 0x52
gives 0x107. *Defect:* the load is not freed then. Every later piece, of another bank too, gives 0 until the load
is given up with address 0, and the bank's memory on the IOP is lost even so. A replacement frees everything at
once, and the next piece begins a new load.

A bank with an empty part 2 has the result 1 after its last byte, and is loaded with one more piece, which may have
size 0. A replacement has to do the same.

### Unloading

As in PAL, with its defect for an empty part 2 with a size at +0x2C, for which PAL says what a new driver does.

## 3.1.4

Differences from 3.1.3:

**No sequences.** Commands 0x04, 0x05 and 0x07 are gone ([10-module.md](10-module.md)). A music bank with a third
part loads without it: error 0x82 is reported, part 3 is not read, and the result is the bank. The records of
kinds 4 and 5 then stay without music, and command 0x08 reports error 0x5A for each. *Defect:* the memory of such
a bank is lost when it is unloaded, because the free function gets the handle, which is 4 bytes more than the
allocator's address, as in US. A replacement frees it.

**A place that belongs to the caller.** Exports 9, 10, 111, 113 and 129 have one more argument at the end. If it
is not 0, the place in the sound chip's memory is the caller's: the driver does not allocate it, and does not
free it at the unload. The place is the address given to the export, or else that of the header. With export 129 it
counts, like the place, with the piece that brings the first samples. The commands pass 0. *Defect:* with flag 0x4
in the header and no address given, the driver allocates as usual and then never frees it. A replacement frees at
the unload what it has allocated.

**Loading in pieces** is as in 3.1.3, with the results 1 and 2 and the bytes that are lost after a rest. But a
bank with three parts can not be loaded in this way. The first piece that has bytes of part 3 gives error 0x82
and the result 0, and so does every later one: the load is not freed, and must be given up with address 0.
Command 0x52 stays at 0. A replacement has to do the same.

**Unloading** keys off the block sounds of the bank that play, but does not wait for them and does not silence
them ([30-sounds.md](30-sounds.md)). The bank's memory is given back at once, on the IOP and in the sound
chip. *Defect:* the sounds that die away still use both. What is loaded to the place in the sound chip in the
meantime is heard in their release, and a replacement does the same. What the driver reads of the bank itself
for later commands, oscillators and limits lies in memory that belongs to others then; as long as nobody has
written there all goes on as if the bank was still loaded. A replacement does not read that memory. For it all
goes on for these sounds as if the bank was still there. A bank loaded later at the same address has nothing
to do with them: its limits, flag 2, export 30 and unloading do not see them.

**On the disc** of the demo are 30 banks of format 3, with container kind 3, two parts, part 1 at 0x18 and
flags 4, and six of the old format, which are refused.

## 3.1.4, pre-release 24

As in 3.1.4, with these differences:

- **Unloading** silences the sounds of the bank first, as in 3.1.3 and 3.1.7.
- **Loading in pieces.** The result is 1 for each piece but the last, pieces may end anywhere among the samples, and a
  bank with an empty part 2 is loaded with its last byte, all as "3.1.7" says, with the same defect. A bank with
  three parts can not be loaded in pieces, as in 3.1.4.
- **While no DMA channel is free**, a load sleeps for 33,000 µs and looks again, as in 2.9.13 and 3.1.7.
- **The end of a transfer** to the sound chip does not wake the load. It asks whether the transfer is over, and if not,
  sleeps for 1,666 µs and asks again. So each transfer takes at least that long, and its end is seen up to
  1,666 µs late: a bank of 256 bytes of samples takes 1.85 ms in the simulator, not 0.19. A
  replacement has to take that time, too: a program can see when the answer comes.
- **A lost interrupt** *(read, not run)*. If the end has not been announced after 901 rounds, 1.5 s, the driver asks
  the sound chip itself. If that says that the transfer is over, the driver gives the channel back and takes it as
  failed: a load in pieces begins the same transfer again, up to three times in all, and then prints that it gives up
  and returns 0, without an error and without freeing anything. The other loads go on as if all was well. If the chip
  is still at work, the driver goes on waiting. A replacement need not do this.
- **Reads from the disc**, for loads by sector and export 98, are made with 100 tries and `spindlctrl` 0. There is no
  queue of other reads that they have to wait for.

## 3.1.7

Differences from 3.1.4:

**Grains.** Types 0x0A and 0x0B also have an offset into the grain data, 20 bytes each
([60-blocks.md](60-blocks.md)).

**Loading in pieces.**

- The result is 1 for each piece but the last, wherever it ends.
- Among the samples pieces may have any size, as long as each brings at least the bytes that are missing to a
  multiple of 16. The defect for one that brings fewer is still there; a replacement waits for more.
- With an empty part 2 the bank is loaded with its last byte.

*Defect:* **with an empty part 2** the result of the other loads is unpredictable. No bank on the disc has one. A
replacement does what is said for PAL.

While no DMA channel is free, a load sleeps for 33,000 µs and looks again, as in 2.9.13. 3.1.3 and
3.1.4 looped, and got a channel as soon as it was given back.

**Unloading** silences the sounds of the bank first, as in 3.1.3.

## 3.1.7 with music

Block banks are as in 3.1.7. The scenarios are in `sc_music3.py`, and those of music in `sc_banks.py` hold too.

**Banks with sequences and sequence files** load, are linked by command 0x08 and unloaded as in 3.1.3, with
commands 0x04, 0x05 and 0x07 and exports 12 to 14. The group block must be of version 2 or above, and is refused
in the same way if it is not: error 0x79, for a bank 0x13 too, and 0x107 from command 0x52. The bank hook hears
of a bank with sequences when it is loaded and when it is unloaded, but not of one that is refused, nor of
sequence files. What is new in sequence blocks is in [50-midi.md](50-midi.md). Error 0x82 does not occur, and
the memory of a bank with sequences is not lost. Music of the bank that plays is stopped as in PAL: its voices
are keyed off and die away, or are silenced if it is paused.

**In pieces.** The sequences may come in pieces as well. The result is 1 for every piece but the last, also
among the sequences. As in 3.1.3 a piece must not end right after the 16 bytes of their header, or within the 15
bytes after them (*Defect;* a replacement takes pieces that end there). A group of the old version gives 0 with
error 0x79 alone, and the load is then not freed until it is given up, as in 3.1.3; there, too, is what a
replacement does.
