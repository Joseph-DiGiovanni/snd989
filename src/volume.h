/* SPDX-License-Identifier: MIT */
#ifndef VOLUME_H
#define VOLUME_H

#include "types.h"

/* Volume channels: some for sounds, one whose sounds are not scaled, and the master. */
enum {
    SOUND_CHANNELS = 15,
    NO_CHANNEL = SOUND_CHANNELS,
    MASTER_CHANNEL,
    CHANNELS = MASTER_CHANNEL + 8
};

enum output_mode { OUTPUT_STEREO, OUTPUT_MONO, OUTPUT_PLAIN_STEREO };

/* The volumes of a sound that a tone, a program and so on scale go from 0 to 127; all together make a level,
 * of which this is the part for one of them. */
enum { FULL_VOLUME = 127, LEVEL_UNIT = 258 };

/* A level turned into a left and a right volume. A negative one is the same with the phase turned round,
 * which puts a sound behind the listener. */
struct volume_pair {
    s16 left, right;
};

/* Entries for half degrees from the left to the right */
struct pan_entry {
    s16 left, right;
};
extern const struct pan_entry linear_pan[180];

/* The master volume, and unless the chip is to be left alone all that does not belong to a voice; the flags
 * are those of the driver's start. */
void volume_start(u32 flags);
void volume_choose_pan_table(s32 number);

/* Angles are in degrees, 0 in front and 90 to the right. The signs depend on the pair's before. */
void volume_set_pair(struct volume_pair *pair, s32 level, s32 angle);
/* Without the limit to the level */
void volume_set_pair_with(const struct pan_entry *table, struct volume_pair *pair, s32 level, s32 angle);

/* Each of the volumes from 0 to 127 is squared by itself before they are multiplied. */
static inline s32 volume_square(s32 volume) { return volume * volume / FULL_VOLUME; }

/* One side of a pair scaled with the square of a channel's volume; at most 32766 */
s32 volume_scale(s32 value, s32 channel);

/* The same as a voice's register has it: 15 bits, the top one for the chip's ramps. */
static inline u16 volume_register(s32 value, s32 channel)
{
    return (volume_scale(value, channel) & 0xFFFF) >> 1;
}

/* An angle brought into 0 to 359. */
static inline s32 wrap_angle(s32 angle)
{
    if (angle >= 0 && angle < 360)
        return angle;
    angle %= 360;
    return angle < 0 ? angle + 360 : angle;
}

#endif
