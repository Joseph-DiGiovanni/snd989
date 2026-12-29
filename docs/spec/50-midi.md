# Music: sequences and instruments

Confirmed by running the originals in the simulator with made-up sequences, except what is marked *(read, not
run)*. The counts under "What the games use" come from the data on both discs.

A music sound plays *sequences*: standard MIDI events in a compact form, with a small script language in
system-exclusive events. The bank file ([40-banks.md](40-banks.md)) holds the data; this page says what
playing it does. Bytes of the event stream are unsigned unless it is said otherwise.

## Terms

| Term | Meaning |
|---|---|
| sequence | one playing stream of events, with its own position, tempo and 16 channels |
| sequence block | its data in the bank, tagged `MID `: starting tempo, pulses per quarter note, instrument bank, events |
| group | a set of sequence blocks, its *parts*, numbered from 0, tagged `MMID`; parts play one at a time or together, and scripts in them start and stop each other |
| register | one of 16 signed bytes of a playing group, 0 to 15, that scripts and the game read and write |
| level | one number, 0 to 127, shared by the whole driver, that scripts test |
| pulse | the MIDI time unit: a quarter note is `ppq` pulses |
| tick | the driver's tick, 1/240 of a second |

Limits: 32 single sequences and 4 groups play at once. A part belongs to its group and takes none of the 32. A
part has one state only, so it cannot play twice at once.

## Starting

[30-sounds.md](30-sounds.md) describes commands 0x11 and 0x12 (bank, index, volume, pan, pitch modifier, pitch
bend). A sound of kind 4 plays one sequence and a sound of kind 5 plays a group. In both:

- *Volume*: 0x7FFFFFFF stands for 1024. The sound's volume is `(volume * record volume) >> 10`, shift of a
  signed number, kept in 16 bits, then values above 127 become 127. Negative values are not caught.
- *Pan*: -1 and -2 mean the record's pan; another value is taken as it is, in degrees.
- *Pitch modifier*: kept, in 1/128 of a semitone, signed 16 bits.
- *Pitch bend*: ignored.
- The volume channel is the record's.

**Kind 4.** The record's data is either a sequence block or a group block. With a group block the record's
part index picks the part, which is then played as a single sequence.

| Case | Result |
|---|---|
| the record has no data | error 0x1C, result 0 |
| part index above the last part | error 0x1D, result 0 |
| the sequence's instrument bank is not linked | result 0, no message |
| 32 sequences already play | result -1 |
| otherwise | the sound's handle |

The record's repeat count is kept as a byte; see "End of the track".

**Kind 5.**

| Case | Result |
|---|---|
| the record has no data | error 0x59, result 0 |
| this group block is already playing | result 0, nothing changes |
| 4 groups already play | result 0 |
| otherwise | the group's handle; part 0 is started as in "Starting a part" |

The handle is given even if part 0 could not start (its instrument bank is missing); the group then ends on
the next tick. A group block counts as playing until its group ends or is stopped. The repeat count of a kind
5 record is ignored.

Starting reads the first delta time only in the next tick, so nothing sounds before that.

### Starting a part

Starting a part does nothing if the part already plays or its instrument bank is not linked. Otherwise the
part takes the volume, pan, pitch modifier, volume channel and paused state of whoever starts it (the group
for part 0, afterwards the part whose script asks), and begins with a new sequence state and no limit on
repeats. Parts of a group all have the group's sound record.

### New sequence state

| Item | Value |
|---|---|
| position | first byte of the events |
| tempo, `ppq` | from the sequence block |
| instrument bank | the one the sequence block names |
| each channel: program | 0 |
| each channel: volume | 127 |
| each channel: pan | 0 degrees (center) |
| each channel: bend | 0 |
| each channel: sustain | off |
| each channel: muted | no |

Rewinding at the end of the track is not a new start: it changes only the position.

**The first byte of a part reads as 0.** Starting a part, and each rewind of it, puts 0 in the byte at 0xDC of
its sequence block, which is where the events begin in every file known. The first delta time of a part is
thus 0 whatever the file says; one of several bytes would lose its first byte and leave the rest to be read as
an event. A sequence of kind 4 is not touched, and its first delta time is honored.

## Order of work in a tick

Each tick runs all playing sounds in the order they were started. A sound started while the tick runs (a part
started by a script) goes to the end of that order and so has its first tick in the same tick. In a new group,
part 0 comes before the group itself.

