/* SPDX-License-Identifier: MIT */
#ifndef TICK_H
#define TICK_H

#include "types.h"

enum { TICKS_PER_SECOND = 240 };

/* Ticks since the module was loaded, the one that runs included. */
extern u32 tick_count;

/* True for what is called from the tick itself */
extern volatile bool tick_runs;

/* While it is held the tick does nothing; what it owes is made up for when it is let go. */
void tick_hold(void);
void tick_release(void);

#endif
