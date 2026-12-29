/* SPDX-License-Identifier: MIT
 *
 * The remote calls: two services for the main processor, each with a thread of its own, so that a bank can
 * load while other commands are served. */
#include "bank.h"
#include "callbacks.h"
#include "disc.h"
#include "error.h"
#include "iop.h"
#include "memory.h"
#include "module.h"
#include "ring.h"
#include "sound.h"
#include "thread.h"
#include "tick.h"
#include "transfer.h"
#include "voice.h"

enum { ARGUMENT_BYTES = 4096, REPLY_WORDS = 264, LOAD_ARGUMENT_WORDS = 64 };

/* What a driver for banks only says of the drive, which it does not ask */
enum { DRIVE_UNKNOWN = 32 };

static u32 *command_arguments;
static u32 *reply;

/* The low half of a word, which is all that counts of some arguments */
static s16 low_half(u32 word) { return (s16)word; }
static u16 high_half(u32 word) { return word >> 16; }

/* Loads, which both services take. Returns false for other commands. Only the one for loads takes a place for
 * the samples, and only for pieces. */
static bool run_load(u32 command, const u32 *a, bool with_place, u32 *result)
{
    switch (command) {
    case CMD_LOAD_BANK_FILE: *result = snd_load_bank_file((const char *)&a[1], a[0], 0, 0, 0); return true;
    case CMD_LOAD_BANK_DISC: *result = snd_load_bank_disc(a[0], a[1], 0, 0, 0); return true;
    case CMD_UNUSED_04:
    case CMD_UNUSED_05: *result = 0; return true;
    case CMD_LOAD_BANK_MAIN: *result = snd_load_bank_main(a[0], 0, 0, 0); return true;
    case CMD_LOAD_BANK_IOP: *result = snd_load_bank_iop(a[0], 0, 0, 0); return true;
    case CMD_LOAD_BANK_PIECE:
        *result = snd_load_bank_piece(a[0], a[1], with_place ? a[2] : 0, with_place ? a[3] : 0, 0);
        return true;
    default: return false;
    }
}

static u32 play_stream(const u32 *a)
{
    /* Volume and pan are not sign-extended, so that a negative one can not be given here. */
    return snd_play_stream(a[0], a[1], (u16)a[2], (u16)a[3], high_half(a[2]), high_half(a[3]), a[4], a[5],
                           a[6], a[7]);
}

static u32 open_ring(const u32 *a)
{
    return ring_open(a[0], a[1], a[2], a[3], a[4], a[5]);
}

static u32 find_sound_data(const u32 *a)
{
    return bank_send_sound_data(a[0], (const char *)&a[2], a[1], (const char *)&a[4], a[8]);
}

static u32 call_extension(const u32 *a)
{
    bool found;
    return extension_call(a[0], a[1], (const s32 *)&a[2], &found);
}

/* The function gets the address of what follows the first three words. */
static u32 call_extension_with_data(const u32 *a)
{
    const s32 arguments[5] = {a[2], (s32)&a[3]};
    bool found;
    return extension_call(a[0], a[1], arguments, &found);
}

/* Streams and reads for the game. Returns false for other commands. */
static bool run_stream_command(u32 command, const u32 *a, u32 *result)
{
    switch (command) {
    case CMD_START_STREAMING: *result = snd_start_streaming(a[0], a[1], a[2], a[3]); break;
    case CMD_PLAY_STREAM: *result = play_stream(a); break;
    case CMD_PAUSE_STREAM: snd_pause_stream(a[0]); break;
    case CMD_CONTINUE_STREAM: snd_continue_stream(a[0]); break;
    case CMD_STOP_STREAM: snd_stop_stream(a[0]); break;
    case CMD_STREAM_FILES_LEFT: *result = snd_stream_files_left(a[0]); break;
    case CMD_STREAM_POSITION: *result = snd_stream_position(a[0]); break;
    case CMD_STREAM_TIME_LEFT: *result = snd_stream_time_left(a[0]); break;
    case CMD_STREAM_LENGTH: *result = snd_stream_length(a[0]); break;
    case CMD_HAS_STREAM_BEGUN: *result = snd_has_stream_begun(a[0]); break;
    case CMD_STOP_STREAMS: snd_stop_streams(); break;
    case CMD_END_STREAMING: snd_end_streaming(); break;
    case CMD_SET_BUFFER_RANGE: snd_set_buffer_range(a[0], a[1], a[2]); break;
    case CMD_SET_STREAM_PART: snd_set_stream_part(a[0], a[1], a[2], a[3]); break;
    case CMD_DISC_IS_IDLE: *result = snd_is_disc_idle(a[0]); break;
    case CMD_BREAK_READ: *result = snd_break_read(); break;
    case CMD_READ_TO_MAIN: snd_read_to_main(a[0], a[1], (void *)a[2]); break;
    case CMD_FIND_FILE: *result = snd_find_file_for_main((void *)a[0], (const char *)&a[1]); break;

    default: return false;
    }
    return true;
}

