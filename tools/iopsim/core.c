/* SPDX-License-Identifier: MIT
 * The simulator's frame: memory, time, events, interrupts, the trace, the module loader and the interface
 * that iopsim.py calls. */
#include "iopsim.h"
#include <stdarg.h>

#define API __attribute__((visibility("default")))

/* ---- faults and memory ---- */

void sim_fault(Sim *s, const char *format, ...)
{
    if (s->fault) return;
    Context *c = context_now(s);
    char *p = s->message, *end = s->message + sizeof s->message;
    va_list args;
    va_start(args, format);
    p += vsnprintf(p, (size_t)(end - p), format, args);
    va_end(args);
    s->fault = s->leave = 1;
    if (!c || p >= end) return;
    const u32 *r = c->regs.r;
    u32 pc = c->regs.pc, physical = pc & 0x1FFFFFFF;
    p += snprintf(p, (size_t)(end - p), "\n  at pc %08x", pc);
    for (int i = 0; i < s->module_count && p < end; i++) {
        Module *m = &s->modules[i];
        if (physical - m->base < m->size)
            p += snprintf(p, (size_t)(end - p), " (%s+0x%x)", m->name, physical - m->base);
        else if (physical >= HOST_BASE && r[31] - m->base < m->size)
            p += snprintf(p, (size_t)(end - p), " (called from %s+0x%x)", m->name, r[31] - m->base);
    }
    if (p < end)
        p += snprintf(p, (size_t)(end - p), ", %s, time %.6f s, tick %u, hi %08x lo %08x",
                      c == &s->intr ? "interrupt" : "thread", (double)s->now / CLOCKS_PER_SECOND, s->tick,
                      c->regs.hi, c->regs.lo);
    static const char names[] = "zeroat  v0  v1  a0  a1  a2  a3  t0  t1  t2  t3  t4  t5  t6  t7  "
                                "s0  s1  s2  s3  s4  s5  s6  s7  t8  t9  k0  k1  gp  sp  fp  ra  ";
    for (int i = 0; i < 32 && p < end; i++)
        p += snprintf(p, (size_t)(end - p), "%s%.4s %08x", i % 8 ? "  " : "\n  ", names + 4 * i, r[i]);
}

u8 *mem_range(Sim *s, u32 addr, u32 size, int write)
{
    u32 physical = addr & 0x1FFFFFFF, segment = addr >> 29;
    if ((segment != 0 && segment != 4 && segment != 5) || physical >= IOP_RAM_SIZE ||
        size > IOP_RAM_SIZE - physical) {
        sim_fault(s, "%s of %u bytes at %08x, outside the memory", write ? "write" : "read", size, addr);
        return NULL;
    }
    if (physical < s->low_memory && size) {
        if (s->strict) {
            sim_fault(s, "%s of %u bytes at %08x, in the kernel's low memory", write ? "write" : "read", size,
                      addr);
            return NULL;
        }
        Context *c = context_now(s);
        trace_add(s, T_LOW_MEMORY, 4, addr, size, (u32)write, c ? c->regs.pc : 0);
    }
    return s->ram + physical;
}

u32 mem_read32(Sim *s, u32 addr)
{
    u32 v = 0;
    u8 *p = mem_range(s, addr, 4, 0);
    if (p) memcpy(&v, p, 4);
    return v;
}

void mem_write32(Sim *s, u32 addr, u32 value)
{
    u8 *p = mem_range(s, addr, 4, 1);
    if (p) memcpy(p, &value, 4);
}

void mem_write16(Sim *s, u32 addr, u32 value)
{
    u8 *p = mem_range(s, addr, 2, 1);
    if (p) memcpy(p, &value, 2);
}

/* Copies a string out of guest memory; returns its length, or -1 after a fault. */
int mem_string(Sim *s, u32 addr, char *out, int room)
{
    for (int n = 0;; n++) {
        const u8 *p = mem_range(s, addr + (u32)n, 1, 0);
        if (!p) { out[0] = 0; return -1; }
        out[n < room - 1 ? n : room - 1] = n < room - 1 ? (char)*p : 0;
        if (!*p) return n;
    }
}

