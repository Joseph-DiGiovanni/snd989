/* SPDX-License-Identifier: MIT
 * The disc drive behind cdvdman, reading an image file. A command takes cd_seek clocks unless it goes on
 * where the last one stopped, and then its sectors at cd_rate. Names and numbers are those of ps2sdk's
 * libcdvd-common.h. */
#include "iopsim.h"

enum { READ = 1, SEEK = 4, STANDBY, STOP, PAUSE, BREAK };
enum { ERROR_NONE = 0, ERROR_ABORT = 1, ERROR_NO_DISC = 0x12, ERROR_PLACE = 0x20 };

static u64 sector_clocks(const Sim *s, u32 count)
{
    return (u64)count * 2048 * CLOCKS_PER_SECOND / s->cd_rate;
}

/* Puts the sectors that have arrived by now into memory. */
static void cd_deliver(Sim *s, u32 upto)
{
    if (s->cd_function != READ) return;
    if (upto > s->cd_count) upto = s->cd_count;
    if (upto <= s->cd_copied) return;
    u32 n = (upto - s->cd_copied) * 2048;
    u8 *to = mem_range(s, s->cd_buffer + s->cd_copied * 2048, n, 1);
    if (!to) return;
    fseeko(s->iso, (off_t)(s->cd_lbn + s->cd_copied) * 2048, SEEK_SET);
    size_t got = fread(to, 1, n, s->iso);
    memset(to + got, 0, n - got);
    s->cd_copied = upto;
}

static u32 cd_enter(Sim *s, Irq *irq)
{
    s->cd_busy = 0;
    s->cd_error = s->cd_next_error;
    trace_add(s, T_CD_DONE, 2, irq->a, (u32)s->cd_error);
    thread_wake_all(s, TSW_CD, 0, 0);
    thread_wake_all(s, TSW_CD, 1, 2);
    irq->args[0] = irq->a;
    return s->cd_callback;
}

static void cd_over(Sim *s, u32 function, u32 b)
{
    (void)b;
    if (function == READ && s->cd_next_error == ERROR_NONE) cd_deliver(s, s->cd_count);
    if (function == READ || function == BREAK) s->cd_head = s->cd_lbn + s->cd_copied;
    irq_raise(s, cd_enter, NULL, function, 0);
}

static void cd_command(Sim *s, int function, u64 time)
{
    s->cd_busy = 1;
    s->cd_function = function;
    s->cd_error = s->cd_next_error = ERROR_NONE;
    s->cd_copied = 0;
    if (!s->iso) s->cd_next_error = ERROR_NO_DISC;
    event_add(s, s->now + time, cd_over, (u32)function, 0);
}

static u32 sceCdRead(Sim *s, u32 *a)
{
    u32 mode = a[3] ? mem_read32(s, a[3]) : 0, result = !s->cd_busy;
    trace_add(s, T_CD_READ, 6, a[0], a[1], a[2], mode & 255, mode >> 8 & 0xFFFF, result);
    if (s->fault || !result) return 0;
    if (mode >> 16 & 255) {
        sim_fault(s, "disc reads of sectors other than 2048 bytes are not simulated");
        return 0;
    }
    if (a[1] > IOP_RAM_SIZE / 2048 || !mem_range(s, a[2], a[1] * 2048, 1)) {
        sim_fault(s, "disc read of %u sectors to %08x", a[1], a[2]);
        return 0;
    }
    s->cd_lbn = a[0];
    s->cd_count = a[1];
    s->cd_buffer = a[2];
    u64 seek = a[0] == s->cd_head ? CLOCKS_PER_SECOND / 10000 : s->cd_seek;
    s->cd_start = s->now + seek;
    cd_command(s, READ, seek + sector_clocks(s, a[1]));
    u32 bad = a[1];     /* the first sector that fails */
    CdFault *fault = NULL;
    for (int i = 0; i < MAX_CD_FAULTS; i++) {
        CdFault *f = &s->cd_faults[i];
        if (!f->times || f->lbn >= a[0] + a[1] || f->lbn + f->count <= a[0]) continue;
        u32 at = f->lbn > a[0] ? f->lbn - a[0] : 0;
        if (!fault || at < bad) { bad = at; fault = f; }
    }
    if (fault) {
        if (fault->times > 0) fault->times--;
        s->cd_next_error = (int)fault->error;
    } else if (s->iso && (a[0] >= s->iso_sectors || a[1] > s->iso_sectors - a[0])) {
        bad = a[0] >= s->iso_sectors ? 0 : s->iso_sectors - a[0];
        s->cd_next_error = ERROR_PLACE;
    }
    if (s->cd_next_error) {
        event_cancel(s, cd_over, READ);
        event_add(s, s->cd_start + sector_clocks(s, bad), cd_over, READ, 0);
        if (s->iso) cd_deliver(s, bad);
    }
    return 1;
}

