/* SPDX-License-Identifier: MIT */
#ifndef MODULE_H
#define MODULE_H

#include "types.h"

/* What the arguments of the module's load set. */
struct module_options {
    s32 tick_priority, command_priority, stream_priority;
    s32 serve_commands;
    bool look_like_2_mb;
};
extern struct module_options module_options;

/* The module's entry, with the arguments of its load after its path. It stays in memory when this returns
 * 0. */
int module_start(int count, char **arguments);

/* Starts the threads that serve the main processor's calls. */
bool commands_start(void);

#endif