- A paused sequence is skipped: its countdown stands still.
- A group has no events. In its own turn it ends if none of its parts plays. A group whose only part ends thus
  ends in the same tick if that part comes before the group in the order (part 0 of its first start), and in
  the next tick if it comes after.
- When a sequence ends, it is stopped as described in "Stop".

Key-on and key-off commands go to the sound chip after all sounds have had their turn;
[20-voices.md](20-voices.md) gives the order.

## Time

The arithmetic is in integers. `T` = 4170 is the driver's idea of a tick in microseconds. (It is 100000000 /
23976, and slightly more than the timer's real period of about 4166.7.) `tempo` is microseconds per quarter
note. All divisions drop the remainder.

Step, in hundredths of a pulse per tick, computed at the first tick and again at each tempo event:

    step = (T * 1000) / (tempo / (ppq / 10))

A delta time is a standard variable-length number: seven bits per byte, most significant first, the top bit
set on all but the last byte. There is no limit of four bytes.

Wait in ticks for `p` pulses:

    wait(p) = ((tempo * p) / ppq - 1 + T) / T

This is the time in microseconds divided by `T` and rounded up, and 0 for a time of 0. The arithmetic is
unsigned and wraps at 32 bits, so `tempo * p` must be below 2^32 for the wait to be right; at 120 quarter
notes a minute that is 8589 pulses.

**First tick.** The step is computed. With `p` the first delta time, the sequence waits `wait(p)` ticks. The
rounding error of this first wait is forgotten: the carry is set to 0. If the wait is 0 the first events are
handled in this same tick.

**Later ticks.** The countdown goes down by one. While it is 0, events are handled: one event, then the next
delta time `p`, with the carry `c` (signed, hundredths of a pulse):

1. `d = 100 * p + c`.
2. If `d` is negative or `d < step / 2`, the next event is handled at once in this tick, and `c = d`.
3. Otherwise `w = wait(d / 100)`, the countdown becomes `w`, and `c = d - step * w`. If `w` is 0 (`d` below
   100 with a small step), `c = d` and the next event also comes at once.

A countdown of `w` set in one tick makes the next event fall `w` ticks later. Any number of events can be
handled in one tick. After a rewind or a tempo event the same rules go on with the carry as it was.

Example: tempo 342857, `ppq` 480 gives `step` = 583. Delta times 0, 240, 240, 240, 240, 1, 1, 1, 1, 1 give
waits 0, 42, 41, 41, 41, 0, 0, 0, 0, 1 and carries 0, -486, -389, -292, -195, -95, 5, 105, 205, -278.

`ppq` is a signed 16-bit number. `ppq` below 10, or a tempo so small that `tempo / (ppq / 10)` is 0, divides
by zero and stops the console's sound processor *(read, not run)*. A replacement should end the sequence.

## Events

If the byte at the position has its top bit set it becomes the *status* and is passed over; otherwise the last
status holds (running status). Unlike the MIDI standard, **every** status is kept, 0xF0 and 0xFF included: a
data byte after a system-exclusive or meta event would be read as another one of that kind. The status is not
reset by a rewind. Before the first status it is 0, and a data byte there gives error 0x62 with 0 and ends the
sequence.

`ch` is the low four bits of the status.

| Status | Data bytes | Effect |
|---|---|---|
| 0x80 | key, velocity | note off; the velocity is ignored |
| 0x90 | key, velocity | velocity 0: note off, even on a muted channel. Otherwise note on, unless the channel is muted |
| 0xA0 | | error 0x62 with 0xA0; the sequence ends |
| 0xB0 | controller, value | see "Controllers" |
| 0xC0 | program | the channel's program for later notes |
| 0xD0 | key | **note off**, with one data byte. This is the compact form both games' music uses for every note off. It is not channel pressure |
| 0xE0 | low, high | pitch bend |
| 0xF0 | | first data byte 0x75: script, see below. Otherwise everything through the next 0xF7 is passed over with error 0x61, and the sequence goes on |
| 0xF1 to 0xFE | | error 0x62 with 0xF0; the sequence ends |
| 0xFF | type | meta event, see below |

0xF0 and 0xFF events have no length after them, except where the table below says so.

### Meta events

| Type | Following bytes | Effect |
|---|---|---|
| 0x2F | (not read) | end of the track |
| 0x51 | one byte, not looked at (3 in a standard file), then the tempo in three bytes, most significant first | new tempo and step. The delta time after the event already uses them |
| other | | error 0x60 with the type as a signed byte; the sequence ends |

