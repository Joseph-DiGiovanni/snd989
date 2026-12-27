/* SPDX-License-Identifier: MIT */
#ifndef MODULE_H
#define MODULE_H

#include "types.h"

/* The module's entry. It stays in memory when this returns 0. */
int module_start(int count, char **arguments);

#endif
