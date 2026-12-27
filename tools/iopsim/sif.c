/* SPDX-License-Identifier: MIT
 * The interface to the main processor: DMA to its memory (sifman) and remote calls from it (sifcmd). The host
 * plays the main processor. Structures of the calls are those of ps2sdk's sifrpc-common.h. */
#include "iopsim.h"

/* Offsets in the public structures. */
enum {
    SD_SID = 0,
    SD_FUNC = 4,
    SD_BUF = 8,
    SD_SIZE = 12,
    SD_CLIENT = 28,
    SD_PKT = 32,
    SD_FNO = 36,
    SD_RECVBUF = 40,
    SD_RSIZE = 44,
    SD_RMODE = 48,
    SD_RID = 52,
    SD_LINK = 56,
    SD_NEXT = 60,
    SD_BASE = 64,
    SD_WORDS = 17
};
enum { QD_THREAD = 0, QD_ACTIVE = 4, QD_LINK = 8, QD_START = 12, QD_END = 16, QD_NEXT = 20 };

static u64 transfer_time(const Sim *s, u32 size)
{
    return s->sif_latency + (u64)size * CLOCKS_PER_SECOND / s->sif_rate + 1;
}

/* ---- DMA to the main processor ---- */

enum { NOWHERE = 0xFFFFFFFF };      /* for a command's packet: the program that takes it is not here */

static u32 dma_enter(Sim *s, Irq *irq) { (void)s; irq->args[0] = irq->b; return irq->a; }

static void dma_done(Sim *s, u32 a, u32 b)
{
    (void)a; (void)b;
    SifDma *d = &s->dmas[s->dma_head];
    if (d->ee != NOWHERE) memcpy(s->ee + d->ee, d->data, (d->size + 15) & ~15u);
    if (crc32_of(s->ram + d->iop, d->size) != d->crc) trace_add(s, T_RACE, 4, 1u, d->ee, d->iop, d->size);
    free(d->data);
    d->data = NULL;
    s->dma_head = (s->dma_head + 1) % MAX_SIF_DMA;
    s->dma_count--;
    if (d->callback) irq_raise(s, dma_enter, NULL, d->callback, d->callback_arg);
}

static int dma_id(Sim *s)
{
    int id = ++s->dma_next_id & 0x7FFF;
    return id ? id : (s->dma_next_id = 1);
}

/* Queues the bytes at `iop`, of which `whole` are sent, and returns their place in the queue. */
static SifDma *dma_add(Sim *s, int id, u32 ee, u32 iop, const u8 *from, u32 size, u32 attr)
{
    u32 whole = (size + 15) & ~15u;
    SifDma *d = &s->dmas[(s->dma_head + s->dma_count++) % MAX_SIF_DMA];
    *d = (SifDma){.ee = ee,
                  .iop = iop,
                  .size = size,
                  .attr = attr,
                  .id = id,
                  .crc = crc32_of(from, size),
                  .data = calloc(1, whole + 1)};
    if (!d->data) abort();
    memcpy(d->data, from, iop + whole <= IOP_RAM_SIZE ? whole : size);
    if (s->dma_free < s->now) s->dma_free = s->now;
    s->dma_free += transfer_time(s, whole);
    event_add(s, s->dma_free, dma_done, 0, 0);
    return d;
}

static u32 set_dma(Sim *s, u32 list, u32 count, u32 callback, u32 arg)
{
    /* The console's list has 32 places; what does not fit is refused. */
    if (s->dma_count + S(count) > 32 || S(count) <= 0) return 0;
    int id = dma_id(s);
    for (u32 i = 0; i < count; i++) {
        u32 iop = mem_read32(s, list + 16 * i) & 0xFFFFFF, ee = mem_read32(s, list + 16 * i + 4) & 0x1FFFFFFF;
        u32 size = mem_read32(s, list + 16 * i + 8), attr = mem_read32(s, list + 16 * i + 12),
            whole = (size + 15) & ~15u;
        if (s->fault) return 0;
        if ((iop & 3) || (ee & 15) || whole > EE_RAM_SIZE || ee > EE_RAM_SIZE - whole) {
            sim_fault(s, "DMA to the main processor from %08x to %08x, %u bytes", iop, ee, size);
            return 0;
        }
        const u8 *from = mem_range(s, iop, size, 0);
        if (!from) return 0;
        Record *r = trace_add(s, T_SIF_DMA, 4, ee, iop, size, attr);
        trace_data(s, r, from, size);
        SifDma *d = dma_add(s, id, ee, iop, from, size, attr);
        if (i == count - 1) { d->callback = callback; d->callback_arg = arg; }
    }
    return (u32)id << 16 | (count & 0xFF);
}

