/* SPDX-License-Identifier: MIT
 * libsd: the calls by which modules reach the SPU2. Names, ordinals and entry numbers are those of ps2sdk's
 * libsd-common.h; what the calls do to the chip follows the public descriptions of it. */
#include "iopsim.h"
#include <math.h>

enum { WRITE = 0, READ = 1, STOP = 2, WRITE_FROM = 3, LOOP = 0x10, IO_MODE = 8 };
#define BLOCK_BYTES 1024u                           /* 256 samples of the left side, then 256 of the right */
#define BLOCK_CLOCKS (256 * CLOCKS_PER_SAMPLE)

static u32 no_register(Sim *s, u32 entry)
{
    sim_fault(s, "libsd entry %04x, which names no register", entry & 0xFFFF);
    return 0;
}

/* ---- registers ---- */

static u16 *core_volume(Core *c, u32 reg)
{
    return reg >= 0x0B && reg <= 0x0C ? &c->evol[reg - 0x0B]
           : reg <= 0x0E              ? &c->avol[reg - 0x0D]
                                      : &c->bvol[reg - 0x0F];
}

static void set_param(Sim *s, u32 entry, u16 value)
{
    u32 reg = entry >> 8 & 255, core = entry & 1, voice = entry >> 1 & 31;
    trace_add(s, T_SET_PARAM, 2, entry & 0xFFFF, (u32)value);
    spu_sync(s);
    Core *c = &s->cores[core];
    if (reg <= 7) {
        if (voice >= 24) { no_register(s, entry); return; }
        Voice *v = &s->voices[core * 24 + voice];
        switch (reg) {
        case 0: case 1: spu_set_volume(&v->vol[reg], value); break;
        case 2: v->pitch = value & 0x3FFF; break;
        case 3: v->adsr1 = value; break;
        case 4: v->adsr2 = value; break;
        case 5: v->level = value & 0x7FFF; break;
        default: v->vol[reg - 6].now = (s16)value; break;
        }
    } else if (reg == 8) c->mmix = value;
    else if (reg <= 0x0A) spu_set_volume(&c->mvol[reg - 9], value);
    else if (reg <= 0x10) *core_volume(c, reg) = value;
    else if (reg <= 0x12) c->mvol[reg - 0x11].now = (s16)value;
    else no_register(s, entry);
}

static u32 get_param(Sim *s, u32 entry)
{
    u32 reg = entry >> 8 & 255, core = entry & 1, voice = entry >> 1 & 31;
    spu_sync(s);
    Core *c = &s->cores[core];
    if (reg <= 7) {
        if (voice >= 24) return no_register(s, entry);
        const Voice *v = &s->voices[core * 24 + voice];
        const u16 values[8] = {v->vol[0].raw, v->vol[1].raw, v->pitch,           v->adsr1,
                               v->adsr2,      (u16)v->level, (u16)v->vol[0].now, (u16)v->vol[1].now};
        return values[reg];
    }
    if (reg == 8) return c->mmix;
    if (reg <= 0x0A) return c->mvol[reg - 9].raw;
    if (reg <= 0x10) return *core_volume(c, reg);
    if (reg <= 0x12) return (u16)c->mvol[reg - 0x11].now;
    return no_register(s, entry);
}

static u32 *switch_of(Core *c, u32 entry)
{
    u32 *all[9] = {&c->pmon,  &c->non,    &c->kon,   &c->koff,  &c->endx,
                   &c->vmixl, &c->vmixel, &c->vmixr, &c->vmixer};
    u32 reg = (entry >> 8 & 255) - 0x13;
    return reg < 9 ? all[reg] : NULL;
}

static void set_switch(Sim *s, u32 entry, u32 value)
{
    int core = entry & 1;
    trace_add(s, T_SET_SWITCH, 2, entry & 0xFFFF, value);
    spu_sync(s);
    u32 *reg = switch_of(&s->cores[core], entry);
    if (!reg) { no_register(s, entry); return; }
    value &= 0xFFFFFF;
    if ((entry >> 8 & 255) == 0x17) { *reg = 0; return; }       /* any write clears the end flags */
    *reg = value;
    if ((entry >> 8 & 255) == 0x15) spu_key_on(s, core, value);
    if ((entry >> 8 & 255) == 0x16) spu_key_off(s, core, value);
}

