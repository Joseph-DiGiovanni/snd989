/* SPDX-License-Identifier: MIT */
#ifndef MUSIC_H
#define MUSIC_H

#include "bank.h"

enum { MIDI_CHANNELS = 16, GROUP_REGISTERS = 16, GROUP_MACROS = 16, GROUP_FILTERS = 16 };
enum { REGISTER_MAX = 127 };

struct sequence_block;
struct group;

/* Of a sequence or a group; after this their structures differ. */
struct music_block {
    u32 tag;
    s16 version;                            /* of a group */
    s8 unused;
    s8 part_count;
    u32 id;
    struct music_block *next;
};

/* What a script did to the sequence that runs it */
enum event_result { EVENT_DONE, EVENT_ENDS_SEQUENCE };

/* A playing sequence. Those of a group lie in the bank, in the room that the file has for them. */
struct sequence {
    struct sound sound;
    const struct sequence_block *block;
    struct group *group;                    /* NULL for one that was started alone */
    const struct music_bank *bank;          /* of its instruments; a bank select changes it */
    const u8 *position;                     /* in the events */
    u32 tempo;                              /* microseconds per quarter note */
    s32 countdown;                          /* ticks until the next event, -1 before the first tick */
    s32 pulses_per_tick, carry;             /* in hundredths */
    u16 sustained, muted;                   /* a bit for each channel */
    u8 status;                              /* of the last event, for those without one */
    u8 repeats;                             /* 0 for without end */
    bool came_round;                        /* it was at the end of its track in this tick */
    s16 bends[MIDI_CHANNELS];
    u8 programs[MIDI_CHANNELS], volumes[MIDI_CHANNELS], pans[MIDI_CHANNELS];
};

struct sequence_block {
    struct music_block head;
    u32 bank_id;
    struct music_bank *bank;                /* the driver's, as `next` and what the file has room for below */
    u8 *events;
    u32 unused_1;
    u32 tempo;
    s16 pulses_per_quarter;
    u16 unused_2;
    u32 handle;                             /* its type tells silent parts from others */
    struct sequence part;                   /* when it plays as a part of a group */
};
enum { SEQUENCE_STATE_ROOM = 184 };
_Static_assert(offsetof(struct sequence_block, part) == 0x2C, "as in the file");
_Static_assert(sizeof(struct sequence) <= SEQUENCE_STATE_ROOM,
               "a part's state fits into its place in the file");

/* The first byte after a part's state, where the events of all known files begin */
static inline u8 *part_first_byte(struct sequence_block *block)
{
    return (u8 *)&block->part + SEQUENCE_STATE_ROOM;
}

struct group_block {
    struct music_block head;
    struct sequence_block *parts[];
};

struct group {
    struct sound sound;
    struct group_block *block;
    s8 registers[GROUP_REGISTERS];
    const u8 *macros[GROUP_MACROS];         /* first operation; NULL for one that is not defined */
    const u8 *filters[GROUP_FILTERS];
};

void music_reset(void);
/* Starts what a record stands for; NULL, and all records but those of music, have nothing to play. */
u32 music_play(const struct music_record *record, s32 volume, s32 pan, s16 modifier);

/* Starts a part as one that `from` asks for: it takes over the volume and so on. */
void part_start(struct group *g, s32 number, const struct sound *from);
bool part_plays(const struct sequence_block *part);

/* Sets all registers of a group. */
void music_set_registers(u32 handle, const s8 *values);

/* Runs a script from its first operation on; *position is left after its end. */
enum event_result script_run(struct sequence *q, const u8 **position);

/* The sequences and groups that are loaded */
void music_prepare(struct music_block *music);
void music_unload(struct music_block *music);
void music_unload_all(void);
void programs_prepare(struct music_bank *bank);
void music_link(struct music_record *record);

/* A bank with sequences of its own has their address in the word before it. */
static inline struct music_block **music_of_bank(struct bank *bank)
{
    return (struct music_block **)bank - 1;
}

/* What was allocated for it */
static inline void *memory_of_bank(struct bank *bank)
{
    return MUSIC && bank->flags & BANK_HAS_MUSIC ? (void *)music_of_bank(bank) : (void *)bank;
}

/* NULL, with an error, when the bank has no such program */
const struct program *bank_program(const struct music_bank *bank, s32 number);
/* The tones of a program whose keys include the note, one after another; only the first 32 tones count. */
const struct tone *program_next_tone(const struct program *program, s32 note, const struct tone *after);
/* The first music bank with a number, or NULL */
struct music_bank *bank_of_number(s8 number);

/* What the goal of a volume ramp is a part of. For groups the original has none, so that each of their ramps
 * ends in silence. */
static inline s32 music_ramp_base(const struct sound *s)
{
    return s->type == SOUND_GROUP ? 0 : ((const struct music_record *)s->record)->volume;
}

/* Functions of the library that do one thing to a part of a group that plays. They get the address of the
 * part's `handle` in the bank. */
void snd_music_note_on(void *part);
void snd_music_note_off(void *part);
void snd_music_bend(void *part);
void snd_music_let_go(void *part);
void snd_music_reset_channels(void *part);

static inline struct group *group_of(struct sound *s) { return (struct group *)s; }

#endif
