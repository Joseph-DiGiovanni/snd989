# SPDX-License-Identifier: MIT
#
# make                  the driver: build/989snd.irx
# make BANKS_ONLY=0     the driver with all it can: build/full/989snd.irx
# make BANKS_ONLY=0 STREAMS=0
#                       the driver without streams: build/nostreams/989snd.irx
# make size             what it takes of the IOP's memory
# make stack            what its threads need of their stacks at most
# See docs/BUILDING.md.

CC      := clang
LD      := ld.lld
SIZE    := llvm-size
PYTHON  := python3

# 1 for a driver that plays banks and has no more: neither streams, nor the ring, nor reverb
BANKS_ONLY ?= 1
# 0 for a driver without streams and reads for the game
STREAMS ?= 1
ifeq ($(BANKS_ONLY),1)
override STREAMS := 0
BUILD := build
else
BUILD := $(if $(filter 0,$(STREAMS)),build/nostreams,build/full)
endif

# iopfixup makes an IRX of a linked object; it is part of https://github.com/Joseph-DiGiovanni/iop-tools
IOP_TOOLS ?= ../openps2sdk/iop-tools
IOPFIXUP  ?= $(or $(shell command -v iopfixup),$(IOP_TOOLS)/iopfixup)

TARGET   := -target mipsel-none-elf -march=mips1 -mabi=32 -msoft-float -mno-abicalls -fno-pic
CPPFLAGS := -Iinclude -Isrc -I$(BUILD)/tables -DSTREAMS=$(STREAMS) -DBANKS_ONLY=$(BANKS_ONLY) -MMD -MP
CFLAGS   := -G0 -std=c11 -ffreestanding -Os -fwrapv -fno-asynchronous-unwind-tables -mno-check-zero-division \
            -fno-strict-aliasing -Wall -Wextra -Wstrict-prototypes -Wmissing-prototypes

# In the order in which they are linked
SOURCES := bank.c block_sound.c callbacks.c commands.c error.c grain.c load.c memory.c \
           module.c oscillator.c ramp.c random.c sound.c spu_memory.c thread.c tick.c transfer.c voice.c volume.c imports.S exports.S ducker.c
ifneq ($(BANKS_ONLY),1)
SOURCES += reverb.c ring.c
endif
ifneq ($(STREAMS),0)
SOURCES += disc.c feed.c stream.c stream_file.c
endif
OBJECTS := $(SOURCES:%=$(BUILD)/%.o)

all: $(BUILD)/989snd.irx

$(BUILD)/%.c.o: src/%.c src/hazards.py Makefile | $(BUILD)/tables/pan_tables.h $(BUILD)/tables/cosine.h
	$(CC) $(TARGET) $(CPPFLAGS) $(CFLAGS) -MT $@ -S -o $(@:.o=.s) $<
	$(PYTHON) src/hazards.py $(@:.o=.s)
	$(CC) $(TARGET) -c -o $@ $(@:.o=.s)

$(BUILD)/%.S.o: src/%.S Makefile
	@mkdir -p $(@D)
	$(CC) $(TARGET) $(CPPFLAGS) -MT $@ -c -o $@ $<

$(BUILD)/989snd.rel: $(OBJECTS) src/module.ld src/addresses.py src/relocations.py
	$(LD) -r -T src/module.ld -Map $(@:.rel=.map) -o $@ $(OBJECTS)
	$(PYTHON) src/addresses.py $@ $(@:.rel=.map)
	$(PYTHON) src/relocations.py $@

$(BUILD)/989snd.irx: $(BUILD)/989snd.rel
	$(IOPFIXUP) -e module_start -o $@ $<

-include $(OBJECTS:.o=.d)

$(BUILD)/tables/pan_tables.h: src/tables.py
	@mkdir -p $(@D)
	$(PYTHON) $< pan $@

$(BUILD)/tables/cosine.h: src/tables.py
	@mkdir -p $(@D)
	$(PYTHON) $< cosine $@

size: $(BUILD)/989snd.irx
	$(SIZE) $(BUILD)/989snd.rel

stack: $(BUILD)/989snd.irx
	$(PYTHON) src/stack.py $(BUILD)

clean:
	rm -rf build/*.o build/*.s build/*.d build/989snd.* build/tables build/nostreams build/full

.DELETE_ON_ERROR:
.PHONY: all size stack clean
