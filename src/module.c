/* SPDX-License-Identifier: MIT
 *
 * Loading the module, and starting and stopping the driver in it. */
#include "module.h"

#include "bank.h"
#include "callbacks.h"
#include "ducker.h"
#include "error.h"
#include "iop.h"
#include "load.h"
#include "memory.h"
#include "random.h"
#include "reverb.h"
#include "ring.h"
#include "sound.h"
#include "spu_memory.h"
#include "stream.h"
#include "thread.h"
#include "tick.h"
#include "transfer.h"
#include "voice.h"
#include "volume.h"

/* The module's name and version, for the linker that makes the IRX of it. */
extern const struct module_id Module;
const struct module_id {
    const char *name;
    u16 version;
} Module = {"989snd_Library", 0x0301};

extern struct export_table exports;

struct module_options module_options = {
    .tick_priority = 9, .command_priority = 58, .stream_priority = 60, .serve_commands = 1};

#define VERSION "3.1.4, pre-release 24"

static bool started;

/* The number in an argument such as "tick_priority=9": what comes before it does not matter. */
static s32 argument_value(const char *text)
{
    while (*text && *text != '-' && (*text < '0' || *text > '9'))
        text++;
    return strtol(text, NULL, 10);
}

static bool argument_is(const char *text, const char *name, size_t length)
{
    return !strncmp(text, name, length);
}
#define ARGUMENT_IS(text, name) argument_is(text, name, sizeof(name) - 1)

static void read_argument(const char *text)
{
    if (ARGUMENT_IS(text, "tick_priority"))
        module_options.tick_priority = argument_value(text);
    else if (ARGUMENT_IS(text, "rpc_priority"))
        module_options.command_priority = argument_value(text);
    else if (ARGUMENT_IS(text, "stream_priority"))
        module_options.stream_priority = argument_value(text);
    else if (ARGUMENT_IS(text, "do_rpc"))
        module_options.serve_commands = argument_value(text);
    else if (ARGUMENT_IS(text, "limit_2meg"))
        module_options.look_like_2_mb = true;
    else
        report_error_with(ERR_ARGUMENT, (u32)text, 0, 0, 0);
}

static void print_banner(void)
{
    const struct module_options *o = &module_options;

    printf("snd989 sound driver, in the place of 989snd %s\n", VERSION);
    printf("  priorities: tick %d, commands %d, bank loads %d, streams %d to %d\n", o->tick_priority,
           o->command_priority, o->command_priority + 1, o->stream_priority, o->stream_priority + 3);
}

int module_start(int count, char **arguments)
{
    for (int i = 1; i < count; i++)
        read_argument(arguments[i]);
    random_init();
    tick_init();
    snd_register_library();
    print_banner();
    if (!sceSifCheckInit())
        sceSifInit();
    sceSifInitRpc(0);
    if (module_options.serve_commands != 1)
        return 0;
    return commands_start() ? 0 : 1;
}

s32 snd_register_library(void)
{
    static bool registered;

    if (!registered) {
        if (RegisterLibraryEntries(&exports))
            return 1;
        registered = true;
    }
    return 0;
}

s32 snd_start(u32 flags)
{
    if (started || !load_init())
        return -1;
    messages_on = !(flags & SND_START_QUIET);
    name_messages_on = messages_on && !(flags & SND_START_QUIET_NAMES);
    duckers_reset();
    spu_memory_reset();
    snd_set_memory_functions(NULL, NULL);
    voices_reset();
    sounds_reset();
    transfers_reset();
    if (!BANKS_ONLY)
        reverb_reset();
    tick_reset();
    if (!(flags & SND_START_LEAVE_CHIP))
        sceSdInit(0);
    snd_start_ticks();
    snd_set_output_mode(OUTPUT_STEREO);
    volume_start(flags);
    started = true;
    return 0;
}

s32 snd_stop(void)
{
    if (!started)
        return 0;
    printf("989snd: the driver stops\n");
    voices_close();         /* whoever had it: only the tick can end sounds and streams */
    banks_unload_all();
    if (!BANKS_ONLY) {
        snd_set_reverb_depth(BOTH_CORES, 0, 0);
        snd_set_reverb_type(BOTH_CORES, REVERB_OFF);
        ring_close();
    }
    if (STREAMS)
        snd_end_streaming();
    load_give_up();
    snd_stop_ticks();
    for (int core = 0; core < CORES; core++)
        sceSdSetSwitch(SD_KOFF | core, 0xFFFFFF);
    for (int core = 0; core < CORES; core++) {
        sceSdSetSwitch(SD_VMIXL | core, 0);
        sceSdSetSwitch(SD_VMIXR | core, 0);
    }
    snd_set_channel_volume(MASTER_CHANNEL, 0);
    if (!BANKS_ONLY)
        reverb_give_transfer_channels();
    transfers_wait_until_free();
    started = false;
    return 0;
}

s32 snd_has_started(void) { return started; }
