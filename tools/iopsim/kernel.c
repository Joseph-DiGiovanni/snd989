/* SPDX-License-Identifier: MIT
 * The IOP's kernel as its modules see it: sysmem, intrman, thbase, thsemap, thevent, timrman, vblank. Names,
 * ordinals and structures are those of ps2sdk's headers. */
#include "iopsim.h"

#define FAIL(code) return (u32)(code)
#define THREAD_ONLY() do { if (s->in_intr) FAIL(KE_ILLEGAL_CONTEXT); } while (0)

/* ---- memory, in units of 256 bytes ---- */

u32 mem_alloc(Sim *s, int mode, u32 size, u32 addr)
{
    size = (size + 255) & ~255u;
    if (!size || size > IOP_RAM_SIZE || s->block_count == MAX_BLOCKS) return 0;
    u32 found = 0;
    int place = 0;
    for (int i = 0; i <= s->block_count; i++) {     /* the gap before block i */
        u32 start = i ? s->blocks[i - 1].addr + s->blocks[i - 1].size : s->heap_start;
        u32 end = i < s->block_count ? s->blocks[i].addr : s->heap_end;
        if (end < start || end - start < size) continue;
        if (mode == 2) {
            if (addr < start || addr + size > end || (addr & 255)) continue;
            found = addr;
        } else {
            found = mode == 1 ? end - size : start;
        }
        place = i;
        if (mode != 1) break;
    }
    if (!found) return 0;
    memmove(&s->blocks[place + 1], &s->blocks[place], sizeof(MemBlock) * (size_t)(s->block_count++ - place));
    s->blocks[place] = (MemBlock){found, size};
    return found;
}

int mem_free(Sim *s, u32 addr)
{
    for (int i = 0; i < s->block_count; i++)
        if (s->blocks[i].addr == addr) {
            memmove(&s->blocks[i], &s->blocks[i + 1], sizeof(MemBlock) * (size_t)(--s->block_count - i));
            return 0;
        }
    return -1;
}

static u32 free_memory(Sim *s, int total)
{
    u32 most = 0, sum = 0;
    for (int i = 0; i <= s->block_count; i++) {
        u32 start = i ? s->blocks[i - 1].addr + s->blocks[i - 1].size : s->heap_start;
        u32 end = i < s->block_count ? s->blocks[i].addr : s->heap_end;
        sum += end - start;
        if (end - start > most) most = end - start;
    }
    return total ? sum : most;
}

static u32 AllocSysMemory(Sim *s, u32 *a)
{
    u32 addr = mem_alloc(s, S(a[0]), a[1], a[2]);
    if (addr && s->clear_memory) memset(s->ram + addr, 0, a[1]);
    return addr;
}
static u32 FreeSysMemory(Sim *s, u32 *a) { return (u32)mem_free(s, a[0]); }
static u32 QueryMemSize(Sim *s, u32 *a) { (void)s; (void)a; return IOP_RAM_SIZE; }
static u32 QueryMaxFreeMemSize(Sim *s, u32 *a) { (void)a; return free_memory(s, 0); }
static u32 QueryTotalFreeMemSize(Sim *s, u32 *a) { (void)a; return free_memory(s, 1); }

static const MemBlock *block_of(Sim *s, u32 addr)
{
    for (int i = 0; i < s->block_count; i++)
        if (addr - s->blocks[i].addr < s->blocks[i].size) return &s->blocks[i];
    return NULL;
}
static u32 QueryBlockTopAddress(Sim *s, u32 *a)
{
    const MemBlock *b = block_of(s, a[0]);
    return b ? b->addr : (u32)-1;
}
static u32 QueryBlockSize(Sim *s, u32 *a)
{
    const MemBlock *b = block_of(s, a[0]);
    return b ? b->size : (u32)-1;
}

/* ---- interrupts ---- */

/* The lines are never masked here: libsd and the timers have theirs on as soon as they use them. */
static u32 EnableIntr(Sim *s, u32 *a) { (void)s; return a[0] < 0x40 ? KE_OK : (u32)KE_ILLEGAL_INTRCODE; }

static u32 CpuDisableIntr(Sim *s, u32 *a)
{
    (void)a;
    Context *c = context_now(s);
    int was = c->intr_on;
    c->intr_on = 0;
    return was ? 0 : (u32)KE_CPUDI;
}

static u32 CpuEnableIntr(Sim *s, u32 *a)
{
    (void)a;
    THREAD_ONLY();
    context_now(s)->intr_on = 1;
    s->leave = 1;
    return 0;
}

static u32 CpuSuspendIntr(Sim *s, u32 *a)
{
    mem_write32(s, a[0], context_now(s)->intr_on ? 1 : 0);
    return CpuDisableIntr(s, a);
}

static u32 CpuResumeIntr(Sim *s, u32 *a)
{
    if (!s->in_intr) {
        context_now(s)->intr_on = a[0] != 0;
        if (s->irq_count) s->leave = 1;
    }
    return 0;
}

