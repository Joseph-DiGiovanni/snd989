/* SPDX-License-Identifier: MIT */
#ifndef CALLBACKS_H
#define CALLBACKS_H

#include "types.h"

/* Tell the module that has hung itself in with snd_set_callbacks. */
void callback_bank(s32 bank, bool loaded);
void callback_channel_volume(s32 channel, s32 volume);

/* Calls a function of an extension. *found tells whether there is one. */
s32 extension_call(s32 number, s32 function, const s32 arguments[5], bool *found);

#endif
