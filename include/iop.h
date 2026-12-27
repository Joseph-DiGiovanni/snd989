/* SPDX-License-Identifier: MIT
 *
 * What the driver uses of the console's own modules. Names, numbers and structures are the public ones, as in
 * ps2sdk's headers; src/imports.S has the table that connects them. */
#ifndef IOP_H
#define IOP_H

#include "types.h"

/* loadcore */
struct export_table;
int RegisterLibraryEntries(struct export_table *table);

/* stdio */
int printf(const char *format, ...) __attribute__((format(printf, 1, 2)));

#endif
