/* SPDX-License-Identifier: MIT */
#ifndef REVERB_H
#define REVERB_H

#include "types.h"

/* No type is not the type for off: both make no sound, but a change from one to the other is a change. */
enum { REVERB_NONE = -1, REVERB_OFF = 0, REVERB_TYPES = 10 };

void reverb_reset(void);
void reverb_tick(void);
/* A block sound's way: REVERB_KEEP stands for what the core has, for both cores what the first has. The depth
 * is on the scale of the game's volumes. */
enum { REVERB_KEEP = -1 };
void reverb_set_partly(u32 mask, s32 type, s32 depth, s32 delay, s32 feedback);

#endif
