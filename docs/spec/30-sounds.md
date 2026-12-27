# Sounds and their handles

This page was confirmed by running the original in the simulator with banks made for the purpose
and with the disc's own; what was not run is marked *(read, not run)*.

A *sound* is one thing started by a play command: a tone sound, a piece of music, a block sound or a stream.
This page says how sounds are numbered, started, changed, faded, paused and ended, whatever their type. What
a type does while it plays is on its own page. Command numbers are those of the remote service
([10-module.md](10-module.md)); "word 0" is a command's first 32-bit argument.

## Types and pools

| Type | What | Started by | Pool | Details |
|---|---|---|---|---|
| 0 | tone sound: tones of an instrument | 0x11, record kinds 1 to 3 | 48 | here, [voices](20-voices.md) |

## Handles

A handle is 32 bits:

| Bits | Meaning |
|---|---|
| 0-15 | serial number of the slot's use |
| 16-23 | index of the slot in the pool of its type, from 0 |
| 24-28 | type, 0 to 5 |
| 29-30 | 0 |
| 31 | 1 while the sound plays |

Each slot keeps its own serial number. It is 1 when the driver starts up; every use of the slot adds 1
first, and after 0xFFFF comes 0. So the first block sound of a session is 0x85000002, and a second one that
plays at the same time is 0x85010002. A new sound takes the free slot with the lowest index. When the sound
ends, bit 31 of the slot's value is cleared.

A handle given to a command is compared, all 32 bits, with the slot's present value. Equal means the sound
plays. Anything else, such as a sound that ended or a slot used again, is a stale handle. A stale handle is
not an error: commands that change something do nothing and print nothing, and commands with a result return
the value given for them below.

One kind of invented value is not stale in the original: the value of a slot that is free. That is a handle
with bit 31 cleared after its sound has ended and before the slot is used again (0x05000007 after
0x85000007), and, for a slot not used yet, the serial number 1 (0x05000001; 1 for the first tone sound).
While the sound plays, the same value is stale. The driver never gives out such a value, so a game does
not have one. Every command that takes a handle accepts it as a sound that plays:

- 0x19 and 0x21 return the value, 0x1D and 0x28 what the last sound left there;
- commands that change, pause or stop the sound have no effect that can be heard; for a stream, 0x1B and stops
  report error 77;
- a ramp takes one of the 64 and is lost;
- 0x31, 0x32 and 0x33 divide by 0 and stop the sound processor for a stream that has ended.

**A replacement should treat every handle with bit 31 cleared as stale**, for all commands and without an
error.

No handle reports an error: 0xFFFFFFFF and an index beyond the pool are stale like any other wrong handle, and so is
one of type 3, or of a type from 6 on. Handle 0 reads as type 0, index 0 and is stale. The pool sizes are 48, 32, 4,
the number of streams set up, and 64. The original does not check the index and compares the handle with whatever memory
lies there, for a stream before 0x2A with low memory. A replacement should check it.

## Playing

### 0x11 and 0x12: by bank and index

0x11 returns the handle. 0x12 takes the same words and has no result.

| Word | Meaning |
|---|---|
| 0 | bank handle; -1 is the first block bank in the list, the one loaded longest ago |
| 1 | index of the sound in the bank |
| 2 | volume, 1024 = as the bank has it; 0x7FFFFFFF means 1024 |
| 3 | pan in degrees; -1 and -2 mean the bank's pan |
| 4 | pitch modifier, low 16 bits signed, in 1/128 of a semitone |
| 5 | pitch bend, low 16 bits signed; -0x8000 to 0x7FFF is the tone's whole bend range |

The result is 0 when nothing starts:

- the bank is 0 (or -1 with no block bank loaded), or the index is negative or not below the bank's count;
- the sound's record is empty: a block sound without grains, another record whose second word is 0, or a
  record of a kind other than 1 to 5 ([40-banks.md](40-banks.md));
- a tone sound finds no tone for its note or gets no voice for any of its tones;
- a sequence or a group has no music loaded. For a sequence, error 28 is reported if the record has no
  music and error 29 if the record asks for a member the music does not have; there is no error if the
  music's instruments are missing. For a group, error 89 is reported if the record has no music;
- the group music plays already (each group can play only once at a time), or 4 groups play;
- 64 block sounds play;

**When 32 sequences play, a further one returns -1 (0xFFFFFFFF), not 0.** The -1 is not a handle; 0x19 answers
it with 0, as if the sound had ended.

The pool of tone sounds cannot run out: each tone sound holds at least one of the 48 voices, and it gets its
slot only after its first voice, whose old owner has lost it by then.

A full pool never makes the driver stop an older sound. Voices are different: they are stolen by priority
([20-voices.md](20-voices.md)).

Some sounds are *exclusive* (tone records of kind 2, block sounds with flag 2). Starting one first stops
every playing sound of the same record, in the way 0x15 does. This happens even if the new sound then finds
no free slot or voice.

The volume at the start, on a scale of 0 to 127, is

    min(127, floor(volume * record volume / 1024))

