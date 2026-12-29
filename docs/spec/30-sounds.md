# Sounds and their handles

This page was confirmed by running the original, US and PAL, in the simulator with banks made for the purpose
and with the discs' own; what was not run is marked *(read, not run)*.

A *sound* is one thing started by a play command: a tone sound, a piece of music, a block sound or a stream.
This page says how sounds are numbered, started, changed, faded, paused and ended, whatever their type. What
a type does while it plays is on its own page. Command numbers are those of the remote service
([10-module.md](10-module.md)); "word 0" is a command's first 32-bit argument.

## Types and pools

| Type | What | Started by | Pool | Details |
|---|---|---|---|---|
| 0 | tone sound: tones of an instrument | 0x11, record kinds 1 to 3 | 48 | here, [voices](20-voices.md) |
| 1 | one MIDI sequence | 0x11, record kind 4 | 32 | [50-midi.md](50-midi.md) |
| 2 | group music: sequences switched by registers | 0x11, record kind 5 | 4 | [50-midi.md](50-midi.md) |
| 3 | sequence of a group, without a handle | type 2 | in the music data | [50-midi.md](50-midi.md) |
| 4 | stream from the disc | 0x2C | set by 0x2A | [70-streams.md](70-streams.md) |
| 5 | block sound | 0x11, block bank | 64 with children | [60-blocks.md](60-blocks.md) |

The ring for movies ([80-ring.md](80-ring.md)) is not a sound: it has no handle, and no command on this page
reaches it, except that 0x18 silences its voices too.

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
0x85000007), and, for a slot not used yet, the serial number 1 (0x05000001; 1 for the first tone sound in
US). While the sound plays, the same value is stale. The driver never gives out such a value, so a game does
not have one. Every command that takes a handle accepts it as a sound that plays:

- 0x19 and 0x21 return the value, 0x1D and 0x28 what the last sound left there;
- commands that change, pause or stop the sound have no effect that can be heard; for a stream, 0x1B and stops
  report error 0x4D;
- a ramp takes one of the 64 and is lost;
- 0x31, 0x32 and 0x33 divide by 0 and stop the sound processor for a stream that has ended.

**A replacement should treat every handle with bit 31 cleared as stale**, for all commands and without an
error (the index is checked as below).

Two cases report an error through the module's error report:

| Handle | Error code | First value |
|---|---|---|
| 0xFFFFFFFF | 0x64 | 0 |
| type 0, 1, 2, 4 or 5 with an index beyond the pool | 0x65 | the handle |

The pool sizes are 48, 32, 4, the number of streams set up, and 64. The other values are 0.

After the error the handle counts as stale. A handle of type 3, or of a type from 6 on, is stale without an
error. Handle 0 reads as type 0, index 0 and is stale. The pool is only looked at if the command has a use
for the handle's type (the routing table below); 0x15, 0x19, 0x21 and the four ramps 0x22 to 0x25 look for
every type.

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
- a sequence or a group has no music loaded. For a sequence, error 0x1C is reported if the record has no
  music and error 0x1D if the record asks for a member the music does not have; there is no error if the
  music's instruments are missing. For a group, error 0x59 is reported if the record has no music;
- the group music plays already (each group can play only once at a time), or 4 groups play;
- 64 block sounds play;
- a block sound ran all its grains at once and has neither a voice nor a child
  ([60-blocks.md](60-blocks.md)).

**When 32 sequences play, a further one returns -1 (0xFFFFFFFF), not 0.** The -1 is not a handle, and 0x19
answers it with -1, so a game that waits for this sound to end waits forever.

The pool of tone sounds cannot run out: each tone sound holds at least one of the 48 voices, and it gets its
slot only after its first voice, whose old owner has lost it by then.

A full pool never makes the driver stop an older sound. Voices are different: they are stolen by priority
([20-voices.md](20-voices.md)).

Some sounds are *exclusive* (tone records of kind 2, block sounds with flag 2). Starting one first stops
every playing sound of the same record, in the way 0x15 does. This happens even if the new sound then finds
no free slot or voice.

The volume at the start, on a scale of 0 to 127, is

    min(127, floor(volume * record volume / 1024))

It has no lower limit, and a negative volume has no special meaning here, unlike in 0x1B. A block sound with
a negative volume is silent, because its tones limit the volume to 0 ([60-blocks.md](60-blocks.md)). Music
with a negative volume is not: it plays as loud as with the positive one, with both sides' volumes negative
(the phase reversed). The pan is kept as given, and is brought to 0-359 where it is used. Sequences and
groups ignore the pitch bend.

The sound's voices are keyed on in the next tick ([20-voices.md](20-voices.md)). A block sound runs its
first grains inside the command, up to the first grain with a delay.

### Tone sounds

The record names a program of an instrument bank, a note and a fine note (1/128 of a semitone). The first 32
tones of the program are looked at; each whose lowest and highest note enclose the note, both included,
starts one voice, in the order of the program. A program number that the bank does not have reports error 0x4E
and starts nothing. Tones that get no voice are left out. The sound ends when its last voice has ended, been
stolen or been keyed off: its handle is stale from the key-off on, though the release can still be heard.

### 0x54 and 0x55: by name

0x54 returns the handle; 0x55 has no result. Only block banks have names.

| Word | Meaning |
|---|---|
| 0 | bank handle, or 0 |
| 1 | not used |
| 2-3 | bank name, 8 bytes; all 0 for none |
| 4-7 | sound name, 16 bytes |
| 8-11 | volume, pan, pitch modifier, pitch bend, as words 2 to 5 of 0x11 |

- With a bank handle the bank name is ignored. A bank that is not a block bank gives 0. The value -1 is not
  special here and must not be used.
- Without a bank handle but with a bank name, the first bank in the list whose name has the same 8 bytes is
  used. If there is none, the driver prints that it did not find the named bank, and returns 0.
- Without both, all block banks are searched in list order, and the first that has the sound is used.

Banks without names ([40-banks.md](40-banks.md)) are passed over; one given by handle has no sound of any
name. If the sound is not found, the driver prints that it did not find the sound, with its name, and the
result is 0. Otherwise the sound is played as 0x11 plays it.

A name matches if all 16 bytes are the same, so what follows a shorter name's end counts. The names are
found through a table of 32 entries. The entry is the sum of the name's bytes 0, 4, 8 and 12, read as
signed, mod 32. It is not made positive: a name whose sum is negative (it has bytes from 0x80 on) reads
before the table, so names must be ASCII. The list a table entry leads to ends at a name whose first 4 bytes
are 0.

### 0x56: a sound's data record

This copies the 16 bytes of data that a block bank can hold for each sound ([40-banks.md](40-banks.md)) to
the main processor's memory. The driver does not use them itself.

