/* SPDX-License-Identifier: MIT */
#include "memory.h"

#include "interrupts.h"
#include "iop.h"

static void *kernel_alloc(s32 bytes, s32 kind, s32 *got)
{
    /* What stays goes to the top; what a load gives back at once, and the ring, to the bottom. */
    int place = kind >= MEMORY_BANK && kind <= MEMORY_GAME && kind != MEMORY_RING ? ALLOC_LAST : ALLOC_FIRST;
    void *memory;
    int state = interrupts_off();

    if (kind == MEMORY_TRANSFER)
        bytes = min_s32(bytes, QueryMaxFreeMemSize() & ~15u);
    memory = bytes > 0 ? AllocSysMemory(place, bytes, NULL) : NULL;
    interrupts_back(state);
    if (got)
        *got = memory ? bytes : 0;
    return memory;
}

static void kernel_free(void *memory)
{
    int state = interrupts_off();
    FreeSysMemory(memory);
    interrupts_back(state);
}

static snd_alloc_function alloc_function = kernel_alloc;
static snd_free_function free_function = kernel_free;

void snd_set_memory_functions(snd_alloc_function alloc, snd_free_function free)
{
    alloc_function = alloc ? alloc : kernel_alloc;
    free_function = free ? free : kernel_free;
}

void *memory_alloc(s32 bytes, enum snd_memory kind, s32 *got) { return alloc_function(bytes, kind, got); }
void memory_free(void *memory) { free_function(memory); }