static u32 command(Sim *s, int function, u64 time)
{
    u32 result = !s->cd_busy;
    trace_add(s, T_CD_COMMAND, 2, (u32)function, result);
    if (result) cd_command(s, function, time);
    return result;
}

static u32 sceCdStop(Sim *s, u32 *a) { (void)a; s->cd_head = ~0u; return command(s, STOP, s->cd_stop); }
static u32 sceCdPause(Sim *s, u32 *a) { (void)a; return command(s, PAUSE, CLOCKS_PER_SECOND / 1000); }
static u32 sceCdStandby(Sim *s, u32 *a) { (void)a; return command(s, STANDBY, s->cd_seek); }
static u32 sceCdSeek(Sim *s, u32 *a)
{
    if (!s->cd_busy) s->cd_head = a[0];
    return command(s, SEEK, s->cd_seek);
}

/* Ends the command under way; the sectors that have come stay. Its callback gets BREAK. */
static u32 sceCdBreak(Sim *s, u32 *a)
{
    (void)a;
    trace_add(s, T_CD_COMMAND, 2, (u32)BREAK, (u32)s->cd_busy);
    if (!s->cd_busy) { s->cd_error = ERROR_ABORT; return 1; }
    for (int i = 0; i < s->irq_count; i++)
        if (s->irqs[(s->irq_head + i) % MAX_IRQS].enter == cd_enter) return 1;     /* it has just ended */
    if (s->iso && s->now > s->cd_start && !s->cd_next_error)
        cd_deliver(s, (u32)((s->now - s->cd_start) * s->cd_rate / (2048ull * CLOCKS_PER_SECOND)));
    event_cancel(s, cd_over, (u32)s->cd_function);
    s->cd_next_error = ERROR_ABORT;
    event_add(s, s->now + CLOCKS_PER_SECOND / 1000, cd_over, BREAK, 0);
    return 1;
}

static u32 sceCdGetError(Sim *s, u32 *a) { (void)a; return (u32)s->cd_error; }

static u32 sceCdSync(Sim *s, u32 *a)
{
    if ((a[0] & 15) == 1) { poll_call(s); return (u32)s->cd_busy; }
    if (!s->cd_busy) return 0;
    if (s->in_intr) { host_retry(s); wait_busy(s); return 0; }
    thread_wait(s, TSW_CD, 0);
    return 0;
}

static u32 sceCdDiskReady(Sim *s, u32 *a)
{
    if (a[0] == 0 && s->cd_busy && !s->in_intr) { thread_wait(s, TSW_CD, 1); return 0; }
    poll_call(s);
    return s->cd_busy || !s->iso ? 6 : 2;
}

static u32 sceCdStatus(Sim *s, u32 *a)
{
    (void)a;
    poll_call(s);
    return s->cd_busy ? (s->now < s->cd_start ? 0x12 : 6) : 0x0A;
}

static u32 sceCdGetReadPos(Sim *s, u32 *a)
{
    (void)a;
    poll_call(s);
    if (!s->cd_busy || s->cd_function != READ || s->now <= s->cd_start) return 0;
    u64 n = (s->now - s->cd_start) * s->cd_rate / (2048ull * CLOCKS_PER_SECOND);
    return (u32)(n < s->cd_count ? n : s->cd_count) * 2048;
}

