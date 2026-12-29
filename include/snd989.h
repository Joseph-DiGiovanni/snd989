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
    CMD_LOAD_MUSIC_FILE,        /* those of music only do something in a driver that is built with it */
    CMD_LOAD_MUSIC_DISC,
    CMD_UNLOAD_BANK,
    CMD_UNLOAD_MUSIC,
    CMD_LINK_BANKS,
    CMD_SET_CHANNEL_VOLUME,
    CMD_GET_CHANNEL_VOLUME,
    CMD_SET_OUTPUT_MODE,
    CMD_GET_OUTPUT_MODE,
    CMD_SPLIT_CORES,
    CMD_SET_REVERB_TYPE,
    CMD_SET_REVERB_DEPTH,
    CMD_FADE_REVERB_DEPTH = 0x10,
    CMD_PLAY,
    CMD_PLAY_NO_RESULT,
    CMD_PAUSE,
    CMD_CONTINUE,
    CMD_STOP_SOUND,
    CMD_PAUSE_CHANNELS,
    CMD_CONTINUE_CHANNELS,
    CMD_STOP_ALL,
    CMD_IS_PLAYING,
    CMD_DOES_LOOP,
    CMD_SET_VOLUME_PAN,
    CMD_BANK_NOTE,
    CMD_GET_NOTE,
    CMD_SET_NOTE,
    CMD_SET_BEND,
    CMD_SET_MODIFIER = 0x20,
    CMD_SET_SEVERAL,
    CMD_RAMP_VOLUME,
    CMD_RAMP_PAN,
    CMD_RAMP_NOTE,
    CMD_RAMP_BEND,
    CMD_GET_LEVEL,
    CMD_SET_LEVEL,
    CMD_GET_MUSIC_REGISTER,
    CMD_SET_MUSIC_REGISTER,
    CMD_START_STREAMING,
    CMD_UNUSED_2B,
    CMD_PLAY_STREAM,
    CMD_PAUSE_STREAM,
    CMD_CONTINUE_STREAM,
    CMD_STOP_STREAM,
    CMD_STREAM_FILES_LEFT = 0x30,
    CMD_STREAM_POSITION,
    CMD_STREAM_TIME_LEFT,
    CMD_STREAM_LENGTH,
    CMD_STOP_STREAMS,
    CMD_END_STREAMING,
    CMD_DISC_IS_IDLE,
    CMD_BREAK_READ,
    CMD_READ_TO_MAIN,
    CMD_ALLOC,
    CMD_FREE,
    CMD_OPEN_RING,
    CMD_CLOSE_RING,
    CMD_STOP_RING,
    CMD_START_RING,
    CMD_PAUSE_RING,
    CMD_RING_POSITION = 0x40,
    CMD_GET_TICKS,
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
    CMD_CALL_EXTENSION,
    CMD_BATCH,
    CMD_SET_VOICE_RANGE,
    CMD_HAS_STREAM_BEGUN,
    CMD_SET_REVERB = 0x50,
    CMD_RESERVE_REVERB,
    CMD_LOAD_ERROR,
    CMD_CHOOSE_PAN_TABLE,
    CMD_PLAY_NAMED,
    CMD_PLAY_NAMED_NO_RESULT,
    CMD_FIND_SOUND_DATA,
    CMD_LOAD_BANK_MAIN,
    CMD_SET_RING_VOLUME,
    CMD_LOAD_BANK_IOP,
    CMD_SEND_RING,
    CMD_RING_SPU_POSITION,
    CMD_PLAY_WITH,
    CMD_GET_REGISTER,
    CMD_SET_REGISTER,
    CMD_SET_REGISTERS,
    CMD_SET_DUCKER,
    CMD_STOP_CHANNELS,
    CMD_SET_BUFFER_RANGE,
    CMD_SET_STREAM_PART,
    CMD_FEED_REVERB,
    CMD_DISC_STATUS,
    CMD_GET_GLOBAL_REGISTER,
    CMD_SET_GLOBAL_REGISTER,
    CMD_CALL_EXTENSION_WITH_DATA,
    CMD_FIND_FILE,
    CMD_LOAD_BANK_PIECE
};

/* The first two or three words of a reply hold this where they are not a result. */
#define SND_REPLY_MARK 0xFFFFFFFFu

/* A handle: 1 bit for "plays", 5 of the type, 8 of the place among the sounds of the type, 16 of a serial
 * number */
#define SND_HANDLE_PLAYING 0x80000000u
#define SND_NO_HANDLE 0xFFFFFFFFu