static void in_kernel_mode(Sim *s, u32 v0, u32 a, u32 b) { (void)a; (void)b; context_now(s)->regs.r[2] = v0; }
static u32 CpuInvokeInKmode(Sim *s, u32 *a)
{
    u32 args[4] = {a[1], a[2], a[3], HARG(4)};
    guest_call(s, context_now(s), a[0], args, 4, in_kernel_mode, 0, 0);
    return 0;
}

static u32 QueryIntrContext(Sim *s, u32 *a) { (void)a; return (u32)s->in_intr; }

/* ---- threads ---- */

int thread_id(const Sim *s, const Thread *t) { return (int)(t - s->threads) + 1; }

static Thread *thread_of(Sim *s, u32 id)
{
    if (id == 0) return s->current;
    return id <= MAX_THREADS && s->threads[id - 1].used ? &s->threads[id - 1] : NULL;
}

void thread_ready(Sim *s, Thread *t, int front)
{
    t->status = THS_READY;
    t->order = front ? --s->order_front : ++s->order_back;
    s->leave = 1;
}

void thread_wait(Sim *s, int type, int id)
{
    Thread *t = s->current;
    t->status = THS_WAIT;
    t->ctx.quiet_calls = 0;
    t->wait_type = type;
    t->wait_id = id;
    t->order = ++s->order_back;
    s->leave = 1;
}

Thread *thread_first_waiting(Sim *s, int type, int id)
{
    int by_priority = type == TSW_SEMA ? s->semas[id - 1].attr & 1 : 0;
    Thread *best = NULL;
    for (int i = 0; i < MAX_THREADS; i++) {
        Thread *t = &s->threads[i];
        if (!t->used || t->status != THS_WAIT || t->wait_type != type || t->wait_id != id) continue;
        if (!best || (by_priority && t->priority < best->priority)
            || ((!by_priority || t->priority == best->priority) && t->order < best->order)) best = t;
    }
    return best;
}

void thread_wake_all(Sim *s, int type, int id, u32 v0)
{
    Thread *t;
    while ((t = thread_first_waiting(s, type, id))) {
        t->ctx.regs.r[2] = v0;
        thread_ready(s, t, 0);
    }
}

Thread *thread_new(Sim *s, u32 entry, int priority, u32 stack_size, u32 gp)
{
    for (int i = 0; i < MAX_THREADS; i++) {
        Thread *t = &s->threads[i];
        if (t->used) continue;
        u32 stack = mem_alloc(s, 1, stack_size, 0);
        if (!stack) return NULL;
        *t = (Thread){.used = 1,
                      .status = THS_DORMANT,
                      .init_priority = priority,
                      .priority = priority,
                      .entry = entry,
                      .stack = stack,
                      .stack_size = (stack_size + 255) & ~255u,
                      .gp = gp};
        return t;
    }
    return NULL;
}

void thread_start(Sim *s, Thread *t, const u32 *args, int nargs)
{
    memset(&t->ctx, 0, sizeof t->ctx);
    Regs *g = &t->ctx.regs;
    g->r[28] = t->gp;
    g->r[29] = (t->stack + t->stack_size - 0x40 - 4 * (u32)nargs) & ~7u;
    g->r[31] = HOST_RETURN;
    for (int i = 0; i < nargs; i++) {
        if (i < 4) g->r[4 + i] = args[i];
        else mem_write32(s, g->r[29] + 4 * (u32)i, args[i]);
    }
    g->pc = t->entry;
    g->npc = t->entry + 4;
    t->ctx.intr_on = 1;
    t->priority = t->init_priority;
    t->wakeups = 0;
    thread_ready(s, t, 0);
}

void thread_exit(Sim *s, Thread *t)
{
    t->status = THS_DORMANT;
    s->leave = 1;
    if (t->host) s->stop = 1;
}

static u32 CreateThread(Sim *s, u32 *a)
{
    THREAD_ONLY();
    u32 attr = mem_read32(s, a[0]), entry = mem_read32(s, a[0] + 8), size = mem_read32(s, a[0] + 12),
        priority = mem_read32(s, a[0] + 16);
    if (priority - 1 >= 126) FAIL(KE_ILLEGAL_PRIORITY);
    if (entry & 3) FAIL(KE_ILLEGAL_ENTRY);
    if (size < 0x130) FAIL(-404);
    Thread *t = thread_new(s, entry, S(priority), size, s->current->ctx.regs.r[28]);
    if (!t) FAIL(KE_NO_MEMORY);
    t->attr = attr;
    t->option = mem_read32(s, a[0] + 4);
    return (u32)thread_id(s, t);
}

static u32 DeleteThread(Sim *s, u32 *a)
{
    THREAD_ONLY();
    if (a[0] == 0) FAIL(KE_ILLEGAL_THID);
    Thread *t = thread_of(s, a[0]);
    if (!t) FAIL(KE_UNKNOWN_THID);
    if (t->status != THS_DORMANT) FAIL(KE_NOT_DORMANT);
    mem_free(s, t->stack);
    t->used = 0;
    return 0;
}

static u32 start_thread(Sim *s, u32 id, const u32 *args, int nargs)
{
    if (id == 0) FAIL(KE_ILLEGAL_THID);
    Thread *t = thread_of(s, id);
    if (!t) FAIL(KE_UNKNOWN_THID);
    if (t->status != THS_DORMANT) FAIL(KE_NOT_DORMANT);
    thread_start(s, t, args, nargs);
    return 0;
}