| Word | Meaning |
|---|---|
| 0 | bank handle, or 0 to use the bank name |
| 1 | index of the sound, or -1 to use the sound name |
| 2-3 | bank name, 8 bytes |
| 4-7 | sound name, 16 bytes |
| 8 | address in the main processor's memory for the 16 bytes |

The result is 1 after the copy has finished, and 0 if the bank or the sound was not found (with the same
messages as 0x54) or if the bank is not a block bank. If the transfer cannot be queued, error 0x63 is reported
and the result is 0 *(read, not run)*. With word 0 equal to 0 the bank name is always used, also when it is
all 0: the command cannot search every bank, though the exported function can when it gets no bank name,
sound -1 and a sound name. Neither the index nor whether the bank has such data is checked.

## What each command does by type

"-" means that the command does nothing for that type; a command with a result returns 0 there.

| Command | Tone 0 | Sequence 1 | Group 2 | Stream 4 | Block 5 |
|---|---|---|---|---|---|
| 0x13 pause, 0x14 continue | yes | yes | with its sequences | as 0x2D, 0x2E | with later family |
| 0x15 stop | yes | yes | with its sequences | as 0x2F | with later family |
| 0x19 is playing | yes | yes | yes | yes | yes |
| 0x1B volume and pan | yes | yes | with its sequences | yes | with family |
| 0x1D get note, 0x1E set note | yes | - | - | - | yes, this sound only |
| 0x1F pitch bend | yes | - | - | - | with family |
| 0x20 pitch modifier | yes | yes | with its sequences | - | with family |
| 0x26-0x29 registers | - | - | 0x28, 0x29 | - | - |

The registers are on [50-midi.md](50-midi.md): 0x26 and 0x27 read and set one global value and take no
handle; 0x28 and 0x29 read and set the 16 registers of a group. In US nothing outside can reach the
registers of a block sound.

Changes to volume, pan and pitch are written to the voices' registers inside the command, not in the next
tick. For a paused sound they are only kept, and are written when it goes on.

## Asking about a sound

**0x19, is it playing** (handle). The result is 0 for handle 0, -1 for handle -1, the handle itself if the
sound plays, and 0 if not. Paused sounds count as playing. A sequence plays until its last event, not until
its last note has died away; a stream until its voices and buffers are given back.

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

Block sounds do not keep a sound volume but a *relative volume* R, with 1024 for the bank's volume:

- volume 0 or more: R = volume;
- volume negative: R = floor(-volume * 1024 / 127);
- sound volume = floor(R * base / 1024) + volume offset of the LFOs, limited to 0..127, where base is the
  record's volume (for a child, the volume its parent gave it);
- pan = pan given + pan offset of the LFOs, brought to 0..359.

So a negative volume does include the base volume for a block sound: -127 is the bank's volume, not full
volume. If neither the resulting volume nor the pan differs from before, R is kept but nothing is written
and no child is changed. Otherwise, if the sound is the head of a family (see below), each other member is
given the volume floor(R * base / 127), with R and base of the head, and the pan word as it came in the
command, so -1 gives each its own pan. Then the head's voices are updated. The priority of its tones can
depend on R too ([60-blocks.md](60-blocks.md)).

### 0x1E, 0x1F, 0x20: pitch

- **0x1E** (handle, value of 32 bits): sets the note, value = note * 128 + fine note. Dividing drops the
  remainder toward zero, and the fine note is the signed remainder. The note is kept as 8 bits, signed:
  values from -16384 to 16383 work as expected, and beyond that the note wraps by 256, so 16384 (note 128)
  becomes note -128 and 0x7FFF becomes note -1 with fine note 127.
- **0x1F** (handle, 16 bits signed): sets the pitch bend. For a block sound this is the bend from outside;
  the LFOs' is added and the sum limited to -0x8000..0x7FFF.
- **0x20** (handle, 16 bits signed): sets the pitch modifier, in 1/128 of a semitone, added to the note. For
  a block sound the LFOs' modifier is added.

[20-voices.md](20-voices.md) makes the voice's pitch from note, modifier and bend. For the head of a family
of block sounds, 0x1F and 0x20 give the same value to every other member.

### 0x21: several at once

Words: handle, flags, volume, pan, pitch modifier (16 bits), pitch bend (16 bits). The result is the handle,
or 0 if it is stale (then nothing is changed).

| Flag | Effect |
|---|---|
| 1 | set the volume (values as in 0x1B) |
| 2 | set the pan at once (values as in 0x1B) |
| 4 | move the pan smoothly: as 0x23 with direction 0, time 30, mode 4. Wins over flag 2 |
| 8 | set the pitch modifier |
| 16 | set the pitch bend |

They are done in this order: volume with pan, smooth pan, pitch modifier, pitch bend. With flag 4 the pan
goes the shorter way at 6 degrees or a little more per tick, and at once if it is less than 6 degrees away.

## Ramps

A ramp moves one quantity to a target over time.

| Command | Words | Quantity |
|---|---|---|
| 0x22 | handle, volume (s16), ticks (s16), mode (s16) | sound volume |
| 0x23 | handle, pan, direction, ticks, mode | pan |
| 0x24 | handle, note value, ticks, mode | note, as in 0x1E |
| 0x25 | handle, bend, ticks, mode | pitch bend, as in 0x1F; the target is kept as 16 bits |

None has a result. A sound can have one ramp of each quantity at a time, and a new command for the same
quantity replaces the running ramp, starting from the present value. Commands that set the quantity (0x1B,
0x1E, 0x1F, 0x21) do not end its ramp: its next step starts from the value they set.

Ticks is the time and must not be negative. Mode 3 is about replacing a ramp, mode 4 is only for the pan,
and any other mode means "ticks is the time from the present value to the target".

### Starting one

Let P be the present value, T the target and D = T - P.

1. If ticks is 0, a running ramp of the quantity is ended and the target is set at once.
2. If D is 0, a running ramp is ended. The note and the bend are set to the target once more; volume and pan
   are not touched.
3. In mode 3, if a ramp of this quantity runs, ticks is the time to go from the old ramp's target to the new
   one: ticks becomes max(1, floor(|D * ticks / (T - old target)|)). If both targets are the same, the ramp
   is ended and the target set at once. If no ramp runs, mode 3 is like the others. The old target of a
   running fade to -4 (0x22) counts as -4 here, though the new target of such a fade counts as 0. So a fade
   to -4 that is replaced by -4 or by 0 never has "the same target": from volume 100 with ticks 80, ticks
   becomes |-100 * 80 / 4| = 2000, a step of 1 down every 20 ticks.
4. If |D| < ticks, the ramp makes steps of 1 (up or down), one every floor(ticks / |D|) ticks, the first
   after that many ticks. This period must stay below 65536.
5. Otherwise it makes a step every tick. The step S, 16 bits signed, is D * 32 / ticks for volume and pan,
   and D / ticks for note and bend, with the remainder dropped toward zero.