static u32 get_switch(Sim *s, u32 entry)
{
    spu_sync(s);
    const u32 *reg = switch_of(&s->cores[entry & 1], entry);
    return reg ? *reg : no_register(s, entry);
}

/* Addresses are in bytes and lose their low 4 bits. */
static void set_addr(Sim *s, u32 entry, u32 value)
{
    u32 reg = entry >> 8 & 255, voice = entry >> 1 & 31;
    trace_add(s, T_SET_ADDR, 2, entry & 0xFFFF, value);
    spu_sync(s);
    Core *c = &s->cores[entry & 1];
    value &= SPU_RAM_SIZE - 16;
    if (reg == 0x1C) c->esa = value;
    else if (reg == 0x1D) c->eea = value | 0x1FFFF;
    else if (reg == 0x1E) c->tsa = value;
    else if (reg == 0x1F) c->irqa = value;
    else if ((reg == 0x20 || reg == 0x21) && voice < 24) {
        Voice *v = &s->voices[(entry & 1) * 24 + voice];
        if (reg == 0x20) v->ssa = value;
        else { v->lsa = value; v->lsa_fixed = 1; }
    } else if (reg == 0x22 && voice < 24) spu_set_nax(s, (int)((entry & 1) * 24 + voice), value);
    else no_register(s, entry);
}

static u32 get_addr(Sim *s, u32 entry)
{
    u32 reg = entry >> 8 & 255, voice = entry >> 1 & 31;
    spu_sync(s);
    const Core *c = &s->cores[entry & 1];
    if (reg == 0x1C) return c->esa;
    if (reg == 0x1D) return c->eea;
    if (reg == 0x1E) return c->tsa;
    if (reg == 0x1F) return c->irqa;
    if (reg < 0x20 || reg > 0x22 || voice >= 24) return no_register(s, entry);
    const Voice *v = &s->voices[(entry & 1) * 24 + voice];
    return reg == 0x20 ? v->ssa : reg == 0x21 ? v->lsa : spu_nax(v);
}

/* ---- the chip's interrupt: looked for every 32 samples while a core has it enabled ---- */

static u32 chip_enter(Sim *s, Irq *irq)
{
    irq->args[0] = s->irq_handler ? irq->a : 0;
    irq->args[1] = s->irq_handler_arg;
    return s->irq_handler ? s->irq_handler : s->irq_callback;
}

static void chip_watch(Sim *s, u32 a, u32 b)
{
    (void)a; (void)b;
    u32 bits = 0;
    spu_sync(s);
    for (int i = 0; i < 2; i++) {
        Core *c = &s->cores[i];
        if (!c->irq_flag) continue;
        c->irq_flag = 0;
        c->attr &= (u16)~0x40;
        bits |= 1u << i;
    }
    if (bits) irq_raise(s, chip_enter, NULL, bits, 0);
    if ((s->cores[0].attr | s->cores[1].attr) & 0x40)
        event_add(s, s->now + 32 * CLOCKS_PER_SAMPLE, chip_watch, 0, 0);
}

static void set_core_attr(Sim *s, u32 entry, u32 value)
{
    static const u8 shifts[3] = {7, 6, 14};
    Core *c = &s->cores[entry & 1];
    trace_add(s, T_CORE_ATTR, 2, entry & 0xFFFF, value & 0xFFFF);
    spu_sync(s);
    switch (entry & 0xFFFE) {
    case 2: case 4: case 6: {
        int shift = shifts[(entry & 0xE) / 2 - 1];
        c->attr = (u16)((c->attr & ~(1 << shift)) | (value & 1) << shift);
        if (shift == 6 && (value & 1)) {
            c->irq_flag = 0;
            event_cancel(s, chip_watch, 0);
            event_add(s, s->now + 32 * CLOCKS_PER_SAMPLE, chip_watch, 0, 0);
        }
        break;
    }
    case 8: c->attr = (u16)((c->attr & ~0x3F00) | (value & 0x3F) << 8); break;
    case 10: s->spdif_mode = (int)(value & 0xFFFF); break;
    default: no_register(s, entry);
    }
}