static u32 StartThread(Sim *s, u32 *a) { THREAD_ONLY(); return start_thread(s, a[0], &a[1], 1); }

static u32 StartThreadArgs(Sim *s, u32 *a)
{
    THREAD_ONLY();
    Thread *t = thread_of(s, a[0]);
    u32 args[2] = {a[1], 0}, size = (a[1] + 3) & ~3u;
    if (t && S(a[1]) > 0 && a[2]) {
        const u8 *from = mem_range(s, a[2], a[1], 0);
        args[1] = t->stack + t->stack_size - size;
        if (from) memcpy(s->ram + args[1], from, a[1]);
    }
    u32 result = start_thread(s, a[0], args, 2);
    if (!result) t->ctx.regs.r[29] = (t->ctx.regs.r[29] - size) & ~7u;
    return result;
}

static u32 ExitThread(Sim *s, u32 *a) { (void)a; THREAD_ONLY(); thread_exit(s, s->current); return 0; }

static u32 ExitDeleteThread(Sim *s, u32 *a)
{
    (void)a;
    THREAD_ONLY();
    Thread *t = s->current;
    thread_exit(s, t);
    if (!t->host) {
        mem_free(s, t->stack);
        t->used = 0;
        s->current = NULL;
    }
    return 0;
}

static void delay_over(Sim *s, u32 id, u32 b);

static u32 TerminateThread(Sim *s, u32 *a)
{
    if (s->in_intr && a[0] == 0) FAIL(KE_ILLEGAL_THID);
    Thread *t = thread_of(s, a[0]);
    if (!t) FAIL(KE_UNKNOWN_THID);
    if (t->status == THS_DORMANT) FAIL(KE_DORMANT);
    event_cancel(s, delay_over, (u32)thread_id(s, t));
    thread_exit(s, t);
    return 0;
}

static u32 ChangeThreadPriority(Sim *s, u32 *a)
{
    Thread *t = thread_of(s, a[0]);
    if (!t) FAIL(KE_UNKNOWN_THID);
    if (t->status == THS_DORMANT) FAIL(KE_DORMANT);
    u32 priority = a[1] ? a[1] : (u32)(s->current ? s->current->priority : t->priority);
    if (priority - 1 >= 126) FAIL(KE_ILLEGAL_PRIORITY);
    t->priority = S(priority);
    if (t->status == THS_READY || t->status == THS_RUN) thread_ready(s, t, 0);
    return 0;
}

static u32 RotateThreadReadyQueue(Sim *s, u32 *a)
{
    if (a[0] >= 127) FAIL(KE_ILLEGAL_PRIORITY);
    int priority = a[0] ? S(a[0]) : s->current ? s->current->priority : 0;
    Thread *t = s->current;
    if (!t || t->status != THS_RUN || t->priority != priority) {
        t = NULL;
        for (int i = 0; i < MAX_THREADS; i++) {
            Thread *u = &s->threads[i];
            if (u->used && u->status == THS_READY && u->priority == priority && (!t || u->order < t->order))
                t = u;
        }
    }
    if (t) thread_ready(s, t, 0);
    return 0;
}

static u32 ReleaseWaitThread(Sim *s, u32 *a)
{
    if (a[0] == 0) FAIL(KE_ILLEGAL_THID);
    Thread *t = thread_of(s, a[0]);
    if (!t) FAIL(KE_UNKNOWN_THID);
    if (t->status != THS_WAIT) FAIL(KE_NOT_WAIT);
    event_cancel(s, delay_over, a[0]);
    t->ctx.regs.r[2] = (u32)KE_RELEASE_WAIT;
    thread_ready(s, t, 0);
    return 0;
}

static u32 GetThreadId(Sim *s, u32 *a) { (void)a; THREAD_ONLY(); return (u32)thread_id(s, s->current); }
static u32 GetThreadCurrentPriority(Sim *s, u32 *a)
{
    (void)a;
    THREAD_ONLY();
    return (u32)s->current->priority;
}

static u32 CheckThreadStack(Sim *s, u32 *a)
{
    (void)a;
    return s->in_intr ? 0 : s->current->ctx.regs.r[29] - s->current->stack;
}

static u32 ReferThreadStatus(Sim *s, u32 *a)
{
    if (s->in_intr && a[0] == 0) FAIL(KE_ILLEGAL_THID);
    Thread *t = thread_of(s, a[0]);
    if (!t) FAIL(KE_UNKNOWN_THID);
    const u32 info[17] = {t->attr,
                          t->option,
                          (u32)t->status,
                          t->entry,
                          t->stack,
                          t->stack_size,
                          t->gp,
                          (u32)t->init_priority,
                          (u32)t->priority,
                          t->status == THS_WAIT ? (u32)t->wait_type : 0,
                          t->status == THS_WAIT ? (u32)t->wait_id : 0,
                          (u32)t->wakeups,
                          0};
    u8 *p = mem_range(s, a[1], sizeof info, 1);
    if (p) memcpy(p, info, sizeof info);
    poll_call(s);
    return 0;
}

