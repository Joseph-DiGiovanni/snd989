/* SPDX-License-Identifier: MIT
 *
 * The driver as other programs see it: the numbers of its remote calls, its errors, and the functions of the
 * library "snd989" that modules on the IOP can import. docs/spec describes what each does. */
#ifndef SND989_H
#define SND989_H

#include "types.h"

/* Remote calls */
enum { SND_SERVICE_COMMANDS = 0x123456 };

enum snd_command {
    CMD_START = 0x00,
    CMD_STOP,
    CMD_SET_CHANNEL_VOLUME = 0x09,
    CMD_GET_CHANNEL_VOLUME,
    CMD_SET_OUTPUT_MODE,
    CMD_GET_OUTPUT_MODE,
    CMD_GET_TICKS = 0x41,
    CMD_BATCH = 0x4D
};

/* The first two or three words of a reply hold this where they are not a result. */
#define SND_REPLY_MARK 0xFFFFFFFFu

/* The volumes of channels go from 0 to this. */
enum { SND_VOLUME_FULL = 0x400 };

/* What a module can hang into the driver */
typedef void (*snd_error_handler)(s32 code, u32 a, u32 b, u32 c, u32 d);

/* Errors, in the order of their numbers */
enum snd_error {
    ERR_NO_COMMAND_BUFFER = 0x05, ERR_NO_REPLY_BUFFER, ERR_ARGUMENT, ERR_CHANNEL_NOT_SETTABLE = 0x53
};

/* The library's functions, by number */
s32 snd_register_library(void);                                                                     /* 0 */
s32 snd_start(void);
s32 snd_stop(void);
s32 snd_has_started(void);
s32 snd_start_ticks(void);
void snd_stop_ticks(void);
void snd_set_channel_volume(s32 channel, s32 volume);
s32 snd_get_channel_volume(s32 channel);
void snd_set_output_mode(s32 mode);
s32 snd_get_output_mode(void);
u32 snd_get_ticks(void);                                                                            /* 70 */
void snd_set_error_handler(snd_error_handler handler);                                              /* 100 */

#endif