u32 crc32_of(const u8 *p, u32 size)
{
    static u32 table[256];
    if (!table[1])
        for (u32 i = 0; i < 256; i++) {
            u32 c = i;
            for (int k = 0; k < 8; k++) c = c >> 1 ^ (c & 1 ? 0xEDB88320u : 0);
            table[i] = c;
        }
    u32 c = ~0u;
    while (size--) c = c >> 8 ^ table[(c ^ *p++) & 255];
    return ~c;
}

/* ---- trace ---- */

Record *trace_add(Sim *s, int kind, int n, ...)
{
    spu_sync(s);        /* what the chip did before comes first */
    if (s->trace_count == s->trace_room) {
        s->trace_room = s->trace_room ? s->trace_room * 2 : 4096;
        s->trace = realloc(s->trace, s->trace_room * sizeof *s->trace);
        if (!s->trace) abort();
    }
    Record *r = &s->trace[s->trace_count++];
    memset(r, 0, sizeof *r);
    r->time = s->now;
    r->tick = s->tick;
    r->kind = (u16)kind;
    r->context = s->in_event || !context_now(s) ? -1 : s->in_intr ? 0 : (s16)thread_id(s, s->current);
    va_list args;
    va_start(args, n);
    for (int i = 0; i < n; i++) r->a[i] = va_arg(args, u32);
    va_end(args);
    return r;
}

void trace_data(Sim *s, Record *r, const void *data, u32 size)
{
    while (s->data_count + size > s->data_room) {
        s->data_room = s->data_room ? s->data_room * 2 : 65536;
        s->data = realloc(s->data, s->data_room);
        if (!s->data) abort();
    }
    if (size) memcpy(s->data + s->data_count, data, size);
    r->crc = crc32_of(data, size);
    r->data = s->data_count;
    r->size = size;
    s->data_count += size;
}

/* ---- time ---- */

void event_add(Sim *s, u64 time, EventFn fn, u32 a, u32 b)
{
    if (s->event_count == MAX_EVENTS) { sim_fault(s, "too many events"); return; }
    s->events[s->event_count++] = (Event){time < s->now ? s->now : time, s->event_seq++, fn, a, b};
}

void event_cancel(Sim *s, EventFn fn, u32 a)
{
    for (int i = 0; i < s->event_count;)
        if (s->events[i].fn == fn && s->events[i].a == a) s->events[i] = s->events[--s->event_count];
        else i++;
}

static int event_first(const Sim *s)
{
    int best = -1;
    for (int i = 0; i < s->event_count; i++)
        if (best < 0 || s->events[i].time < s->events[best].time ||
            (s->events[i].time == s->events[best].time && s->events[i].seq < s->events[best].seq))
            best = i;
    return best;
}

u64 event_next(const Sim *s)
{
    int i = event_first(s);
    return i < 0 ? NEVER : s->events[i].time;
}

static void time_set(Sim *s, u64 time)
{
    if (time > s->now) {
        s->now = time;
        s->guard_start = s->instructions;
    }
}

void time_step(Sim *s, u64 step)
{
    time_set(s, s->now + step);
    s->leave = 1;
}

void poll_call(Sim *s)
{
    context_now(s)->quiet_calls = 0;
    time_step(s, s->poll_step);
}

/* The running code can only go on after something outside it happens: moves on to the next event, or to the
 * end of the run, after which the host may do something. */
void wait_busy(Sim *s)
{
    u64 next = event_next(s);
    const Context *c = context_now(s);
    s->leave = 1;
    if (s->irq_count && c->intr_on) return;
    if (next == NEVER && !c->intr_on) sim_fault(s, "a wait that nothing can end, with interrupts off");
    else time_set(s, next <= s->limit || !c->intr_on ? next : s->limit + 1);
}