static u32 SleepThread(Sim *s, u32 *a)
{
    (void)a;
    THREAD_ONLY();
    if (s->current->wakeups) { s->current->wakeups--; return 0; }
    thread_wait(s, TSW_SLEEP, 0);
    return 0;
}

int thread_wakeup(Sim *s, int id)
{
    if (id == 0) return KE_ILLEGAL_THID;
    Thread *t = thread_of(s, (u32)id);
    if (!t) return KE_UNKNOWN_THID;
    if (t->status == THS_DORMANT) return KE_DORMANT;
    if (t->status == THS_WAIT && t->wait_type == TSW_SLEEP) thread_ready(s, t, 0);
    else t->wakeups++;
    return 0;
}

static u32 WakeupThread(Sim *s, u32 *a)
{
    THREAD_ONLY();
    if (thread_of(s, a[0]) == s->current) FAIL(KE_ILLEGAL_THID);
    return (u32)thread_wakeup(s, S(a[0]));
}

static u32 iWakeupThread(Sim *s, u32 *a)
{
    if (!s->in_intr) FAIL(KE_ILLEGAL_CONTEXT);
    return (u32)thread_wakeup(s, S(a[0]));
}

static u32 CancelWakeupThread(Sim *s, u32 *a)
{
    Thread *t = thread_of(s, a[0]);
    if (!t) FAIL(KE_UNKNOWN_THID);
    int n = t->wakeups;
    t->wakeups = 0;
    return (u32)n;
}

/* ---- time ---- */

static u64 clocks_of(u32 usec) { return (u64)usec * 36864 / 1000; }

static void delay_over(Sim *s, u32 id, u32 b)
{
    (void)b;
    thread_ready(s, &s->threads[id - 1], 0);
}

static u32 DelayThread(Sim *s, u32 *a)
{
    THREAD_ONLY();
    u64 wait = clocks_of(a[0]);
    event_add(s, s->now + (wait < 2000 ? 2000 : wait), delay_over, (u32)thread_id(s, s->current), 0);
    thread_wait(s, TSW_DELAY, 0);
    return 0;
}

static u32 GetSystemTime(Sim *s, u32 *a)
{
    poll_call(s);
    mem_write32(s, a[0], (u32)s->now);
    mem_write32(s, a[0] + 4, (u32)(s->now >> 32));
    return 0;
}
static u32 GetSystemTimeLow(Sim *s, u32 *a) { (void)a; poll_call(s); return (u32)s->now; }

static void alarm_due(Sim *s, u32 fn, u32 arg);
static void alarm_done(Sim *s, u32 v0, u32 fn, u32 arg)
{
    if (v0) event_add(s, s->now + v0, alarm_due, fn, arg);
}
static u32 alarm_enter(Sim *s, Irq *irq) { (void)s; irq->args[0] = irq->b; return irq->a; }
static void alarm_due(Sim *s, u32 fn, u32 arg) { irq_raise(s, alarm_enter, alarm_done, fn, arg); }

static u32 SetAlarm(Sim *s, u32 *a)
{
    for (int i = 0; i < s->event_count; i++)
        if (s->events[i].fn == alarm_due && s->events[i].a == a[1] && s->events[i].b == a[2])
            FAIL(KE_FOUND_HANDLER);
    u64 wait = (u64)mem_read32(s, a[0] + 4) << 32 | mem_read32(s, a[0]);
    event_add(s, s->now + (wait < 2000 ? 2000 : wait), alarm_due, a[1], a[2]);
    return 0;
}

static u32 CancelAlarm(Sim *s, u32 *a)
{
    for (int i = 0; i < s->event_count; i++)
        if (s->events[i].fn == alarm_due && s->events[i].a == a[0] && s->events[i].b == a[1]) {
            s->events[i] = s->events[--s->event_count];
            return 0;
        }
    FAIL(KE_NOTFOUND_HANDLER);
}

static u32 USec2SysClock(Sim *s, u32 *a)
{
    u64 clocks = clocks_of(a[0]);
    mem_write32(s, a[1], (u32)clocks);
    mem_write32(s, a[1] + 4, (u32)(clocks >> 32));
    return 0;
}

static u32 SysClock2USec(Sim *s, u32 *a)
{
    u64 usec = ((u64)mem_read32(s, a[0] + 4) << 32 | mem_read32(s, a[0])) * 1000 / 36864;
    mem_write32(s, a[1], (u32)(usec / 1000000));
    mem_write32(s, a[2], (u32)(usec % 1000000));
    return 0;
}

/* ---- semaphores ---- */

static Sema *sema_of(Sim *s, u32 id)
{
    return id - 1 < MAX_SEMAS && s->semas[id - 1].used ? &s->semas[id - 1] : NULL;
}

static u32 CreateSema(Sim *s, u32 *a)
{
    THREAD_ONLY();
    for (u32 i = 0; i < MAX_SEMAS; i++) {
        Sema *p = &s->semas[i];
        if (p->used) continue;
        *p = (Sema){1, mem_read32(s, a[0]),        mem_read32(s, a[0] + 4), S(mem_read32(s, a[0] + 8)),
                    0, S(mem_read32(s, a[0] + 12))};
        p->count = p->initial;
        return i + 1;
    }
    FAIL(KE_NO_MEMORY);
}

