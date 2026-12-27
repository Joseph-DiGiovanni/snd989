/* SPDX-License-Identifier: MIT
 * The SPU2: 48 voices in two cores, made a sample at a time from what is publicly known of the chip. It runs
 * up to the present whenever something looks at it or writes to it. Reverb is not made. */
#include "iopsim.h"

#define SPU_MASK (SPU_RAM_SIZE - 1)
#define CHUNK 256

static int clamp16(s32 v) { return v < -0x8000 ? -0x8000 : v > 0x7FFF ? 0x7FFF : v; }

/* ---- envelopes and volume ramps ---- */

/* One sample of a ramp at a 7-bit rate: 5 bits of shift, 2 of step. */
static int ramp(int level, u32 *counter, int rate, int exponential, int down)
{
    int shift = rate >> 2, step = down ? -8 + (rate & 3) : 7 - (rate & 3);
    if (rate >= 0x7F) return level;
    u32 add = shift > 11 ? 0x8000u >> (shift - 11) : 0x8000u;
    if (shift < 11) step <<= 11 - shift;
    if (exponential && !down && level > 0x6000) {
        if (shift < 10) step /= 4;
        else if (shift == 10) { step /= 2; add /= 2; }
        else add /= 4;
    }
    if (exponential && down) step = step * level >> 15;
    *counter += add ? add : 1;
    if (*counter < 0x8000) return level;
    *counter = 0;
    level += step;
    return level < 0 ? 0 : level > 0x7FFF ? 0x7FFF : level;
}

static inline void envelope(Voice *v)
{
    int level = v->level;
    switch (v->phase) {
    case ENV_ATTACK:
        level = ramp(level, &v->counter, v->adsr1 >> 8 & 0x7F, v->adsr1 >> 15, 0);
        if (level == 0x7FFF) { v->phase = ENV_DECAY; v->counter = 0; }
        break;
    case ENV_DECAY:
        if (level > ((v->adsr1 & 15) + 1) * 0x800)
            level = ramp(level, &v->counter, (v->adsr1 >> 4 & 15) << 2, 1, 1);
        if (level <= ((v->adsr1 & 15) + 1) * 0x800) { v->phase = ENV_SUSTAIN; v->counter = 0; }
        break;
    case ENV_SUSTAIN:
        level = ramp(level, &v->counter, v->adsr2 >> 6 & 0x7F, v->adsr2 >> 15, v->adsr2 >> 14 & 1);
        break;
    case ENV_RELEASE:
        level = ramp(level, &v->counter, (v->adsr2 & 31) << 2, v->adsr2 >> 5 & 1, 1);
        if (level == 0) v->phase = ENV_OFF;
        break;
    default:
        break;
    }
    v->level = level;
}

void spu_set_volume(Volume *v, u16 raw)
{
    v->raw = raw;
    v->counter = 0;
    if (!(raw & 0x8000)) v->now = (s16)(raw << 1);
}

/* Bits 14 to 12 of a ramp are its curve, its direction and the side of 0 it is on. */
static inline void volume_step(Volume *v)
{
    if (!(v->raw & 0x8000)) return;
    int level = v->now < 0 ? -(v->now + (v->now == -0x8000)) : v->now;
    level = ramp(level, &v->counter, v->raw & 0x7F, v->raw >> 14 & 1, v->raw >> 13 & 1);
    v->now = (s16)(v->raw >> 12 & 1 ? -level : level);
}

/* ---- voices ---- */

/* The next 16-bit word a voice will read: a frame's header, then a word every four samples. */
u32 spu_nax(const Voice *v) { return (v->block + 2 + (u32)(v->index >> 2) * 2) & SPU_MASK; }

static void irq_check(Sim *s, u32 block)
{
    for (int c = 0; c < 2; c++)
        if ((s->cores[c].attr & 0x40) && (s->cores[c].irqa & ~15u) == block) s->cores[c].irq_flag = 1;
}

static void open_block(Sim *s, Voice *v)
{
    v->flags = s->spu[v->block + 1];
    v->decoded = 0;
    if ((v->flags & 4) && !v->lsa_fixed) v->lsa = v->block;
    if ((s->cores[0].attr | s->cores[1].attr) & 0x40) irq_check(s, v->block);
}

static void decode(Sim *s, Voice *v)
{
    static const s32 filters[5][2] = {{0, 0}, {60, 0}, {115, -52}, {98, -55}, {122, -60}};
    const u8 *p = s->spu + v->block;
    int shift = p[0] & 15, filter = p[0] >> 4 & 7;
    if (shift > 12) shift = 9;
    if (filter > 4) filter = 4;
    const s32 f0 = filters[filter][0], f1 = filters[filter][1];
    s32 old1 = v->old1, old2 = v->old2;
    for (int i = 0; i < 28; i++) {
        s32 n = (s16)((p[2 + i / 2] >> (i & 1) * 4 & 15) << 12) >> shift;
        n = clamp16(n + ((old1 * f0 + old2 * f1 + 32) >> 6));
        old2 = old1;
        v->pcm[i] = (s16)(old1 = n);
    }
    v->old1 = old1;
    v->old2 = old2;
    v->decoded = 1;
}