**End of the track.** The repeat count of the sound record, an unsigned byte `r`, says how often the track
plays:

| `r` | Plays |
|---|---|
| 0, or 129 to 255 | without end |
| 1 to 128 | `r` times, then the sequence ends |

To repeat, the position goes to the first byte of the events, and the delta time read next is the track's
first. Notes that sound go on sounding, and programs, volumes, pans, bends, sustain, mutes, tempo and carry
stay as they are. There are no other loop points; parts of a group always repeat without end and must be ended
by a script. A track that is empty of time (all delta times 0) would never leave the tick, so silent parts
need the next rule. For a track that has no time a replacement should end the sequence.

**Silent parts.** The handle word that a sequence block carries in the file ([40-banks.md](40-banks.md)) gives
the part's kind in bits 24 to 28. Ordinary parts have 3 there. A part with 0 is started, stopped, paused and
counted as playing like any other, but its events are never read: it makes no sound, runs no script and never
ends by itself. It keeps the group playing in silence until something stops it. Both games have such parts,
whose events are only `00 FF 2F 00`.

### Controllers

| Controller | Effect |
|---|---|
| 0, bank select | the sequence's instruments now come from the loaded bank whose *number* (a byte in the bank, [40-banks.md](40-banks.md)) is the value. Banks of the `SBv2` kind are searched first. If there is none, the sequence ends, without a message in US |
| 7, volume | the channel's volume, 0 to 127 |
| 10, pan | the channel's pan, in degrees: value 64 or more: `(value - 64) * 90 / 63`; below 64: `270 + value * 90 / 64` |
| 64, sustain | value 64 or more: on. Below: off, and the notes it held are released |
| any other | passed over, silently. This includes 1 modulation, 11 expression, 6/38/100/101 parameters, 120 to 123 |

Pan 64 is 0 degrees (center), 127 is 90, 0 is 270 and 63 is 358. Volume and pan apply to later notes only:
notes that already sound keep their level until the sound's own volume or pan is set (see "Volume, pan and
pitch while playing"), which picks up the channel's new values.

## Notes

### Note on

The channel's program picks an instrument of the sequence's bank. A program number at or above the bank's
count gives error 0x4E and no sound. The instrument's tones are looked through in file order, 32 of them at
most, and **each** tone whose key range holds the key (`low <= key <= high`) starts a voice of its own. No
tone, no sound, no message. Tones have no velocity ranges.

For each such tone, in order:

1. A voice is asked for with the sound's volume channel and the tone's priority
   ([20-voices.md](20-voices.md)). If none is given, this tone is dropped and the next is tried.
2. The level and pan are combined as below.
3. The voice starts with the key as its note, fine tuning 0, the channel's bend and the sound's pitch
   modifier. Its sample, envelope and reverb flag are the tone's; [20-voices.md](20-voices.md) has the
   details. No other tone flag matters here.

Notes of the same key do not replace each other: a second note on adds voices.

### Level and pan of a voice

All factors but the sound's volume are bytes of 0 to 127. There is no velocity curve. Every division drops the
remainder, in this order:

    a = velocity * channel volume / 127
    b = a * 258 * tone volume / 127
    c = b * instrument volume / 127
    level = c * sound volume / 127

    angle = channel pan + sound pan + tone pan + instrument pan    (degrees, taken modulo 360)

`level` is at most 32766. The level and the angle become a left and right volume by the output mode and the
pan table, and then the volume channel is applied; both are in [20-voices.md](20-voices.md).

### Pitch of a voice

The note number in 1/128 of a semitone is

    key * 128 + sound pitch modifier + bend offset

    bend offset = down * bend * 128 / 32768     for bend < 0
                = up * bend * 128 / 32767       for bend >= 0

both divisions rounding toward zero. `down` and `up` are the tone's bend ranges in semitones. The conversion
of the note number, the tone's center note and its fine tuning to the chip's pitch is in
[20-voices.md](20-voices.md).

### Pitch bend

With `v` = low 7 bits of the first data byte + 128 * the low 7 bits of the second (0 to 16383), the channel's
bend becomes

    bend = v * 65535 / 16383 - 32768

so 0 gives -32768, 8192 (the MIDI center) gives +1, and 16383 gives 32767. At the center the offset still
rounds to 0. The new bend is used by later notes and at once by all voices of the channel, whose pitch
registers are written in this tick, in the order the voices were started.

### Note off and sustain

