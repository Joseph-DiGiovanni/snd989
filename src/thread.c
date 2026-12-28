/* SPDX-License-Identifier: MIT */
#include "thread.h"

int thread_start(void (*entry)(void *arg), int priority, int stack_size)
{
    struct thread_param param = {
        .attr = TH_C, .entry = entry, .stack_size = stack_size, .priority = priority};
    int thread = CreateThread(&param);

    if (thread > 0)
        StartThread(thread, NULL);
    return thread;
}

void thread_end(int thread)
{
    TerminateThread(thread);
    DeleteThread(thread);
}

int sema_make(int initial)
{
    struct sema_param param = {.initial = initial, .max = 1};
    return CreateSema(&param);
}

int sema_make_by_priority(int initial)
{
    struct sema_param param = {.attr = SA_THPRI, .initial = initial, .max = 1};
    return CreateSema(&param);
}
