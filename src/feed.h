/* SPDX-License-Identifier: MIT */
#ifndef FEED_H
#define FEED_H

#include "types.h"

/* A file that the game hands over piece by piece: it writes the file into a ring in the main processor's
 * memory, and the driver takes it from there as it would read it from the disc. */

/* What the game and the driver tell each other, in the main processor's memory. */
struct control_block {
    u32 size;                   /* of the ring */
    u8 *ring;
    u8 *next;                   /* the driver's place in it */
    u32 taken;                  /* bytes in all, without those that it has passed over */
};

struct feed {
    struct control_block *block;
    bool is_lost;               /* the block could not be read */
    /* The block's words as they were when it was read, and the place since then */
    struct control_block own;
};

/* All of these but the last wait for the main processor's memory. This one reads the block, which is done only
 * once. If it can not be read the next that takes bytes fails. */
void feed_open(struct feed *f, struct control_block *block);

/* False when the stream can not go on; the reason has been reported then. */
bool feed_take(struct feed *f, void *to, u32 bytes);
/* The same bytes come again with the next call. */
bool feed_look(struct feed *f, void *to, u32 bytes);
/* Goes on to the next multiple of a unit from the ring's beginning, and some bytes further. The game sees that
 * with the next piece. */
void feed_align(struct feed *f, u32 unit, u32 more);

/* Copies from the main processor's memory and waits for it. */
bool fetch_from_main(const void *from, void *to, u32 bytes);

#endif