void irq_raise(Sim *s, u32 (*enter)(Sim *, Irq *), ReturnFn leave, u32 a, u32 b)
{
    if (s->irq_count == MAX_IRQS) { sim_fault(s, "too many interrupts waiting"); return; }
    s->irqs[(s->irq_head + s->irq_count++) % MAX_IRQS] = (Irq){enter, leave, a, b, {0}};
    s->leave = 1;
}

static void irq_take(Sim *s)
{
    Irq irq = s->irqs[s->irq_head];
    s->irq_head = (s->irq_head + 1) % MAX_IRQS;
    s->irq_count--;
    memset(&s->intr, 0, sizeof s->intr);
    s->intr.regs.r[28] = s->gp;
    s->intr.regs.r[29] = s->intr_stack;
    s->in_intr = 1;
    u32 handler = irq.enter ? irq.enter(s, &irq) : 0;
    if (handler) guest_call(s, &s->intr, handler, irq.args, 4, irq.leave, irq.a, irq.b);
    else s->in_intr = 0;
}

/* ---- calls ---- */

Context *context_now(Sim *s) { return s->in_intr ? &s->intr : s->current ? &s->current->ctx : NULL; }

/* Has the context call a guest function; done runs when it returns, with the registers already back. */
void guest_call(Sim *s, Context *c, u32 fn, const u32 *args, int nargs, ReturnFn done, u32 a, u32 b)
{
    if (c->depth == MAX_FRAMES) { sim_fault(s, "calls nested too deeply"); return; }
    Regs *g = &c->regs;
    c->frames[c->depth++] = (Frame){done, a, b, g->pc, g->r[29]};
    g->r[29] = (g->r[29] - 16 - (nargs > 4 ? 4 * (u32)(nargs - 4) : 0)) & ~7u;
    for (int i = 0; i < nargs; i++) {
        if (i < 4) g->r[4 + i] = args[i];
        else mem_write32(s, g->r[29] + 4 * (u32)i, args[i]);
    }
    g->pc = fn;
    g->npc = fn + 4;
    g->r[31] = HOST_RETURN;
}

u32 host_arg(Sim *s, const u32 *a, int n)
{
    return n < 4 ? a[n] : mem_read32(s, context_now(s)->regs.r[29] + 4 * (u32)n);
}

void host_retry(Sim *s)
{
    Regs *g = &context_now(s)->regs;
    g->pc = s->host_call;
    g->npc = g->pc + 4;
}

u32 host_add(Sim *s, const char *lib, int ordinal, const char *name, HostFn fn)
{
    if (s->host_count == MAX_HOST) { sim_fault(s, "too many host functions"); return 0; }
    s->host[s->host_count] = (HostEntry){lib, ordinal, name, fn};
    return HOST_BASE + 8 * (u32)s->host_count++;
}

u32 host_find(Sim *s, const char *lib, int ordinal)
{
    for (int i = 1; i < s->host_count; i++)
        if (s->host[i].ordinal == ordinal && !strcmp(s->host[i].lib, lib)) return HOST_BASE + 8 * (u32)i;
    return 0;
}

/* A library a module has registered comes before the simulator's own. */
u32 import_find(Sim *s, const char *lib, int ordinal)
{
    for (int i = s->library_count - 1; i >= 0; i--)
        if (!strcmp(s->libraries[i].name, lib) && ordinal < s->libraries[i].count)
            return s->libraries[i].functions[ordinal];
    return host_find(s, lib, ordinal);
}

static u32 host_unknown(Sim *s, u32 *a)
{
    (void)a;
    const HostEntry *e = &s->host[(s->host_call - HOST_BASE) / 8];
    sim_fault(s, "call of %s ordinal %d, which the simulator does not have", e->lib, e->ordinal);
    return 0;
}