/* Reverb, and the ring. Returns false for other commands. */
static bool run_reverb_or_ring_command(u32 command, const u32 *a, u32 *result)
{
    switch (command) {
    case CMD_SET_REVERB_TYPE: snd_set_reverb_type(a[0], a[1]); break;
    case CMD_SET_REVERB_DEPTH: snd_set_reverb_depth(a[0], a[1], a[2]); break;
    case CMD_FADE_REVERB_DEPTH: snd_fade_reverb_depth(a[0], a[1], a[2], a[3]); break;
    case CMD_SET_REVERB: snd_set_reverb(a[0], a[1], a[2], a[3], a[4]); break;
    case CMD_RESERVE_REVERB: snd_reserve_reverb(a[0], a[1]); break;
    case CMD_FEED_REVERB: snd_feed_reverb(a[0]); break;

    case CMD_OPEN_RING: *result = open_ring(a); break;
    case CMD_CLOSE_RING: ring_close(); break;
    case CMD_STOP_RING: ring_stop(); break;
    case CMD_START_RING: ring_start((void *)a[0], a[1], (void *)a[2], a[3], a[4]); break;
    case CMD_PAUSE_RING: *result = ring_pause(); break;
    case CMD_RING_POSITION: *result = ring_position(); break;
    case CMD_SET_RING_VOLUME: snd_set_ring_volume(a[0], a[1]); break;
    case CMD_SEND_RING: ring_send(a[0], a[1]); break;
    case CMD_RING_SPU_POSITION: *result = ring_spu_position(); break;

    default: return false;
    }
    return true;
}

/* Those of them that have a result, which is 0 in a driver that does not have what they ask. The others do nothing
 * there. */
static bool asks_what_is_missing(u32 command)
{
    switch (command) {
    case CMD_START_STREAMING:
    case CMD_PLAY_STREAM:
    case CMD_STREAM_FILES_LEFT:
    case CMD_STREAM_POSITION:
    case CMD_STREAM_TIME_LEFT:
    case CMD_STREAM_LENGTH:
    case CMD_HAS_STREAM_BEGUN:
    case CMD_DISC_IS_IDLE:
    case CMD_BREAK_READ: return !STREAMS;
    case CMD_OPEN_RING:
    case CMD_PAUSE_RING:
    case CMD_RING_POSITION:
    case CMD_RING_SPU_POSITION: return BANKS_ONLY;
    default: return false;
    }
}

