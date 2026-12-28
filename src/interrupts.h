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

/* Whether they were off already, as in an interrupt handler */
static inline bool interrupts_are_off(void)
{
    int state;
    bool off = CpuSuspendIntr(&state) == KE_CPUDI;
    CpuResumeIntr(state);
    return off;
}

#endif