static u32 get_core_attr(Sim *s, u32 entry)
{
    const Core *c = &s->cores[entry & 1];
    switch (entry & 0xFFFE) {
    case 2: return c->attr >> 7 & 1;
    case 4: return c->attr >> 6 & 1;
    case 6: return c->attr >> 14 & 1;
    case 8: return c->attr >> 8 & 0x3F;
    case 10: return (u32)s->spdif_mode;
    default: return no_register(s, entry);
    }
}

static u32 sceSdSetParam(Sim *s, u32 *a) { set_param(s, a[0], (u16)a[1]); return 0; }
static u32 sceSdGetParam(Sim *s, u32 *a) { return get_param(s, a[0]); }
static u32 sceSdSetSwitch(Sim *s, u32 *a) { set_switch(s, a[0], a[1]); return 0; }
static u32 sceSdGetSwitch(Sim *s, u32 *a) { return get_switch(s, a[0]); }
static u32 sceSdSetAddr(Sim *s, u32 *a) { set_addr(s, a[0], a[1]); return 0; }
static u32 sceSdGetAddr(Sim *s, u32 *a) { return get_addr(s, a[0]); }
static u32 sceSdSetCoreAttr(Sim *s, u32 *a) { set_core_attr(s, a[0], a[1]); return 0; }
static u32 sceSdGetCoreAttr(Sim *s, u32 *a) { return get_core_attr(s, a[0]); }

/* ---- pitch ---- */

/* 0x8000 times 2 to the power of n of `steps` in an octave, rounded down. */
static u32 power(int n, int steps) { return (u32)(0x8000 * pow(2, (double)n / steps)); }

/* The pitch, of 0x1000 for the centre note, that is `fine` 128ths of a halftone from it: a power of 2 for the
 * halftone and one for the rest, multiplied and shifted to the octave. From two octaves up the pitch comes
 * down to the highest octave. With the two fine values together below -128 and no multiple of it the
 * console's function leaves its tables, and mostly returns 0. */
static u32 sceSdNote2Pitch(Sim *s, u32 *a)
{
    (void)s;
    s32 fine = (s16)a[3] + (s32)(u16)a[1];
    if (fine < -128 && fine % 128) return 0;
    s32 all = ((s16)a[2] - (s16)a[0]) * 128 + fine;
    s32 octave = all >= 0 ? all / 1536 : -((1535 - all) / 1536), rest = all - octave * 1536,
        shift = 2 - octave;
    s32 pitch = (s32)(power(rest / 128, 12) * power(rest % 128, 1536) >> 16);
    if (shift > 0) pitch = shift > 16 ? 0 : (pitch + (1 << (shift - 1))) >> shift;
    return (u16)pitch;
}

/* The note, in the high byte, and the 128ths of a halftone above it, always even, that make a pitch. */
static u32 sceSdPitch2Note(Sim *s, u32 *a)
{
    (void)s;
    u32 pitch = a[2] & 0xFFFF;
    if (pitch > 0x3FFF) pitch = 0x3FFF;
    int top = pitch ? 31 - __builtin_clz(pitch) : 0, note = 11, rest = 127;
    u32 v = pitch << (15 - top);
    while (note && v < power(note, 12)) note--;
    v = v * 0x8000 / power(note, 12);
    while (rest && v < power(rest, 1536)) rest--;
    s32 fine = (s32)(u16)a[1] + rest + 1;
    return (u16)((((s32)(u16)a[0] + note + (top - 12) * 12 + fine / 128) << 8) + (fine & 0x7E));
}

/* ---- transfers to and from the chip's memory ---- */

static u32 transfer_enter(Sim *s, Irq *irq)
{
    Core *c = &s->cores[irq->a];
    if (irq->b == 0) c->voice_busy = 0, c->voice_done = 1;
    if (c->handler) {
        irq->args[0] = irq->a;
        irq->args[1] = c->handler_arg;
        return c->handler;
    }
    return c->callback;
}