There are 64 ramps for all sounds together. If none is free, the target is set at once.

### Stepping

A step reads the sound's present value, computes the new one, sets it as 0x1B, 0x1E or 0x1F would, and ends
the ramp if the new value is the target. For volume and pan in case 5, the new value is

    floor((present * 32 + S) / 32)

with floor toward minus infinity. The fraction is not kept from tick to tick, so the move is not as long as
asked for: going up, each tick adds floor(S / 32); going down, it takes away |S| / 32 rounded up. For
example, a tone sound's volume goes from 127 to 0 in 120 ticks with S = -33: 2 per tick, done after 64
ticks. From 0 to 127 it goes with S = 33: 1 per tick, done after 127 ticks. For note and bend the new value
is present + S, with the same kind of error. In each case a value that would pass the target becomes the
target.

The steps can take less or more time than asked for, so a ramp ends when the value arrives, not at a fixed
tick.

### 0x22: volume

The target is floor(volume * base / 1024), limited to 127 at the top, with base the record's volume (the
base volume of a block sound). The volume -4 is special: the target is 0, and the sound ends when it arrives
there. Values from 0 on are the ones to use otherwise.

- **Streams**: base is the volume the stream was started with (not from 3.1.3 on, see there). A stream
  started at volume 512 (63 of 127) can only be raised to 63 by a ramp to 1024, while 0x1B with 1024 gives
  127.
- **Group music**: base is 0, because the driver does not set it for this type in
  either version. Every ramp of a group's volume therefore goes to silence, whatever volume is asked for.
- **Block sounds**: each step sets the volume n as 0x1B with the volume -n does, so the volume the next step
  starts from is

      floor(floor(n * 1024 / 127) * base / 1024) + LFO offset, limited to 0..127

  and not n. Without an offset this is less than n, except for n = 0 and for n = 127 with base 127. The
  effect is large and a game can hear it:
  - Fades down are much faster than asked for. From full volume to silence in "240 ticks" takes 64 ticks
    with base 127 (a step every tick, volumes 125, 123, 121, ...) and 24 ticks with base 100 (a step every 2
    ticks, volumes 77, 59, 45, 34, 25, 18, 13, 9, 6, 3, 1, 0).
  - Slow rises never arrive. With base 127, a rise of 1 per step stays where it is for good (unless the
    target is just 1 away), and one of 2 per step climbs by 1. With a smaller base the volume stops where
    the loss equals the step. The ramp then goes on until it is replaced or the sound ends.
  - The ramp ends when n is the target, so the last volume is too low as well. With base 100, a ramp to 512
    has the target 50 and leaves the volume at 39.

**The end of a fade to -4.** The step that arrives at 0 sets the volume to 0, ends the ramp, and the sound
is stopped in the same tick: its voices are released, as with 0x15, but *its followers are not stopped*. For
a block sound with children, the children were set to volume 0 with it; they go on silently, hold their
slots and voices, and nothing outside has their handle.

For group music, the sequences that play go on in the same way at volume 0, though the group counts as
ended. They still run their events, and their scripts then work on wrong memory, because there is no group
any more *(the scripts: read, not run)*. Starting the group again gives a new handle, but no music: a
sequence that still plays is left alone, silent, and if it is the one that the music goes to, the group ends
at once. Only 0x18 or unloading the music clears this. **A new driver should stop the group's sequences
together with the group here**, as 0x15 does; then a new start plays. The other ways to end a group work:
0x15, and -4 with ticks 0.

With ticks 0, -4 stops the sound at once, followers included, as 0x15 does.

Three cases of -4 do not stop the sound:

- its volume is already 0 and ticks is not 0: only a running ramp is ended, and the sound plays on, silent;
- none of the 64 ramps is free: the volume becomes 0 and the sound plays on;
- mode 3 replaces a ramp whose target was exactly 0 (not -4): the same.

### 0x23: pan

Direction 1 (or more) goes up, -1 (or less) goes down, 0 takes the shorter way, and up if both are 180 degrees.
In full, D and the way are found like this:

1. The way is the direction given; for 0 it is up for now.
2. If the way is up and D is negative, 360 is added to D; if it is down and D is positive, 360 is taken away.
3. If the direction given was 0 and |D| is now above 180, the way becomes down, and 360 is taken away from D.

"Starting one" looks at this D, so a way of a whole turn is none: from 360 to 0 with direction 0 or 1, D is 0, a
running ramp ends, and the pan is not set. In mode 4, and so with flag 4 of 0x21, D = 0 gives 0 ticks: the pan
is set at once, which writes the volumes of a sequence once more. From pre-release 24 of 3.1.4 on it is not set
then either. Only a sequence in 3.1.7 with music shows that; for pre-release 24 it is *(read, not run)*, as a
block sound writes nothing in any version when its volumes stay the same.

In mode 3 the distance between the old and the new target is made to match **the way** as in step 2, for
direction 0, too: the way counts there, not the sign of D. The two differ only if the present pan lies outside
0..359: from -357 to 333 with direction 0, D is 690 at first, then 330, and the way is nevertheless down. Then
an old target of 82 gives -109, not 251, and 11 ticks become 330 * 11 / 109 = 33. `sc_pan_ramps.py` checks this
for block sounds, sequences and streams.

In mode 4 ticks is the time for 180 degrees: it becomes floor(ticks * |D| / 180) before all else, and a result
of 0 sets the pan at once.