static u32 DeleteSema(Sim *s, u32 *a)
{
    THREAD_ONLY();
    Sema *p = sema_of(s, a[0]);
    if (!p) FAIL(KE_UNKNOWN_SEMID);
    thread_wake_all(s, TSW_SEMA, S(a[0]), (u32)KE_WAIT_DELETE);
    p->used = 0;
    return 0;
}

static u32 signal_sema(Sim *s, u32 id)
{
    Sema *p = sema_of(s, id);
    if (!p) FAIL(KE_UNKNOWN_SEMID);
    Thread *t = thread_first_waiting(s, TSW_SEMA, S(id));
    if (t) { t->ctx.regs.r[2] = 0; thread_ready(s, t, 0); return 0; }
    if (p->count >= p->max) FAIL(KE_SEMA_OVF);
    p->count++;
    return 0;
}
static u32 SignalSema(Sim *s, u32 *a) { THREAD_ONLY(); return signal_sema(s, a[0]); }
static u32 iSignalSema(Sim *s, u32 *a)
{
    if (!s->in_intr) FAIL(KE_ILLEGAL_CONTEXT);
    return signal_sema(s, a[0]);
}

static u32 WaitSema(Sim *s, u32 *a)
{
    THREAD_ONLY();
    Sema *p = sema_of(s, a[0]);
    if (!p) FAIL(KE_UNKNOWN_SEMID);
    if (p->count > 0) p->count--;
    else thread_wait(s, TSW_SEMA, S(a[0]));
    return 0;
}

static u32 PollSema(Sim *s, u32 *a)
{
    THREAD_ONLY();
    Sema *p = sema_of(s, a[0]);
    if (!p) FAIL(KE_UNKNOWN_SEMID);
    if (p->count <= 0) { poll_call(s); FAIL(KE_SEMA_ZERO); }
    p->count--;
    return 0;
}

static u32 count_waiting(Sim *s, int type, u32 id)
{
    u32 n = 0;
    for (int i = 0; i < MAX_THREADS; i++)
        n += s->threads[i].used && s->threads[i].status == THS_WAIT && s->threads[i].wait_type == type &&
             s->threads[i].wait_id == S(id);
    return n;
}

static u32 ReferSemaStatus(Sim *s, u32 *a)
{
    const Sema *p = sema_of(s, a[0]);
    if (!p) FAIL(KE_UNKNOWN_SEMID);
    const u32 info[8] = {p->attr,     p->option,     (u32)p->initial,
                         (u32)p->max, (u32)p->count, count_waiting(s, TSW_SEMA, a[0])};
    u8 *out = mem_range(s, a[1], sizeof info, 1);
    if (out) memcpy(out, info, sizeof info);
    poll_call(s);
    return 0;
}

/* ---- event flags ---- */

static EventFlag *flag_of(Sim *s, u32 id)
{
    return id - 1 < MAX_EVENT_FLAGS && s->flags[id - 1].used ? &s->flags[id - 1] : NULL;
}

static u32 CreateEventFlag(Sim *s, u32 *a)
{
    THREAD_ONLY();
    for (u32 i = 0; i < MAX_EVENT_FLAGS; i++) {
        EventFlag *p = &s->flags[i];
        if (p->used) continue;
        *p = (EventFlag){1, mem_read32(s, a[0]), mem_read32(s, a[0] + 4), mem_read32(s, a[0] + 8), 0};
        p->bits = p->initial;
        return i + 1;
    }
    FAIL(KE_NO_MEMORY);
}

static u32 DeleteEventFlag(Sim *s, u32 *a)
{
    THREAD_ONLY();
    EventFlag *p = flag_of(s, a[0]);
    if (!p) FAIL(KE_UNKNOWN_EVFID);
    thread_wake_all(s, TSW_EVENTFLAG, S(a[0]), (u32)KE_WAIT_DELETE);
    p->used = 0;
    return 0;
}

static int flag_met(EventFlag *p, u32 bits, u32 mode, u32 *result)
{
    if (mode & 1 ? !(p->bits & bits) : (p->bits & bits) != bits) return 0;
    *result = p->bits;
    if (mode & 0x10) p->bits = 0;
    return 1;
}

static u32 set_event_flag(Sim *s, u32 id, u32 bits)
{
    EventFlag *p = flag_of(s, id);
    if (!p) FAIL(KE_UNKNOWN_EVFID);
    p->bits |= bits;
    for (;;) {
        Thread *best = NULL;
        u32 result = 0;
        for (int i = 0; i < MAX_THREADS; i++) {
            Thread *t = &s->threads[i];
            EventFlag look = *p;
            if (t->used && t->status == THS_WAIT && t->wait_type == TSW_EVENTFLAG && t->wait_id == S(id) &&
                flag_met(&look, t->wait_bits, t->wait_mode, &result) && (!best || t->order < best->order))
                best = t;
        }
        if (!best) return 0;
        flag_met(p, best->wait_bits, best->wait_mode, &result);
        if (best->wait_result) mem_write32(s, best->wait_result, result);
        best->ctx.regs.r[2] = 0;
        thread_ready(s, best, 0);
    }
}
static u32 SetEventFlag(Sim *s, u32 *a) { return set_event_flag(s, a[0], a[1]); }