static void voice_transfer_over(Sim *s, u32 core, u32 b)
{
    (void)b;
    Core *c = &s->cores[core];
    spu_sync(s);
    u32 size = c->voice_size, whole = (size + 63) & ~63u, at = c->voice_spu;
    if (whole > IOP_RAM_SIZE - c->voice_iop) whole = size;
    if (whole > SPU_RAM_SIZE - at) whole = SPU_RAM_SIZE - at;
    if (c->voice_clears) memset(s->spu + at, 0, size);
    else if (c->voice_read) memcpy(s->ram + c->voice_iop, s->spu + at, whole);
    else {
        if (crc32_of(s->ram + c->voice_iop, size) != c->voice_crc)
            trace_add(s, T_RACE, 4, 0u, at, c->voice_iop, size);
        memcpy(s->spu + at, s->ram + c->voice_iop, whole);
        if (s->clear_filler) memset(s->spu + at + size, 0, whole - size);
    }
    trace_add(s, T_DMA_DONE, 2, core, 0u);
    irq_raise(s, transfer_enter, NULL, core, 0);
}

/* With crc_to_end a piece of a stream (as large as half a stream's buffer) counts up to the block that ends the voice:
 * nothing behind it is heard, and it is what other files have left in the buffer. */
static u32 heard(const u8 *p, u32 size)
{
    if (size == 0x1000 || size == 0x2000 || size == 0x4000)
        for (u32 i = 0; i < size; i += 16)
            if (p[i + 1] == 1 || p[i + 1] == 7 || (p[i + 1] == 3 && i + 16 < size && !(p[i + 17] & 4)))
                return i + 16;
    return size;
}

static u32 sceSdVoiceTrans(Sim *s, u32 *a)
{
    u32 core = a[0] & 1, mode = a[1] & 0xFFFF, spu = a[3] & (SPU_RAM_SIZE - 1), size = HARG(4);
    Core *c = &s->cores[core];
    int busy = c->voice_busy || c->block.active, back = (mode & 3) == READ;
    trace_add(s, T_VOICE_TRANS, 6, core, mode, spu, size, a[2], busy ? ~0u : size);
    u32 record = s->trace_count - 1, crc = 0;
    if (s->fault) return 0;
    if ((mode & 3) > READ) { sim_fault(s, "sceSdVoiceTrans with mode %x", mode); return 0; }
    if (busy) return (u32)-1;
    u8 *p = mem_range(s, a[2], size, back);
    if (!p || size > SPU_RAM_SIZE - spu) {
        sim_fault(s, "sceSdVoiceTrans of %u bytes at %x in the chip", size, spu);
        return 0;
    }
    if (!back) {
        crc = crc32_of(p, size);
        s->trace[record].crc = s->crc_to_end ? crc32_of(p, heard(p, size)) : crc;
    }
    c->tsa = spu;
    if (mode & IO_MODE) {
        spu_sync(s);
        if (back) { sim_fault(s, "sceSdVoiceTrans: reads without DMA are not simulated"); return 0; }
        memcpy(s->spu + spu, p, size);
        return 0;
    }
    c->voice_busy = 1;
    c->voice_done = 0;
    c->voice_read = back;
    c->voice_clears = 0;
    c->voice_iop = a[2] & 0x1FFFFFFF;
    c->voice_spu = spu;
    c->voice_size = size;
    c->voice_crc = crc;
    event_add(s, s->now + (u64)((size + 63) & ~63u) * CLOCKS_PER_SECOND / s->spu_rate + 1,
              voice_transfer_over, core, 0);
    return size;
}

static u32 sceSdVoiceTransStatus(Sim *s, u32 *a)
{
    const Core *c = &s->cores[a[0] & 1];
    if (c->voice_done) return 1;
    if (a[1] & 1) { host_retry(s); wait_busy(s); return 0; }
    poll_call(s);
    return (u32)c->voice_done;
}

/* ---- block transfers: samples played straight from the IOP's memory ---- */

static void block_fetch(Sim *s, u32 core, u32 first);