static u32 sceSifSetDma(Sim *s, u32 *a) { return set_dma(s, a[0], a[1], 0, 0); }
static u32 sceSifSetDmaIntr(Sim *s, u32 *a) { return set_dma(s, a[0], a[1], a[2], a[3]); }

/* A command to the main processor: a packet of 16 to 112 bytes, whose first 16 are filled in here, and more data that
 * goes to `ee` before it. The trace has the packet behind those 16 bytes. */
static u32 sceSifSendCmd(Sim *s, u32 *a)
{
    u32 command = a[0], packet = a[1] & 0xFFFFFF, size = a[2], iop = a[3] & 0xFFFFFF, ee = HARG(4) & 0x1FFFFFFF,
        more = HARG(5);
    if (S(more) < 0) more = 0;
    if (size < 16 || size > 112 || s->dma_count + 2 > 32) return 0;
    if ((packet & 3) || (more && ((iop & 3) || (ee & 15) || more > EE_RAM_SIZE - 15 || ee > EE_RAM_SIZE - ((more + 15) & ~15u)))) {
        sim_fault(s, "command %08x to the main processor: packet %08x, %u bytes from %08x to %08x", command, packet, more, iop, ee);
        return 0;
    }
    const u8 *data = more ? mem_range(s, iop, more, 0) : NULL;
    if (s->fault) return 0;
    mem_write32(s, packet, size | more << 8);
    mem_write32(s, packet + 4, more ? ee : 0);
    mem_write32(s, packet + 8, command);
    const u8 *words = mem_range(s, packet, size, 0);
    if (!words) return 0;
    int id = dma_id(s);
    if (more) {
        trace_data(s, trace_add(s, T_SIF_DMA, 4, ee, iop, more, 0), data, more);
        dma_add(s, id, ee, iop, data, more, 0);
    }
    trace_data(s, trace_add(s, T_SIF_COMMAND, 5, command, size, more ? ee : 0, packet, more), words + 16, size - 16);
    dma_add(s, id, NOWHERE, packet, words, size, 0);
    return (u32)id << 16 | (more ? 2 : 1);
}

static u32 sceSifDmaStat(Sim *s, u32 *a)
{
    poll_call(s);
    for (int i = 0; i < s->dma_count; i++)
        if (s->dmas[(s->dma_head + i) % MAX_SIF_DMA].id == S(a[0]) >> 16) return i ? 1 : 0;
    return (u32)-1;
}

static u32 zero(Sim *s, u32 *a) { (void)s; (void)a; return 0; }
static u32 one(Sim *s, u32 *a) { (void)s; (void)a; return 1; }

/* ---- remote calls ---- */

static u32 sceSifSetRpcQueue(Sim *s, u32 *a)
{
    const u32 words[6] = {a[1]};
    u8 *p = mem_range(s, a[0], sizeof words, 1);
    if (!p) return 0;
    memcpy(p, words, sizeof words);
    u32 q = s->rpc_queue;
    if (!q) s->rpc_queue = a[0];
    else {
        while (mem_read32(s, q + QD_NEXT)) q = mem_read32(s, q + QD_NEXT);
        mem_write32(s, q + QD_NEXT, a[0]);
    }
    return 0;
}

