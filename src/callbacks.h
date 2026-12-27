/* SPDX-License-Identifier: MIT */
#ifndef CALLBACKS_H
#define CALLBACKS_H

#include "types.h"

/* Calls a function of an extension. *found tells whether there is one. */
s32 extension_call(s32 number, s32 function, const s32 arguments[5], bool *found);

#endif
