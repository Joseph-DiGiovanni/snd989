/* SPDX-License-Identifier: MIT
 * The MIPS I processor. */
#include "iopsim.h"

/* Whether the instruction reads register `n`. */
static int reads(u32 ins, u32 n)
{
    u32 op = ins >> 26, rs = ins >> 21 & 31, rt = ins >> 16 & 31, fn = ins & 63;
    switch (op) {
    case 0:
        if (fn == 0 || fn == 2 || fn == 3) return rt == n;          /* shifts by a constant */
        if (fn == 8 || fn == 9 || fn == 0x11 || fn == 0x13) return rs == n;
        if (fn == 0x10 || fn == 0x12 || fn == 12 || fn == 13) return 0;
        return rs == n || rt == n;
    case 2: case 3: case 15: return 0;
    case 1: case 6: case 7: return rs == n;
    case 4: case 5: case 0x28: case 0x29: case 0x2A: case 0x2B: case 0x2E: return rs == n || rt == n;
    case 0x10: return (rs & 4) && rt == n;
    default: return rs == n;    /* lwl and lwr merge with a load still under way */
    }
}

/* Runs the host function at `pc`, or goes on after a guest function the simulator had called. */
static void run_host(Sim *s, Context *c, u32 index, int strict)
{
    Regs *g = &c->regs;
    if (index == 0) {
        if (c->depth) {
            Frame f = c->frames[--c->depth];
            g->pc = f.ra;
            g->npc = f.ra + 4;
            g->r[29] = f.sp;
            if (f.fn) f.fn(s, g->r[2], f.a, f.b);
        } else if (c != &s->intr) {
            thread_exit(s, s->current);
        }
        if (c == &s->intr && c->depth == 0) {
            s->in_intr = 0;
            s->leave = 1;
        }
        return;
    }
    if (index >= (u32)s->host_count || !s->host[index].fn) {
        sim_fault(s, "call of host function %u, which does not exist", index);
        return;
    }
    u32 back = g->r[31];
    int depth = c->depth;
    s->host_call = HOST_BASE + index * 8;
    g->pc = back;
    g->npc = back + 4;
    if (++c->quiet_calls > 20000) time_step(s, s->poll_step);
    if (s->tick_after && c != &s->intr && !--s->tick_after) time_step(s, CLOCKS_PER_SECOND / 240);
    u32 v0 = s->host[index].fn(s, &g->r[4]);
    if (g->pc == s->host_call) return;      /* to be tried again */
    if (c->depth == depth) g->r[2] = v0;
    if (strict && g->pc == back && c->depth == depth) {
        /* what a called function may change, it does */
        static const u8 temporaries[] = {1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 24, 25};
        for (u32 i = 0; i < sizeof temporaries; i++) g->r[temporaries[i]] = 0xDEAD0000 + temporaries[i];
        g->hi = g->lo = 0xDEAD0020;
    }
}

#define FAULT(...) do { c->regs.pc = at; sim_fault(s, __VA_ARGS__); goto out; } while (0)
#define ADDR (r[rs] + (u32)(s32)(s16)ins)
/* A pointer to the memory an instruction uses; the slow way checks and reports. */
#define MEM(var, address, bytes, write) \
    u32 ea = (address); u8 *var; \
    if (ea - low < IOP_RAM_SIZE - low && !(ea & (bytes - 1))) { \
        var = ram + ea; \
    } else { \
        c->regs.pc = at; \
        if (ea & (bytes - 1)) FAULT("unaligned access of %d bytes at %08x", bytes, ea); \
        var = mem_range(s, ea, bytes, write); \
        if (!var) goto out; \
    }
#define LOADED(n) do { if (strict) pending = (n); } while (0)
#define BRANCH(cond)                                                                                         \
    do {                                                                                                     \
        if (cond) { npc = at + 4 + ((u32)(s32)(s16)ins << 2); }                                              \
        if (strict) slot = 2;                                                                                \
    } while (0)
#define HILO_WRITE()                                                                                         \
    do {                                                                                                     \
        if (strict && hilo) FAULT("HI/LO written less than two instructions after a read");                  \
    } while (0)

