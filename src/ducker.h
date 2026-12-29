/* SPDX-License-Identifier: MIT */
#ifndef DUCKER_H
#define DUCKER_H

#include "types.h"

void duckers_reset(void);
void duckers_tick(void);
/* The square of a channel's volume as far as duckers leave it. */
s32 ducker_scale(s32 squared_volume, s32 channel);

#endif
