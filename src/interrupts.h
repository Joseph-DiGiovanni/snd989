/* SPDX-License-Identifier: MIT */
#ifndef INTERRUPTS_H
#define INTERRUPTS_H

#include "iop.h"

/* For the few instructions in which neither an interrupt nor another thread may come in between. */
static inline int interrupts_off(void)
{
    int state;
    CpuSuspendIntr(&state);
    return state;
}
static inline void interrupts_back(int state) { CpuResumeIntr(state); }

#endif