P is the pan as it was last set. For block sounds it was brought into 0..359; for other types it can lie
outside, and then the first distance is wrong by as much. (From PAL on a stream's is brought into the range too,
and from pre-release 24 of 3.1.4 on a block sound's is not.)

The pan crosses between 359 and 0 on its way. A step goes from the present pan P to n, which "Stepping"
gives:

1. If n is 360 or more, n and P are both lowered by 360; if n is below 0, both are raised by 360. This is done
   once, not until they are in range.
2. If the step reaches or passes the target, before or after this shift, the pan becomes the target and the
   ramp ends.
3. Otherwise the pan becomes n, after the shift.

This is complete for targets from 0 to 359, wherever P is, with one exception that a game does not meet: a
distance of 1024 or more in 1 tick does not fit in S, which wraps, and the ramp can then run away. A
replacement should not limit S here; the ramp then ends in its first step.

With a target outside 0..359 the original looks for the target only on one side of the border, and most such
ramps go round until the sound ends or another command ends them. **A replacement should bring the target
into 0..359 first** (adding or taking away 360 as often as needed); then every ramp ends. The rule above
alone is not enough for that. -1 and -2 have no meaning of their own in this command, except that with ticks
0 they act as in 0x1B.

### 0x24 and 0x25: note and pitch bend

A note ramp does nothing if the sound's present note value is 0, which includes all types without a note
(0x1D). A bend ramp on a type without a bend changes nothing that can be heard, but it uses one of the 64
ramps. Because the bend always reads as 0, it goes on until the sound ends, unless its first step reaches
the target. For a block sound P is the bend from outside, without the LFOs'.

### Ramps that are lost

When a sound ends while a ramp of it runs, the ramp is never given back. Each time takes one of the 64 for
good, until the driver is shut down (0x01) and started again. When all are
lost, ramps act at once, and 0x22 with -4 and a time only silences the sound without ending it. A new driver
should give them back; there is nothing here that a game could rely on.

## Families of block sounds

A block sound's grains can start other sounds of its bank as children ([60-blocks.md](60-blocks.md)). A
family is kept as one row, not as a tree: a new child goes to the end of the row that its parent is in, also
when the parent is itself a child. The first sound is the *head*, and the only one whose handle the game
has. The *followers* of a sound are all that come after it in the row.

- 0x15 on a sound stops it and all its followers. 0x13 and 0x14 pause and continue it and all its followers.
- Volume, pan, pitch bend and pitch modifier spread from the head to all others. A member that is not the
  head changes alone.
- When a member ends by itself, the row closes over the gap. If the head ends by a fade to -4, the next one
  becomes the head.
- A head that has run its grains and has no voices left goes on as long as it has followers
  ([60-blocks.md](60-blocks.md)).

A group and its sequences form such a row too, with the group at its head. The group ends in the first tick
in which it has no sequence left.

## Stopping

**0x15** (handle). The sound and its followers are stopped. No result. By type:

- tone, sequence, block: the voices are keyed off and die away with their release. If the sound is paused,
  they are silenced at once instead. The handle is stale when the command is done.
- block with a stop marker: the grains after the marker are run now, and if they start voices, the sound
  goes on until those end ([60-blocks.md](60-blocks.md)). Until then its handle stays good.
- group: its sequences are stopped, and it can be played again.
- stream: the volume is set to 0 now; the sound ends in a later tick, when no disc read or transfer to the
  sound chip for it is under way ([70-streams.md](70-streams.md)). Until then 0x19 still returns the handle.

**0x18** (no words) stops everything and waits. First it stops every sound as 0x15 does, but silences the
voices at once instead of releasing them. Then it silences all 48 voices, those of streams, the ring and
[20-voices.md](20-voices.md)'s direct voices included. If a sound is still left (a stream being read, a
block sound running the grains after its stop marker), it prints that it is waiting for all sounds to stop,
waits 33 ms at a time while printing a dot for each further round, and prints that it is done when none is
left. The command returns only then, and holds up all commands behind it.

Unloading a bank stops the sounds that play from its records, with their followers, and silences them at
once; music that was loaded with the bank is stopped before that and released ([40-banks.md](40-banks.md)).
Stopping a bank's sounds is also an exported function, with a word that chooses between silence (not 0) and
release (0).

## Pausing

**0x13** and **0x14** (handle) pause and continue one sound with its followers.

- Pausing writes 0 to the left volume, right volume and pitch of each of the sound's voices. The envelope is
  not stopped.
- While paused, sequences and block sounds do not advance, and no ramp of the sound steps.
- Continuing writes volumes and pitch again from the present values, with the present channel volume. On a
  sound that is not paused this changes nothing that can be heard.
- Pauses do not count: one 0x14 undoes any number of 0x13.
- For streams, these are 0x2D and 0x2E. 0x14 also starts a stream that was started cued, because such a
  stream counts as paused.

**0x16** and **0x17** (one word, a mask; bit n = volume channel n) do this for all sounds whose volume
channel is in the mask. 0x16 passes over sounds that are already paused, 0x17 over those that are not. The
followers of a sound go with it, whatever their own channel. Sounds started later are not paused, and
neither command remembers the mask. So 0x17 also continues sounds paused one by one with 0x13, and starts
cued streams.

## The tick

In each tick the driver goes through the playing sounds in the order in which they were added to its list
(what else a tick does, and when it is put off, is on [10-module.md](10-module.md)). A sound is added when its
start is complete, so children that its first grains start come before it, and so does the first sequence of a
group. For each sound:

1. The type's own work: a sequence plays its due events; a block sound counts down and runs due grains; a
   stream looks after its buffers; a group checks whether it has a sequence left; a tone sound has none.
   Sequences and block sounds are left out while paused; streams and groups are not.
2. If step 1 did not end the sound and it is not paused, its ramps step, the one started last first.
3. If step 1 or 2 ended the sound, it is stopped as with 0x15, but without its followers.

A sound started during this walk, such as a child or a sequence of a group, goes to the end of the row and
has its first turn in the same tick. (A child whose start stops the sound that starts it can be the
exception, [60-blocks.md](60-blocks.md), section 4.) A sound started by a command has its first turn in the
next tick. Voices keyed on or off during the walk reach the sound chip together after it, in the same tick.

## What a change or a stop costs

A game can notice how long the driver takes over a batch of commands. Sly 3 sends one with two commands 0x21,
and asks its next question in the same frame if the answer comes early enough, otherwise a frame later. The
original answers late enough for that, and a faster driver starts the sounds after it a frame early. So the
work described here is part of the behavior, in all versions.

To find the voices of a sound the driver examines **all 48 voices**, from the first to the last, and asks of
each whether it is one of the sound's. It does not end early when it has found all of them, nor when the sound
has none. One such look through all voices is a *pass* here. It costs the same whatever the sound has; what is
done for each voice found comes on top. The operations with a pass, and what a pass costs:

| Operation | One pass for each | Instructions for each of the 48 voices |
|---|---|---|
| setting volume and pan, modifier, bend or note | value set and sound that gets it | 19 |
| stop with key-off | sound stopped | 22; in 2.9.13 and 3.1.3 25, from 3.1.4 on 24 |
| stop with silence | sound stopped | 22; from 2.9.13 on 26 |
| pause | sound paused | 10 |
| going on after a pause | sound | 12; from 2.9.13 on 10 |

So one value set costs about 900 instructions for its pass, and a stop about 1050 to 1200.

- **Values.** 0x1B makes one pass for volume and pan together; 0x1E, 0x1F and 0x20 make one each. 0x21 makes
  one for volume and pan together, one for the modifier and one for the bend, so three with all of them: about
  2700 instructions. A 0x1B or 0x21 that has nothing to set makes none: with the same volume and pan as before
  in 2.9.x, with "keep" and the same pan from 3.1.3 on (there a volume that is given always counts, see
  "Volume" under 3.1.3). The modifier, the bend and the note are not compared, and always make their pass.
- **Families.** Each sound that gets the value makes its own passes. With two children playing, 0x1F makes
  three, and 0x21 with volume, modifier and bend makes nine. 0x1E, which children do not get, makes one.