static u32 host_callback(Sim *s, u32 *a)
{
    const HostEntry *e = &s->host[(s->host_call - HOST_BASE) / 8];
    trace_add(s, T_CALLBACK, 1 + (e->ordinal >> 16), (u32)e->ordinal & 0xFFFF, a[0], a[1], a[2], a[3]);
    return (u32)(uintptr_t)e->name;
}

/* ---- the loop ---- */

static Thread *thread_best(Sim *s)
{
    Thread *best = NULL;
    for (int i = 0; i < MAX_THREADS; i++) {
        Thread *t = &s->threads[i];
        if (t->used && t->status == THS_READY &&
            (!best || t->priority < best->priority ||
             (t->priority == best->priority && t->order < best->order)))
            best = t;
    }
    return best;
}

/* Runs until time `until`. Returns 0 then, 1 when a call or thread the host waits for has ended, -1 at a
 * fault. */
API int iopsim_run(Sim *s, u64 until)
{
    s->guard_start = s->instructions;
    s->limit = until;
    s->stop = 0;
    while (!s->fault && !s->stop) {
        int i = event_first(s);
        if (i >= 0 && s->events[i].time <= s->now) {
            Event e = s->events[i];
            s->events[i] = s->events[--s->event_count];
            s->in_event = 1;
            e.fn(s, e.a, e.b);
            s->in_event = 0;
            continue;
        }
        if (s->now > until) break;
        if (s->in_intr) {
            cpu_run(s, &s->intr);
            continue;
        }
        Thread *t = s->current;
        if (t && t->status != THS_RUN) t = s->current = NULL;
        if (s->irq_count && (!t || t->ctx.intr_on)) {
            irq_take(s);
            continue;
        }
        Thread *best = thread_best(s);
        if (best && (!t || best->priority < t->priority)) {
            if (t) thread_ready(s, t, 1);
            t = s->current = best;
            t->status = THS_RUN;
        }
        if (t) {
            if (t->ctx.regs.r[29] - t->stack < 0xA8 || t->ctx.regs.r[29] > t->stack + t->stack_size) {
                sim_fault(s, "stack overflow, the stack is %08x to %08x", t->stack, t->stack + t->stack_size);
                break;
            }
            cpu_run(s, &t->ctx);
            continue;
        }
        if (i < 0 || s->events[i].time > until) {
            time_set(s, until);
            break;
        }
        time_set(s, s->events[i].time);
    }
    spu_sync(s);
    return s->fault ? -1 : s->stop;
}

/* ---- loader ---- */

static u32 get32(const u8 *p) { u32 v; memcpy(&v, p, 4); return v; }
static u32 get16(const u8 *p) { u16 v; memcpy(&v, p, 2); return v; }
static void put32(u8 *p, u32 v) { memcpy(p, &v, 4); }

static int relocate(Sim *s, const u8 *file, u32 size, u8 *image, u32 room, u32 base)
{
    u32 sections = get32(file + 32), count = get16(file + 48);
    for (u32 i = 0; i < count; i++) {
        const u8 *h = file + sections + 40 * i;
        if (get32(h + 4) != 9) continue;        /* SHT_REL */
        u32 at = get32(h + 16), bytes = get32(h + 20), pending[64], highs = 0;
        if (at > size || bytes > size - at) { sim_fault(s, "relocations outside the file"); return -1; }
        for (const u8 *p = file + at; p < file + at + bytes; p += 8) {
            u32 place = get32(p), type = get32(p + 4) & 255;
            if (type == 0) continue;
            if (place > room - 4) { sim_fault(s, "relocation outside the module"); return -1; }
            u8 *w = image + place;
            u32 word = get32(w);
            switch (type) {
            case 2: put32(w, word + base); break;
            case 4: put32(w, (word & 0xFC000000) | ((word + (base >> 2)) & 0x3FFFFFF)); break;
            case 5:
                if (highs == 64) { sim_fault(s, "too many high halves without a low half"); return -1; }
                pending[highs++] = place;
                break;
            case 6: {
                u32 low = (u32)(s32)(s16)word + base;
                for (u32 k = 0; k < highs; k++) {
                    u32 high = get32(image + pending[k]);
                    put32(image + pending[k], (high & 0xFFFF0000) | (((high << 16) + low + 0x8000) >> 16));
                }
                highs = 0;
                put32(w, (word & 0xFFFF0000) | (low & 0xFFFF));
                break;
            }
            case 7: break;          /* relative to gp: the module moves as one */
            default: sim_fault(s, "relocation of type %u", type); return -1;
            }
        }
        if (highs) { sim_fault(s, "a high half without a low half"); return -1; }
    }
    return 0;
}