/* Volumes and pans with a meaning of their own */
enum { SND_VOLUME_FULL = 0x400, SND_VOLUME_KEEP = 0x7FFFFFFF, SND_VOLUME_FADE_AND_STOP = -4 };
enum { SND_PAN_OF_BANK = -1, SND_PAN_KEEP = -2 };

/* Flags of CMD_SET_SEVERAL */
enum {
    SND_SET_VOLUME = 1,
    SND_SET_PAN = 2,
    SND_SET_PAN_SMOOTHLY = 4,
    SND_SET_MODIFIER = 8,
    SND_SET_BEND = 0x10
};

/* Flags of CMD_PLAY_STREAM */
enum {
    SND_STREAM_CUED = 1,
    SND_STREAM_REVERB = 2,
    SND_STREAM_LOOP = 4,
    SND_STREAM_NOT_AHEAD = 8,
    SND_STREAM_ONLY_QUEUE = 0x10,
    SND_STREAM_TWO_VOICES = 0x20,
    SND_STREAM_OWN_VOLUME = 0x40,
    SND_STREAM_IN_IOP = 0x800,
    SND_STREAM_IGNORE_ERRORS = 0x1000,
    SND_STREAM_IN_MAIN = 0x2000,
    SND_STREAM_RING_IN_MAIN = 0x4000,           /* a ring that the game fills, and its control block */
    SND_STREAM_RING_MAIN_CONTROL = 0x8000,      /* the ring in the IOP's memory */
    SND_STREAM_RING_IN_IOP = 0x10000,           /* both there */
    SND_STREAM_IGNORE_ERRORS_2 = 0x20000,       /* the same as the first one */
    SND_STREAM_ENDLESS = 0x40000
};

/* What the start takes */
enum {
    SND_START_QUIET_NAMES = 1,
    SND_START_QUIET = 2,
    SND_START_LEAVE_CHIP = 4,           /* the game has set it up */
    SND_START_DVD = 8,                  /* what the digital output says of the medium, */
    SND_START_MAY_COPY = 0x10           /* and that it may be copied */
};

/* The argument of CMD_PLAY_WITH */
struct snd_play_params {
    union {
        char name[8];
        s32 handle;
    } bank;
    s32 volume, pan;
    union {
        char name[16];
        s16 index;
    } sound;
    s16 modifier, bend;
    s8 registers[4];
    u32 flags;
};
enum {
    SND_WITH_BANK_HANDLE = 1, SND_WITH_INDEX = 2, SND_WITH_VOLUME = 4, SND_WITH_PAN = 8,
    SND_WITH_MODIFIER = 0x10, SND_WITH_BEND = 0x20, SND_WITH_REGISTERS = 0x40
};

/* A ducker: a channel that turns others down while it has sound */
struct snd_ducker {
    s32 trigger;            /* channel, or -1 for none */
    u32 channels;           /* mask of those it turns down */
    s32 level;              /* down to this, 0x10000 for full */
    s32 time_down, time_up; /* 1/65536ths of half a second */
    s32 unused;
};

