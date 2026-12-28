/* SPDX-License-Identifier: MIT */
#ifndef RING_H
#define RING_H

#include "types.h"

/* A ring of sound that the main processor fills while it plays, for movies */
enum { RING_FORMAT_VOICES = 3 }; /* the chip's own format, played by voices; all others are 16-bit samples */

/* The size of a channel's part of the chip's memory may be 0, for four times the ring's. */
u32 ring_open(u32 size, u32 channel_size, s32 volume, s32 pan, s32 channel, s32 format);
void ring_close(void);
void ring_start(void *ring, u32 size, void *from, u32 rate, u32 voice_count);
void ring_stop(void);
u32 ring_pause(void);
u32 ring_position(void);
void ring_send(u32 size, u32 place);
u32 ring_spu_position(void);
/* The volume of a volume channel has changed. */
void ring_channel_changed(s32 channel);

#endif
