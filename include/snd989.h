/* SPDX-License-Identifier: MIT
 *
 * The driver as other programs see it: the functions of the library "snd989" that modules on the IOP can
 * import. docs/spec describes what each does. */
#ifndef SND989_H
#define SND989_H

#include "types.h"

/* The library's functions, by number */
s32 snd_register_library(void);                                                                     /* 0 */

#endif