/* What a module can hang into the driver */
struct snd_extension {
    s32 number;
    s32 count;
    struct snd_extension *next;
    s32 reserved;
    s32 (*functions[])(s32, s32, s32, s32, s32);
};
struct snd_callbacks {
    void (*bank)(s32 bank, s32 loaded);
    void (*channel_volume)(s32 channel, s32 volume);
};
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
    ERR_EXTENSION_TAKEN = 0x01, ERR_EXTENSION_NOT_FOUND, ERR_NO_EXTENSION, ERR_NO_EXTENSION_FUNCTION,
    ERR_NO_COMMAND_BUFFER, ERR_NO_REPLY_BUFFER, ERR_ARGUMENT, ERR_LOOP_WITHOUT_START, ERR_LOOP_WITHOUT_END,
    ERR_NESTED_RANDOM_CHOICE, ERR_NO_MARKER, ERR_NO_RANDOM_MARKER, ERR_NESTED_TURN_CHOICE,
    ERR_BANK_NOT_READ, ERR_NO_BANK_MEMORY, ERR_NO_TRANSFER_MEMORY, ERR_BANK_BODY_NOT_READ,
    ERR_SAMPLES_NOT_SENT, ERR_BANK_MUSIC, ERR_UNLOAD_NO_BANK, ERR_UNLOAD_MUSIC_BANK, ERR_UNLOAD_BLOCK_BANK,
    ERR_NO_MUSIC_MEMORY, ERR_BANK_TRANSFER_BUSY = 0x19, ERR_NO_SAMPLE_MEMORY, ERR_SAMPLE_PLACE_TAKEN,
    ERR_SEQUENCE_NO_MUSIC, ERR_SEQUENCE_NO_PART, ERR_RING_SIZE, ERR_NO_RING_MEMORY, ERR_NO_SPU_MEMORY,
    ERR_SPU_LIST_FULL, ERR_SPU_PLACE_TOO_SMALL, ERR_SPU_PLACE_TAKEN, ERR_HOLD_COUNT, ERR_STREAMING_ALREADY,
    ERR_NO_TRANSFER_THREAD, ERR_NO_DISC_THREAD, ERR_NO_TRANSFER_DONE_THREAD, ERR_NO_DISC_DONE_THREAD,
    ERR_NO_STREAM_MEMORY, ERR_NO_STREAM_BUFFERS, ERR_NO_STREAM_SPU_MEMORY, ERR_NO_BUFFER_RECORD,
    ERR_NO_DATA_BUFFER, ERR_NOT_STREAMING, ERR_NO_STREAM, ERR_STREAM_OUTSIDE_AT_START = 0x34,
    ERR_STREAM_OUTSIDE, ERR_STREAM_TOO_FAST, ERR_STREAM_BACKWARDS, ERR_DISC_WAIT, ERR_DATA_NOT_STREAMING,
    ERR_DATA_NO_BUFFER, ERR_DATA_BUSY, ERR_DATA_SECOND_WAIT, ERR_DATA_NOT_STARTED,
    ERR_STREAM_READ_NOT_STARTED, ERR_DISC_DONE_WAIT, ERR_STREAM_READ, ERR_DATA_READ, ERR_DATA_NOT_SENT,
    ERR_STREAM_BUFFER_SIZE, ERR_NO_NEIGHBORS, ERR_NOT_A_STREAM, ERR_TRANSFER_WAIT, ERR_TRANSFER_DONE_WAIT,
    ERR_STREAM_LATE, ERR_HALF_QUEUED_TWICE, ERR_IDLE_NOT_STREAMING, ERR_BUFFER_GIVEN_TWICE,
    ERR_NEXT_BUFFER_GIVEN_TWICE, ERR_STREAM_WITHOUT_BUFFERS, ERR_NO_PROGRAM, ERR_LOCK_WAIT = 0x50,
    ERR_VOICE_TWICE = 0x52, ERR_CHANNEL_NOT_SETTABLE, ERR_NOT_A_BANK, ERR_REVERB_RESERVE, ERR_NO_REVERB_MEMORY,
    ERR_REVERB_TOO_LARGE, ERR_REVERB_PLACE, ERR_GROUP_NO_MUSIC, ERR_MUSIC_NOT_LOADED, ERR_MUSIC_BANK_NOT_LOADED,
    ERR_MUSIC_REGISTER, ERR_SPU_FREE_NOTHING, ERR_DATA_NO_SECTORS, ERR_UNKNOWN_GRAIN, ERR_META_EVENT,
    ERR_SYSTEM_EVENT, ERR_EVENT, ERR_DATA_RECORD_NOT_SENT, ERR_HANDLE, ERR_HANDLE_PLACE,
    ERR_SECTOR_BUFFER, ERR_NO_RING_SPU_MEMORY, ERR_RING_VOICES, ERR_NO_BANK_OF_NUMBER = 0x68,
    ERR_SAMPLE_PLACE_SMALL, ERR_TWO_VOICES_OF_MANY, ERR_FUNCTION_GONE = 0x6C,
    ERR_STREAM_NOT_FETCHED = 0x6E, ERR_RING_OPEN = 0x70, ERR_OLD_BLOCK_BANK, ERR_CONTROL_NOT_FETCHED,
    ERR_NO_LOAD_SEMAPHORE, ERR_NOT_A_CHILD, ERR_CHILD_OF_TWO, ERR_CHILDREN_LEFT = 0x78, ERR_OLD_MUSIC,
    ERR_FILE_VOICES = 0x7A, ERR_WAIT_IN_INTERRUPT = 0x7C, ERR_SOURCE_REFUSED,
    ERR_TRACK_WITHOUT_TIME = 0x80, ERR_MUSIC_LEFT_OUT = 0x82,
    ERR_NO_PAN_TABLE, ERR_LOCK_NOT_TAKEN
};
_Static_assert(ERR_STREAM_READ == 0x40 && ERR_LOCK_WAIT == 0x50 && ERR_REVERB_PLACE == 0x58 &&
                   ERR_RING_VOICES == 0x68,
               "the errors keep their numbers");

