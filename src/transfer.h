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

#endif