static u32 sceSifRegisterRpc(Sim *s, u32 *a)
{
    u32 q = HARG(6);
    mem_write32(s, a[0] + SD_SID, a[1]);
    mem_write32(s, a[0] + SD_FUNC, a[2]);
    mem_write32(s, a[0] + SD_BUF, a[3]);
    mem_write32(s, a[0] + 16, HARG(4));
    mem_write32(s, a[0] + 20, HARG(5));
    mem_write32(s, a[0] + SD_LINK, 0);
    mem_write32(s, a[0] + SD_NEXT, 0);
    mem_write32(s, a[0] + SD_BASE, q);
    u32 at = q + QD_LINK;
    while (mem_read32(s, at)) at = mem_read32(s, at) + SD_LINK;
    mem_write32(s, at, a[0]);
    return 0;
}

static u32 unlink_from(Sim *s, u32 at, u32 item, u32 next)
{
    for (u32 p; (p = mem_read32(s, at)) != 0; at = p + next)
        if (p == item) { mem_write32(s, at, mem_read32(s, p + next)); return item; }
    return 0;
}
static u32 sceSifRemoveRpc(Sim *s, u32 *a) { return unlink_from(s, a[1] + QD_LINK, a[0], SD_LINK); }

static u32 sceSifRemoveRpcQueue(Sim *s, u32 *a)
{
    if (s->rpc_queue == a[0]) { s->rpc_queue = mem_read32(s, a[0] + QD_NEXT); return a[0]; }
    return s->rpc_queue ? unlink_from(s, s->rpc_queue + QD_NEXT, a[0], QD_NEXT) : 0;
}

static u32 server_find(Sim *s, u32 sid)
{
    for (u32 q = s->rpc_queue; q; q = mem_read32(s, q + QD_NEXT))
        for (u32 sd = mem_read32(s, q + QD_LINK); sd; sd = mem_read32(s, sd + SD_LINK))
            if (mem_read32(s, sd + SD_SID) == sid) return sd;
    return 0;
}

/* The call and its data are in the IOP's memory: queues the request and wakes the server's thread. */
static u32 call_enter(Sim *s, Irq *irq)
{
    RpcCall *c = &s->calls[irq->a];
    u32 sd = c->sd, q = mem_read32(s, sd + SD_BASE), last = mem_read32(s, q + QD_END);
    if (c->size) {
        u8 *to = mem_range(s, mem_read32(s, sd + SD_BUF), c->size, 1);
        if (!to) return 0;
        memcpy(to, c->payload, c->size);
    }
    mem_write32(s, sd + SD_NEXT, 0);
    mem_write32(s, mem_read32(s, q + QD_START) ? last + SD_NEXT : q + QD_START, sd);
    mem_write32(s, q + QD_END, sd);
    mem_write32(s, sd + SD_CLIENT, irq->a + 1);
    mem_write32(s, sd + SD_PKT, 0);
    mem_write32(s, sd + SD_FNO, c->fno);
    mem_write32(s, sd + SD_SIZE, c->size);
    mem_write32(s, sd + SD_RECVBUF, c->reply_ee);
    mem_write32(s, sd + SD_RSIZE, c->reply_size);
    mem_write32(s, sd + SD_RMODE, 1);
    mem_write32(s, sd + SD_RID, irq->a);
    if (S(mem_read32(s, q + QD_THREAD)) >= 0 && !mem_read32(s, q + QD_ACTIVE))
        thread_wakeup(s, S(mem_read32(s, q + QD_THREAD)));
    return 0;
}

static void call_arrives(Sim *s, u32 i, u32 b) { (void)b; irq_raise(s, call_enter, NULL, i, 0); }

static void reply_arrives(Sim *s, u32 i, u32 b)
{
    (void)b;
    RpcCall *c = &s->calls[i];
    if (c->reply_ee) memcpy(s->ee + c->reply_ee, c->reply, c->got);
    c->done = 1;
    c->end = s->now;
    s->stop = 1;
}

static u32 next_request(Sim *s, u32 q)
{
    u32 sd = mem_read32(s, q + QD_START);
    mem_write32(s, q + QD_ACTIVE, sd != 0);
    mem_write32(s, q + QD_START, sd ? mem_read32(s, sd + SD_NEXT) : 0);
    return sd;
}
static u32 sceSifGetNextRequest(Sim *s, u32 *a) { return next_request(s, a[0]); }