static void link_imports(Sim *s, u8 *image, u32 text)
{
    for (u32 i = 0; i + 20 <= text; i += 4) {
        if (get32(image + i) != 0x41E00000 || get32(image + i + 4) != 0) continue;
        char lib[9] = {0};
        memcpy(lib, image + i + 12, 8);
        for (i += 20; i + 8 <= text && get32(image + i); i += 8) {
            int ordinal = (int)(get32(image + i + 4) & 0xFFFF);
            u32 target = import_find(s, lib, ordinal);
            if (!target) target = host_add(s, strdup(lib), ordinal, "", host_unknown);
            put32(image + i, 0x08000000 | (target >> 2 & 0x3FFFFFF));
        }
    }
}

/* Puts a module into memory, at `base` or in the first free memory. Returns its number, or -1. */
API int iopsim_load(Sim *s, const u8 *file, u32 size, const char *name, u32 base)
{
    if (s->module_count == MAX_MODULES) { sim_fault(s, "too many modules"); return -1; }
    if (size < 52 ||
        memcmp(file,
               "\x7f"
               "ELF\1\1",
               6) ||
        get16(file + 18) != 8) {
        sim_fault(s, "not a MIPS ELF file");
        return -1;
    }
    u32 programs = get32(file + 28), count = get16(file + 44), sections = get32(file + 32),
        nsections = get16(file + 48);
    if (programs + 32 * count > size || (sections && sections + 40 * nsections > size)) {
        sim_fault(s, "a damaged ELF file");
        return -1;
    }
    const u8 *load = NULL, *mod = NULL;
    for (u32 i = 0; i < count; i++) {
        const u8 *h = file + programs + 32 * i;
        if (get32(h) == 1 && !load) load = h;
        if (get32(h) == 0x70000080) mod = file + get32(h + 4);
    }
    if (!load || !mod || get32(load + 4) + get32(load + 16) > size || mod + 26 >= file + size) {
        sim_fault(s, "not an IOP module: no .iopmod or nothing to load");
        return -1;
    }
    u32 file_size = get32(load + 16), memory = get32(load + 20);
    u32 at = base ? mem_alloc(s, 2, memory + 0x30, base & ~0xFFu) : mem_alloc(s, 0, memory + 0x30, 0);
    if (!at) { sim_fault(s, "no memory for a module of %u bytes", memory); return -1; }
    base = at + 0x30;
    u8 *image = s->ram + base;
    memcpy(image, file + get32(load + 4), file_size);
    memset(image + file_size, 0, memory - file_size);
    if (relocate(s, file, size, image, memory, base)) return -1;
    Module *m = &s->modules[s->module_count];
    snprintf(m->name, sizeof m->name, "%s", name);
    m->base = base;
    m->size = memory;
    m->text_size = get32(mod + 12);
    m->entry = get32(mod + 4) + base;
    m->gp = get32(mod + 8) + base;
    m->version = get16(mod + 24);
    s->gp = m->gp;
    link_imports(s, image, m->text_size);
    return s->fault ? -1 : s->module_count++;
}

API const Module *iopsim_module(const Sim *s, int i)
{
    return i >= 0 && i < s->module_count ? &s->modules[i] : NULL;
}