/* The library's functions, by number. Of modifiers, bends and numbers of grains only the low 16 bits count.
 * Those without a function here do nothing, and so do those of music in a driver without it. */
s32 snd_register_library(void);                                                                     /* 0 */
s32 snd_start(u32 flags);                                                                           /* 4 */
s32 snd_stop(void);
s32 snd_has_started(void);
s32 snd_start_ticks(void);
void snd_stop_ticks(void);
/* The place in the sound chip's memory is 0 for the bank's own; one that is the caller's is neither taken nor
 * given back. */
s32 snd_load_bank_file(const char *file, s32 offset, u32 spu_address, u32 spu_size,
                       s32 place_of_caller);                                                        /* 9 */
s32 snd_load_bank_disc(u32 sector, s32 offset, u32 spu_address, u32 spu_size, s32 place_of_caller);
s32 snd_unload_bank(s32 bank);
s32 snd_load_music_file(const char *file, s32 offset);
s32 snd_load_music_disc(u32 sector, s32 offset);
void snd_unload_music(s32 music);
void snd_link_banks(void);                                                                          /* 15 */
void snd_set_channel_volume(s32 channel, s32 volume);
s32 snd_get_channel_volume(s32 channel);
void snd_set_output_mode(s32 mode);
s32 snd_get_output_mode(void);
void snd_split_cores(s32 split, s32 feed_reverb);                                                   /* 20 */
void snd_set_reverb_type(u32 cores, s32 type);
void snd_set_reverb_depth(u32 cores, s32 left, s32 right);
void snd_fade_reverb_depth(u32 cores, s32 depth, s32 ticks, s32 sides);
u32 snd_play(s32 bank, s32 index, s32 volume, s32 pan, s32 modifier, s32 bend);
u32 snd_is_playing(u32 handle);                                                                     /* 25 */
s32 snd_does_loop(s32 bank, s32 index);
void snd_pause(u32 handle);
void snd_continue(u32 handle);
void snd_stop_sound(u32 handle);
void snd_stop_bank_sounds(s32 bank, s32 silence);                                                   /* 30 */
void snd_stop_all(void);
void snd_set_volume_pan(u32 handle, s32 volume, s32 pan);
void snd_set_note(u32 handle, s32 note);
s32 snd_bank_note(s32 bank, s32 index);
s32 snd_get_note(u32 handle);                                                                       /* 35 */
void snd_set_bend(u32 handle, s32 bend);
s32 snd_get_bend(u32 handle);
void snd_set_modifier(u32 handle, s32 modifier);
void snd_ramp_volume(u32 handle, s32 volume, s32 ticks, s32 mode);                                  /* 40 */
void snd_ramp_pan(u32 handle, s32 pan, s32 direction, s32 ticks, s32 mode);
void snd_ramp_note(u32 handle, s32 note, s32 ticks, s32 mode);
void snd_ramp_bend(u32 handle, s32 bend, s32 ticks, s32 mode);
void snd_set_music_register(u32 handle, s32 number, s32 value);
s32 snd_get_music_register(u32 handle, s32 number);                                                 /* 45 */
void snd_set_level(s32 level);                                                                      /* 46 */
s32 snd_get_level(void);
s32 snd_start_streaming(s32 buffers, s32 buffer_size, s32 spin, s32 data_buffer);
u32 snd_play_stream(u32 sector_1, u32 sector_2, s32 offset_1, s32 offset_2, s32 volume, s32 pan, s32 channel,
                    u32 behind, s32 tag, u32 flags);                                                /* 49 */