static void send_reply(Sim *s, u32 sd, u32 from)
{
    u32 i = mem_read32(s, sd + SD_RID), size = from ? mem_read32(s, sd + SD_RSIZE) : 0;
    if (i >= MAX_CALLS || !s->calls[i].used) { sim_fault(s, "a reply to a call that is not there"); return; }
    RpcCall *c = &s->calls[i];
    if (size > c->reply_size) {
        sim_fault(s, "a reply of %u bytes where %u were asked for", size, c->reply_size);
        return;
    }
    const u8 *p = size ? mem_range(s, from, size, 0) : NULL;
    if (size && !p) return;
    if (size) memcpy(c->reply, p, size);
    c->got = size;
    trace_data(s, trace_add(s, T_RPC_REPLY, 4, c->sid, c->fno, size, i), c->reply, size);
    event_add(s, s->now + transfer_time(s, size), reply_arrives, i, 0);
}

static void exec_returned(Sim *s, u32 v0, u32 sd, u32 b) { (void)b; send_reply(s, sd, v0); }

static void exec_request(Sim *s, u32 sd, ReturnFn done, u32 b)
{
    const u32 args[3] = {mem_read32(s, sd + SD_FNO), mem_read32(s, sd + SD_BUF), mem_read32(s, sd + SD_SIZE)};
    guest_call(s, context_now(s), mem_read32(s, sd + SD_FUNC), args, 3, done, sd, b);
}

static u32 sceSifExecRequest(Sim *s, u32 *a) { exec_request(s, a[0], exec_returned, 0); return 0; }

static void loop_returned(Sim *s, u32 v0, u32 sd, u32 q)
{
    /* The frame's return address is the loop itself, which goes on. */
    send_reply(s, sd, v0);
    s->current->ctx.regs.r[4] = q;
}

static u32 sceSifRpcLoop(Sim *s, u32 *a)
{
    if (s->in_intr) return (u32)KE_ILLEGAL_CONTEXT;
    u32 sd = next_request(s, a[0]);
    host_retry(s);
    if (sd) {
        /* Called again with its first return address when the function comes back. */
        exec_request(s, sd, loop_returned, a[0]);
    } else if (s->current->wakeups) {
        s->current->wakeups--;
    } else {
        thread_wait(s, TSW_SLEEP, 0);
    }
    return 0;
}

/* ---- reads of the main processor's memory ---- */

static void other_arrives(Sim *s, u32 rd, u32 thread)
{
    u32 from = mem_read32(s, rd + 16), to = mem_read32(s, rd + 20), size = mem_read32(s, rd + 24);
    u8 *p = mem_range(s, to, size, 1);
    if (p) memcpy(p, s->ee + (from & 0x1FFFFFFF), size);
    mem_write32(s, rd, 0);
    if (thread) { s->threads[thread - 1].ctx.regs.r[2] = 0; thread_ready(s, &s->threads[thread - 1], 0); }
}

static u32 sceSifGetOtherData(Sim *s, u32 *a)
{
    u32 size = a[3], mode = HARG(4), ee = a[1] & 0x1FFFFFFF;
    if (size > EE_RAM_SIZE || ee > EE_RAM_SIZE - size) {
        sim_fault(s, "read of the main processor's memory at %08x, %u bytes", a[1], size);
        return 0;
    }
    int wait = !(mode & 1);
    if (wait && s->in_intr) return (u32)-4;
    if (s->other_fault && s->other_fault - ee < size) return (u32)-1;
    trace_add(s, T_OTHER_DATA, 4, a[1], a[2], size, mode);
    mem_write32(s, a[0], 1);
    mem_write32(s, a[0] + 16, a[1]);
    mem_write32(s, a[0] + 20, a[2]);
    mem_write32(s, a[0] + 24, size);
    event_add(s, s->now + 2 * transfer_time(s, size), other_arrives, a[0],
              wait ? (u32)thread_id(s, s->current) : 0);
    if (wait) thread_wait(s, TSW_SIF, 0);
    return 0;
}