A note off acts on every voice the sequence started on that channel with that key, whatever tone it plays and
however many notes of that key are held:

- channel's sustain off: the voice is keyed off and goes into its envelope's release;
- sustain on: the voice is marked as held.

Sustain off keys off the marked voices of that channel. Voices whose key is still down are not marked and go
on. A key-off of a voice already in its release changes nothing.

A voice stays with its sequence for bends, volume, pan and pitch changes during its release, until it is free
or taken by another sound.

Unloading the music does not end that in the original: a part of music loaded later that comes to lie at the
same address takes such a voice for its own, and pauses, bends and volume changes reach it. A replacement
should let go of the voices of music that is unloaded; they go on with their release.

### Muted channels

A script can mute channels of its own part ("filter" below). A muted channel starts no notes. Everything else
on the channel is handled, note offs included; notes already sounding are not cut.

## Scripts

A script is an event `F0 75 operations F7`. Its operations run in one go, in the tick of the event. It works
on:

- the 16 **registers** of the group;
- the **level**, set by command 0x27;
- 16 **macros** of the group: pieces of script stored for later;
- 16 **filters** of the group: lists of channels with ranges;
- the parts of the group, by number.

"The group" is the one the running part belongs to. In a single sequence (kind 4) there is no group, and the
operations on registers, macros and filters write over other data of the original *(read, not run)*. No script
should be put there; a replacement should pass over it.

An operation is one byte and its arguments. After each operation, if the next byte is 0xF7 the script is at
its end and the delta time follows. The first operation is not checked for this, so `F0 75 F7` does not end
there (0xF7 is an unknown operation of one byte) and must not be used; neither must an empty macro *(read, not
run)*. A replacement should take 0xF7 as the end there too.

### Conditions

A test that holds changes nothing. A test that fails **skips the next operation**, which must be passed over
with the right number of bytes. The state is one of *run*, *skip one* and *skip block*:

| Operation met | in *run* | in *skip one* | in *skip block* |
|---|---|---|---|
| 0x04, begin block | nothing | go to *skip block* | nothing |
| 0x05, end block | nothing | nothing, still *skip one* | go to *run* |
| 0x0B, define macro | macro defined | macro defined, still *skip one* | macro defined |
| unknown operation | nothing | nothing, still *skip one* | nothing |
| any other | done | not done, go to *run* | not done |

So `test op` does `op` if the test holds, and `test 04 op op ... 05` does the block if it holds. A failed test
before another test skips that test, so two tests in a row are not an "and". Blocks do not nest: the first
0x05 ends the skipping. Each script and each called macro begins in *run*, and a macro's state does not reach
its caller.

### Operations

`r` is a register number, `n` a macro or filter number, `p` a part number (from 0), `v` a value. Numbers are
not checked against their limits: a part, register, macro or filter that does not exist, or a macro never
defined, makes the original read or write wrong memory and can crash it. A replacement should do nothing then.

| Code | Arguments | Meaning |
|---|---|---|
| 0x00 | v | test: level > v |
| 0x01 | v | test: level = **v + 1** (probably a fault; "level = v" was surely meant) |
| 0x02 | v | test: level < v |
| 0x03 | p | stop part p, as in "Stop"; nothing if it does not play. If p is the running part, the script ends and the part ends |
| 0x04 | | begin block |
| 0x05 | | end block |
| 0x06 | r, v | test: register r < v |
| 0x07 | r, v | test: register r > v |
| 0x08 to 0x0A | | unknown operations: one byte, no effect |
| 0x0B | n, operations, 0xF7 | define macro n as the operations up to its own 0xF7. They are not run now. The script goes on after that 0xF7 |
| 0x0C | n | run macro n in the running part, then go on. If the macro ends the part, the rest of the script is dropped. Macros can call macros |
| 0x0D | r | start the part whose number is register r **minus 1**, then end the running part and the script |
| 0x0E | r | start the part whose number is register r minus 1, and go on |
| 0x0F | n, s, then triples of channel, low, high, then 0xF7 | define filter n: source s and up to 16 triples, replacing what it was. The script goes on after that 0xF7 |
| 0x10 | n | apply filter n to the running part |
| 0x11 | p | start part p, then end the running part and the script |
| 0x12 | p | start part p, and go on |
| 0x13 | r, v | register r = v |
| 0x14 | r | register r goes up by 1, not above 127 |
| 0x15 | r | register r goes down by 1, not below 0 |
| 0x16 | r, v | test: register r = v |
| 0x17 to 0xFF | | unknown operations: one byte, no effect |

