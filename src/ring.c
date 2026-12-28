/* SPDX-License-Identifier: MIT */
#include "ring.h"

#include "error.h"
#include "iop.h"
#include "memory.h"
#include "transfer.h"
#include "voice.h"
#include "volume.h"

enum { FIRST_BLOCK = 0x400 };           /* 256 samples of each side */
enum { MIX_BLOCK_INPUT = 0xC0 };        /* the block input, dry, both sides */
enum { RING_VOICES = 2 };

static struct {
    bool taken;                         /* from the allocation of its memory to the command that closes it,
                                         * also when it could not be opened */
    bool open, started, by_voices;
    int transfer_channel;               /* and the core whose block input plays the ring */
    void *memory;
    u32 spu_memory, channel_size;
    struct voice *voices[RING_VOICES];
    u32 voice_count;                    /* started */
    u32 resume_place;
    s32 volume, pan, channel;
    struct volume_pair pair;
} ring;

/* Volume */

static void compute_pair(void)
{
    volume_set_pair_with(linear_pan, &ring.pair, LEVEL_UNIT * (ring.volume * FULL_VOLUME >> 10), ring.pan);
}

static void write_volume(void)
{
    u16 left, right;

    if (!ring.by_voices) {
        sceSdSetParam(SD_BVOLL | ring.transfer_channel, volume_scale(ring.pair.left, ring.channel));
        sceSdSetParam(SD_BVOLR | ring.transfer_channel, volume_scale(ring.pair.right, ring.channel));
        return;
    }
    left = volume_register(ring.pair.left, ring.channel);
    right = volume_register(ring.pair.right, ring.channel);
    if (ring.voice_count < 2) {
        voice_write_volume_pair(ring.voices[0], left, right);
    } else {
        voice_write_volume_pair(ring.voices[0], left, 0);
        voice_write_volume_pair(ring.voices[1], 0, right);
    }
}

void snd_set_ring_volume(s32 volume, s32 pan)
{
    ring.volume = volume;
    ring.pan = pan;
    if (ring.started) {
        compute_pair();
        write_volume();
    }
}

void ring_channel_changed(s32 channel)
{
    if (ring.started && ring.channel == channel) {
        compute_pair();         /* by the output mode there is now */
        write_volume();
    }
}

/* Opening and closing */

static void free_voices(void)
{
    voices_lock();
    for (int i = 0; i < RING_VOICES; i++)
        if (ring.voices[i])
            voice_free(ring.voices[i]);
    voices_unlock();
}

static bool open_voices(u32 size, u32 channel_size)
{
    voices_lock();
    for (int i = 0; i < RING_VOICES; i++)
        ring.voices[i] = voice_allocate(ring.channel, PRIORITY_KEPT);
    voices_unlock();
    if (!ring.voices[0] || !ring.voices[1]) {
        free_voices();
        report_error(ERR_RING_VOICES);
        return false;
    }
    ring.channel_size = channel_size ? channel_size : 4 * size;
    ring.spu_memory = snd_spu_alloc(RING_VOICES * ring.channel_size);
    if (!ring.spu_memory) {
        free_voices();
        report_error_with(ERR_NO_RING_SPU_MEMORY, RING_VOICES * ring.channel_size, 0, 0, 0);
        return false;
    }
    return true;
}

u32 ring_open(u32 size, u32 channel_size, s32 volume, s32 pan, s32 channel, s32 format)
{
    if (size % 4) {
        report_error(ERR_RING_SIZE);
        return 0;
    }
    if (ring.taken) {
        report_error(ERR_RING_OPEN);
        return 0;
    }
    ring.memory = memory_alloc(size, MEMORY_RING, NULL);
    if (!ring.memory) {
        report_error_with(ERR_NO_RING_MEMORY, size, 0, 0, 0);
        return 0;
    }
    ring.taken = true;
    ring.volume = volume;
    ring.pan = pan;
    ring.channel = channel;
    ring.by_voices = format == RING_FORMAT_VOICES;
    ring.resume_place = 0;
    if (ring.by_voices && !open_voices(size, channel_size)) {
        memory_free(ring.memory);
        return 0;
    }
    ring.transfer_channel = transfer_take_channel_and_wait();
    if (!ring.by_voices) {
        memset(ring.memory, 0, size);
        sceSdBlockTrans(ring.transfer_channel, SD_TRANS_WRITE, ring.memory, FIRST_BLOCK, NULL);
    }
    ring.open = true;
    return (u32)ring.memory;
}

