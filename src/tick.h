/* SPDX-License-Identifier: MIT */
#ifndef TICK_H
#define TICK_H

#include "types.h"

enum { TICKS_PER_SECOND = 240 };

/* Ticks since the module was loaded, the one that runs included. */
extern u32 tick_count;
/* The first of the ticks that are made up for at once, mostly the present one */
extern u32 tick_first_owed;

/* The tick is held by one thread at a time, for as long as it changes what the tick works on. Meanwhile the
 * tick does nothing, and what it owes is made up for later. Another thread that wants it sleeps; the thread
 * that has it may hold it again. False, with an error, where a thread can not sleep: in an interrupt handler,
 * and with interrupts off. */
bool tick_hold(void);
void tick_release(void);
/* The same for the driver's own threads, where that can not be */
void tick_hold_inside(void);
/* Whoever holds the tick and waits says that a more urgent thread may do meanwhile what no tick may come into. */
void tick_lend(bool on);
bool tick_is_lent(void);
/* For the thread that holds it: whether the next release lets it go. */
bool tick_is_held_once(void);
/* Between two parts of a function: a tick that is due and other threads have their turn, unless the thread holds it
 * for something greater. What has been looked up has to be looked up again. */
void tick_let_go(void);

/* Makes what the above need, when the module is loaded. */
void tick_init(void);
/* For a start of the driver, before that of the ticks. Once they have been stopped only this lets them go on.
 * */
void tick_reset(void);

/* Waits until the thread of the tick has been woken by the timer, held or not. */
void tick_wait(void);

#endif