static void voice_end(Sim *s, int n, u32 reason, u64 time)
{
    u64 now = s->now;
    int in_event = s->in_event;
    s->voices[n].end_time = s->now = time;
    s->in_event = 1;
    trace_add(s, T_VOICE_END, 2, (u32)n, reason);
    s->in_event = in_event;
    s->now = now;
}

/* The chip lets a program write the address that a voice reads next. What the voice does then is an assumption: it
 * goes on with the frame there, from its first sample. */
void spu_set_nax(Sim *s, int n, u32 address)
{
    Voice *v = &s->voices[n];
    v->block = address & ~15u & SPU_MASK;
    v->index = 0;
    open_block(s, v);
}

/* The frame has been played: on to the next one, or to the loop address. */
static void next_block(Sim *s, int n, u64 time)
{
    Voice *v = &s->voices[n];
    if (v->flags & 1) {
        s->cores[n / 24].endx |= 1u << n % 24;
        if (!(v->flags & 2)) {
            if (v->phase != ENV_OFF) voice_end(s, n, 1, time);
            v->phase = ENV_OFF;
            v->level = 0;
        }
        v->block = v->lsa;
    } else {
        v->block = (v->block + 16) & SPU_MASK;
    }
    open_block(s, v);
}

void spu_key_on(Sim *s, int core, u32 mask)
{
    spu_sync(s);
    for (int i = 0; i < 24; i++) {
        if (!(mask >> i & 1)) continue;
        Voice *v = &s->voices[core * 24 + i];
        s->cores[core].endx &= ~(1u << i);
        v->block = v->lsa = v->ssa & ~15u;
        v->lsa_fixed = 0;
        v->phase = ENV_ATTACK;
        v->level = v->index = 0;
        v->counter = v->fraction = 0;
        v->old1 = v->old2 = v->previous = 0;
        v->starts++;
        v->start_time = s->now;
        v->end_time = 0;
        open_block(s, v);
    }
}

void spu_key_off(Sim *s, int core, u32 mask)
{
    spu_sync(s);
    for (int i = 0; i < 24; i++) {
        Voice *v = &s->voices[core * 24 + i];
        if ((mask >> i & 1) && v->phase != ENV_OFF && v->phase != ENV_RELEASE) {
            v->phase = ENV_RELEASE;
            v->counter = 0;
        }
    }
}

/* Makes n samples of a voice, into out when there is a listener. Voices that are off read on in silence, as
 * the chip's do, and set the end flags again. */
static void voice_run(Sim *s, int index, int n, s32 *left, s32 *right)
{
    Voice *v = &s->voices[index];
    Core *c = &s->cores[index / 24];
    u32 bit = 1u << index % 24;
    int modulated = index % 24 && (c->pmon & bit), noise = !!(c->non & bit),
        pitch = v->pitch > 0x3FFF ? 0x3FFF : v->pitch;

    if (v->phase == ENV_OFF && !modulated) {
        v->out = 0;
        for (int side = 0; side < 2; side++)
            if (v->vol[side].raw & 0x8000)
                for (int i = 0; i < n; i++) volume_step(&v->vol[side]);
        u64 ahead = v->fraction + (u64)pitch * (u64)n;
        v->fraction = ahead & 0xFFF;
        u32 samples = (u32)(ahead >> 12) + (u32)v->index;
        for (; samples >= 28; samples -= 28) next_block(s, index, s->samples * CLOCKS_PER_SAMPLE);
        v->index = (int)samples;
        return;
    }
    const s16 *modulator = modulated ? s->spu_out[index - 1] : NULL;
    s16 *out = s->spu_out[index];
    for (int i = 0; i < n; i++) {
        s32 sample = 0;
        if (v->phase != ENV_OFF && s->mix) {
            if (!v->decoded) decode(s, v);
            s32 now = v->pcm[v->index];
            sample = noise ? s->spu_noise[index / 24][i]
                           : v->previous + ((now - v->previous) * (s32)v->fraction >> 12);
            sample = sample * v->level >> 15;
        }
        out[i] = (s16)sample;
        left[i] = sample * v->vol[0].now >> 15;
        right[i] = sample * v->vol[1].now >> 15;
        volume_step(&v->vol[0]);
        volume_step(&v->vol[1]);
        if (v->phase != ENV_OFF) {
            envelope(v);
            if (v->phase == ENV_OFF) voice_end(s, index, 2, (s->samples + (u64)i + 1) * CLOCKS_PER_SAMPLE);
        }
        int step = pitch;
        if (modulator) {
            step = (int)((s64)v->pitch * (modulator[i] + 0x8000) >> 15);
            if (step > 0x3FFF) step = 0x3FFF;
        }
        v->fraction += (u32)step;
        while (v->fraction >= 0x1000) {
            v->fraction -= 0x1000;
            v->previous = v->pcm[v->index];
            if (++v->index == 28) {
                v->index = 0;
                next_block(s, index, (s->samples + (u64)i + 1) * CLOCKS_PER_SAMPLE);
            }
        }
    }
    v->out = out[n - 1];
}

