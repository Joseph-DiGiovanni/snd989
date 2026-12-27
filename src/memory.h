/* SPDX-License-Identifier: MIT */
#ifndef MEMORY_H
#define MEMORY_H

#include "snd989.h"

/* The IOP's memory, from the kernel or from the functions a module has put in its place. Of MEMORY_TRANSFER
 * there may be less than asked for: *got tells. Otherwise got may be NULL. */
void *memory_alloc(s32 bytes, enum snd_memory kind, s32 *got);
void memory_free(void *memory);

#endif
