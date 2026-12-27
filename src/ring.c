/* SPDX-License-Identifier: MIT */
#include "ring.h"

#include "error.h"
#include "iop.h"
#include "memory.h"
#include "transfer.h"
#include "volume.h"

enum { FIRST_BLOCK = 0x400 };           /* 256 samples of each side */
enum { MIX_BLOCK_INPUT = 0xC0 };        /* the block input, dry, both sides */

static struct {
    bool open;
    int transfer_channel;               /* and the core whose block input plays the ring */
    void *memory;
    s32 volume, pan, channel;
} ring;

/* Volume */

/* The block input's volumes have all 16 bits, where those of voices have 15. The sign is lost, as in the
 * original: a side that is turned round is as loud as can be, and not turned round. */
static s32 block_volume(s32 side) { return min_s32(2 * (u16)volume_scale(side, ring.channel), 0x7FFF); }

static void write_volume(void)
{
    struct volume_pair pair = {0, 0};

    volume_set_pair(&pair, LEVEL_UNIT * (ring.volume * FULL_VOLUME >> 10), ring.pan);
    sceSdSetParam(SD_BVOLL | ring.transfer_channel, block_volume(pair.left));
    sceSdSetParam(SD_BVOLR | ring.transfer_channel, block_volume(pair.right));
}

/* Opening and closing */

u32 ring_open(u32 size, s32 volume, s32 pan, s32 channel)
{
    if (size % 4) {
        report_error(ERR_NO_RING_MEMORY);
        return 0;
    }
    if (ring.open)
        ring_close();
    ring.memory = memory_alloc(size, MEMORY_RING, NULL);
    if (!ring.memory) {
        report_error_with(ERR_NO_RING_MEMORY, size, 0, 0, 0);
        return 0;
    }
    ring.volume = volume;
    ring.pan = pan;
    ring.channel = channel;
    ring.transfer_channel = transfer_take_channel_and_wait();
    memset(ring.memory, 0, size);
    sceSdBlockTrans(ring.transfer_channel, SD_TRANS_WRITE, ring.memory, FIRST_BLOCK, NULL);
    ring.open = true;
    return (u32)ring.memory;
}

void ring_close(void)
{
    if (!ring.open)
        return;
    ring_stop();
    snd_give_transfer_channel(ring.transfer_channel);
    memory_free(ring.memory);
    ring.open = false;
}

/* Playing */

void ring_start(void *from_ring, u32 size, void *from)
{
    int core = ring.transfer_channel;

    if (!ring.open)
        return;
    sceSdBlockTrans(core, SD_TRANS_WRITE_FROM | SD_TRANS_LOOP, from_ring, size, from);
    write_volume();
    sceSdSetParam(SD_MMIX | core, sceSdGetParam(SD_MMIX | core) | MIX_BLOCK_INPUT);
}

static u32 stop_blocks(void) { return sceSdBlockTrans(ring.transfer_channel, SD_TRANS_STOP, NULL, 0, NULL); }

static void silence(void)
{
    sceSdSetParam(SD_BVOLL | ring.transfer_channel, 0);
    sceSdSetParam(SD_BVOLR | ring.transfer_channel, 0);
}

void ring_stop(void)
{
    int core = ring.transfer_channel;

    if (!ring.open)
        return;
    silence();
    sceSdSetParam(SD_MMIX | core, sceSdGetParam(SD_MMIX | core) & ~MIX_BLOCK_INPUT);
    stop_blocks();
}

u32 ring_pause(void)
{
    enum { ADDRESS = 0xFFFFFF };

    if (!ring.open)
        return 0;
    silence();
    return stop_blocks() & ADDRESS;
}

u32 ring_position(void) { return ring.open ? sceSdBlockTransStatus(ring.transfer_channel, 0) : 0; }