Notes:

- *Starting* follows "Starting a part": a part that already plays is left alone and does not start again, so a
  script can repeat `12 p` at every beat to make sure that p plays. The one exception is a part stopped by
  0x03 earlier in the script, which does start again from its beginning.
- `11 p` and `0D r` naming the running part itself do not restart it: it still counts as playing, so it is not
  started, and then it ends.
- `11 p` and `0D r` end the running part even if the new one could not start.
- The new part has its first tick in the same tick, after the old one has been stopped: the old part's voices
  go into release and the new part's first notes, if its first delta time is 0, are keyed on in the same tick.
- 0x0D and 0x0E with a register of 0 start part 0, as with 1. The original has no check for it, and this
  follows from how it chains loaded blocks; no script should depend on it.
- *Applying filter n*: the tested value is the level if s is 0, and register s - 1 otherwise. For each triple
  in order, the channel (0 to 15) is unmuted if `low <= value <= high` and muted if not. Channels not named
  keep their state. The filter acts only when applied; a later change of the value does nothing until it is
  applied again. For a channel named twice the last triple counts.
- Register values are signed bytes; `v` arguments are 0 to 127 in valid data.
- A macro or filter lives as long as the group plays. A part can use those another part defined.

### Registers, macros and filters at the start

Starting a group does **not** clear them. Each of the 4 groups the driver can play keeps what the last group
in that place left; the first free place is taken, so usually the same one. After the driver is loaded they
are 0. Music has to set its registers in part 0, and the games' music does. A replacement should keep
registers the same way, but must not run macros left by a group whose bank is gone.

## The level and the registers from outside

| Command | Arguments | Result | Effect |
|---|---|---|---|
| 0x26 | none | the level | |
| 0x27 | level (s32) | none | sets the level: below 0 becomes 0, above 127 becomes 127. It is 0 when the driver starts and does not change when sounds start or stop |
| 0x28 | handle, register | the register's value, a signed byte widened to 32 bits; 0 if the handle is not of a playing group | the register number is not checked: above 15 the result is meaningless |
| 0x29 | handle, register, value (the low 16 bits, signed) | none | sets the register: below 0 becomes 0, above 127 becomes 127. Nothing if the handle is not of a playing group. Register above 15 (as unsigned): error 0x5C with the register and the value, and in US the write is still done, out of bounds; a replacement should not write |

A handle of another kind of sound gives no message; a handle that looks like a group's with a place above 3
gives the usual error of a bad handle (0x65, [30-sounds.md](30-sounds.md)). The same four functions are in the
exported library ([10-module.md](10-module.md)). None of them does anything to the sound by itself: scripts
see the new values when they next test them.

*Sly Cooper* calls 0x27 the sound level and 0x28/0x29 a voice's parameters; its game code changes music this
way.

## Volume, pan and pitch while playing

These are commands 0x1B, 0x20, 0x21 and the ramps of [30-sounds.md](30-sounds.md), and what they do to music.

**Volume and pan.**

- *Volume* `V`: 0x7FFFFFFF leaves the volume. A negative one sets the sound's volume to `-V` directly (scale 0
  to 127). Otherwise the volume is `(V * record volume) >> 10`. Above 127 becomes 127.
- *Pan*: -2 leaves it, -1 sets the record's pan, any other value is the new pan in degrees.
- Then for every voice of the sequence, in the order they were started, the level and angle are computed again
  by the formulas above, with the voice's own velocity, tone and instrument and the channel's **present**
  volume and pan. The left and right volumes are written to the chip at once, left first; if the sound is
  paused they are only kept.

**Pitch modifier.** The new value replaces the old one for later notes and for all voices of the sequence.
Their pitch registers are written at once, unless the sound is paused.

**On a group**, both set the group's own values, which part 0 took at its start and which have no sound of
their own, and then do the same to every part that plays. The values go from part to part when scripts start
parts, so the music keeps them.

**Note and pitch bend** commands (0x1D to 0x1F) do nothing to sequences and groups.

