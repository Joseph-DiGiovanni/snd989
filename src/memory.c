/* SPDX-License-Identifier: MIT */
#include "memory.h"

#include "error.h"
#include "interrupts.h"
#include "iop.h"
#include "module.h"

/* On a console with 8 MB, limit_2meg has a transfer take only what one with 2 MB would have left. */
enum { MB = 0x100000, SMALL_CONSOLE = 2 * MB, EXTRA_MEMORY = 6 * MB, LEAST_TRANSFER = 0x2800 };

static s32 largest_free_piece(void)
{
    u32 largest = QueryMaxFreeMemSize();

    if (module_options.look_like_2_mb && largest > SMALL_CONSOLE) {
        MESSAGE("989snd: %u bytes free, using as many as a console with 2 MB would have\n", largest);
        largest = largest > EXTRA_MEMORY ? largest - EXTRA_MEMORY : LEAST_TRANSFER;
    }
    return largest & ~15u;
}

static void *kernel_alloc(s32 bytes, s32 kind, s32 *got)
{
    /* What stays goes to the top; what a load gives back at once, and the ring, to the bottom. */
    int place = kind >= MEMORY_BANK && kind <= MEMORY_GAME && kind != MEMORY_RING ? ALLOC_LAST : ALLOC_FIRST;
    void *memory;
    int state = interrupts_off();

    if (kind == MEMORY_TRANSFER)
        bytes = min_s32(bytes, largest_free_piece());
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