static u32 register_library(Sim *s, u32 *a)
{
    const u8 *p = mem_range(s, a[0], 20, 0);
    if (!p || get32(p) != 0x41C00000 || s->library_count == MAX_LIBRARIES) return (u32)-214;
    Library l = {.version = (u16)get16(p + 8), .table = a[0]};
    memcpy(l.name, p + 12, 8);
    for (int i = 0; i < s->library_count; i++)
        if (!strcmp(s->libraries[i].name, l.name) && s->libraries[i].version >> 8 == l.version >> 8)
            return (u32)-212;
    while (mem_read32(s, a[0] + 20 + 4 * (u32)l.count)) l.count++;
    l.functions = malloc(4 * (size_t)(l.count + 1));
    if (!l.functions) abort();
    for (int i = 0; i < l.count; i++) l.functions[i] = mem_read32(s, a[0] + 20 + 4 * (u32)i);
    s->libraries[s->library_count++] = l;
    return 0;
}

static u32 release_library(Sim *s, u32 *a)
{
    for (int i = 0; i < s->library_count; i++)
        if (s->libraries[i].table == a[0]) {
            free(s->libraries[i].functions);
            memmove(&s->libraries[i], &s->libraries[i + 1],
                    sizeof(Library) * (size_t)(--s->library_count - i));
            return 0;
        }
    return (u32)-213;
}

static u32 do_nothing(Sim *s, u32 *a) { (void)s; (void)a; return 0; }

/* ---- the host's interface ---- */

API Sim *iopsim_new(void)
{
    Sim *s = calloc(1, sizeof *s);
    if (!s) return NULL;
    s->ram = calloc(1, IOP_RAM_SIZE);
    s->ee = calloc(1, EE_RAM_SIZE);
    s->spu = calloc(1, SPU_RAM_SIZE);
    if (!s->ram || !s->ee || !s->spu) return NULL;
    s->poll_step = CLOCKS_PER_SECOND / 100000;
    s->guard = 200000000;
    s->low_memory = 0x1000;
    s->mix = 1;
    s->sif_latency = CLOCKS_PER_SECOND / 100000;
    s->sif_rate = 100000000;
    s->spu_rate = 18000000;
    s->cd_rate = 4 * 1385000;
    s->cd_seek = CLOCKS_PER_SECOND / 20;
    s->cd_stop = CLOCKS_PER_SECOND / 10;
    s->host_count = 1;
    kernel_init(s);
    host_add(s, "loadcore", 4, "FlushIcache", do_nothing);
    host_add(s, "loadcore", 5, "FlushDcache", do_nothing);
    host_add(s, "loadcore", 6, "RegisterLibraryEntries", register_library);
    host_add(s, "loadcore", 7, "ReleaseLibraryEntries", release_library);
    lib_init(s);
    sif_init(s);
    cdvd_init(s);
    libsd_init(s);
    spu_reset(s);
    return s;
}

API void iopsim_free(Sim *s)
{
    if (!s) return;
    for (int i = 0; i < s->library_count; i++) free(s->libraries[i].functions);
    for (int i = 0; i < MAX_FILES; i++)
        if (s->files[i].used && s->files[i].f != s->iso) fclose(s->files[i].f);
    sif_free(s);
    if (s->iso) fclose(s->iso);
    free(s->ram); free(s->ee); free(s->spu); free(s->trace); free(s->data); free(s->wav); free(s->hooks); free(s->reached);
    free(s);
}

