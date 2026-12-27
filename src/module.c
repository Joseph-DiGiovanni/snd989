/* SPDX-License-Identifier: MIT
 *
 * Loading the module. */
#include "module.h"

#include "snd989.h"
#include "iop.h"

/* The module's name and version, for the linker that makes the IRX of it. */
extern const struct module_id Module;
const struct module_id {
    const char *name;
    u16 version;
} Module = {"989snd_Library", 0x0206};

extern struct export_table exports;

#define VERSION "2.6.8"

static void print_banner(void)
{
    printf("snd989 sound driver, in the place of 989snd %s\n", VERSION);
}

int module_start(int count, char **arguments)
{
    (void)count;
    (void)arguments;
    snd_register_library();
    print_banner();
    return 0;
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