static u32 sceSifCheckStatRpc(Sim *s, u32 *a) { poll_call(s); return mem_read32(s, a[0]) != 0; }

void sif_init(Sim *s)
{
    static const HostEntry table[] = {
#define E(lib, ordinal, name) {lib, ordinal, #name, name}
        {"sifman", 4, "sceSifDma2Init", zero},  {"sifman", 5, "sceSifInit", zero},
        E("sifman", 7, sceSifSetDma),           E("sifman", 8, sceSifDmaStat),
        {"sifman", 29, "sceSifCheckInit", one}, E("sifman", 32, sceSifSetDmaIntr),
        {"sifcmd", 4, "sceSifInitCmd", zero},   {"sifcmd", 14, "sceSifInitRpc", zero},
        E("sifcmd", 12, sceSifSendCmd),         E("sifcmd", 13, sceSifSendCmd),
        E("sifcmd", 17, sceSifRegisterRpc),     E("sifcmd", 18, sceSifCheckStatRpc),
        E("sifcmd", 19, sceSifSetRpcQueue),     E("sifcmd", 20, sceSifGetNextRequest),
        E("sifcmd", 21, sceSifExecRequest),     E("sifcmd", 22, sceSifRpcLoop),
        E("sifcmd", 23, sceSifGetOtherData),    E("sifcmd", 24, sceSifRemoveRpc),
        E("sifcmd", 25, sceSifRemoveRpcQueue),
#undef E
    };
    for (size_t i = 0; i < sizeof table / sizeof *table; i++)
        host_add(s, table[i].lib, table[i].ordinal, table[i].name, table[i].fn);
}

void sif_free(Sim *s)
{
    for (int i = 0; i < MAX_CALLS; i++) { free(s->calls[i].payload); free(s->calls[i].reply); }
    for (int i = 0; i < MAX_SIF_DMA; i++) free(s->dmas[i].data);
}

/* ---- the host's side ---- */

#define API __attribute__((visibility("default")))

/* Sends a remote call. Returns its number, -1 when no module serves `sid`, -2 with too many calls, -3 for a
 * reply outside the memory, -4 while the service has another call. */
API int iopsim_rpc(Sim *s, u32 sid, u32 fno, const u8 *payload, u32 size, u32 reply_size, u32 reply_ee)
{
    u32 sd = server_find(s, sid);
    if (!sd) return -1;
    reply_ee &= 0x1FFFFFFF;
    if (reply_ee > EE_RAM_SIZE - reply_size) return -3;
    for (u32 i = 0; i < MAX_CALLS; i++)
        if (s->calls[i].used && s->calls[i].sd == sd && !s->calls[i].done) return -4;
    for (u32 i = 0; i < MAX_CALLS; i++) {
        RpcCall *c = &s->calls[i];
        if (c->used) continue;
        *c = (RpcCall){.used = 1,
                       .sd = sd,
                       .sid = sid,
                       .fno = fno,
                       .size = size,
                       .reply_size = reply_size,
                       .reply_ee = reply_ee,
                       .payload = malloc((size_t)size + 1),
                       .reply = calloc(1, (size_t)reply_size + 1),
                       .start = s->now};
        if (!c->payload || !c->reply) abort();
        memcpy(c->payload, payload, size);
        trace_data(s, trace_add(s, T_RPC_CALL, 4, sid, fno, size, i), payload, size);
        event_add(s, s->now + transfer_time(s, size), call_arrives, i, 0);
        return (int)i;
    }
    return -2;
}

/* -1 while a call is under way, else the bytes of its reply, and lets go of it. */
API int iopsim_rpc_result(Sim *s, int i, u8 *reply)
{
    RpcCall *c = &s->calls[i];
    if (!c->used || !c->done) return -1;
    memcpy(reply, c->reply, c->got);
    free(c->payload);
    free(c->reply);
    int got = (int)c->got;
    *c = (RpcCall){0};
    return got;
}
