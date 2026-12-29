/* SPDX-License-Identifier: MIT */
#ifndef FEED_H
#define FEED_H

#include "types.h"

/* A file that a program hands over piece by piece: it writes the file into a ring in memory, and the driver
 * takes it from there as it would read it from the disc. Both games play all their streams so. */

struct control_block;
/* Called before or after bytes are taken. Anything but 0 ends the stream. */
typedef s32 (*feed_function)(struct control_block *, u32 handle, u32 bytes);

/* What the program and the driver tell each other. It may lie in the main processor's memory. */
struct control_block {
    u32 size;                   /* of the ring */
    u8 *ring;
    u8 *next;                   /* the driver's place in it */
    u32 taken;                  /* bytes in all, without those that it has passed over */
    feed_function before, after;
    s32 semaphore;              /* signalled after bytes have been taken, or -1 */
};

struct feed {
    struct control_block *block;
    u32 handle;                 /* of the stream */
    bool block_in_main, ring_in_main;
    /* The block's words as they were when it was read, and the place since then */
    struct control_block own;
};

/* All of these wait for the main processor's memory where that is concerned, and return false when the stream
 * can not go on; the reason has been reported then. This one reads the block, which is done only once. */
bool feed_open(struct feed *f, struct control_block *block, u32 handle, bool block_in_main,
               bool ring_in_main);

bool feed_take(struct feed *f, void *to, u32 bytes);
/* The same bytes come again with the next call. */
bool feed_look(struct feed *f, void *to, u32 bytes);
/* Goes on to the next multiple of a unit from the ring's beginning, and some bytes further. */
bool feed_align(struct feed *f, u32 unit, u32 more);

/* Copies from the main processor's memory and waits for it. */
bool fetch_from_main(const void *from, void *to, u32 bytes);

#endif