/* Runs one command. A command without a result leaves *result as it is. */
static void run_command(u32 command, const u32 *a, u32 *result)
{
    if (run_load(command, a, false, result) || (STREAMS && run_stream_command(command, a, result)) ||
        (!BANKS_ONLY && run_reverb_or_ring_command(command, a, result)))
        return;
    if (asks_what_is_missing(command)) {
        *result = 0;
        return;
    }
    switch (command) {
    case CMD_START:
        status_set_address(a[0]);
        snd_start(a[1]);
        break;
    case CMD_STOP: snd_stop(); break;

    case CMD_UNLOAD_BANK: *result = snd_unload_bank(a[0]); break;
    case CMD_LINK_BANKS: snd_link_banks(); break;
    case CMD_LOAD_ERROR: *result = snd_load_error(); break;

    case CMD_SET_CHANNEL_VOLUME: snd_set_channel_volume(a[0], a[1]); break;
    case CMD_GET_CHANNEL_VOLUME: *result = snd_get_channel_volume(a[0]); break;
    case CMD_SET_OUTPUT_MODE: snd_set_output_mode(a[0]); break;
    case CMD_GET_OUTPUT_MODE: *result = snd_get_output_mode(); break;
    case CMD_CHOOSE_PAN_TABLE: volume_choose_pan_table(a[0]); break;

    case CMD_SPLIT_CORES: snd_split_cores(a[0], a[1]); break;

    case CMD_PLAY: *result = snd_play(a[0], a[1], a[2], a[3], a[4], a[5]); break;
    case CMD_PLAY_NO_RESULT: snd_play(a[0], a[1], a[2], a[3], a[4], a[5]); break;
    case CMD_PLAY_NAMED: *result = 0; break;
    case CMD_PLAY_WITH: *result = snd_play_with((const struct snd_play_params *)a); break;
    case CMD_FIND_SOUND_DATA: *result = find_sound_data(a); break;
    case CMD_PAUSE: snd_pause(a[0]); break;
    case CMD_CONTINUE: snd_continue(a[0]); break;
    case CMD_STOP_SOUND: snd_stop_sound(a[0]); break;
    case CMD_PAUSE_CHANNELS: snd_pause_channels(a[0]); break;
    case CMD_CONTINUE_CHANNELS: snd_continue_channels(a[0]); break;
    case CMD_STOP_CHANNELS: sounds_stop_channels(a[0]); break;
    case CMD_STOP_ALL: snd_stop_all(); break;
    case CMD_IS_PLAYING: *result = snd_is_playing(a[0]); break;
    case CMD_DOES_LOOP: *result = snd_does_loop(a[0], a[1]); break;
    case CMD_SET_VOLUME_PAN: snd_set_volume_pan(a[0], a[1], a[2]); break;
    case CMD_BANK_NOTE: *result = snd_bank_note(a[0], a[1]); break;
    case CMD_GET_NOTE: *result = snd_get_note(a[0]); break;
    case CMD_SET_NOTE: snd_set_note(a[0], a[1]); break;
    case CMD_SET_BEND: snd_set_bend(a[0], a[1]); break;
    case CMD_SET_MODIFIER: snd_set_modifier(a[0], a[1]); break;
    case CMD_SET_SEVERAL:
        *result = snd_set_several(a[0], a[1], a[2], a[3], a[4], a[5]);
        break;
    case CMD_RAMP_VOLUME: snd_ramp_volume(a[0], low_half(a[1]), low_half(a[2]), low_half(a[3])); break;
    case CMD_RAMP_PAN: snd_ramp_pan(a[0], a[1], a[2], a[3], a[4]); break;
    case CMD_RAMP_NOTE: snd_ramp_note(a[0], a[1], a[2], a[3]); break;
    case CMD_RAMP_BEND: snd_ramp_bend(a[0], a[1], a[2], a[3]); break;

    case CMD_GET_LEVEL: *result = snd_get_level(); break;
    case CMD_SET_LEVEL: snd_set_level(a[0]); break;
    case CMD_UNUSED_28: *result = 0; break;
    case CMD_GET_REGISTER: *result = snd_get_register(a[0], a[1]); break;
    case CMD_SET_REGISTER: snd_set_register(a[0], a[1], (s8)a[2]); break;
    case CMD_SET_REGISTERS: snd_set_registers(a[0], (const s8 *)&a[1]); break;
    /* A byte, and the rest of the word stays as it was. The original does so. */
    case CMD_GET_GLOBAL_REGISTER: *(s8 *)result = snd_get_global_register(a[0]); break;
    case CMD_SET_GLOBAL_REGISTER: snd_set_global_register(a[0], a[1]); break;

    case CMD_DISC_STATUS: *result = BANKS_ONLY ? DRIVE_UNKNOWN : sceCdStatus(); break;
    case CMD_UNUSED_2B: *result = snd_function_gone(); break;
    case CMD_ALLOC: *result = (u32)memory_alloc(a[0], MEMORY_GAME, NULL); break;
    case CMD_FREE: memory_free((void *)a[0]); break;
    case CMD_SPU_ALLOC: *result = snd_spu_alloc(a[0]); break;
    case CMD_SPU_ALLOC_AT: *result = snd_spu_alloc_at(a[0], a[1]); break;
    case CMD_SPU_FREE: snd_spu_free(a[0], a[1]); break;
    case CMD_SPU_TOTAL_FREE: *result = snd_spu_total_free(); break;
    case CMD_SPU_LARGEST_FREE: *result = snd_spu_largest_free(); break;

    case CMD_GET_TICKS: *result = snd_get_ticks(); break;
    case CMD_VOICES_IN_USE: *result = voices_in_use(a[0] & 1); break;
    case CMD_LOCK_VOICES: *result = snd_lock_voices(false, 0); break;
    case CMD_RESERVE_VOICE: *result = snd_reserve_voice(a[0], a[1]); break;
    case CMD_FREE_VOICE: snd_free_voice(a[0]); break;
    case CMD_UNLOCK_VOICES: snd_unlock_voices(); break;
    case CMD_SET_VOICE_RANGE: snd_set_voice_range(a[0], a[1], a[2]); break;
    case CMD_SET_DUCKER: snd_set_ducker(a[0], (const struct snd_ducker *)&a[1]); break;
    case CMD_CALL_EXTENSION: *result = call_extension(a); break;
    case CMD_CALL_EXTENSION_WITH_DATA: *result = call_extension_with_data(a); break;
    }
}

