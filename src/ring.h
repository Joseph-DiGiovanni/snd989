/* SPDX-License-Identifier: MIT */
#ifndef RING_H
#define RING_H

#include "types.h"

/* A ring of sound that the main processor fills while it plays, for movies */
u32 ring_open(u32 size, s32 volume, s32 pan, s32 channel);
void ring_close(void);
void ring_start(void *ring, u32 size, void *from);
void ring_stop(void);
u32 ring_pause(void);
u32 ring_position(void);

#endif