static u32 sceCdCallback(Sim *s, u32 *a)
{
    u32 old = s->cd_callback;
    s->cd_callback = a[0];
    trace_add(s, T_HANDLER, 3, 0u, 0u, (u32)(a[0] != 0));
    return old;
}

static u32 sceCdInit(Sim *s, u32 *a) { (void)s; (void)a; return 1; }
static u32 sceCdMmode(Sim *s, u32 *a) { (void)s; (void)a; return 1; }
static u32 sceCdGetDiskType(Sim *s, u32 *a) { (void)a; return s->iso ? 0x14 : 0; }

/* Finds a file in the image's ISO 9660 file system by a path such as \DIR\NAME.EXT;1. */
int cd_find_file(Sim *s, const char *path, u32 *lbn, u32 *size)
{
    u8 sector[2048];
    u32 at, left;
    if (!s->iso) return 0;
    fseeko(s->iso, 16 * 2048, SEEK_SET);
    if (fread(sector, 1, 2048, s->iso) != 2048 || memcmp(sector + 1, "CD001", 5)) return 0;
    memcpy(&at, sector + 156 + 2, 4);
    memcpy(&left, sector + 156 + 10, 4);
    for (;;) {
        while (*path == '\\' || *path == '/') path++;
        size_t n = strcspn(path, "\\/");
        int last = !path[n], hit = 0;
        size_t plain = strcspn(path, ";");
        if (plain > n) plain = n;
        for (; left && !hit; at++, left -= left < 2048 ? left : 2048) {
            fseeko(s->iso, (off_t)at * 2048, SEEK_SET);
            if (fread(sector, 1, 2048, s->iso) != 2048) return 0;
            for (u32 p = 0; p < 2048 && sector[p]; p += sector[p]) {
                const char *name = (const char *)sector + p + 33;
                size_t length = sector[p + 32], bare = 0;
                while (bare < length && name[bare] != ';') bare++;
                if (bare != plain) continue;
                size_t k = 0;
                while (k < plain && (name[k] & ~32) == (path[k] & ~32)) k++;
                if (k != plain) continue;
                memcpy(lbn, sector + p + 2, 4);
                memcpy(size, sector + p + 10, 4);
                hit = 1;
                break;
            }
        }
        if (!hit) return 0;
        if (last) return 1;
        at = *lbn;
        left = *size;
        path += n;
    }
}

static u32 sceCdSearchFile(Sim *s, u32 *a)
{
    char path[1024];
    u32 lbn, size;
    if (mem_string(s, a[1], path, sizeof path) < 0 || !cd_find_file(s, path, &lbn, &size)) return 0;
    u8 *out = mem_range(s, a[0], 32, 1);
    if (!out) return 0;
    memset(out, 0, 32);
    memcpy(out, &lbn, 4);
    memcpy(out + 4, &size, 4);
    const char *name = strrchr(path, '\\');
    name = name ? name + 1 : path;
    memcpy(out + 8, name, strnlen(name, 15));
    return 1;
}

void cdvd_init(Sim *s)
{
    static const HostEntry table[] = {
#define E(ordinal, name) {"cdvdman", ordinal, #name, name}
        E(4, sceCdInit),       E(5, sceCdStandby),     E(6, sceCdRead),        E(7, sceCdSeek),
        E(8, sceCdGetError),   E(10, sceCdSearchFile), E(11, sceCdSync),       E(12, sceCdGetDiskType),
        E(13, sceCdDiskReady), E(15, sceCdStop),       E(28, sceCdStatus),     E(37, sceCdCallback),
        E(38, sceCdPause),     E(39, sceCdBreak),      E(44, sceCdGetReadPos), E(75, sceCdMmode),
#undef E
    };
    s->cd_head = ~0u;
    for (size_t i = 0; i < sizeof table / sizeof *table; i++)
        host_add(s, table[i].lib, table[i].ordinal, table[i].name, table[i].fn);
}