static u32 block_enter(Sim *s, Irq *irq)
{
    BlockTransfer *b = &s->cores[irq->a].block;
    if (irq->b == 2) {
        /* the last block has gone: the input goes quiet */
        b->active = 0;
        s->cores[irq->a].mmix &= 0xFF3F;
    } else if (b->active) {
        b->half ^= 1;
        b->pos = 0;
        b->armed = 1;
    }
    return transfer_enter(s, irq);
}

/* Takes the next 256 samples into the chip's input buffer, whose halves play in turn. */
static void block_fetch(Sim *s, u32 core, u32 first)
{
    BlockTransfer *b = &s->cores[core].block;
    spu_sync(s);
    if (!b->active) return;
    if (b->armed) {
        u32 from = b->base + b->size * (u32)b->half + b->pos, left = b->size - b->pos,
            n = left < BLOCK_BYTES ? left : BLOCK_BYTES;
        u32 place = first ? 0 : (u32)((s->samples - b->start) / 256) + 1;
        u8 *to = s->spu + 0x4000 + 0x800 * core + 0x200 * (place & 1), block[BLOCK_BYTES] = {0};
        const u8 *p = mem_range(s, from, n, 0);
        if (!p) return;
        memcpy(block, p, n);
        memcpy(to, block, 512);
        memcpy(to + 0x400, block + 512, 512);
        b->fetched = place + 1;
        b->pos += n;
        if (b->pos >= b->size) {
            b->armed = 0;
            irq_raise(s, block_enter, NULL, core, b->loop ? 1 : 2);
        }
    }
    if (!first && b->active) event_add(s, s->now + BLOCK_CLOCKS, block_fetch, core, 0);
}

static u32 block_position(const Core *c)
{
    const BlockTransfer *b = &c->block;
    u32 at = b->active ? (b->base + b->size * (u32)b->half + b->pos) & 0xFFFFFF : 0;
    return (u32)b->half << 24 | at;
}

static u32 sceSdBlockTrans(Sim *s, u32 *a)
{
    u32 core = a[0] & 1, mode = a[1] & 0xFFFF, size = a[3], result = 0, skip = 0;
    Core *c = &s->cores[core];
    BlockTransfer *b = &c->block;
    if ((mode & 3) == STOP) {
        result = block_position(c);
        trace_add(s, T_BLOCK_TRANS, 3, core, mode, 0u);
        b->active = 0;
        event_cancel(s, block_fetch, core);
        return result;
    }
    if ((mode & 3) == READ) {
        sim_fault(s, "sceSdBlockTrans: reading a core's output is not simulated");
        return 0;
    }
    if (mode & LOOP) size /= 2;
    size = (size + 63) & ~63u;
    if ((mode & 3) == WRITE_FROM) skip = HARG(4) ? HARG(4) - a[2] : 0;
    if (b->active || c->voice_busy || !size || skip > size * (mode & LOOP ? 2 : 1)) result = (u32)-1;
    trace_add(s, T_BLOCK_TRANS, 6, core, mode, a[3], skip, a[2], result);
    if (result || !mem_range(s, a[2], a[3], 0)) return result;
    *b = (BlockTransfer){
        .active = 1, .loop = !!(mode & LOOP), .armed = 1, .base = a[2] & 0x1FFFFFFF, .size = size};
    if (skip >= size && b->loop) { b->half = 1; skip -= size; }
    b->pos = (skip + BLOCK_BYTES - 1) & ~(BLOCK_BYTES - 1);
    b->start = s->now / CLOCKS_PER_SAMPLE;
    /* the first block plays at once, and the second waits in the other half of the buffer */
    block_fetch(s, core, 1);
    event_add(s, s->now, block_fetch, core, 0);
    return 0;
}

static u32 sceSdBlockTransStatus(Sim *s, u32 *a) { poll_call(s); return block_position(&s->cores[a[0] & 1]); }

