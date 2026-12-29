/* SPDX-License-Identifier: MIT */
#ifndef DISC_H
#define DISC_H

#include "types.h"

enum { SECTOR_BYTES = 2048 };

/* Where a stream comes from. What is in the memory of either processor can be played, too. A feed is in the
 * IOP's memory, or its control block or all of it is in the main processor's. */
enum medium {
    MEDIUM_DISC, MEDIUM_IOP, MEDIUM_MAIN, MEDIUM_FEED, MEDIUM_FEED_TOLD_BY_MAIN, MEDIUM_FEED_IN_MAIN
};
static inline bool is_feed(enum medium m) { return m >= MEDIUM_FEED; }

struct feed;

/* A read for a stream. They are done in the order in which they came, before all other reads. */
struct disc_request {
    struct disc_request *next;
    u32 place;                  /* sector, or address */
    struct feed *feed;          /* in place of it */
    u32 bytes;                  /* from the disc, whole sectors that hold them */
    void *to;                   /* NULL for what stays where it is in memory, and only has its turn */
    bool look;                  /* a feed goes on in front of the bytes, not behind them */
    u8 medium;
    bool ignore_errors;
    bool is_empty;              /* waits like others, and is dropped when it has its turn */
    void *context;
    /* Called in a thread of the disc's when it is over; `error` is 0 when all went well. */
    void (*done)(struct disc_request *, s32 error);
};
void disc_queue(struct disc_request *r);
/* One that has nothing to read. Another call of disc_queue makes a real one of it, which keeps its place. */
void disc_queue_empty(struct disc_request *r);
/* Before all others, for a `done`: starts as soon as that returns, with the tick still held if `with_tick`. */
void disc_go_on(struct disc_request *r, bool with_tick);
/* Takes a request back. False when it is not waiting any more. */
bool disc_cancel(struct disc_request *r);

/* Data for the main processor and for banks comes in pieces of so many sectors, between the reads for
 * streams. `buffer`, which may be NULL, holds a piece on its way to the main processor. */
bool disc_start(int priority, u32 piece_sectors, u8 spin, void *buffer);
/* Data is refused from now on, and what is under way of it ends. */
void disc_end_data(void);
/* Lets the other reads end, too, and stops the drive. */
void disc_end(void);
void disc_break_off(void);

/* Looks after reads that do not come to an end; a part of the tick. */
void disc_watch(void);

#endif
