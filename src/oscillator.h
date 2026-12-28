/* SPDX-License-Identifier: MIT */
#ifndef OSCILLATOR_H
#define OSCILLATOR_H

#include "types.h"

enum { OSCILLATORS = 4 };           /* of a block sound */

struct block_sound;

struct oscillator_grain {
    u8 number;
    u8 target;
    u8 other;                       /* the oscillator that targets 5 and 6 change */
    u8 shape;
    u16 width;                      /* of the square wave, in points of 2048 */
    u16 depth;                      /* 1024 for 1 */
    u8 flags;
    u8 unused;
    u16 start;                      /* point */
    u32 step;
};

/* What oscillators add to a sound */
struct lfo_values {
    s16 volume, pan, modifier, bend;
};

struct oscillator {
    struct oscillator *next;        /* of those that run, in the order in which they were set up */
    struct block_sound *sound;
    s32 position;                   /* a point of the period and 16 bits of fraction */
    s32 step, set_step;             /* now, and as its grain had it */
    s32 range;                      /* the most it adds, by its depth */
    u16 depth, set_depth;
    s32 held;                       /* the value of a random one */
    u16 width;
    u8 target, other, shape, flags;
    bool running;
    bool first_half;                /* the half of the period the held value is for */
};

void oscillators_reset(void);
void oscillators_tick(void);
void oscillator_set_up(struct block_sound *b, const struct oscillator_grain *g);
void oscillators_stop(struct block_sound *b);
/* A record's volume has changed, on which ranges depend. */
void oscillators_record_changed(struct block_sound *b);

#endif
