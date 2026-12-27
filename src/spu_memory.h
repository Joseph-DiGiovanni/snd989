/* SPDX-License-Identifier: MIT */
#ifndef SPU_MEMORY_H
#define SPU_MEMORY_H

#include "types.h"

void spu_memory_reset(void);

/* A piece for a reverb area, which the chip can only end at the end of a unit of 128 KB; 0 if there is
 * none. */
u32 spu_alloc_reverb(u32 size);

#endif
