/* SPDX-License-Identifier: MIT */
#ifndef DISC_H
#define DISC_H

#include "types.h"

enum { SECTOR_BYTES = 2048 };

/* A read for a stream. They are done in the order in which they came. */
struct disc_request {
    struct disc_request *next;
    u32 place;                  /* sector */
    u32 bytes;                  /* whole sectors that hold them are read */
    void *to;
    void *context;
    /* Called in a thread of the disc's when it is over; `error` is 0 when all went well. */
    void (*done)(struct disc_request *, s32 error);
};
void disc_queue(struct disc_request *r);
/* Before all others: for what lies where the disc has just been read. */
void disc_queue_first(struct disc_request *r);
/* Takes a request back. False when it is not waiting any more. */
bool disc_cancel(struct disc_request *r);

bool disc_start(int priority, u8 spin);
/* Lets the read that is under way end, and stops the drive. */
void disc_end(void);

#endif