- **Stopping** makes one pass for each sound stopped, not one for each stage: the voices are keyed off and let
  go in the same pass, and whether any is left is asked for the 48 together, without another. A release part
  runs after the pass, and adds none by itself. The second stop of a sound that 3.1.4 and 3.1.7 still keep for
  its release makes passes again: one in 3.1.7, two in 3.1.4. A sound that is stopped by the new start of an
  exclusive one costs the same.
- **A paused sound** makes the same passes. Only the writes for the voices found are left out. A stop of it
  makes one pass too; in 2.9.x and 3.1.3, without a release part, it is that with silence.
- **Sounds without voices** make the same passes with all 48 voices.
- **0x18** stops each sound with one pass (with silence, but in 3.1.4 the pass that keys off), and then
  examines all 48 voices once more to silence them, also when nothing plays. **Unloading a bank** makes a pass
  for each sound of it that still plays.
- **In the tick** it is the same work: a pass for each step of a ramp and for each value an oscillator sets, but
  none in a tick in which the value stays; a pass for a bend grain, for the grains that key off or silence the
  sound's voices, and for a sound that ends or is stopped there.

No pass is made for:

- a stale handle, or 0x19;
- the start of a ramp with ticks other than 0 (0x22 to 0x25);
- a voice that is taken from a sound. The search for that voice examines all 48 too, but it is that of
  [20-voices.md](20-voices.md) and is made once for each tone when no voice is free;
- volume, pan and bend of a sequence or a group in 2.9.x: the sounding notes are found another way. Stopping,
  pausing and going on do make one pass for each sequence, those of a group each their own;
- streams, whose voices are known from their parts *(read, not run)*.

Tone sounds of 2.9.3 are like block sounds in all this. (2.9.8 does not play them.)

The figures are instructions of the original in the simulator, where calls to the kernel and to libsd count as
one. Whole commands, sent alone, for a block sound with 1 / 3 voices, the empty batch included:

| | 2.9.3 | 2.9.8 | 2.9.13 | 3.1.3 | 3.1.4 | 3.1.7 |
|---|---|---|---|---|---|---|
| 0x1B with a new volume | 1472 / 2010 | 1496 / 2070 | 1491 / 2033 | 1684 / 2348 | 1686 / 2354 | 1700 / 2404 |
| 0x1F | 1301 / 1557 | 1304 / 1560 | 1304 / 1576 | 1427 / 1717 | 1427 / 1717 | 1439 / 1731 |
| 0x21, new volume, modifier and bend | 4099 / 5149 | 4137 / 5223 | 4122 / 5222 | 4563 / 5821 | 4565 / 5827 | 4603 / 5905 |
| 0x15 | 1603 / 1780 | 1614 / 1793 | 1744 / 1892 | 1994 / 2182 | 1715 / 1777 | 1716 / 1778 |
| 0x15 while paused | 1650 / 1898 | 1662 / 1914 | 1847 / 2105 | 2105 / 2453 | 1715 / 1777 | 1716 / 1778 |
| 0x1F, no voice | 1173 | 1176 | 1168 | 1282 | 1282 | 1293 |
| 0x1F, two children, a voice each | 3748 | 3761 | 3726 | 3941 | 3941 | 3977 |
| 0x1F, stale handle | 145 | 146 | 158 | 231 | 231 | 231 |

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
| 34 | 0x1C | 105 | 0x54 |
| 35 | 0x1D | 106 | 0x56, see below |

Function 37 returns, for tone sounds and block sounds, the bend set from outside, without the LFOs'; for
other types and stale handles 0. Functions 105 and 106 take pointers to the names; a null bank pointer means
no bank name. Function 105 takes (bank, bank name, sound name, volume, pan, pitch modifier, pitch bend).
Function 106 takes (bank, bank name, index, sound name, address in IOP memory for the 16 bytes).

## 2.6.8

The differences from 2.8.2, the section behind this one. `sc_sounds26.py` and the scenarios that name the version
check it.

- **No families of block sounds.** No block sound starts another ([60-blocks.md](60-blocks.md)), so what is said of
  heads, followers and children holds for groups of music only.
- **0x19** gives 0 for the handle -1, not -1. The start of a 33rd sequence still returns -1.
- **A pitch modifier given at the start of a block sound is lost** as soon as its bend, modifier or note is set, by
  a command, a ramp, a grain or an oscillator: it counts as 0 from then on. Until then it is heard. The bend of the
  start stays. 0x20 sets a modifier that stays. A replacement has to do the same.
- **Changes in a pause are written at once** to the voices of all types, see [20-voices.md](20-voices.md). Grains,
  events and ramps stand still as in later versions.
- *Defect:* **tone sounds with fewer free voices than tones.** If the voices a tone sound has got so far are all
  taken by its own later tones, the original forgets which record it plays: 0x1B then reads low memory and makes it
  silent, and other commands can hang the driver. A replacement does as 2.8.2.
- **Costs**, as in the table of US, with 1 / 3 voices: 0x1B with a new volume 1401 / 1845, 0x1F 1272 / 1520, 0x21
  with new volume, modifier and bend 3957 / 4897, 0x15 1580 / 1730, 0x15 while paused 1716 / 1950, 0x1F without a
  voice 1148, with a stale handle 129.

## 2.8.2

The differences from US, which is 2.9.3. All else on this page up to here holds; `sc_sounds28.py` and the
scenarios that name the version check it.

- **Handles.** No handle reports an error: 0xFFFFFFFF and an index beyond the pool are stale like any other wrong
  handle, and the codes 0x64 and 0x65 do not exist. 0x19 still answers -1 with -1. The original does not check the
  index and compares the handle with whatever memory lies there, for a stream before 0x2A with low memory. A
  replacement should check it.
- **By name.** There is no 0x54, 0x55 and 0x56, and no export 105 and 106. Sounds are started by index only. For
  what becomes of such a command see [10-module.md](10-module.md).
- **0x21.** Flag 4 does not win over flag 2. With both the pan is set at once, and the smooth move then finds
  nothing to do.
- **0x22 with -4 and 0 ticks** ends a volume ramp that is under way before it stops the sound. If the stop
  leaves the sound playing with its release part, the volume stays where it is; in US the ramp goes on. 0x15
  leaves the ramp alone, as in US.
- **0x18** prints nothing, and looks every 8 ms, not every 33, whether a sound is left.
- **Pan at the start of a tone sound**, and in 0x1B and ramps for one, is not brought up into the range. If it and
  the pans of the tone and the program add up to less than -90, the original reads its volumes outside the table,
  and any loudness can come out. A replacement brings it into 0..359 as in US. For block sounds and
  the ring see [20-voices.md](20-voices.md).
- **Volumes of the voices** are a little lower, 8126 instead of 8190 for a full sound in the middle
  ([20-voices.md](20-voices.md)).

### Volume of block sounds