**Volume ramps on a group** *(a fault)*: a ramp scales its goal by a copy of the record's volume that is set
when a single sequence starts, but never for a group, where it stays 0. A ramp of a group's volume therefore
always goes to 0, whatever goal was given. A driver with the same output keeps this. A ramp to -4 ends the
group but not its parts, which go on at volume 0 with no group above them ([30-sounds.md](30-sounds.md), "The
end of a fade to -4"); their scripts then read and write registers in the wrong memory. A replacement should
stop the parts with the group.

## Stop, pause, continue

**Stop** of a sequence, by command, at its end or by a script: every voice that belongs to it is keyed off and
goes into its release; if the sequence is paused, the voices are silenced at once instead. Voices already in
their release go on fading. Stopping a group by its handle stops the group and all its parts. "Stop all
sounds" silences at once. A part stopped by a script or by its own end leaves the other parts playing.

**Pause** sets left volume, right volume and pitch of each voice of the sequence to 0 and stops its clock. The
envelopes go on, so a decaying note may die while paused. **Continue** computes the three values again from
the voice's present state and writes them (left, right, pitch), and the clock goes on with the countdown and
carry it had, so no pulse is lost. On a group, both act on the group and all its parts.

A group counts as playing (command 0x19) until its last part ends; its parts have no handles for the game.

## Messages

| Error | Cause |
|---|---|
| 0x1C | kind 4 without data |
| 0x1D | part index out of range |
| 0x4E | program number out of range |
| 0x59 | kind 5 without data |
| 0x5C | register number out of range (register, value) |
| 0x60 | unknown meta event (type) |
| 0x61 | system-exclusive event that is not a script |
| 0x62 | unknown status (status with the low four bits cleared) |

The form of the message is in [10-module.md](10-module.md).

## What the games use

Counted in all music of both discs, reading each track once from its first byte:

- All music is kind 5: groups of 2 to 17 parts, `ppq` 480, record volume 127, pan 0, volume channel 1.
- Events: 0x90 with a velocity above 0, 0xD0, 0xC0, 0xE0, meta 0x51 and 0x2F, and scripts. No controllers at
  all, no 0x80. Running status is common.
- Script operations: all the known ones but 0x01 and 0x15.
- Registers 0 to 5, macros 0 to 4, filters 0 and 1, and filters of up to 16 triples.
- Part 0 is a script that sets registers, defines macros and filters, and goes to another part with 0x11. Such
  a track has no 0x2F event.
- The largest `tempo * p` is 0.79 of the 2^32 limit.

## 2.6.8

As in 2.8.2, the section behind this one, with these differences:

- **Paused music.** A volume, bend or pitch modifier set in a pause is written to its voices at once
  ([20-voices.md](20-voices.md)). A sequence that is paused does not go on, so events write nothing then.
- **Command 0x29** (export 44) does not look at the number of the register, and error 0x5C does not exist.
  *Defect:* a number above 15 writes outside the sequence's registers. A replacement does nothing for it.
- **Pan below 0**: a sum below -90 reads outside the table, see [20-voices.md](20-voices.md).

## 2.8.2

The differences from US. The scripts, groups, time, instruments and pitch are the same.

**Level.** The constant is 256, not 258: b = a * 256 * tone volume / 127. The level is at most 32512
([20-voices.md](20-voices.md)).

**Events that are not known.** Errors 0x60, 0x61 and 0x62 do not exist, and no event ends a sequence but the end
of its track and a bank that is not there. After a status 0xA0 or 0xF1 to 0xFE, and after 0xFF with a type other
than 0x2F and 0x51, **only the status is passed over**. What follows it, the type of a meta event included, is
read as the next delta time, and the bytes after that as an event. So the music goes on, with a wait or notes
that nobody wrote: A0 3C 01 waits for 60 pulses, then 01 is a data byte while the status is still A0, so that it
is not passed over but read once more, as a wait of 1. The same goes for a data byte before the first status. A
replacement has to do the same; music with such events is not known. An exclusive event that is not a script is
passed over up to its 0xF7, without a message.

**Unloading** a bank silences its music at once ([40-banks.md](40-banks.md)).

**Stopping a part** by a script (0x03) does not look whether the part plays. *Defect:* if it has ended or was
stopped before, and the part that started it has started others since, those are cut off from the group: they
play on when the group is stopped, and 0x18 then waits for them for ever. An example: start part 1, stop it,
start part 2, stop part 1. A replacement does nothing for a part that does not play, as in US.

## 2.9.5

This build has no music and no tone sounds; the banner says so. Banks and sequences load
([40-banks.md](40-banks.md)), but no record of a music bank starts, whatever its kind: 0, and no error. Commands
0x26 and 0x28 give 0 and 0x27 and 0x29 do nothing, so unlike in 2.9.13 not even the level is kept. The exports for
music by hand (81, 82, 83, 85, 86) do nothing. `music_gives_nothing` in `sc_v295.py` shows it.

## PAL

The player, the script operations (0x01 with its fault included) and the arithmetic are the same. Differences:

- Bank select (controller 0) for a number no loaded bank has reports error 0x68 with the number before the
  sequence ends.
- Command 0x29 with a register above 15 reports error 0x5C and then does nothing.
- Commands 0x5D to 0x5F also read and write a group's registers; see [60-blocks.md](60-blocks.md).

## 2.9.13

The build of this version that is known has no player for music and none for tone sounds; the banner says so. It has
block sounds and streams only. The scenarios are in `sc_midi3.py`.

| Asked for | Answer |
|---|---|
| a music bank without sequences, by any load | loads as before, with its samples in the sound chip's memory ([40-banks.md](40-banks.md)) |
| a music bank with sequences, or a sequence file (`0x04`, `0x05`) | loads as in PAL |
| commands `0x07` and `0x08` | unload, and connect records with their sequences, as before |
| starting a record of a music bank, by `0x11`, `0x12`, `0x5C` or export 105 | 0, for every kind, without an error, whether its music is loaded or not |
| `0x1A` and `0x1C` for such a record | as before: whether it loops, and its note |
| a handle of type 0, 1, 2 or 3 | stale, without an error ([30-sounds.md](30-sounds.md)) |
| `0x26`, `0x27`, exports 46 and 47 (the level) | as before; it is kept and given back, but nothing uses it. It is not one of the global registers of block sounds ([60-blocks.md](60-blocks.md)) |
| `0x28`, export 45 (a group's register) | 0 for any handle and number, without an error |
| `0x29`, export 44 | nothing, without an error |
| `0x5D` to `0x5F` | block sounds only |
| exports 81, 82, 83, 85 and 86 (music by hand) | nothing |
| export 84 (a MIDI pan in degrees) | as before |

The errors 0x1C, 0x1D, 0x4E, 0x59, 0x5C, 0x60 to 0x62 and 0x68 for music do not occur any more. A replacement
may leave out everything else on this page.

## 3.0.0

The player of PAL is back, and the section "2.9.13" of this page does not hold. Everything is as in PAL: data
(group blocks of version 1), time, events, scripts, registers, levels, ramps, stops, errors and the functions
for music by hand. All scenarios of `sc_midi.py` give the same values with both. Tone sounds do not play, which
is as in PAL. What is different comes from the rest of the driver:

- **Voices.** A voice is silent as soon as it is taken, `LSAX` is written, and duckers work as "3.0.0" on
  [20-voices.md](20-voices.md) says.
- **The voice lock.** After 0x43 nearly all commands that write to the voices of music that plays wait for it,
  for ever if the main processor sent the 0x43. As with PAL and 2.9.13 ([20-voices.md](20-voices.md)), a
  replacement lets them go on. No scenario asks for either.
- **Global registers** of block sounds (0x66, 0x67) are others than the registers of music; scripts do not reach
  them.
- The disc of *Jak II* has 21 different music banks with one piece each.

## 3.0.1

As in 3.0.0. Beside music **tone sounds** play, as in US: see [30-sounds.md](30-sounds.md).

## 3.1.3

As 2.9.13, with one difference: a music bank with sequences, or a sequence file, loads only if its group block has
version 2 or above (the s16 at +4). The banks of the older games have 1: error 0x79, and for a bank also 0x13; the
result is 0 and nothing stays loaded.

## 3.1.4

Sequences are gone altogether:

- `0x04` and `0x05`, on both services, and exports 12 and 13 give 0 and read nothing; `0x07` and export 14 do
  nothing.
- A music bank with sequences loads without them, whatever their version, and error 0x82 is reported. Its
  handle is good.

Otherwise as 3.1.3. All of this holds for the build of 3.1.7 without music, too.

## 3.1.7 with music

The same version was also built with music, for *Ratchet & Clank: Size Matters*. In this build the player of PAL
is back, and the sections "2.9.13", "3.1.3" and "3.1.4" of this page do not hold: everything is as in PAL but for what
follows. For all else, block sounds, streams, voices, the lock, it is 3.1.7. The scenarios are in `sc_midi.py`
and `sc_music3.py`, where the version is called 3.1.7m. No music for this build is known: the banks on the
game's disc are block banks.

As in PAL, tone sounds (kinds 1 to 3) do not play.

### Data

**Version 2.** The s16 at +4 of a group block must be 2 or above. A group with a lower one is refused, as in
3.1.3 ([40-banks.md](40-banks.md)). In a sequence block, on its own or in a group, the number is not looked at.

What has changed is the room that a part has in its sequence block for its state: 184 bytes at +0x2C, not 176.
So the events of a part of a group begin at 0xE4 at the earliest. The offset of the events, at +0x18, counts as
before; all else in both blocks is where it was.

**The byte at 0xE4 of a part is set to 0** when the part starts and at each rewind, as the one at 0xDC was. If
the events begin there, the first delta time reads as 0. If they begin further on it counts as it is. A sequence
of kind 4 is not touched, also when its data is a part of a group.

A group of the old layout with the number 2 written into it is taken, but the state then lies over the first
eight bytes of its events, and nothing useful is played. What a replacement does with such a group is free, as
long as it stays within its memory. A lone sequence block plays with events from 0x28 on, for its state is
not kept there.

### Playing

**Level.** All factors are squared, but velocity and channel volume only as one. With q(x) = trunc(x * x / 127),
and every division dropping its remainder, in this order:

    a = velocity * channel volume / 127
    b = 258 * q(a) * q(tone volume) / 127
    c = b * q(instrument volume) / 127
    level = c * q(sound volume) / 127, at most 32766

The pair of volumes and the volume channel are as [20-voices.md](20-voices.md) says for 3.1.7. The sound's
volume itself is still a number up to 127, made from the command's in the same way as in PAL. One below 0 at the
start is not caught, as in PAL, but as it is squared the music plays without the reversed phase: -1024 sounds like
1024, and -4000 is as loud as the limit allows. The angle is the same sum.

**A track without time.** If a sequence comes to the end of its track twice in the same tick, error 0x80 is
reported and it ends, whatever its repeat count is. So a track of no time that is to be played once ends as
before, any other one ends with the error in its first tick, and its notes are not heard if it also lets them
go. A track with some time in it can meet this as well: at 5 pulses of 480 to the quarter note and a tempo of
342857, which is less than a tick, it is only a question of when. 12 pulses, two ticks, never meet it. This also
holds for a rewind and an end in the tick in which the sequence starts.

**Stopping.** As in PAL the handle of a sequence or group is stale at once, and its voices die away by
themselves; what 3.1.4 and 3.1.7 changed for block sounds, that a stopped one keeps its handle, does not hold
for music. A stop of a group stops its parts first. A **fade to -4 of a group stops the parts too**, so the
fault of PAL is gone. 0x61 stops music, like 0x15.

**Ramps** are as in PAL, not as for the block sounds of 3.1.7 ([30-sounds.md](30-sounds.md)): numbers are on the
scale of 127, a new volume by 0x1B does not end a volume ramp, which goes on from there, and a step to 0 or below
does not end it either, so that one from -800 to 500 arrives. That a ramp of a group's volume goes to 0 whatever
goal is given is still so. Two things are new. Mode 4 of 0x22 takes ticks as the time for a change of 127, as for
streams, and the ramps are given back when the music ends.

**Voices.** A voice that is taken is silent at once. Channels that music plays on trigger duckers, but not while
it is paused.

**The voice lock.** While another thread has it, these commands wait if they are for music that plays: 0x13, 0x14,
0x15, 0x16, 0x18, 0x1B, 0x20, 0x21 with flag 1, 2 or 8, 0x22 and 0x23 with ticks 0, 0x61, and 0x06 for its bank;
0x17 if something is paused. Starting music does not wait, nor do 0x19, 0x1D to 0x1F, 0x24, 0x25, 0x27 to 0x29,
0x5D to 0x5F and a ramp with ticks.

**Costs.** In instructions of the simulator, for a group of one part: 472 in a tick without an event (PAL 371),
about 1,300 in one with one event (1,090), 1,700 with a note that starts (1,450).

**The rest** is as in PAL: limits (32 sequences, 4 groups), the results of a start and their errors 0x1C, 0x1D
and 0x59, time, events and controllers with their errors 0x4E, 0x60, 0x61, 0x62 and 0x68, scripts (the test 0x01
with its fault, and no new operation), registers that a group finds as the last one left them, 0x28, 0x29 with
error 0x5C, 0x5D to 0x5F on groups, and the exports for music by hand (81 to 86). The global registers of block
sounds (0x66, 0x67) are others; scripts do not reach them.
