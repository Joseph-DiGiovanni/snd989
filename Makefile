# SPDX-License-Identifier: MIT
#
# make                  the driver: build/989snd.irx
# make MUSIC=0          the driver without music: build/nomusic/989snd.irx
# make STREAMS=0        the driver without streams, for games that leave them out: build/nostreams/989snd.irx
# make size             what it takes of the IOP's memory
# make stack            what its threads need of their stacks at most
# See docs/BUILDING.md.

CC      := clang
LD      := ld.lld
SIZE    := llvm-size
PYTHON  := python3

# 0 for a driver that does not play sequences, and for one without streams and reads for the game
MUSIC   ?= 1
STREAMS ?= 1
BUILD   := build$(if $(filter 0,$(MUSIC)),/nomusic)$(if $(filter 0,$(STREAMS)),/nostreams)

# iopfixup makes an IRX of a linked object; it is part of https://github.com/Joseph-DiGiovanni/iop-tools
IOP_TOOLS ?= ../openps2sdk/iop-tools
IOPFIXUP  ?= $(or $(shell command -v iopfixup),$(IOP_TOOLS)/iopfixup)

TARGET   := -target mipsel-none-elf -march=mips1 -mabi=32 -msoft-float -mno-abicalls -fno-pic
CPPFLAGS := -Iinclude -Isrc -I$(BUILD)/tables -DMUSIC=$(MUSIC) -DSTREAMS=$(STREAMS) -MMD -MP
CFLAGS   := -G0 -std=c11 -ffreestanding -Os -fno-asynchronous-unwind-tables -mno-check-zero-division \
            -fno-strict-aliasing -Wall -Wextra -Wstrict-prototypes -Wmissing-prototypes

# In the order in which they are linked
SOURCES := bank.c block_sound.c callbacks.c commands.c error.c grain.c load.c memory.c \
           module.c oscillator.c ramp.c random.c reverb.c ring.c sound.c spu_memory.c \
           thread.c tick.c transfer.c voice.c volume.c imports.S exports.S ducker.c
ifneq ($(STREAMS),0)
SOURCES += disc.c feed.c stream.c stream_file.c
endif
ifeq ($(MUSIC),1)
SOURCES += music.c script.c tone_sound.c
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
	rm -rf build/*.o build/*.s build/*.d build/989snd.* build/tables build/nomusic build/nostreams

.DELETE_ON_ERROR:
.PHONY: all size stack clean