static u32 ClearEventFlag(Sim *s, u32 *a)
{
    EventFlag *p = flag_of(s, a[0]);
    if (!p) FAIL(KE_UNKNOWN_EVFID);
    p->bits &= a[1];
    return 0;
}

static u32 poll_flag(Sim *s, u32 *a, int wait)
{
    THREAD_ONLY();
    EventFlag *p = flag_of(s, a[0]);
    if (!p) FAIL(KE_UNKNOWN_EVFID);
    if (!a[1]) FAIL(KE_EVF_ILPAT);
    if (!(p->attr & 2) && count_waiting(s, TSW_EVENTFLAG, a[0])) FAIL(KE_EVF_MULTI);
    u32 result = p->bits;
    int met = flag_met(p, a[1], a[2], &result);
    if (met || !wait) {
        if (a[3]) mem_write32(s, a[3], result);
        if (met) return 0;
        poll_call(s);
        FAIL(KE_EVF_COND);
    }
    s->current->wait_bits = a[1];
    s->current->wait_mode = a[2];
    s->current->wait_result = a[3];
    thread_wait(s, TSW_EVENTFLAG, S(a[0]));
    return 0;
}
static u32 WaitEventFlag(Sim *s, u32 *a) { return poll_flag(s, a, 1); }
static u32 PollEventFlag(Sim *s, u32 *a) { return poll_flag(s, a, 0); }

static u32 ReferEventFlagStatus(Sim *s, u32 *a)
{
    const EventFlag *p = flag_of(s, a[0]);
    if (!p) FAIL(KE_UNKNOWN_EVFID);
    const u32 info[7] = {p->attr, p->option, p->initial, p->bits, count_waiting(s, TSW_EVENTFLAG, a[0])};
    u8 *out = mem_range(s, a[1], sizeof info, 1);
    if (out) memcpy(out, info, sizeof info);
    poll_call(s);
    return 0;
}

/* ---- hardware timers ---- */

enum { TC_SYSCLOCK = 1, TC_PIXEL = 2, TC_HLINE = 4 };
static const struct { u8 sources, size; u16 prescale; } timer_kinds[NUM_TIMERS] = {
    {0xB, 16, 1}, {0xD, 16, 1}, {1, 16, 8}, {5, 32, 1}, {1, 32, 256}, {1, 32, 256}};
static const u8 timer_order[NUM_TIMERS] = {2, 5, 4, 3, 0, 1};

/* The clocks in `counts` of the timer's input: a line of the picture is 858 (PAL 864) pixels of 13.5 MHz. */
static u64 timer_clocks(const Sim *s, const HardTimer *t, u64 counts)
{
    counts *= (u64)t->prescale;
    if (t->source == TC_SYSCLOCK) return counts;
    if (t->source == TC_HLINE) counts *= s->pal ? 864 : 858;
    return counts * 36864 / 13500;
}

static u32 timer_count(const Sim *s, const HardTimer *t)
{
    u64 clocks = s->now - t->base;
    if (t->source != TC_SYSCLOCK) clocks = clocks * 13500 / 36864;
    if (t->source == TC_HLINE) clocks /= s->pal ? 864 : 858;
    return (u32)(clocks / (u64)t->prescale);
}

static HardTimer *timer_of(Sim *s, u32 id)
{
    return (id >> 28) - 1 < NUM_TIMERS ? &s->timers[(id >> 28) - 1] : NULL;
}

static u32 AllocHardTimer(Sim *s, u32 *a)
{
    THREAD_ONLY();
    for (int k = 0; k < NUM_TIMERS; k++) {
        int i = timer_order[k];
        if (s->timers[i].allocated || !(timer_kinds[i].sources & a[0]) || timer_kinds[i].size != a[1]
            || timer_kinds[i].prescale < a[2]) continue;
        s->timers[i] = (HardTimer){.allocated = 1, .source = S(a[0]), .prescale = 1, .base = s->now};
        return (u32)(i + 1) << 28 | (u32)i;
    }
    FAIL(KE_NO_TIMER);
}

static void timer_due(Sim *s, u32 i, u32 which);

static void timer_arm(Sim *s, u32 i)
{
    HardTimer *t = &s->timers[i];
    if (t->handler) event_add(s, t->base + timer_clocks(s, t, t->compare ? t->compare : 1), timer_due, i, 0);
    if (t->overflow)
        event_add(s, t->base + timer_clocks(s, t, timer_kinds[i].size == 16 ? 0x10000 : 0x100000000ull),
                  timer_due, i, 1);
}

static void timer_done(Sim *s, u32 v0, u32 i, u32 which)
{
    HardTimer *t = &s->timers[i];
    if (!t->running) return;
    if (!v0 && !which) {
        t->running = 0;
        event_cancel(s, timer_due, i);
        return;
    }
    /* the counter went back to 0 at the interrupt; a result of the compare handler is the next compare value
     */
    if (!v0) t->overflow = 0;
    else if (!which) t->compare = v0;
    event_cancel(s, timer_due, i);
    timer_arm(s, i);
}