API int iopsim_option(Sim *s, const char *name, u64 value)
{
    if (!strcmp(name, "poll_step")) s->poll_step = value ? value : 1;
    else if (!strcmp(name, "guard")) s->guard = value;
    else if (!strcmp(name, "tick_after")) s->tick_after = value;
    else if (!strcmp(name, "tick_at")) s->tick_at = value;
    else if (!strcmp(name, "strict")) s->strict = (int)value;
    else if (!strcmp(name, "pal")) s->pal = (int)value;
    else if (!strcmp(name, "mix")) s->mix = (int)value;
    else if (!strcmp(name, "audio")) { spu_sync(s); s->wav_on = (int)value; }
    else if (!strcmp(name, "clear_memory")) s->clear_memory = value != 0;
    else if (!strcmp(name, "crc_to_end")) s->crc_to_end = value != 0;
    else if (!strcmp(name, "clear_filler")) s->clear_filler = value != 0;
    else if (!strcmp(name, "low_memory")) s->low_memory = (u32)value;
    else if (!strcmp(name, "sif_latency")) s->sif_latency = value;
    else if (!strcmp(name, "sif_rate") && value) s->sif_rate = value;
    else if (!strcmp(name, "other_fault")) s->other_fault = (u32)value & 0x1FFFFFFF;
    else if (!strcmp(name, "spu_rate") && value) s->spu_rate = value;
    else if (!strcmp(name, "cd_rate") && value) s->cd_rate = value;
    else if (!strcmp(name, "cd_seek")) s->cd_seek = value;
    else if (!strcmp(name, "cd_stop")) s->cd_stop = value;
    else if (!strcmp(name, "ram_fill"))
        memset(s->ram + s->heap_start, (int)value, s->heap_end - s->heap_start);
    else return -1;
    return 0;
}

API const char *iopsim_message(const Sim *s) { return s->message; }
API void iopsim_clear_fault(Sim *s) { s->fault = 0; s->message[0] = 0; }
API u64 iopsim_time(const Sim *s) { return s->now; }
API u32 iopsim_tick(const Sim *s) { return s->tick; }
API u64 iopsim_instructions(const Sim *s) { return s->instructions; }
API u8 *iopsim_memory(Sim *s, int which) { return which == 0 ? s->ram : which == 1 ? s->ee : s->spu; }

API int iopsim_set_disc(Sim *s, const char *path)
{
    if (s->iso) fclose(s->iso);
    s->iso = fopen(path, "rb");
    if (!s->iso) return -1;
    fseeko(s->iso, 0, SEEK_END);
    s->iso_sectors = (u32)(ftello(s->iso) / 2048);
    return 0;
}

API void iopsim_set_root(Sim *s, const char *path) { snprintf(s->root, sizeof s->root, "%s", path); }

API u32 iopsim_alloc(Sim *s, u32 size, u32 at) { return mem_alloc(s, at ? 2 : 1, size, at); }
API int iopsim_release(Sim *s, u32 addr) { return mem_free(s, addr); }

/* Starts a thread that calls a function; its number, for iopsim_result. */
API int iopsim_call(Sim *s, u32 fn, const u32 *args, int nargs, int priority, u32 gp)
{
    Thread *t = thread_new(s, fn, priority, 0x4000, gp ? gp : s->gp);
    if (!t) { sim_fault(s, "no memory for a thread"); return -1; }
    t->host = 1;
    thread_start(s, t, args, nargs);
    return s->fault ? -1 : thread_id(s, t);
}

/* Whether a call has returned: the result then goes to *v0. Lets go of its thread. */
API int iopsim_result(Sim *s, int id, u32 *v0)
{
    Thread *t = &s->threads[id - 1];
    if (t->status != THS_DORMANT) return 0;
    *v0 = t->ctx.regs.r[2];
    mem_free(s, t->stack);
    t->used = 0;
    return 1;
}

API u32 iopsim_function(Sim *s, const char *lib, int ordinal) { return import_find(s, lib, ordinal); }
API int iopsim_library(const Sim *s, int i, const char **name, u32 *version, const u32 **functions)
{
    if (i >= s->library_count) return -1;
    *name = s->libraries[i].name;
    *version = s->libraries[i].version;
    *functions = s->libraries[i].functions;
    return s->libraries[i].count;
}

/* The address of a new guest function that puts a "callback" with its first arguments into the trace and
 * returns `result`. */
API u32 iopsim_callback(Sim *s, int id, u32 result, int args)
{
    return host_add(s, "", id | args << 16, (const char *)(uintptr_t)result, host_callback);
}