A block sound does not keep the relative volume R, but its *own volume* V, on the scale of 0 to 127:

- at the start V = min(127, floor(volume * base / 1024)), with 1024 for the volume 0x7FFFFFFF;
- 0x1B with a volume from 0 on: V = floor(volume * base / 1024);
- **0x1B with a negative volume: V = -volume**, whatever the base. So it means the same as for the other types:
  -127 is full volume, and not the bank's;
- 0x7FFFFFFF keeps V;
- after each of them V is at most 127. The new value is cut to 16 bits, signed, before that: -65600 gives 64, and
  a volume of -32768 gives silence;
- sound volume = V + volume offset of the LFOs, limited to 0..127.

If the sound is the head of a family, each other member is first given **the same volume and pan words as they
came in the command**, before the head, and **also if nothing changes for the head**. With a volume from 0 on,
each works out V with its own base; with a negative one all get the same V. For the bases of children see
[60-blocks.md](60-blocks.md).

**Ramps of the volume (0x22)** set the volume n as 0x1B with -n does, and here this gives n. So for block sounds
the next step starts from n (with the LFO offset, limited to 0..127), nothing is lost on the way, and fades and
rises take the time that "Stepping" gives: from 100 to 0 in 200 ticks goes down by 1 every 2 ticks. What the US
text says of fades that are too fast, rises that never arrive and a last volume that is too low is not so here. As
each member of a family gets n itself, the first step brings all of them to the same loudness, a quiet child up to
that of the head.

### Groups left behind by a fade

The sequences of a group that go on at volume 0 after a fade to -4 are not stopped when their music is unloaded,
nor by export 30: they play on from memory that is free, until 0x18. (A group that still plays takes its sequences
along, as in US.) A replacement that stops the sequences together with the group, as asked above, does not meet
this.

### Costs

The passes are those of US, with one more case: 0x1B and 0x21 go to each child also if nothing changes for the
head, and make no pass for a member that stays as it is. As in the table above, with 1 / 3 voices: 0x1B with a new
volume 1426 / 1896, 0x1F 1288 / 1544, 0x21 with new volume, modifier and bend 4014 / 4996, 0x15 1586 / 1748, 0x15
while paused 1631 / 1879, 0x1F without a voice 1160, with two children 3713, with a stale handle 129.

## 2.9.5

The differences from US; `sc_v295.py` and the scenarios of `sc_sounds.py` that name the version check them.

- **Only block sounds and streams** can be started. A start of any sound of a music bank, kinds 1 to 5, gives 0
  without an error. 0x1A and 0x1C still answer for its records.
- **Handles** of the types 0 to 3 are stale without an error, whatever their index; error 0x65 is only for types 4
  and 5.
- **0x5C** and export 114 play by handle, name or index as "PAL" describes, except that an empty bank name does not
  mean all banks: no bank has it, and the result is 0. A line is printed when a bank or sound is not found by its
  name, and this cannot be turned off.
- **0x54 and 0x55 do nothing**, and 0x54 gives 0. Export 105 plays by name as in US, 0x56 and export 106 are as in
  US.
- **0x5D to 0x5F** work on block sounds as in PAL, also with their children left out. For all other sounds they do
  nothing and give 0.
- Children can be sounds of other banks, found by name ([60-blocks.md](60-blocks.md)).
- **0x18** prints nothing, as in PAL. It waits in the same way.
- As in US and not as in PAL: the hash of a name *(read, not run)*, 0x20, which does nothing for streams, and their
  pan, which is kept as it was given.

## PAL

- **Tone sounds are gone.** Type 0 does not exist: records of kinds 1 to 3 do not play (result 0), handles
  of type 0 are stale without an error, and no command does anything for the type. 0x1A and 0x1C still
  answer for such records.
- **Handle 0** is stale before anything else is looked at.
- **0x20 works for streams** ([70-streams.md](70-streams.md)); the pan of a stream is brought to 0..359 when
  it is set.
- **0x18** prints nothing. It waits in the same way.
- The messages about banks and sounds not found are printed only when messages are switched on
  ([10-module.md](10-module.md)).
- **Names**: the table entry is the absolute value of the sum, mod 32, so names with bytes from 0x80 on
  work.
- **0x54 and 0x55 do nothing**: 0x54 returns 0. The exported function 105 still plays by name, and 0x5C is the
  command for it. 0x56 is as in US.
- **0x5C** plays a sound by handle, name or index with only the options that are flagged, and returns the
  handle as 0x11 does; exported function 114 is the same with the address of the argument. The argument is 44
  bytes:

  | Offset | Contents |
  |---|---|
  | 0x00 | bank name, 8 bytes; or the bank handle in the first 4 (flag 1) |
  | 0x08 | volume, s32 (flag 4); otherwise 1024 |
  | 0x0C | pan, s32 (flag 8); otherwise the bank's |
  | 0x10 | sound name, 16 bytes; or the index as s16 in the first 2 (flag 2) |
  | 0x20 | pitch modifier, s16 (flag 16); otherwise 0 |
  | 0x22 | pitch bend, s16 (flag 32); otherwise 0 |
  | 0x24 | first values of the 4 registers of a block sound (flag 64); otherwise 0 |
  | 0x28 | flags, u32 |

  Without flag 1, a bank name whose first byte is 0 means no bank: then all banks are searched for the sound
  name. The index (flag 2) needs a bank. A bank handle of 0 with an index must not be used.
- **Registers from outside** for groups and block sounds, for any other type without effect and with the
  result 0: **0x5D** (handle, index) returns a register, signed 8 bits; **0x5E** (handle, index, value, low
  8 bits) sets one; **0x5F** (handle, then the values, one byte each) sets all, 16 for a group or 4 for a
  block sound. A block sound's index must be 0 to 3, otherwise 0 is returned or nothing is set. For a group,
  0x5E reports error 0x5C for an index from 16 on and sets nothing, and 0x5D does not check the index. A block
  sound's value is not limited; a group's is limited to 0..127 by 0x5E but not by 0x5F.
- When a sound is stopped and the one before it in its row does not know it as its follower, a line is
  printed and the row is left as it is *(read, not run)*. US rewrites the row without looking.
- Children can be sounds of other banks, found by name ([60-blocks.md](60-blocks.md)).
- Ramps, their rounding, the fading of block sounds, the loss of ramps and the sounds that a fade to -4
  leaves behind are as in US.

## 2.9.13

Differences from PAL. The scenarios are in `sc_sounds.py`, `sc_sounds3.py` and `sc_grains3.py`, and in
`sc_sounds13.py` for what only this version does.

**Types.** Only streams (4) and block sounds (5) are left. Records of music banks do not play: every start
gives 0 without an error ([50-midi.md](50-midi.md)). Handles of the types 0 to 3 and from 6 on are stale
without an error for every command, whatever index they have. Handle -1 (error 0x64) and types 4 and 5 with an
index beyond the pool (0x65) are as before.

