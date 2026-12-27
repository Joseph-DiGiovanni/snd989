/* SPDX-License-Identifier: MIT */
#ifndef TYPES_H
#define TYPES_H

#include <stdbool.h>
#include <stddef.h>

typedef signed char s8;
typedef unsigned char u8;
typedef short s16;
typedef unsigned short u16;
typedef int s32;
typedef unsigned int u32;

#define COUNT_OF(array) (sizeof(array) / sizeof((array)[0]))

/* Four characters as a word of a file has them */
#define TAG(a, b, c, d) ((u32)(a) | (u32)(b) << 8 | (u32)(c) << 16 | (u32)(d) << 24)

static inline s32 min_s32(s32 a, s32 b) { return a < b ? a : b; }
static inline s32 max_s32(s32 a, s32 b) { return a > b ? a : b; }
static inline s32 clamp_s32(s32 value, s32 low, s32 high) { return min_s32(max_s32(value, low), high); }
static inline s32 abs_s32(s32 value) { return value < 0 ? -value : value; }
static inline u32 min_u32(u32 a, u32 b) { return a < b ? a : b; }
static inline u32 max_u32(u32 a, u32 b) { return a > b ? a : b; }

#endif