The sound's voices are keyed on in the next tick ([20-voices.md](20-voices.md)). A block sound runs its
first grains inside the command, up to the first grain with a delay.

### Tone sounds

The record names a program of an instrument bank, a note and a fine note (1/128 of a semitone). The first 32
tones of the program are looked at; each whose lowest and highest note enclose the note, both included,
starts one voice, in the order of the program. A program number that the bank does not have reports error 78
and starts nothing. Tones that get no voice are left out. The sound ends when its last voice has ended, been
stolen or been keyed off: its handle is stale from the key-off on, though the release can still be heard.

## What each command does by type

"-" means that the command does nothing for that type; a command with a result returns 0 there.

| Command | Tone 0 | Sequence 1 | Group 2 | Stream 4 | Block 5 |
|---|---|---|---|---|---|
| 0x13 pause, 0x14 continue | yes | yes | with its sequences | as 0x2D, 0x2E | yes |
| 0x15 stop | yes | yes | with its sequences | as 0x2F | yes |
| 0x19 is playing | yes | yes | yes | yes | yes |
| 0x1B volume and pan | yes | yes | with its sequences | yes | yes |
| 0x1D get note, 0x1E set note | yes | - | - | - | yes |
| 0x1F pitch bend | yes | - | - | - | yes |
| 0x20 pitch modifier | yes | yes | with its sequences | - | yes |
| 0x26-0x29 registers | - | - | 0x28, 0x29 | - | - |

Changes to volume, pan and pitch are written to the voices' registers inside the command, not in the next tick,
also if the sound is paused ([20-voices.md](20-voices.md), "Pause").

## Asking about a sound

**0x19, is it playing** (handle). The result is the handle itself if the sound plays, and 0 if not, also for -1.
Paused sounds count as playing. A sequence plays until its last event, not until its last note has died away; a
stream until its voices and buffers are given back.

**0x1A, does it loop** (bank handle, index). For a block bank, the result is flag 1 of the sound's record, 1
or 0; the index is not checked. For other banks it is 1 if the record is of kind 3 or 5, or of kind 4 with a
repeat count of 0; otherwise 0, also for an index outside the bank and for an empty record. Bank 0 gives 0;
-1 must not be used.

**0x1C, the note of a sound in a bank** (bank handle, index). The result is note * 128 + fine note from a
record of kind 1 to 3, and 0 for kinds 4 and 5, an empty record, an index outside the bank or bank 0. For a
block bank it is always 7680 (note 60), whatever the index.

**0x1D, the note of a playing sound** (handle). The result is note * 128 + fine note as 0x1E or a ramp left
it. At the start this is what 0x1C returns. Pitch modifier, bend and LFOs are not in it.

## Changing a sound

### 0x1B: volume and pan

Words: handle, volume, pan. No result.

| Volume | Effect |
|---|---|
| 0 or more | sound volume = floor(volume * record volume / 1024) |
| negative | sound volume = -volume, on the scale of 0 to 127, without the record's volume |
| 0x7FFFFFFF | keep the volume |

| Pan | Effect |
|---|---|
| -1 | the record's pan; 0 for a stream |
| -2 | keep the pan |
| other | the pan, in degrees |

The sound volume is limited to 127 at the top. It is kept as 16 bits. For a stream, the record volume in the
formula is 127. The channel volume (0x09) is not part of the sound volume: it is applied for each voice
after this ([20-voices.md](20-voices.md)).

Block sounds keep their *own volume* V, on the scale of 0 to 127, without the part of the LFOs:

- at the start V = min(127, floor(volume * base / 1024)), with 1024 for the volume 0x7FFFFFFF, where base is the
  record's volume;
- 0x1B with a volume from 0 on: V = floor(volume * base / 1024);
- 0x1B with a negative volume: V = -volume, whatever the base, as for the other types;
- 0x7FFFFFFF keeps V;
- after each of them V is at most 127. The new value is cut to 16 bits, signed, before that: -65600 gives 64, and
  a volume of -32768 gives silence;
- sound volume = V + volume offset of the LFOs, limited to 0..127;
- pan = pan given + pan offset of the LFOs, brought to 0..359.

### 0x1E, 0x1F, 0x20: pitch

- **0x1E** (handle, value of 32 bits): sets the note, value = note * 128 + fine note. Dividing drops the
  remainder toward zero, and the fine note is the signed remainder. The note is kept as 8 bits, signed:
  values from -16384 to 16383 work as expected, and beyond that the note wraps by 256, so 16384 (note 128)
  becomes note -128 and 0x7FFF becomes note -1 with fine note 127.
- **0x1F** (handle, 16 bits signed): sets the pitch bend. For a block sound this is the bend from outside;
  the LFOs' is added and the sum limited to -0x8000..0x7FFF.
- **0x20** (handle, 16 bits signed): sets the pitch modifier, in 1/128 of a semitone, added to the note. For
  a block sound the LFOs' modifier is added.

[20-voices.md](20-voices.md) makes the voice's pitch from note, modifier and bend.

**A pitch modifier given at the start of a block sound is lost** as soon as its bend, modifier or note is set,
by a command, a ramp, a grain or an oscillator: it counts as 0 from then on. Until then it is heard. The bend of
the start stays. 0x20 sets a modifier that stays. A replacement has to do the same.