static void noise_run(Core *c, s16 *out, int n)
{
    /* 6 bits of clock: a shift, then a step of 4 to 7 */
    int clock = c->attr >> 8 & 0x3F;
    u32 add = (u32)(4 + (clock & 3)), limit = 0x20000u >> (clock >> 2);
    for (int i = 0; i < n; i++) {
        c->noise_counter += add;
        while (c->noise_counter >= (limit ? limit : 1)) {
            c->noise_counter -= limit ? limit : 1;
            u16 x = (u16)c->noise;
            c->noise = (s16)(x << 1 | ((x >> 15 ^ x >> 12 ^ x >> 11 ^ x >> 10 ^ 1) & 1));
            if (limit <= add) { c->noise_counter = 0; break; }
        }
        out[i] = c->noise;
    }
}

static s32 scale(s32 v, s32 volume) { return (s32)((s64)v * volume >> 15); }

static void chunk(Sim *s, int n)
{
    static s32 left[CHUNK], right[CHUNK];
    s32 mix[2][2][CHUNK] = {{{0}}};
    for (int k = 0; k < 2; k++) {
        Core *c = &s->cores[k];
        if (c->non) noise_run(c, s->spu_noise[k], n);
        for (int i = 0; i < 24; i++) {
            Voice *v = &s->voices[k * 24 + i];
            int on = v->phase != ENV_OFF;
            if (!on) memset(s->spu_out[k * 24 + i], 0, sizeof s->spu_out[0]);
            voice_run(s, k * 24 + i, n, left, right);
            if (!on || !s->mix) continue;
            if (c->vmixl >> i & 1) for (int j = 0; j < n; j++) mix[k][0][j] += left[j];
            if (c->vmixr >> i & 1) for (int j = 0; j < n; j++) mix[k][1][j] += right[j];
        }
    }
    if (s->wav_on) {
        while (s->wav_count + (u64)n > s->wav_room) {
            s->wav_room = s->wav_room ? s->wav_room * 2 : 1 << 20;
            s->wav = realloc(s->wav, s->wav_room * 4);
            if (!s->wav) abort();
        }
    }
    for (int j = 0; j < n; j++) {
        s32 before[2] = {0, 0};
        for (int k = 0; k < 2; k++) {
            Core *c = &s->cores[k];
            const BlockTransfer *b = &c->block;
            u64 at = s->samples + (u64)j - b->start;
            for (int side = 0; side < 2; side++) {
                /* the mixer's bits: 11 and 10 the voices, 7 and 6 the block input, 3 and 2 the other core */
                s32 v = c->mmix >> (11 - side) & 1 ? clamp16(mix[k][side][j]) : 0;
                if (b->active && at < (u64)b->fetched * 256 && (c->mmix >> (7 - side) & 1)) {
                    s16 input;
                    memcpy(&input, s->spu + 0x4000 + 0x800 * k + 0x400 * side + (at & 511) * 2, 2);
                    v += scale(input, (s16)c->bvol[side]);
                }
                if (k && (c->mmix >> (3 - side) & 1)) v += scale(before[side], (s16)c->avol[side]);
                v = clamp16(v);
                volume_step(&c->mvol[side]);
                before[side] = clamp16(scale(v, c->mvol[side].now));
            }
        }
        if (s->wav_on) {
            s->wav[2 * s->wav_count] = (s16)before[0];
            s->wav[2 * s->wav_count++ + 1] = (s16)before[1];
        }
    }
    s->samples += (u64)n;
}

void spu_sync(Sim *s)
{
    if (s->spu_busy) return;
    u64 target = s->now / CLOCKS_PER_SAMPLE;
    if (target <= s->samples) return;
    s->spu_busy = 1;
    while (s->samples < target) {
        u64 n = target - s->samples;
        chunk(s, n < CHUNK ? (int)n : CHUNK);
    }
    s->spu_busy = 0;
}

/* The state sceSdInit leaves: all volumes 0, every voice on a silent loop at 0x5000, the second core taking
 * the first's output. */
void spu_reset(Sim *s)
{
    static const u8 silence[16] = {7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7};
    memset(s->spu + 0x5000, 0, 32);
    memcpy(s->spu + 0x5000, silence, 16);
    for (int i = 0; i < 48; i++) {
        Voice *v = &s->voices[i];
        u32 starts = v->starts;
        memset(v, 0, sizeof *v);
        v->starts = starts;
        v->pitch = 0x3FFF;
        v->ssa = v->lsa = v->block = 0x5000;
        open_block(s, v);
    }
    for (int i = 0; i < 2; i++) {
        Core *c = &s->cores[i];
        memset(c, 0, sizeof *c);
        c->vmixl = c->vmixr = c->vmixel = c->vmixer = 0xFFFFFF;
        c->mmix = i ? 0xFFC : 0xFF0;
        c->attr = (u16)(0xC000 | i);
        c->avol[0] = c->avol[1] = i ? 0x7FFF : 0;
        c->eea = i ? 0x1FFFFF : 0x1DFFFF;
        c->esa = c->eea - 14;
        c->noise = 1;
        c->voice_done = 1;
    }
}
