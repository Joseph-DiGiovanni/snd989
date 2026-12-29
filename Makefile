# SPDX-License-Identifier: MIT
#
# make                  the driver: build/989snd.irx
# make MUSIC=1          the driver with music, for games that have it: build/music/989snd.irx
# make size             what it takes of the IOP's memory
# make stack            what its threads need of their stacks at most
# See docs/BUILDING.md.

CC      := clang
LD      := ld.lld
SIZE    := llvm-size
PYTHON  := python3

# 1 for a driver that plays sequences
MUSIC ?= 0
BUILD := $(if $(filter 1,$(MUSIC)),build/music,build)

# iopfixup makes an IRX of a linked object; it is part of https://github.com/Joseph-DiGiovanni/iop-tools
IOP_TOOLS ?= ../openps2sdk/iop-tools
IOPFIXUP  ?= $(or $(shell command -v iopfixup),$(IOP_TOOLS)/iopfixup)

TARGET   := -target mipsel-none-elf -march=mips1 -mabi=32 -msoft-float -mno-abicalls -fno-pic
CPPFLAGS := -Iinclude -Isrc -I$(BUILD)/tables -DMUSIC=$(MUSIC) -MMD -MP
CFLAGS   := -G0 -std=c11 -ffreestanding -Os -fwrapv -fno-asynchronous-unwind-tables -mno-check-zero-division \
            -fno-strict-aliasing -Wall -Wextra -Wstrict-prototypes -Wmissing-prototypes

# In the order in which they are linked
SOURCES := bank.c block_sound.c callbacks.c commands.c disc.c error.c feed.c grain.c load.c memory.c \
           module.c oscillator.c ramp.c random.c reverb.c ring.c sound.c spu_memory.c stream.c stream_file.c \
           thread.c tick.c transfer.c voice.c volume.c imports.S exports.S ducker.c
ifeq ($(MUSIC),1)
SOURCES += music.c script.c sequence_bank.c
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
	rm -rf build/*.o build/*.s build/*.d build/989snd.* build/tables build/music

.DELETE_ON_ERROR:
.PHONY: all size stack clean