static u32 timer_enter(Sim *s, Irq *irq)
{
    HardTimer *t = &s->timers[irq->a];
    if (!t->running) return 0;
    irq->args[0] = irq->b ? t->overflow_arg : t->handler_arg;
    if (!irq->b) { spu_sync(s); s->tick++; }
    return irq->b ? t->overflow : t->handler;
}

static void timer_due(Sim *s, u32 i, u32 which)
{
    HardTimer *t = &s->timers[i];
    t->base += timer_clocks(s, t,
                            which        ? (timer_kinds[i].size == 16 ? 0x10000 : 0x100000000ull)
                            : t->compare ? t->compare
                                         : 1);
    irq_raise(s, timer_enter, timer_done, i, which);
}

static u32 FreeHardTimer(Sim *s, u32 *a)
{
    THREAD_ONLY();
    HardTimer *t = timer_of(s, a[0]);
    if (!t || !t->allocated) FAIL(KE_ILLEGAL_TIMERID);
    event_cancel(s, timer_due, (a[0] >> 28) - 1);
    memset(t, 0, sizeof *t);
    return 0;
}

static u32 SetTimerHandler(Sim *s, u32 *a)
{
    HardTimer *t = timer_of(s, a[0]);
    if (!t) FAIL(KE_ILLEGAL_TIMERID);
    if (t->running) FAIL(KE_TIMER_NOT_INUSE);
    t->compare = a[1];
    t->handler = a[2];
    t->handler_arg = a[3];
    return 0;
}

static u32 SetOverflowHandler(Sim *s, u32 *a)
{
    HardTimer *t = timer_of(s, a[0]);
    if (!t) FAIL(KE_ILLEGAL_TIMERID);
    if (t->running) FAIL(KE_TIMER_NOT_INUSE);
    t->overflow = a[1];
    t->overflow_arg = a[2];
    return 0;
}

static u32 SetupHardTimer(Sim *s, u32 *a)
{
    THREAD_ONLY();
    HardTimer *t = timer_of(s, a[0]);
    if (!t) FAIL(KE_ILLEGAL_TIMERID);
    if (t->running) FAIL(KE_TIMER_BUSY);
    if (a[1] != TC_SYSCLOCK && a[1] != TC_PIXEL && a[1] != TC_HLINE) FAIL(KE_ILLEGAL_SOURCE);
    if (a[2]) { sim_fault(s, "timer gate mode %u is not simulated", a[2]); return 0; }
    if (a[3] != 1 && a[3] != 8 && a[3] != 16 && a[3] != 256) FAIL(KE_ILLEGAL_PRESCALE);
    t->source = S(a[1]);
    t->prescale = S(a[3]);
    t->mode = 1;
    return 0;
}

static u32 StartHardTimer(Sim *s, u32 *a)
{
    HardTimer *t = timer_of(s, a[0]);
    if (!t) FAIL(KE_ILLEGAL_TIMERID);
    if (t->running) FAIL(KE_TIMER_BUSY);
    if (!t->mode) FAIL(KE_TIMER_NOT_SETUP);
    t->running = 1;
    t->base = s->now;
    trace_add(s, T_TIMER, 4, 1u, (u32)t->source, (u32)t->prescale, t->compare);
    timer_arm(s, (a[0] >> 28) - 1);
    return 0;
}

static u32 StopHardTimer(Sim *s, u32 *a)
{
    HardTimer *t = timer_of(s, a[0]);
    if (!t) FAIL(KE_ILLEGAL_TIMERID);
    if (!t->running) FAIL(KE_TIMER_NOT_INUSE);
    t->running = 0;
    event_cancel(s, timer_due, (a[0] >> 28) - 1);
    trace_add(s, T_TIMER, 4, 0u, (u32)t->source, (u32)t->prescale, t->compare);
    return 0;
}

static u32 SetTimerCounter(Sim *s, u32 *a)
{
    HardTimer *t = timer_of(s, a[0]);
    if (!t) FAIL(KE_ILLEGAL_TIMERID);
    u64 back = timer_clocks(s, t, a[1]);
    t->base = back < s->now ? s->now - back : 0;
    return 0;
}

static u32 GetTimerCounter(Sim *s, u32 *a)
{
    const HardTimer *t = timer_of(s, a[0]);
    if (!t) FAIL(KE_ILLEGAL_TIMERID);
    poll_call(s);
    return timer_count(s, t) & (timer_kinds[(a[0] >> 28) - 1].size == 16 ? 0xFFFF : ~0u);
}

static u32 GetHardTimerIntrCode(Sim *s, u32 *a)
{
    static const u8 codes[NUM_TIMERS] = {4, 5, 6, 14, 15, 16};
    (void)s;
    return (a[0] >> 28) - 1 < NUM_TIMERS ? codes[(a[0] >> 28) - 1] : (u32)KE_ILLEGAL_TIMERID;
}

/* ---- picture ---- */

static u64 frame_clocks(const Sim *s)
{
    return s->pal ? CLOCKS_PER_SECOND / 50 : CLOCKS_PER_SECOND * 1001ull / 60000;
}

static void vblank_wake(Sim *s, u32 id, u32 b) { (void)b; thread_ready(s, &s->threads[id - 1], 0); }

