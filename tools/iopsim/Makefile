# SPDX-License-Identifier: MIT
CC ?= cc
CFLAGS ?= -O2 -g
FLAGS := -std=gnu11 -D_FILE_OFFSET_BITS=64 -Wall -Wextra -Wno-unused-parameter -fPIC -fvisibility=hidden
HERE := $(dir $(lastword $(MAKEFILE_LIST)))
BUILD := $(abspath $(HERE)../../build/iopsim)
SRC := $(wildcard $(HERE)*.c)
OBJ := $(patsubst %.c,$(BUILD)/%.o,$(notdir $(SRC)))

$(BUILD)/libiopsim.so: $(OBJ)
	$(CC) $(CFLAGS) -shared -o $@.new $^ -lm
	mv $@.new $@

$(BUILD)/%.o: $(HERE)%.c $(HERE)iopsim.h | $(BUILD)
	$(CC) $(CFLAGS) $(FLAGS) -c -o $@ $<

$(BUILD):
	mkdir -p $@

clean:
	rm -rf $(BUILD)
.PHONY: clean
