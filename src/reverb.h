/* SPDX-License-Identifier: MIT */
#ifndef REVERB_H
#define REVERB_H

#include "types.h"

/* No type is not the type for off: both make no sound, but a change from one to the other is a change. */
enum { REVERB_NONE = -1, REVERB_OFF = 0, REVERB_TYPES = 10 };

void reverb_reset(void);
void reverb_tick(void);
/* Gives back the transfer channels it still has when there will be no more ticks. */
void reverb_give_transfer_channels(void);

#endif
