/* SPDX-License-Identifier: MIT */
#ifndef THREAD_H
#define THREAD_H

#include "iop.h"

enum { STACK_SIZE = 2048 };

/* Makes a thread and starts it. The result is its number, or negative. */
int thread_start(void (*entry)(void *arg), int priority, int stack_size);
void thread_end(int thread);
/* Whether the driver has made this thread. */
bool thread_is_own(int thread);

int sema_make(int initial);

/* Waits for something that has no wakeup of its own. */
static inline void wait_a_little(void) { DelayThread(1000); }

#endif
