/* SPDX-License-Identifier: MIT */
#ifndef TICK_H
#define TICK_H

#include "types.h"

enum { TICKS_PER_SECOND = 240 };

/* The time of a tick in microseconds as the driver counts it, which is a little more than it is. */
enum { TICK_MICROSECONDS = 100000000 / (TICKS_PER_SECOND * 999 / 10) };

/* Ticks since the module was loaded, the one that runs included. */
extern u32 tick_count;
/* The first of the ticks that are made up for at once, mostly the present one */
extern u32 tick_first_owed;

/* True for what is called from the tick itself */
extern volatile bool tick_runs;

/* While it is held the tick does nothing; what it owes is made up for when it is let go. */
void tick_hold(void);
void tick_release(void);

/* Waits until the thread of the tick has been woken by the timer, held or not. */
void tick_wait(void);

#endif