/* From the first call on, the bits of the instructions that run are kept, one for each word of memory. */
API const u32 *iopsim_reached(Sim *s)
{
    if (!s->reached) s->reached = calloc(IOP_RAM_SIZE / 128, 4);
    return s->reached;
}

API void iopsim_hook(Sim *s, u32 addr, int on)
{
    if (!s->hooks) s->hooks = calloc(IOP_RAM_SIZE / 128, 4);
    if (!s->hooks || addr >= IOP_RAM_SIZE) return;
    if (on) s->hooks[addr >> 7] |= 1u << (addr >> 2 & 31);
    else s->hooks[addr >> 7] &= ~(1u << (addr >> 2 & 31));
}

API u32 iopsim_trace(const Sim *s, const Record **records, const u8 **data, u32 *data_size)
{
    *records = s->trace;
    *data = s->data;
    *data_size = s->data_count;
    return s->trace_count;
}

API void iopsim_trace_clear(Sim *s) { s->trace_count = s->data_count = 0; }

API int iopsim_cd_fault(Sim *s, u32 lbn, u32 count, u32 error, int times)
{
    for (int i = 0; i < MAX_CD_FAULTS; i++)
        if (!s->cd_faults[i].times) {
            s->cd_faults[i] = (CdFault){lbn, count, error, times};
            return 0;
        }
    return -1;
}

API const Voice *iopsim_voice(const Sim *s, int i) { return &s->voices[i]; }
API const Core *iopsim_core(const Sim *s, int i) { return &s->cores[i]; }

/* 32-bit facts of a voice, in the order iopsim.py names them. */
API void iopsim_voice_state(const Sim *s, int i, s64 *out)
{
    const Voice *v = &s->voices[i];
    const Core *c = &s->cores[i / 24];
    u32 bit = 1u << i % 24;
    const s64 values[] = {
        v->vol[0].raw,
        v->vol[1].raw,
        v->vol[0].now,
        v->vol[1].now,
        v->pitch,
        v->adsr1,
        v->adsr2,
        v->ssa,
        v->lsa,
        spu_nax(v),
        v->phase,
        v->level,
        !!(c->endx & bit),
        !!(c->vmixl & bit),
        !!(c->vmixr & bit),
        !!(c->vmixel & bit),
        !!(c->vmixer & bit),
        !!(c->non & bit),
        !!(c->pmon & bit),
        v->starts,
        (s64)v->start_time,
        (s64)v->end_time,
        v->out,
    };
    memcpy(out, values, sizeof values);
}

API void iopsim_core_state(const Sim *s, int i, s64 *out)
{
    const Core *c = &s->cores[i];
    const s64 values[] = {
        c->mvol[0].raw, c->mvol[1].raw, c->mvol[0].now, c->mvol[1].now, c->evol[0],    c->evol[1],
        c->avol[0],     c->avol[1],     c->bvol[0],     c->bvol[1],     c->mmix,       c->attr,
        c->esa,         c->eea,         c->tsa,         c->irqa,        c->endx,       c->effect[1],
        c->effect[2],   c->effect[3],   c->effect[4],   c->effect[5],   c->voice_busy, c->block.active,
    };
    memcpy(out, values, sizeof values);
}

API u64 iopsim_wav(const Sim *s, const s16 **samples) { *samples = s->wav; return s->wav_count; }
API void iopsim_wav_clear(Sim *s) { s->wav_count = 0; }

/* Facts of the threads, for a look at who waits for what: priority, status, wait type, wait id, pc, entry. */
API int iopsim_thread_state(const Sim *s, int i, u32 *out)
{
    const Thread *t = &s->threads[i];
    if (i >= MAX_THREADS || !t->used) return 0;
    const u32 values[] = {(u32)t->priority, (u32)t->status, (u32)t->wait_type,
                          (u32)t->wait_id,  t->ctx.regs.pc, t->entry,
                          t->stack,         t->stack_size,  (u32)t->wakeups};
    memcpy(out, values, sizeof values);
    return 1;
}