**Commands.** These answer differently; all others on this page have the same words and results.

| No. | Now |
|---|---|
| `0x28`; `0x29` | 0; nothing, for any handle |
| `0x5D` to `0x5F` | block sounds only |
| `0x61` | (mask) **stops** all sounds of the volume channels in the mask, as `0x15` does, with those behind them in their chains, and streams too; in PAL it was the same as `0x16` |
| `0x66` | (number) a global register of the block sounds, 1 to 32 ([60-blocks.md](60-blocks.md)); only the lowest byte of the result word is written, and a replacement has to do the same |
| `0x67` | (number, value) sets one |

`0x61` goes through the active sounds in the order they became active. The sounds behind one that it stops are
stopped with it, whatever their channel. *Fault:* if such a one comes later in the order and has the channel, too,
the original stops it a second time although it is gone, and reads low memory for its grains. A replacement passes
it over. If a release voice still keeps it active it is stopped again, and its part runs a second time, as under
"Stopped twice" in [60-blocks.md](60-blocks.md); a replacement has to do the same.

**Exports.** 124 and 125 are `0x66` and `0x67`. 44 does nothing and 45 gives 0.

### Limits for a sound

A block sound's record can say how often it may play at once: the s8 at +5 is the limit if flag 8 is set.
Three flags belong to it:

| Flag | Meaning |
|---|---|
| 8 | the limit counts. Alone: a start that would pass it gives 0 |
| 0x10 | the quietest one that plays gives way, if the new one is louder |
| 0x20 | the oldest one gives way, always |

At each start of such a record, after the rule for exclusive sounds (flag 2) and before a place is taken from
the pool:

1. All active block sounds that play this record are counted. For a start by the game, those are counted too
   that were started from this record and play another by now (grain `0x08`). For a child, and for a sound
   that goes over to this record by `0x08`, only those that play it at present. Paused and stopping sounds
   count.
2. If there are fewer than the limit, the sound starts.
3. Otherwise one is chosen, in the order in which they became active: the first one, and each later one in its
   place if flag 0x10 is set and its game volume is lower than that of the present choice, or flag 0x20 is set
   and it was started in an earlier tick. Game volumes are those on the scale of 1024 as last set, without the
   record's volume and the oscillators.
4. The start is refused, with the result 0, if none plays (a limit of 0 or below), or if flag 0x20 is not set
   and either flag 0x10 is not set or the new sound's game volume is not above that of the choice.
5. Otherwise the choice is stopped as by `0x15`, released with all sounds behind it, and its release part is played
   like after any stop, with its tones and children. Then the new sound starts.

A child's game volume is what it gets from its parent (parent's game volume x base volume / 127). A sound that
comes to its limit by `0x08` ends if it is refused, and does not stop itself if it is the choice.

As a sound that plays its release part still counts, it can be the choice, too, and as the oldest it is. It is
stopped again then: its release voices are keyed off, and the part runs once more ([60-blocks.md](60-blocks.md),
"Stopping"). So the new sound starts, and the one that was meant to go after it plays on. A replacement has to do
the same.

A sound can start a child of a record whose limit chooses the starter itself, or one before it in its chain. Then the
starter is stopped with it, before the child begins. That is what a child with flag 2 can do, too, and
[60-blocks.md](60-blocks.md), sections 4 and 13, say what happens and what a replacement does.

If a release part starts a child of its own record, and the limit chooses the sound that is just playing the part, the
original stops it again, which runs the part again, and so on until it crashes. In a replacement a sound whose release
part is being run at this moment is not stopped once more, and the child is not started.

If a sound goes over to a record (`0x08`) whose limit chooses one that is *before* it in its own chain, the original
stops that one with all behind it, so also the one that runs the grain, and goes on with it all the same *(read, not
run)*: one of the 64 places is lost for good. In a replacement the sound has ended, and runs nothing more.

### What else is new

- **Silence leaves release parts out.** "Stop all", unloading a bank and export 30 with silence do not run them any
  more; export 30 without silence does.
- **Ramps are given back** when a sound ends, so that there are always 64 for the sounds that play. In PAL they stay
  lost until the next start, if the sound ends by itself or is stopped while a ramp runs.
- **A sound that only waits** for its children ends when there are none, however the last one went
  ([60-blocks.md](60-blocks.md)).

Volumes, all ramps with their rounding, families in chains, the order of stops and what a fade to -4 leaves behind
are as in PAL. So a volume below 0 is on the scale of 127, a new volume does not end a ramp, and a volume or pan
that is no change does nothing.

## 3.0.0

Differences from 2.9.13. The scenarios are those of `sc_sounds.py`, `sc_sounds3.py` and `sc_sounds13.py` that name
the version, and `sc_v300.py`.

- **Music is back**, types 1 and 2: sequences and groups start, and their handles are looked at, with error 0x65 for
  an index beyond their pools of 32 and 4. The commands reach them as in PAL. See [50-midi.md](50-midi.md). Types 0,
  3 and from 6 on are stale without an error; records of the kinds 1 to 3 do not play.
- **0x61** passes over sounds that have ended with one before them. The fault of 2.9.13 is gone.
- **Ramps are lost again** when their sound ends, as "Ramps that are lost" says for US; 2.9.13 gives them back. A
  replacement gives them back.
- All else is as in 2.9.13: the limits, the volumes of block sounds on the scale of the bank's, their ramps with all
  that is said of them for US, families as rows, and stops with silence that leave release parts out.
- **Costs**, as in the table of US, with 1 / 3 voices: 0x1B with a new volume 1497 / 2039, 0x1F 1320 / 1610, 0x21
  with new volume, modifier and bend 4156 / 5278, 0x15 1745 / 1891, 0x15 while paused 1871 / 2173, 0x1F without a
  voice 1175, with two children 3768.

## 3.0.1

As 3.0.0, except:

- **Tone sounds** (type 0) play again: records of the kinds 1 to 3, as in US, with 48 places and the handles
  0x80000002 and so on. All commands of "What each command does by type" reach them as there, and an index beyond
  the pool reports error 0x65.
- **No streams.** A handle of type 4 is stale without an error, whatever its index. 0x2D to 0x2F and the like do
  nothing ([10-module.md](10-module.md)).

## 3.1.3

Differences from 2.9.13. The scenarios are in `sc_sounds3.py`, `sc_grains3.py` and `sc_midi3.py`.

**Commands.** `0x1B`, `0x21` and `0x22` answer differently for block sounds, see "Volume". All others on this page
have the same words and results as in 2.9.13.

**Exports.** **126** is command `0x21`, set several at once: (handle, flags, volume, pan, s16 pitch modifier, s16
pitch bend). It takes both kinds of sound, and does with each what the single commands do: for a stream the bend
does nothing. The result is the handle, or 0 if it is stale. Before, this function had no number in the library.
128 (handle) ends a block sound's grains and keys off its voices ([60-blocks.md](60-blocks.md)).

