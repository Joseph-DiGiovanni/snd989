# SPDX-License-Identifier: MIT
#
# make                  the driver: build/989snd.irx
# make size             what it takes of the IOP's memory
# make stack            what its threads need of their stacks at most
# See docs/BUILDING.md.

CC      := clang
LD      := ld.lld
SIZE    := llvm-size
PYTHON  := python3

# iopfixup makes an IRX of a linked object; it is part of https://github.com/Joseph-DiGiovanni/iop-tools
IOP_TOOLS ?= ../openps2sdk/iop-tools
IOPFIXUP  ?= $(or $(shell command -v iopfixup),$(IOP_TOOLS)/iopfixup)

TARGET   := -target mipsel-none-elf -march=mips1 -mabi=32 -msoft-float -mno-abicalls -fno-pic
CPPFLAGS := -Iinclude -Isrc -Ibuild/tables -MMD -MP
CFLAGS   := -G0 -std=c11 -ffreestanding -Os -fno-asynchronous-unwind-tables -mno-check-zero-division \
            -fno-strict-aliasing -Wall -Wextra -Wstrict-prototypes -Wmissing-prototypes

# In the order in which they are linked
SOURCES := bank.c block_sound.c callbacks.c commands.c disc.c error.c grain.c load.c memory.c module.c \
           music.c oscillator.c ramp.c random.c reverb.c ring.c script.c sound.c spu_memory.c stream.c \
           stream_file.c thread.c tick.c transfer.c voice.c volume.c imports.S exports.S tone_sound.c
OBJECTS := $(SOURCES:%=build/%.o)

all: build/989snd.irx

build/%.c.o: src/%.c src/hazards.py Makefile | build/tables/pan_tables.h build/tables/cosine.h
	$(CC) $(TARGET) $(CPPFLAGS) $(CFLAGS) -MT $@ -S -o $(@:.o=.s) $<
	$(PYTHON) src/hazards.py $(@:.o=.s)
	$(CC) $(TARGET) -c -o $@ $(@:.o=.s)

build/%.S.o: src/%.S Makefile
	@mkdir -p $(@D)
	$(CC) $(TARGET) $(CPPFLAGS) -MT $@ -c -o $@ $<

build/989snd.rel: $(OBJECTS) src/module.ld src/addresses.py src/relocations.py
	$(LD) -r -T src/module.ld -Map $(@:.rel=.map) -o $@ $(OBJECTS)
	$(PYTHON) src/addresses.py $@ $(@:.rel=.map)
	$(PYTHON) src/relocations.py $@

build/989snd.irx: build/989snd.rel
	$(IOPFIXUP) -e module_start -o $@ $<

-include $(OBJECTS:.o=.d)

build/tables/pan_tables.h: src/tables.py
	@mkdir -p $(@D)
	$(PYTHON) $< pan $@

build/tables/cosine.h: src/tables.py
	@mkdir -p $(@D)
	$(PYTHON) $< cosine $@

size: build/989snd.irx
	$(SIZE) build/989snd.rel

stack: build/989snd.irx
	$(PYTHON) src/stack.py build

clean:
	rm -rf build/*.o build/*.s build/*.d build/989snd.* build/tables

.DELETE_ON_ERROR:
.PHONY: all size stack clean