static u32 WaitVblankStart(Sim *s, u32 *a)
{
    (void)a;
    THREAD_ONLY();
    u64 frame = frame_clocks(s);
    event_add(s, (s->now / frame + 1) * frame, vblank_wake, (u32)thread_id(s, s->current), 0);
    thread_wait(s, TSW_VBLANK, 0);
    return 0;
}

void kernel_init(Sim *s)
{
    static const HostEntry table[] = {
#define E(lib, ordinal, name) {lib, ordinal, #name, name}
        E("sysmem", 4, AllocSysMemory),
        E("sysmem", 5, FreeSysMemory),
        E("sysmem", 6, QueryMemSize),
        E("sysmem", 7, QueryMaxFreeMemSize),
        E("sysmem", 8, QueryTotalFreeMemSize),
        E("sysmem", 9, QueryBlockTopAddress),
        E("sysmem", 10, QueryBlockSize),
        E("intrman", 6, EnableIntr),
        E("intrman", 8, CpuDisableIntr),
        E("intrman", 9, CpuEnableIntr),
        E("intrman", 14, CpuInvokeInKmode),
        E("intrman", 17, CpuSuspendIntr),
        E("intrman", 18, CpuResumeIntr),
        E("intrman", 19, CpuSuspendIntr),
        E("intrman", 20, CpuResumeIntr),
        E("intrman", 23, QueryIntrContext),
        E("thbase", 4, CreateThread),
        E("thbase", 5, DeleteThread),
        E("thbase", 6, StartThread),
        E("thbase", 7, StartThreadArgs),
        E("thbase", 8, ExitThread),
        E("thbase", 9, ExitDeleteThread),
        E("thbase", 10, TerminateThread),
        {"thbase", 11, "iTerminateThread", TerminateThread},
        E("thbase", 14, ChangeThreadPriority),
        {"thbase", 15, "iChangeThreadPriority", ChangeThreadPriority},
        E("thbase", 16, RotateThreadReadyQueue),
        {"thbase", 17, "iRotateThreadReadyQueue", RotateThreadReadyQueue},
        E("thbase", 18, ReleaseWaitThread),
        {"thbase", 19, "iReleaseWaitThread", ReleaseWaitThread},
        E("thbase", 20, GetThreadId),
        E("thbase", 21, CheckThreadStack),
        E("thbase", 22, ReferThreadStatus),
        {"thbase", 23, "iReferThreadStatus", ReferThreadStatus},
        E("thbase", 24, SleepThread),
        E("thbase", 25, WakeupThread),
        E("thbase", 26, iWakeupThread),
        E("thbase", 27, CancelWakeupThread),
        {"thbase", 28, "iCancelWakeupThread", CancelWakeupThread},
        E("thbase", 33, DelayThread),
        E("thbase", 34, GetSystemTime),
        E("thbase", 35, SetAlarm),
        {"thbase", 36, "iSetAlarm", SetAlarm},
        E("thbase", 37, CancelAlarm),
        {"thbase", 38, "iCancelAlarm", CancelAlarm},
        E("thbase", 39, USec2SysClock),
        E("thbase", 40, SysClock2USec),
        E("thbase", 42, GetThreadCurrentPriority),
        E("thbase", 43, GetSystemTimeLow),
        E("thsemap", 4, CreateSema),
        E("thsemap", 5, DeleteSema),
        E("thsemap", 6, SignalSema),
        E("thsemap", 7, iSignalSema),
        E("thsemap", 8, WaitSema),
        E("thsemap", 9, PollSema),
        E("thsemap", 11, ReferSemaStatus),
        {"thsemap", 12, "iReferSemaStatus", ReferSemaStatus},
        E("thevent", 4, CreateEventFlag),
        E("thevent", 5, DeleteEventFlag),
        E("thevent", 6, SetEventFlag),
        {"thevent", 7, "iSetEventFlag", SetEventFlag},
        E("thevent", 8, ClearEventFlag),
        {"thevent", 9, "iClearEventFlag", ClearEventFlag},
        E("thevent", 10, WaitEventFlag),
        E("thevent", 11, PollEventFlag),
        E("thevent", 13, ReferEventFlagStatus),
        {"thevent", 14, "iReferEventFlagStatus", ReferEventFlagStatus},
        E("timrman", 4, AllocHardTimer),
        E("timrman", 6, FreeHardTimer),
        E("timrman", 9, SetTimerCounter),
        E("timrman", 10, GetTimerCounter),
        E("timrman", 16, GetHardTimerIntrCode),
        E("timrman", 20, SetTimerHandler),
        E("timrman", 21, SetOverflowHandler),
        E("timrman", 22, SetupHardTimer),
        E("timrman", 23, StartHardTimer),
        E("timrman", 24, StopHardTimer),
        E("vblank", 4, WaitVblankStart),
#undef E
    };
    s->heap_start = 0x40000;
    s->heap_end = IOP_RAM_SIZE;
    s->intr_stack = mem_alloc(s, 0, 0x2000, 0) + 0x2000 - 0x40;
    for (size_t i = 0; i < sizeof table / sizeof *table; i++)
        host_add(s, table[i].lib, table[i].ordinal, table[i].name, table[i].fn);
}
