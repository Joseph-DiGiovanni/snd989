/* SPDX-License-Identifier: MIT */
#ifndef DUCKER_H
#define DUCKER_H

#include "types.h"

void duckers_reset(void);
void duckers_tick(void);
/* A channel's volume as far as duckers leave it. */
s32 ducker_scale(s32 volume, s32 channel);

#endif
