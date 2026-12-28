/* SPDX-License-Identifier: MIT */
#ifndef RAMP_H
#define RAMP_H

#include "sound.h"

/* What the time of a ramp is the time of, when it is not that from the present value to the goal */
enum ramp_mode { RAMP_TIME_BETWEEN_GOALS = 3, RAMP_TIME_OF_HALF_CIRCLE = 4 };
enum pan_direction { PAN_DOWN = -1, PAN_SHORTER_WAY, PAN_UP };

void ramps_reset(void);
/* Moves what ramps of the sound there are. True if one of them ends the sound. */
bool ramps_step(struct sound *s);
void ramps_give_back(struct sound *s);
/* The volume stays where it is. */
void ramp_end_volume(struct sound *s);

void ramp_pan(struct sound *s, s32 pan, s32 direction, s32 ticks, s32 mode);

#endif