### Limits for a sound

As in 2.9.13, but for what happens to the choice: its release part, and those of the sounds below it, start no
tones and no children ([60-blocks.md](60-blocks.md), "Giving way").

### Volume

The scale of a block sound's volume is that of the game throughout, 1024 for the bank's volume:

- `0x1B`: volume *v* from 0 up is the game volume; -*v* is the same, not *v* of 127. There is no upper limit.
  What is heard is made from it as [60-blocks.md](60-blocks.md) says, where every factor is squared: 512 is a
  quarter as loud as 1024.
- A volume from 0 up **ends a volume ramp** that runs. One below 0 and "keep" do not. The same goes for each
  sound below, whose volume is set with it: every step of a parent's ramp ends the volume ramps of its
  children. So does a new pan with "keep", by command or by a step of a pan ramp: it leaves the sound's own
  volume ramp alone, but each sound below gets its volume anew. If the pan is what it was, nothing below is
  touched.
- `0x22` for a block sound: the target is a game volume, and so is the present value it starts from. The
  record's volume has no part in it, and the target is not limited. The rules for steps are the same, but each
  step now sets exactly the number it has come to, so slow rises arrive and the last volume is the target. The
  rounding is as before: a step is a whole number, rounded up on the way down and down on the way up. From
  1024 to 0 in 240 ticks takes 205, in 900 ticks 512.
- **A step that comes to 0 or below ends the ramp**, whether or not it is the target, because it sets the
  number without its sign as `0x1B` with a volume from 0 up does. From game volume -768 to 128 in 20 ticks the
  first step comes to -724: the volume becomes 724, and that is all. A target below 0 is thus never reached;
  the ramp ends at 0 or a little above it. So does a fade to -4 that begins below 0, and the sound plays on
  unless the step comes to exactly 0. A replacement has to do the same.
- For streams see [70-streams.md](70-streams.md). The target of `0x22` does not depend on the volume the stream was
  started with any more.
- **A fade to -4** now stops the sound with all below it. The three cases in which it does not stop the sound
  are the same. With ticks 0 it stops the sound as `0x15` does, but ends a volume ramp that runs first; after
  `0x15` such a ramp goes on in the release part.

The numbers of a ramp are kept in 32 bits, so periods from 65536 ticks on work.

### Families are trees

A child belongs to the sound that started it. Volume, pan, pitch bend and pitch modifier spread from any sound
to all below it, each passing on its own volume; pausing, continuing and stopping go down in the same way, to
the oldest child first and to the sound itself last. A sound that ends in the middle leaves those below to the
one above. See [60-blocks.md](60-blocks.md).

### Stopping

The sounds below are stopped before the sound itself. In the tick, a sound that ends or fades out
is stopped **with** the sounds below it. A second stop of a sound that still plays its release part ends it at
once.

"Stop all" (`0x18`) passes over sounds that are being stopped, with all below them, and can then wait without
end ([60-blocks.md](60-blocks.md), "Ending"). **A replacement has to stop them too, because the original can
hang there.**

## 3.1.4

Differences from 3.1.3:

- **A stopped block sound keeps its handle until its voices have died away.** The stop keys the voices off as
  before, but `0x19` gives the handle until the last release has ended, and all commands still work on the
  sound: `0x1B` changes the volume of what can still be heard, `0x13` pauses it. This holds for `0x15`,
  `0x61`, fades to -4 with ticks (whose voices are silent then), exclusive sounds, limits and export 30
  without silence; also for a paused sound, which 3.1.3 silenced at once. The sound keeps its place in the
  pool as long. A second stop makes the handle stale at once; the release goes on. "Stop all" is at once, as
  before.
- **Export 30 with silence, and unloading a bank**, do not silence what plays: it is keyed off like the
  others, though without its release part, and keeps its handle until it has died away. Only a sound that is
  being stopped already is silenced and gone in the call; one without a voice is gone too, if no child of it
  stays. See [60-blocks.md](60-blocks.md), and [40-banks.md](40-banks.md) for what this means after an unload.
- **Limits**: a sound counts as long as it is there, so also one that only dies away. It can be the choice,
  but as it is stopping already it is left alone, and nobody else is stopped for it. So:
  - with flag 8 alone a start is refused until the old ones have died away. That holds for a record that has
    flag 2 as well: the old sound is stopped, and the new one is refused all the same;
  - with flag 0x20 the first ones to die away are the oldest ones and so the choice of each start until they
    are gone. The sounds that are started meanwhile are not stopped, and more than the limit can play;
  - with flag 0x10 the same happens if one that dies away is the quietest and quieter than the new one.

  A replacement has to do the same.

## 3.1.4, pre-release 24

As in 3.1.4 with these differences, all of which 3.1.7 has too and describes:

- **Export 30 with silence, and unloading a bank**, silence every sound at once, and the handles are stale.
- **Ramps by speed**: mode 4 for the volume (range 1024) and the pitch bend (range 65535), with the fade to -4.
- **Pan ramps** step from the pan without the oscillators' part.

**Not** as in 3.1.7: a sound that is being stopped still counts for the limits and can be the choice, as in 3.1.4.

There are no streams. Only handles of type 5 are looked at, so a handle of type 4 is stale without an error; errors
0x64 and 0x65 are as before for the others.

## 3.1.7

Differences from 3.1.4:

- **Export 30 with silence, and unloading**, silence every sound at once again, and the handles are stale.
- **Limits**: sounds that are being stopped do not count, and are not chosen.
- **Ramps by speed**: mode 4 is now for the volume and the pitch bend too. Ticks is the time for the whole
  range, and the ramp gets floor(ticks x |D| / range) ticks: the range is 1024 for the volume of a block
  sound, 127 for that of a stream, and 65535 for the bend. The way to -4 is measured from the present volume
  to 0. With a result of 0 the target is set at once, and with -4 the sound is stopped at once, as with ticks
  0: also one whose volume is 0 already, which the other modes leave alone.
- **Pan ramps** of a block sound step from the pan that the game or a ramp has set, without the oscillators'
  part. In 3.1.4 and before the oscillator's part got into it, and a ramp with an oscillator on the pan could
  go round without end (a replacement for those has to do the same). The pan is taken as it was given, so it
  can lie outside 0 to 359 at the first step, as for music. With ticks 0 nothing is written if the pan is
  the target already.

## 3.1.7 with music

Handles of the types 1, single sequences, and 2, groups, are there as in PAL; types 0, 3 and from 6 on are stale
without an error. What each command does with music is in [50-midi.md](50-midi.md). Groups and their parts are
families like those of block sounds: stopping, pausing and continuing reach the parts through the group.