static u32 swap_handler(Sim *s, u32 *slot, u32 value, u32 which, u32 core)
{
    u32 old = *slot;
    *slot = value;
    trace_add(s, T_HANDLER, 3, which, core, (u32)(value != 0));
    return old;
}
static u32 sceSdSetTransCallback(Sim *s, u32 *a)
{
    return swap_handler(s, &s->cores[a[0] & 1].callback, a[1], 1, a[0] & 1);
}
static u32 sceSdSetIRQCallback(Sim *s, u32 *a) { return swap_handler(s, &s->irq_callback, a[0], 2, 0); }
static u32 sceSdSetTransIntrHandler(Sim *s, u32 *a)
{
    s->cores[a[0] & 1].handler_arg = a[2];
    return swap_handler(s, &s->cores[a[0] & 1].handler, a[1], 3, a[0] & 1);
}
static u32 sceSdSetSpu2IntrHandler(Sim *s, u32 *a)
{
    s->irq_handler_arg = a[1];
    return swap_handler(s, &s->irq_handler, a[0], 4, 0);
}

static u32 sceSdStopTrans(Sim *s, u32 *a) { u32 b[4] = {a[0], STOP, 0, 0}; return sceSdBlockTrans(s, b); }

/* ---- reverb: settings are kept, none is made ---- */

/* The work areas' sizes in units of 16 bytes. */
static const u16 effect_sizes[10] = {1, 0x26C, 0x1F4, 0x484, 0x6FE, 0xADE, 0xF6C, 0x1804, 0x1804, 0x3C0};

static void clear_effect(Sim *s, u32 core, u32 mode)
{
    if (mode == 0) return;
    u32 end = s->cores[core].eea + 1, size = effect_sizes[mode] * 16u;
    spu_sync(s);
    memset(s->spu + end - size, 0, size);
}

static u32 sceSdSetEffectAttr(Sim *s, u32 *a)
{
    s32 attr[5];
    const u8 *p = mem_range(s, a[1], sizeof attr, 0);
    if (!p) return 0;
    memcpy(attr, p, sizeof attr);
    u32 core = a[0] & 1, mode = (u32)attr[1] & ~0x100u;
    Core *c = &s->cores[core];
    s32 depth_left = (s16)attr[2], depth_right = attr[2] >> 16;
    trace_add(s, T_EFFECT, 6, core, (u32)attr[1], (u32)depth_left, (u32)depth_right, (u32)attr[3],
              (u32)attr[4]);
    if (mode > 9) return (u32)-1;
    if ((attr[1] & 0x100) && (c->attr & 0x80)) clear_effect(s, core, (u32)c->effect[1] & 0xFF);
    const s32 kept[6] = {(s32)core, (s32)mode, depth_left, depth_right, attr[3], attr[4]};
    memcpy(c->effect, kept, sizeof kept);
    c->evol[0] = (u16)depth_left;
    c->evol[1] = (u16)depth_right;
    c->esa = (c->eea + 1 - effect_sizes[mode] * 16u) & (SPU_RAM_SIZE - 1);
    if (attr[1] & 0x100) clear_effect(s, core, mode);
    return 0;
}

static u32 sceSdGetEffectAttr(Sim *s, u32 *a)
{
    const s32 *e = s->cores[a[0] & 1].effect;
    mem_write32(s, a[1], (u32)e[0]);
    mem_write32(s, a[1] + 4, (u32)e[1]);
    mem_write16(s, a[1] + 8, (u32)e[2]);
    mem_write16(s, a[1] + 10, (u32)e[3]);
    mem_write32(s, a[1] + 12, (u32)e[4]);
    mem_write32(s, a[1] + 16, (u32)e[5]);
    return 0;
}

static u32 sceSdClearEffectWorkArea(Sim *s, u32 *a)
{
    trace_add(s, T_CLEAR_EFFECT, 3, a[0], a[1], a[2]);
    if (a[2] > 9) return (u32)-1;
    clear_effect(s, a[0] & 1, a[2]);
    return 0;
}

