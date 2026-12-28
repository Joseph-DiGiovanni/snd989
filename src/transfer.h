/* SPDX-License-Identifier: MIT */
#ifndef TRANSFER_H
#define TRANSFER_H

#include "types.h"

/* The sound chip has two channels for transfers to its memory. Whoever wants one takes it for as long as it
 * needs it; the kernel's handler for the end of a transfer is none then. */
enum { TRANSFER_CHANNELS = 2, NO_TRANSFER_CHANNEL = -1 };

void transfers_reset(void);
int transfer_take_channel_and_wait(void);
void transfers_wait_until_free(void);

/* Writes to the chip's memory and returns when it is done; false if the transfer did not start. Only for
 * loads, of which there is one at a time. */
bool transfer_and_wait(void *from, u32 spu_address, u32 size);

/* Transfers of streams wait here for a channel. Each is done in the order in which they came, and then `done`
 * is called in the thread of the transfers. */
struct transfer {
    struct transfer *next;
    void *from;
    u32 spu_address, size;
    bool unwanted;                          /* it was taken back */
    void *context;
    void (*arrived)(struct transfer *);     /* called before that, and does not wait for a tick that is lent */
    void (*done)(struct transfer *);
};
bool transfer_thread_start(int priority);
void transfer_thread_end(void);
void transfer_queue(struct transfer *t);
/* Takes back one that has been queued. False when it is under way. */
bool transfer_cancel(struct transfer *t);
/* Before the memory of one that may have been taken back is used for something else */
void transfer_forget(struct transfer *t);

/* Copies to the main processor's memory and returns when it has arrived; false if it could not be sent. The
 * size is a multiple of 16. */
bool send_to_main(const void *from, void *to, int size);

/* The status packet: where the main processor sees whether the driver reads the disc, and the last error. */
void status_set_address(u32 address);
void status_send(s32 reading, s32 error);

#endif