## Groups

A group and its sequences form a row, with the group at its head. A command to the group goes to all of them.
The group ends in the first tick in which it has no sequence left.

## Stopping

**0x15** (handle). The sound is stopped, a group with its sequences. No result. By type:

- tone, sequence, block: the voices are keyed off and die away with their release. If the sound is paused,
  they are silenced at once instead. The handle is stale when the command is done.
- group: its sequences are stopped, and it can be played again.

**0x18** (no words) stops everything and waits. First it stops every sound as 0x15 does, but silences the
voices at once instead of releasing them. Then it silences all 48 voices, those of streams and
[20-voices.md](20-voices.md)'s direct voices included. If a sound is still left (a stream being read, a
block sound running the grains after its stop marker), it looks every 8 ms whether one is left. The command returns only
when none is, and holds up all commands behind it.

Unloading a bank stops the sounds that play from its records and silences them at once, music that was loaded
with the bank included ([40-banks.md](40-banks.md)). Stopping a bank's sounds is also an exported function, with
a word that chooses between silence (not 0) and release (0).

## Pausing

**0x13** and **0x14** (handle) pause and continue one sound, a group with its sequences.

- Pausing writes 0 to the left volume, right volume and pitch of each of the sound's voices. The envelope is
  not stopped.
- While paused, sequences and block sounds do not advance, and no ramp of the sound steps.
- Continuing writes volumes and pitch again from the present values, with the present channel volume. On a
  sound that is not paused this changes nothing that can be heard.
- Pauses do not count: one 0x14 undoes any number of 0x13.
- For streams, these are 0x2D and 0x2E. 0x14 also starts a stream that was started cued, because such a
  stream counts as paused.

**0x16** and **0x17** (one word, a mask; bit n = volume channel n) do this for all sounds whose volume channel
is in the mask. 0x16 passes over sounds that are already paused, 0x17 over those that are not. The sequences of
a group go with it, whatever their own channel. Sounds started later are not paused, and neither command
remembers the mask. So 0x17 also continues sounds paused one by one with 0x13, and starts cued streams.

## The tick

In each tick the driver goes through the playing sounds in the order in which they were added to its list (what
else a tick does, and when it is put off, is on [10-module.md](10-module.md)). A sound is added when its start
is complete, so the first sequence of a group comes before the group. For each sound:

1. The type's own work: a sequence plays its due events; a block sound counts down and runs due grains; a
   stream looks after its buffers; a group checks whether it has a sequence left; a tone sound has none.
   Sequences and block sounds are left out while paused; streams and groups are not.
2. If step 1 did not end the sound and it is not paused, its ramps step, the one started last first.
3. If step 1 or 2 ended the sound, it is stopped as with 0x15, but a group without its sequences.

## What a change or a stop costs

A game can notice how long the driver takes over a batch of commands. It can ask its next question in the
same frame if the answer comes early enough, otherwise a frame later, and a faster driver then starts the
sounds after it a frame early. So the work described here is part of the behavior.

To find the voices of a sound the driver examines **all 48 voices**, from the first to the last, and asks of
each whether it is one of the sound's. It does not end early when it has found all of them, nor when the sound
has none. One such look through all voices is a *pass* here. It costs the same whatever the sound has; what is
done for each voice found comes on top. The operations with a pass, and what a pass costs:

| Operation | One pass for each | Instructions for each of the 48 voices |
|---|---|---|
| setting volume and pan, modifier, bend or note | value set and sound that gets it | 19 |
| stop with key-off | sound stopped | 22 |
| stop with silence | sound stopped | 22 |
| pause | sound paused | 10 |
| going on after a pause | sound | 12 |

So one value set costs about 900 instructions for its pass, and a stop about 1050.

- **Sounds without voices** make the same passes with all 48 voices.
- **0x18** stops each sound with one pass (with silence), and then examines all 48 voices once more to silence
  them, also when nothing plays. **Unloading a bank** makes a pass for each sound of it that still plays.

No pass is made for:

- a stale handle, or 0x19;

## Exported functions

The functions with these numbers in the library take the words of the commands above as arguments, in the
same order, and return the same results:

| Number | Same as | Number | Same as |
|---|---|---|---|
| 24 | 0x11 | 36 | 0x1F |
| 25 | 0x19 | 37 | none: the present pitch bend of a handle |
| 26 | 0x1A | 38 | 0x20 |
| 27 | 0x13 | 39 | none: takes a handle, always returns 0 |
| 28 | 0x14 | 40 | 0x22 |
| 29 | 0x15 | 41 | 0x23 |
| 30 | none: stop all sounds of a bank (bank, silence) | 42 | 0x24 |
| 31 | 0x18 | 43 | 0x25 |
| 32 | 0x1B | 67 | 0x16 |
| 33 | 0x1E | 68 | 0x17 |
| 34 | 0x1C | | |
| 35 | 0x1D | | |

Function 37 returns, for tone sounds and block sounds, the bend set from outside, without the LFOs'; for
other types and stale handles 0.