/* The same as a transfer that goes on by itself and whose end sceSdVoiceTransStatus tells. */
static u32 sceSdCleanEffectWorkArea(Sim *s, u32 *a)
{
    trace_add(s, T_CLEAN_EFFECT, 3, a[0], a[1], a[2]);
    if (a[2] > 9) return (u32)-1;
    if (a[2] == 0) return 0;
    u32 size = effect_sizes[a[2]] * 16u, channel = a[1] & 1;
    Core *c = &s->cores[channel];
    if (c->voice_busy || c->block.active) return (u32)-1;
    c->voice_busy = c->voice_clears = 1;
    c->voice_done = c->voice_read = 0;
    c->voice_spu = s->cores[a[0] & 1].eea + 1 - size;
    c->voice_size = size;
    event_add(s, s->now + (u64)size * CLOCKS_PER_SECOND / s->spu_rate + 1, voice_transfer_over, channel, 0);
    return 0;
}

/* ---- the rest ---- */

static u32 sceSdInit(Sim *s, u32 *a)
{
    trace_add(s, T_SD_INIT, 1, a[0]);
    spu_sync(s);
    for (u32 i = 0; i < 2; i++) { event_cancel(s, block_fetch, i); event_cancel(s, voice_transfer_over, i); }
    s->irq_callback = s->irq_handler = s->irq_handler_arg = 0;
    spu_reset(s);
    return 0;
}

static u32 sceSdQuit(Sim *s, u32 *a)
{
    (void)a;
    for (u32 i = 0; i < 2; i++) {
        u32 b[4] = {i, STOP};
        sceSdBlockTrans(s, b);
    }
    return 0;
}

/* A list of calls: func, entry (16 bits each) and value. */
static u32 sceSdProcBatch(Sim *s, u32 *a)
{
    for (u32 i = 0; i < a[2]; i++) {
        u32 head = mem_read32(s, a[0] + 8 * i), value = mem_read32(s, a[0] + 8 * i + 4), entry = head >> 16,
            result = 0;
        switch (head & 0xFFFF) {
        case 1: set_param(s, entry, (u16)value); break;
        case 2: set_switch(s, entry, value); break;
        case 3: set_addr(s, entry, value); break;
        case 4: set_core_attr(s, entry, value); break;
        case 5: mem_write32(s, value, entry); break;
        case 0x11: result = get_param(s, entry); break;
        case 0x12: result = get_switch(s, entry); break;
        case 0x13: result = get_addr(s, entry); break;
        case 0x14: result = get_core_attr(s, entry); break;
        case 6: case 7: sim_fault(s, "sceSdProcBatch: function %u is not simulated", head & 0xFFFF); return 0;
        default: return (u32)-1 - i;
        }
        if (a[1]) mem_write32(s, a[1] + 4 * i, result);
        if (s->fault) return 0;
    }
    return a[2];
}

void libsd_init(Sim *s)
{
    static const HostEntry table[] = {
#define E(ordinal, name) {"libsd", ordinal, #name, name}
        E(2, sceSdQuit),
        E(4, sceSdInit),
        E(5, sceSdSetParam),
        E(6, sceSdGetParam),
        E(7, sceSdSetSwitch),
        E(8, sceSdGetSwitch),
        E(9, sceSdSetAddr),
        E(10, sceSdGetAddr),
        E(11, sceSdSetCoreAttr),
        E(12, sceSdGetCoreAttr),
        E(13, sceSdNote2Pitch),
        E(14, sceSdPitch2Note),
        E(15, sceSdProcBatch),
        E(17, sceSdVoiceTrans),
        E(18, sceSdBlockTrans),
        E(19, sceSdVoiceTransStatus),
        E(20, sceSdBlockTransStatus),
        E(21, sceSdSetTransCallback),
        E(22, sceSdSetIRQCallback),
        E(23, sceSdSetEffectAttr),
        E(24, sceSdGetEffectAttr),
        E(25, sceSdClearEffectWorkArea),
        E(26, sceSdSetTransIntrHandler),
        E(27, sceSdSetSpu2IntrHandler),
        E(30, sceSdStopTrans),
        E(31, sceSdCleanEffectWorkArea),
#undef E
    };
    for (size_t i = 0; i < sizeof table / sizeof *table; i++)
        host_add(s, table[i].lib, table[i].ordinal, table[i].name, table[i].fn);
}