void ring_close(void)
{
    ring.taken = false;
    if (!ring.open)
        return;
    ring_stop();
    snd_give_transfer_channel(ring.transfer_channel);
    memory_free(ring.memory);
    if (ring.by_voices) {
        snd_spu_free(ring.spu_memory, RING_VOICES * ring.channel_size);
        free_voices();
    }
    ring.open = false;
}

/* Playing */

static void start_voice(int number, u32 rate)
{
    struct voice *v = ring.voices[number];
    u16 entry = voice_entry(v);

    sceSdSetParam(SD_ADSR1 | entry, STEADY_ADSR1);
    sceSdSetParam(SD_ADSR2 | entry, STEADY_ADSR2);
    voice_write_pitch_value(v, pitch_of_rate(rate));
    sceSdSetAddr(SD_SSA | entry, ring.spu_memory + number * ring.channel_size + ring.resume_place);
    voice_join_dry_mix(v);
}

static void start_voices(u32 rate)
{
    u16 left = volume_register(ring.pair.left, ring.channel),
        right = volume_register(ring.pair.right, ring.channel);

    voices_lock();
    start_voice(0, rate);
    voice_write_volume_pair(ring.voices[0], left, ring.voice_count < 2 ? right : 0);
    if (ring.voice_count >= 2) {
        start_voice(1, rate);
        voice_write_volume_pair(ring.voices[1], 0, right);
    }
    for (u32 i = 0; i < min_u32(max_s32(ring.voice_count, 1), RING_VOICES); i++)
        voice_queue_key_on(ring.voices[i], false);
    voices_unlock();
}

void ring_start(void *from_ring, u32 size, void *from, u32 rate, u32 voice_count)
{
    if (!ring.open)
        return;
    ring.voice_count = voice_count;
    ring.pair.left = ring.pair.right = 0;
    compute_pair();
    if (ring.by_voices) {
        start_voices(rate);
    } else {
        int core = ring.transfer_channel;
        sceSdBlockTrans(core, SD_TRANS_WRITE_FROM | SD_TRANS_LOOP, from_ring, size, from);
        write_volume();
        sceSdSetParam(SD_MMIX | core, sceSdGetParam(SD_MMIX | core) | MIX_BLOCK_INPUT);
    }
    ring.started = true;
}

static void queue_key_offs(void)
{
    voices_lock();
    for (int i = 0; i < RING_VOICES; i++)
        voice_queue_key_off(ring.voices[i]);
    voices_unlock();
}

static u32 stop_blocks(void) { return sceSdBlockTrans(ring.transfer_channel, SD_TRANS_STOP, NULL, 0, NULL); }

static void silence_blocks(void)
{
    sceSdSetParam(SD_BVOLL | ring.transfer_channel, 0);
    sceSdSetParam(SD_BVOLR | ring.transfer_channel, 0);
}

void ring_stop(void)
{
    if (!ring.open)
        return;
    ring.started = false;
    if (ring.by_voices) {
        queue_key_offs();
    } else {
        int core = ring.transfer_channel;
        silence_blocks();
        sceSdSetParam(SD_MMIX | core, sceSdGetParam(SD_MMIX | core) & ~MIX_BLOCK_INPUT);
        stop_blocks();
    }
}

/* The ring counts as started after this, though it does not play. */
u32 ring_pause(void)
{
    enum { ADDRESS = 0xFFFFFF };

    if (!ring.open)
        return 0;
    if (ring.by_voices) {
        ring.resume_place = ring_spu_position();
        queue_key_offs();
        return ring.resume_place;
    }
    silence_blocks();
    return stop_blocks() & ADDRESS;
}

u32 ring_position(void) { return ring.open ? sceSdBlockTransStatus(ring.transfer_channel, 0) : 0; }

void ring_send(u32 size, u32 place)
{
    if (!ring.open || !ring.by_voices)
        return;
    sceSdVoiceTrans(ring.transfer_channel, SD_TRANS_WRITE, ring.memory, ring.spu_memory + place, size);
    sceSdVoiceTransStatus(ring.transfer_channel, 1);
}

u32 ring_spu_position(void)
{
    if (!ring.open || !ring.by_voices)
        return 0;
    return sceSdGetAddr(SD_NAX | voice_entry(ring.voices[0])) - ring.spu_memory;
}