static inline __attribute__((always_inline)) void run(Sim *s, Context *c, const int strict, const int hooked)
{
    u32 *r = c->regs.r;
    u8 *ram = s->ram;
    const u32 low = s->low_memory;
    u32 pc = c->regs.pc, npc = c->regs.npc;
    u64 count = 0;
    u32 pending = 0, hilo = 0, slot = 0; /* strict: a load under way, instructions since mfhi, a delay slot */
    Regs seen = {0};
    u32 seen_pc = 1;
    int stored = 0;

    for (;;) {
        if ((++count & 4095) == 0) {
            if (s->instructions + count - s->guard_start > s->guard) {
                c->regs.pc = pc;
                sim_fault(s, "%llu instructions without waiting", (unsigned long long)s->guard);
                goto out;
            }
            seen = c->regs;
            seen_pc = pc;
            seen.npc = npc;
            stored = 0;
        } else if (pc == seen_pc && !stored && npc == seen.npc && !memcmp(r, seen.r, sizeof seen.r)
                   && c->regs.hi == seen.hi && c->regs.lo == seen.lo) {
            /* The same state again and nothing written: only an interrupt can end this loop. */
            c->regs.pc = pc;
            c->regs.npc = npc;
            wait_busy(s);
            goto done;
        }
        u32 at = pc;
        if (hooked && s->tick_at && c != &s->intr && !--s->tick_at) {
            c->regs.pc = pc;
            c->regs.npc = npc;
            time_step(s, CLOCKS_PER_SECOND / 240);
            goto done;
        }
        if (at >= IOP_RAM_SIZE || (at & 3)) {
            u32 physical = at & 0x1FFFFFFF;
            if (physical >= HOST_BASE && physical < HOST_BASE + MAX_HOST * 8 && !(at & 7)) {
                run_host(s, c, (physical - HOST_BASE) / 8, strict);
                if (s->leave) goto done;
                pc = c->regs.pc;
                npc = c->regs.npc;
                seen_pc = 1;
                pending = hilo = slot = 0;
                continue;
            }
            if ((at & 3) || physical >= IOP_RAM_SIZE || (at >> 29 != 0 && at >> 29 != 4 && at >> 29 != 5))
                FAULT("jump to %08x", at);
            at = physical;
        }
        if (at < low) FAULT("jump to %08x", at);
        if (hooked && s->reached) s->reached[at >> 7] |= 1u << (at >> 2 & 31);
        if (hooked && s->hooks && (s->hooks[at >> 7] >> (at >> 2 & 31) & 1))
            trace_add(s, T_HOOK, 6, at, r[4], r[5], r[6], r[7], r[31]);
        u32 ins;
        memcpy(&ins, ram + at, 4);
        at = pc;
        pc = npc;
        npc = pc + 4;
        u32 rs = ins >> 21 & 31, rt = ins >> 16 & 31, rd = ins >> 11 & 31;
        if (strict) {
            if (pending && reads(ins, pending))
                FAULT("register %u read in the delay slot of its load", pending);
            pending = 0;
            if (hilo) hilo--;
            if (slot && --slot && (ins >> 26 == 1 || (ins >> 26 >= 2 && ins >> 26 <= 7)
                                   || (ins >> 26 == 0 && ((ins & 63) == 8 || (ins & 63) == 9))))
                FAULT("jump in the delay slot of a jump");
        }
        switch (ins >> 26) {
        case 0:
            switch (ins & 63) {
            case 0x00: r[rd] = r[rt] << (ins >> 6 & 31); break;
            case 0x02: r[rd] = r[rt] >> (ins >> 6 & 31); break;
            case 0x03: r[rd] = (u32)(S(r[rt]) >> (ins >> 6 & 31)); break;
            case 0x04: r[rd] = r[rt] << (r[rs] & 31); break;
            case 0x06: r[rd] = r[rt] >> (r[rs] & 31); break;
            case 0x07: r[rd] = (u32)(S(r[rt]) >> (r[rs] & 31)); break;
            case 0x08: npc = r[rs]; if (strict) slot = 2; break;
            case 0x09: { u32 to = r[rs]; r[rd] = at + 8; npc = to; if (strict) slot = 2; break; }
            case 0x0C: FAULT("syscall %u", ins >> 6 & 0xFFFFF);
            case 0x0D:
                FAULT("break %u%s", ins >> 16 & 1023, (ins >> 16 & 1023) == 7 ? " (division by zero)" : "");
            case 0x10: r[rd] = c->regs.hi; if (strict) hilo = 3; break;
            case 0x11: HILO_WRITE(); c->regs.hi = r[rs]; break;
            case 0x12: r[rd] = c->regs.lo; if (strict) hilo = 3; break;
            case 0x13: HILO_WRITE(); c->regs.lo = r[rs]; break;
            case 0x18: {
                HILO_WRITE();
                s64 p = (s64)S(r[rs]) * S(r[rt]);
                c->regs.lo = (u32)p;
                c->regs.hi = (u32)((u64)p >> 32);
                break;
            }
            case 0x19: {
                HILO_WRITE();
                u64 p = (u64)r[rs] * r[rt];
                c->regs.lo = (u32)p;
                c->regs.hi = (u32)(p >> 32);
                break;
            }
            case 0x1A: {
                HILO_WRITE();
                s32 n = S(r[rs]), d = S(r[rt]);
                if (d == 0) { c->regs.lo = n < 0 ? 1 : ~0u; c->regs.hi = (u32)n; }
                else if (d == -1) { c->regs.lo = 0u - (u32)n; c->regs.hi = 0; }
                else { c->regs.lo = (u32)(n / d); c->regs.hi = (u32)(n % d); }
                break;
            }
            case 0x1B:
                HILO_WRITE();
                if (r[rt] == 0) { c->regs.lo = ~0u; c->regs.hi = r[rs]; }
                else { u32 n = r[rs], d = r[rt]; c->regs.lo = n / d; c->regs.hi = n % d; }
                break;
            case 0x20: {
                s32 v;
                if (__builtin_add_overflow(S(r[rs]), S(r[rt]), &v)) FAULT("overflow");
                r[rd] = (u32)v;
                break;
            }
            case 0x21: r[rd] = r[rs] + r[rt]; break;
            case 0x22: {
                s32 v;
                if (__builtin_sub_overflow(S(r[rs]), S(r[rt]), &v)) FAULT("overflow");
                r[rd] = (u32)v;
                break;
            }
            case 0x23: r[rd] = r[rs] - r[rt]; break;
            case 0x24: r[rd] = r[rs] & r[rt]; break;
            case 0x25: r[rd] = r[rs] | r[rt]; break;
            case 0x26: r[rd] = r[rs] ^ r[rt]; break;
            case 0x27: r[rd] = ~(r[rs] | r[rt]); break;
            case 0x2A: r[rd] = S(r[rs]) < S(r[rt]); break;
            case 0x2B: r[rd] = r[rs] < r[rt]; break;
            default: FAULT("instruction %08x is not of MIPS I", ins);
            }
            break;
        case 0x01: {
            int taken = rt & 1 ? S(r[rs]) >= 0 : S(r[rs]) < 0;
            if (rt & ~0x11u) FAULT("instruction %08x is not of MIPS I", ins);
            if (rt & 0x10) r[31] = at + 8;
            BRANCH(taken);
            break;
        }
        case 0x02: npc = (pc & 0xF0000000) | (ins & 0x3FFFFFF) << 2; if (strict) slot = 2; break;
        case 0x03:
            r[31] = at + 8;
            npc = (pc & 0xF0000000) | (ins & 0x3FFFFFF) << 2;
            if (strict) slot = 2;
            break;
        case 0x04: BRANCH(r[rs] == r[rt]); break;
        case 0x05: BRANCH(r[rs] != r[rt]); break;
        case 0x06: BRANCH(S(r[rs]) <= 0); break;
        case 0x07: BRANCH(S(r[rs]) > 0); break;
        case 0x08: {
            s32 v;
            if (__builtin_add_overflow(S(r[rs]), (s32)(s16)ins, &v)) FAULT("overflow");
            r[rt] = (u32)v;
            break;
        }
        case 0x09: r[rt] = r[rs] + (u32)(s32)(s16)ins; break;
        case 0x0A: r[rt] = S(r[rs]) < (s32)(s16)ins; break;
        case 0x0B: r[rt] = r[rs] < (u32)(s32)(s16)ins; break;
        case 0x0C: r[rt] = r[rs] & (ins & 0xFFFF); break;
        case 0x0D: r[rt] = r[rs] | (ins & 0xFFFF); break;
        case 0x0E: r[rt] = r[rs] ^ (ins & 0xFFFF); break;
        case 0x0F: r[rt] = ins << 16; break;
        case 0x10:
            /* the status and processor registers, read only */
            if (rs != 0 || (rd != 12 && rd != 15)) FAULT("coprocessor instruction %08x", ins);
            r[rt] = rd == 15 ? 0x1F : (u32)(c->intr_on ? 0x401 : 0x400);
            LOADED(rt);
            break;
        case 0x20: { MEM(p, ADDR, 1, 0) r[rt] = (u32)(s32)(s8)*p; LOADED(rt); break; }
        case 0x21: { MEM(p, ADDR, 2, 0) s16 v; memcpy(&v, p, 2); r[rt] = (u32)(s32)v; LOADED(rt); break; }
        case 0x23: { MEM(p, ADDR, 4, 0) memcpy(&r[rt], p, 4); LOADED(rt); break; }
        case 0x24: { MEM(p, ADDR, 1, 0) r[rt] = *p; LOADED(rt); break; }
        case 0x25: { MEM(p, ADDR, 2, 0) u16 v; memcpy(&v, p, 2); r[rt] = v; LOADED(rt); break; }
        case 0x22: {
            u32 a = ADDR, shift = (a & 3) * 8, v;
            MEM(p, a & ~3u, 4, 0)
            memcpy(&v, p, 4);
            r[rt] = (r[rt] & (0x00FFFFFFu >> shift)) | v << (24 - shift);
            LOADED(rt);
            break;
        }
        case 0x26: {
            u32 a = ADDR, shift = (a & 3) * 8, v;
            MEM(p, a & ~3u, 4, 0)
            memcpy(&v, p, 4);
            r[rt] = (r[rt] & ~(0xFFFFFFFFu >> shift)) | v >> shift;
            LOADED(rt);
            break;
        }
        case 0x28: { MEM(p, ADDR, 1, 1) *p = (u8)r[rt]; stored = 1; break; }
        case 0x29: { MEM(p, ADDR, 2, 1) memcpy(p, &r[rt], 2); stored = 1; break; }
        case 0x2B: { MEM(p, ADDR, 4, 1) memcpy(p, &r[rt], 4); stored = 1; break; }
        case 0x2A: {
            u32 a = ADDR, shift = (a & 3) * 8, v;
            MEM(p, a & ~3u, 4, 1)
            memcpy(&v, p, 4);
            v = (v & ~(0xFFFFFFFFu >> (24 - shift))) | r[rt] >> (24 - shift);
            memcpy(p, &v, 4);
            stored = 1;
            break;
        }
        case 0x2E: {
            u32 a = ADDR, shift = (a & 3) * 8, v;
            MEM(p, a & ~3u, 4, 1)
            memcpy(&v, p, 4);
            v = (v & ~(0xFFFFFFFFu << shift)) | r[rt] << shift;
            memcpy(p, &v, 4);
            stored = 1;
            break;
        }
        default: FAULT("instruction %08x is not of MIPS I", ins);
        }
        r[0] = 0;
    }
out:
    /* a fault: the state stays at the instruction */
done:
    s->instructions += count;
}

void cpu_run(Sim *s, Context *c)
{
    s->leave = 0;
    if (s->hooks || s->reached || s->tick_at) {
        if (s->strict) run(s, c, 1, 1); else run(s, c, 0, 1);
    } else {
        if (s->strict) run(s, c, 1, 0); else run(s, c, 0, 0);
    }
}