/* Many commands in one call: a count, and then each with a head of two halves, its number and the bytes of
 * its arguments. A batch in a batch puts its results into the same row. What is nested deeper than that, or
 * has no place in the reply, does not run. */
enum { MOST_NESTED_BATCHES = 4 };

static u32 *run_batch(const u32 *a, u32 *result, int nested)
{
    s32 count = *a++;

    if (nested > MOST_NESTED_BATCHES)
        return result;
    while (count-- > 0 && result < &reply[REPLY_WORDS - 1]) {
        u32 command = a[0] & 0xFFFF, bytes = high_half(a[0]);
        const u32 *arguments = a + 1;
        if (command == CMD_BATCH)
            result = run_batch(arguments, result, nested + 1);
        else
            run_command(command, arguments, result++);
        a = arguments + (bytes + 3) / 4;
    }
    return result;
}

static void *serve_command(int command, void *arguments, int size)
{
    u32 *end = &reply[2];

    (void)size;
    reply[0] = SND_REPLY_MARK;
    if (command == CMD_BATCH)
        end = run_batch(arguments, &reply[1], 0);
    else
        run_command(command, arguments, &reply[1]);
    *end = SND_REPLY_MARK;
    return reply;
}

static void *serve_load(int command, void *arguments, int size)
{
    static u32 load_reply[4];

    (void)size;
    load_reply[0] = 0;
    run_load(command, arguments, true, load_reply);
    return load_reply;
}

static void serve(struct rpc_server *server, struct rpc_queue *queue, int service, rpc_function function,
                  void *buffer)
{
    sceSifInitRpc(0);
    sceSifSetRpcQueue(queue, GetThreadId());
    sceSifRegisterRpc(server, service, function, buffer, NULL, NULL, queue);
    sceSifRpcLoop(queue);
}

static void command_thread(void *arg)
{
    static struct rpc_server server;
    static struct rpc_queue queue;

    (void)arg;
    serve(&server, &queue, SND_SERVICE_COMMANDS, serve_command, command_arguments);
}

static void load_thread(void *arg)
{
    static struct rpc_server server;
    static struct rpc_queue queue;
    static u32 arguments[LOAD_ARGUMENT_WORDS] __attribute__((aligned(16)));

    (void)arg;
    serve(&server, &queue, SND_SERVICE_LOADS, serve_load, arguments);
}

static void *alloc_buffer(u32 bytes, enum snd_error error)
{
    void *buffer = AllocSysMemory(ALLOC_FIRST, bytes, NULL);

    if (!buffer)
        report_error(error);
    return buffer;
}

bool commands_start(void)
{
    s32 priority = module_options.command_priority;

    command_arguments = alloc_buffer(ARGUMENT_BYTES, ERR_NO_COMMAND_BUFFER);
    if (!command_arguments)
        return false;
    reply = alloc_buffer(REPLY_WORDS * sizeof *reply, ERR_NO_REPLY_BUFFER);
    if (!reply) {
        FreeSysMemory(command_arguments);
        return false;
    }
    memset(reply, 0, REPLY_WORDS * sizeof *reply);
    return thread_start(command_thread, priority, LARGE_STACK_SIZE) > 0
        && thread_start(load_thread, priority + 1, STACK_SIZE) > 0;
}
