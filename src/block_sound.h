/* SPDX-License-Identifier: MIT */
#ifndef BLOCK_SOUND_H
#define BLOCK_SOUND_H

#include "bank.h"
#include "oscillator.h"

enum { BLOCK_REGISTERS = 4, GLOBAL_REGISTERS = 32, BLOCK_SOUNDS = 64 };
enum { BLOCK_NOTE = 60 };           /* that of every block sound until the game sets another */

enum grain_type {
    GRAIN_NONE = 0x00,
    GRAIN_TONE,
    GRAIN_2,
    GRAIN_3,
    GRAIN_OSCILLATOR,
    GRAIN_START_CHILD,
    GRAIN_STOP_CHILD,
    GRAIN_EXTENSION,
    GRAIN_BRANCH,
    GRAIN_NOISE,
    GRAIN_DUCKER,
    GRAIN_REVERB,
    GRAIN_WAIT = 0x14,
    GRAIN_LOOP_START,
    GRAIN_LOOP_END,
    GRAIN_LOOP_LEAVE,
    GRAIN_END,
    GRAIN_CHOOSE_RANDOM,
    GRAIN_WAIT_RANDOM,
    GRAIN_BEND_RANDOM,
    GRAIN_BEND_SET,
    GRAIN_BEND_ADD,
    GRAIN_REGISTER_SET,
    GRAIN_REGISTER_RANDOM,
    GRAIN_REGISTER_UP = 0x20,
    GRAIN_REGISTER_DOWN,
    GRAIN_REGISTER_TEST,
    GRAIN_MARKER,
    GRAIN_GO_TO,
    GRAIN_GO_TO_RANDOM,
    GRAIN_WAIT_FOR_VOICES,
    GRAIN_CHOOSE_IN_TURN,
    GRAIN_REGISTER_ADD,
    GRAIN_KEY_OFF,
    GRAIN_SILENCE,
    GRAIN_RELEASE_PART,
    GRAIN_REGISTER_COPY
};

/* What lies in the grain data of the bank */
struct child_grain {        /* also what a sound goes on as */
    s32 volume, pan;
    u32 unused;
    s32 index;              /* negative to look for the name in all banks */
    char name[16];
};
struct ducker_grain {
    s16 number, trigger;
    u32 channels;
    s32 level, time_down, time_up;
};
struct reverb_grain {
    u32 cores;
    s32 type, depth, delay, feedback;
};
struct extension_grain {
    s32 extension, function;
    u8 arguments[24];
};
_Static_assert(sizeof(struct child_grain) == 32 && sizeof(struct extension_grain) == 32 &&
                   sizeof(struct oscillator_grain) == 16 && sizeof(struct ducker_grain) == 20 &&
                   sizeof(struct reverb_grain) == 20, "as in the file");

struct grain {
    union {
        struct {
            s8 numbers[3];
            u8 type;
        };
        u32 word;           /* for some types the low 24 bits are one number, or a place in the grain data */
    };
    s16 delay;
    s16 unused;
};
_Static_assert(sizeof(struct grain) == 8, "as in the file");
static inline u32 grain_number(const struct grain *g) { return g->word & 0xFFFFFF; }
static inline const void *grain_data(const struct block_bank *bank, const struct grain *g)
{
    return bank->grain_data + grain_number(g);
}

struct block_sound {
    struct sound sound; /* the volume is the game's, 1024 for all of the base, and so is the pan */
    struct block_bank *bank;
    const struct block_record *first_record;    /* the one it was started from; it can go over to others */
    u32 start_tick;
    s16 base_volume;                /* the record's, or what the sound that started it wants */
    s16 game_bend, game_modifier;
    s16 bend;                       /* with the oscillators' */
    s16 lfo_level;                  /* what the oscillators leave of the volume, 127 for all */
    s16 lfo_pan;                    /* the pan with theirs, 0 to 359 */
    s8 note, fine;
    s8 registers[BLOCK_REGISTERS];
    s16 position;                   /* of the next grain, or NO_POSITION */
    s16 countdown;                  /* ticks until it */
    bool starting;                  /* it has not joined the sounds that play yet */
    bool has_looped;                /* a loop has gone back in this turn */
    bool gives_way;                 /* stopped for another one: it starts nothing any more */
    s16 choice_grains;              /* left in the choice that runs, 0 for none */
    s16 choice_skip;                /* grains to pass over after it */
    struct lfo_values lfo;
    u32 voices[CORES];
    struct oscillator oscillators[OSCILLATORS];
};
enum { NO_POSITION = -1 };

struct block_start {
    s32 volume, pan;
    s16 modifier, bend;
    s32 base_volume, base_pan;      /* -1 for the record's */
    s8 registers[BLOCK_REGISTERS];  /* first values */
    bool is_child;
};
/* NULL when nothing plays after the first grains */
struct block_sound *block_start(struct block_bank *bank, s32 index, const struct block_start *start);
u32 block_play(struct block_bank *bank, s32 index, const struct block_start *start);

static inline const struct block_record *block_record(const struct block_sound *b) { return b->sound.record; }
static inline struct block_sound *block_of(struct sound *s) { return (struct block_sound *)s; }

/* Computes volume and pan, and writes them if they are not what they were. The oscillators keep that to the
 * sound. */
void block_refresh_level(struct block_sound *b);
/* Computes bend and modifier, and writes the pitch of the voices. */
void block_refresh_pitch(struct block_sound *b);
void block_set_bend(struct sound *s, s16 bend);
/* The sample is an address in the chip's memory. */
void block_play_tone(struct block_sound *b, const struct tone *tone, u32 sample);
/* They stay with the sound until their releases are over. */
void block_stop_voices(struct block_sound *b);
/* The sound lets go of them at once. */
void block_end_voices(struct block_sound *b, bool silence);
/* The sound's own registers from 0 on, or the global ones from -1 down. Others read as 0 and keep nothing. */
s8 block_register(const struct block_sound *b, s32 number);
void block_set_register(struct block_sound *b, s32 number, s32 value);
/* That of a volume or pan below 0 in the bank: the sound's own, then BLOCK_RANDOM, then the global ones. */
enum { BLOCK_RANDOM = -5 };
s8 block_argument_register(const struct block_sound *b, s32 argument);
/* Goes on with the first grain of another record. False if its limit does not let the sound in. */
bool block_branch(struct block_sound *b, struct block_bank *bank, struct block_record *record);
static inline bool block_has_voices(const struct block_sound *b) { return !mask_is_empty(b->voices); }

/* Does the work of the grain at the position. Returns ticks to add to the next delay, or GRAIN_FAILED. The
 * sound can be gone afterwards, stopped by what the grain has started. */
s32 grain_run(struct block_sound *b, struct grain *g);
/* A grain that starts or stops another sound runs that one's grains, and so on. True where that has to end
 * because of the stack. */
bool grains_are_nested_deep(void);
enum { GRAIN_FAILED = -1 };

#endif
