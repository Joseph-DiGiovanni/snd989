/* SPDX-License-Identifier: MIT */
#ifndef THREAD_H
#define THREAD_H

#include "iop.h"

/* The large ones are for threads that run grains or scripts. `make stack` shows what is left of them. */
enum { STACK_SIZE = 2048, LARGE_STACK_SIZE = 4096 };

/* Makes a thread and starts it. The result is its number, or negative. */
int thread_start(void (*entry)(void *arg), int priority, int stack_size);
void thread_end(int thread);

int sema_make(int initial);
/* Of the threads that wait the most urgent goes first. */
int sema_make_by_priority(int initial);

/* What a thread waits a long time for is looked at this often, in microseconds. */
enum { SLOW_POLL = 33000 };

/* Waits for something that has no wakeup of its own. */
static inline void wait_a_little(void) { DelayThread(1000); }

#endif
