/* SPDX-License-Identifier: MIT
 *
 * The driver as other programs see it: the numbers of its remote calls, its errors, and the functions of the
 * library "snd989" that modules on the IOP can import. docs/spec describes what each does. */
#ifndef SND989_H
#define SND989_H

#include "types.h"

/* Remote calls */
enum { SND_SERVICE_COMMANDS = 0x123456, SND_SERVICE_LOADS = 0x123457 };

enum snd_command {
    CMD_START = 0x00,
    CMD_STOP,
    CMD_LOAD_BANK_FILE,
    CMD_LOAD_BANK_DISC,
    CMD_UNLOAD_BANK = 0x06,
    CMD_SET_CHANNEL_VOLUME = 0x09,
    CMD_GET_CHANNEL_VOLUME,
    CMD_SET_OUTPUT_MODE,
    CMD_GET_OUTPUT_MODE,
    CMD_SPLIT_CORES,
    CMD_SET_REVERB_TYPE,
    CMD_SET_REVERB_DEPTH,
    CMD_FADE_REVERB_DEPTH,
    CMD_ALLOC = 0x39,
    CMD_FREE,
    CMD_GET_TICKS = 0x41,
    CMD_VOICES_IN_USE,
    CMD_LOCK_VOICES,
    CMD_RESERVE_VOICE,
    CMD_FREE_VOICE,
    CMD_UNLOCK_VOICES,
    CMD_SPU_ALLOC,
    CMD_SPU_ALLOC_AT,
    CMD_SPU_FREE,
    CMD_SPU_TOTAL_FREE,
    CMD_SPU_LARGEST_FREE,
    CMD_BATCH = 0x4D,
    CMD_SET_VOICE_RANGE,
    CMD_SET_REVERB = 0x50,
    CMD_RESERVE_REVERB,
    CMD_LOAD_ERROR
};

/* The first two or three words of a reply hold this where they are not a result. */
#define SND_REPLY_MARK 0xFFFFFFFFu

/* The volumes of channels go from 0 to this. */
enum { SND_VOLUME_FULL = 0x400 };

/* What a module can hang into the driver */
typedef void (*snd_error_handler)(s32 code, u32 a, u32 b, u32 c, u32 d);
typedef void *(*snd_alloc_function)(s32 bytes, s32 kind, s32 *got);
typedef void (*snd_free_function)(void *memory);

/* What memory is asked for */
enum snd_memory {
    MEMORY_BANK = 1, MEMORY_MUSIC = 3, MEMORY_STREAM_RECORDS = 4, MEMORY_STREAM_BUFFERS = 5, MEMORY_RING = 6,
    MEMORY_GAME = 7, MEMORY_TRANSFER = 8
};

/* Errors, in the order of their numbers */
enum snd_error {
    ERR_NO_COMMAND_BUFFER = 0x05, ERR_NO_REPLY_BUFFER, ERR_ARGUMENT, ERR_BANK_NOT_READ = 0x0E,
    ERR_NO_BANK_MEMORY, ERR_NO_TRANSFER_MEMORY, ERR_BANK_BODY_NOT_READ, ERR_SAMPLES_NOT_SENT,
    ERR_UNLOAD_NO_BANK = 0x14, ERR_UNLOAD_MUSIC_BANK, ERR_UNLOAD_BLOCK_BANK, ERR_BANK_TRANSFER_BUSY = 0x19,
    ERR_NO_SAMPLE_MEMORY, ERR_SAMPLE_PLACE_TAKEN, ERR_NO_SPU_MEMORY = 0x20, ERR_SPU_LIST_FULL,
    ERR_SPU_PLACE_TOO_SMALL, ERR_SPU_PLACE_TAKEN, ERR_HOLD_COUNT, ERR_LOCK_INTERRUPTS = 0x4F, ERR_LOCK_WAIT,
    ERR_UNLOCK_INTERRUPTS, ERR_CHANNEL_NOT_SETTABLE = 0x53, ERR_NOT_A_BANK, ERR_REVERB_RESERVE,
    ERR_NO_REVERB_MEMORY, ERR_REVERB_TOO_LARGE, ERR_REVERB_PLACE
};

/* The library's functions, by number */
s32 snd_register_library(void);                                                                     /* 0 */
s32 snd_start(void);
s32 snd_stop(void);
s32 snd_has_started(void);
s32 snd_start_ticks(void);
void snd_stop_ticks(void);
s32 snd_load_bank_file(const char *file, s32 offset);
s32 snd_load_bank_disc(u32 sector, s32 offset);
void snd_unload_bank(s32 bank);
void snd_set_channel_volume(s32 channel, s32 volume);
s32 snd_get_channel_volume(s32 channel);
void snd_set_output_mode(s32 mode);
s32 snd_get_output_mode(void);
void snd_split_cores(s32 split);                                                                    /* 20 */
void snd_set_reverb_type(u32 cores, s32 type);
void snd_set_reverb_depth(u32 cores, s32 left, s32 right);
void snd_fade_reverb_depth(u32 cores, s32 depth, s32 ticks, s32 sides);
s32 snd_read_to_iop(u32 sector, u32 count, void *to);
s32 snd_read_sync(s32 mode);
s32 snd_break_read(void);                                                                           /* 65 */
s32 snd_read_error(void);
s32 snd_voice_state(s32 voice);
u32 snd_get_ticks(void);                                                                            /* 70 */
s32 snd_lock_voices(s32 wait);
s32 snd_reserve_voice(s32 channel, s32 priority);
void snd_free_voice(s32 voice);
void snd_unlock_voices(void);
u32 snd_spu_alloc(u32 size);                                                                        /* 75 */
u32 snd_spu_alloc_at(u32 address, u32 size);
void snd_spu_free(u32 address, u32 size);
u32 snd_spu_total_free(void);
u32 snd_spu_largest_free(void);
s32 snd_take_transfer_channel(void);
void snd_give_transfer_channel(s32 channel);
void snd_set_voice_range(s32 channel, s32 first, s32 last);
void snd_set_memory_functions(snd_alloc_function alloc, snd_free_function free);
s32 snd_read_bytes(u32 sector, u32 offset, u32 size, void *to);
void snd_set_error_handler(snd_error_handler handler);                                              /* 100 */
void snd_set_reverb(u32 cores, s32 type, s32 depth, s32 delay, s32 feedback);
void snd_reserve_reverb(u32 cores, s32 type);
s32 snd_load_error(void);
void snd_print_spu_memory(void);                                                                    /* 104 */

#endif