void snd_pause_stream(u32 handle);                                                                  /* 50 */
void snd_pause_streams(void);
void snd_continue_stream(u32 handle);
s32 snd_stream_files_left(u32 handle);
void snd_set_stream_volume_pan(u32 handle, s32 volume, s32 pan);
void snd_stop_stream(u32 handle);                                                                   /* 55 */
void snd_end_streaming(void);
void snd_stop_streams(void);
u32 snd_stream_position(u32 handle);
u32 snd_stream_time_left(u32 handle);
u32 snd_stream_length(u32 handle);                                                                  /* 60 */
s32 snd_is_disc_idle(s32 wait);
s32 snd_read_to_iop(u32 sector, u32 count, void *to);
s32 snd_read_to_main(u32 sector, u32 count, void *to);
s32 snd_read_sync(s32 mode);
s32 snd_break_read(void);                                                                           /* 65 */
s32 snd_read_error(void);
void snd_pause_channels(u32 channels);
void snd_continue_channels(u32 channels);
s32 snd_voice_state(s32 voice);
u32 snd_get_ticks(void);                                                                            /* 70 */
s32 snd_lock_voices(s32 wait, u32 mark);
s32 snd_reserve_voice(s32 channel, s32 priority);
void snd_free_voice(s32 voice);
void snd_unlock_voices(void);
u32 snd_spu_alloc(u32 size);                                                                        /* 75 */
u32 snd_spu_alloc_at(u32 address, u32 size);
void snd_spu_free(u32 address, u32 size);
u32 snd_spu_total_free(void);
u32 snd_spu_largest_free(void);
s32 snd_speed_modifier(s32 miles_an_hour);                                                          /* 80 */
s32 snd_midi_pan(s32 pan);                                                                          /* 84 */
u32 snd_play_grain(s32 bank, s32 index, s32 grain);                                                 /* 87 */
s32 snd_take_transfer_channel(void);
void snd_give_transfer_channel(s32 channel);
void snd_key_on(s32 core, s32 voice, s32 reverb);                                                   /* 90 */
void snd_key_off(s32 core, s32 voice);
void snd_set_pan_table(const void *table);
s32 snd_add_extension(struct snd_extension *extension);
s32 snd_remove_extension(struct snd_extension *extension);
struct snd_extension *snd_find_extension(s32 number);                                               /* 95 */
void snd_set_voice_range(s32 channel, s32 first, s32 last);
void snd_set_memory_functions(snd_alloc_function alloc, snd_free_function free);
s32 snd_read_bytes(u32 sector, u32 offset, u32 size, void *to);
s32 snd_has_stream_begun(u32 handle);
void snd_set_error_handler(snd_error_handler handler);                                              /* 100 */
void snd_set_reverb(u32 cores, s32 type, s32 depth, s32 delay, s32 feedback);
void snd_reserve_reverb(u32 cores, s32 type);
s32 snd_load_error(void);
void snd_print_spu_memory(void);
u32 snd_play_named(s32 bank, const char *bank_name, const char *name, s32 volume, s32 pan, s32 modifier,
                   s32 bend);                                                                       /* 105 */
s32 snd_find_sound_data(s32 bank, const char *bank_name, s32 index, const char *name, void *to);
void snd_set_callbacks(const struct snd_callbacks *callbacks);
u32 snd_spu_free_piece(s32 from, u32 *address);
void snd_record_changed(const void *record);
void snd_announce_banks(void);                                                                      /* 110 */
s32 snd_load_bank_main(u32 address, u32 spu_address, u32 spu_size, s32 place_of_caller);
void snd_set_ring_volume(s32 volume, s32 pan);
s32 snd_load_bank_iop(u32 address, u32 spu_address, u32 spu_size, s32 place_of_caller);
u32 snd_play_with(const struct snd_play_params *params);
s32 snd_get_register(u32 handle, s32 number);                                                       /* 115 */
void snd_set_register(u32 handle, s32 number, s32 value);
void snd_set_registers(u32 handle, const s8 *values);
u32 snd_bank_spu_size(s32 bank);
void snd_set_ducker(s32 number, const struct snd_ducker *ducker);
s32 snd_function_gone(void);                                                                        /* 120 */
void snd_set_buffer_range(s32 channel, s32 first, s32 last);
void snd_set_stream_part(u32 handle, s32 tag, s32 volume, s32 pan);
void snd_feed_reverb(s32 on);
s32 snd_get_global_register(s32 number);
void snd_set_global_register(s32 number, s32 value);                                                /* 125 */
u32 snd_set_several(u32 handle, u32 what, s32 volume, s32 pan, s32 modifier, s32 bend);
s32 snd_find_file(void *to, const char *path);
void snd_end_grains(u32 handle);
s32 snd_load_bank_piece(u32 address, u32 size, u32 spu_address, u32 spu_size, s32 place_of_caller);
const void *snd_get_pan_table(void);                                                                /* 130 */
void snd_make_volume_pair(s32 volume_1, s32 angle_1, s32 volume_2, s32 angle_2, s32 volume_3, s32 angle_3,
                          s16 *pair, u32 flags);
s32 snd_scale_volume(s32 value, s32 channel);
u32 snd_read_main(u32 address, void *to, u32 size);

/* Command 0x69: the same as snd_find_file for an address in the main processor's memory */
s32 snd_find_file_for_main(void *to, const char *path);

#endif
