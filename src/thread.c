/* SPDX-License-Identifier: MIT */
#include "thread.h"

/* 0 where there is none */
static int own_threads[8];

static bool replace_own(int from, int to)
{
    for (size_t i = 0; i < COUNT_OF(own_threads); i++)
        if (own_threads[i] == from) {
            own_threads[i] = to;
            return true;
        }
    return false;
}

bool thread_is_own(int thread) { return thread > 0 && replace_own(thread, thread); }

int thread_start(void (*entry)(void *arg), int priority, int stack_size)
{
    struct thread_param param = {
        .attr = TH_C, .entry = entry, .stack_size = stack_size, .priority = priority};
    int thread = CreateThread(&param);

    if (thread > 0) {
        replace_own(0, thread);
        StartThread(thread, NULL);
    }
    return thread;
}

void thread_end(int thread)
{
    TerminateThread(thread);
    DeleteThread(thread);
    replace_own(thread, 0);
}

int sema_make(int initial)
{
    struct sema_param param = {.initial = initial, .max = 1};
    return CreateSema(&param);
}
