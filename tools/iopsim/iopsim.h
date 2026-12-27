/* SPDX-License-Identifier: MIT
 * iopsim: a deterministic simulator of the PlayStation 2's IOP for testing sound modules.
 *
 * Time is counted in clocks of the IOP, 36,864,000 a second: a sample of the sound chip is 768 of them. Guest
 * code takes no time. Time moves on when every thread waits, and by a small step at each polling call.
 */
#ifndef IOPSIM_H
#define IOPSIM_H
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef int8_t s8;
typedef int16_t s16;
typedef int32_t s32;
typedef int64_t s64;

#define CLOCKS_PER_SECOND 36864000u
#define CLOCKS_PER_SAMPLE 768u
#define IOP_RAM_SIZE 0x200000u
#define EE_RAM_SIZE 0x2000000u
#define SPU_RAM_SIZE 0x200000u
#define NEVER (~(u64)0)

/* Host functions live at addresses outside RAM, two words each; the first is where every guest function
 * called by the simulator returns to. */
#define HOST_BASE 0x0F000000u
#define HOST_RETURN HOST_BASE
#define MAX_HOST 1024

/* Public error numbers of the IOP kernel (ps2sdk kerr.h). */
#define KE_OK 0
#define KE_ERROR (-1)
#define KE_ILLEGAL_CONTEXT (-100)
#define KE_ILLEGAL_INTRCODE (-101)
#define KE_CPUDI (-102)
#define KE_FOUND_HANDLER (-104)
#define KE_NOTFOUND_HANDLER (-105)
#define KE_NO_TIMER (-150)
#define KE_ILLEGAL_TIMERID (-151)
#define KE_ILLEGAL_SOURCE (-152)
#define KE_ILLEGAL_PRESCALE (-153)
#define KE_TIMER_BUSY (-154)
#define KE_TIMER_NOT_SETUP (-155)
#define KE_TIMER_NOT_INUSE (-156)
#define KE_NO_MEMORY (-400)
#define KE_ILLEGAL_ENTRY (-402)
#define KE_ILLEGAL_PRIORITY (-403)
#define KE_ILLEGAL_MODE (-405)
#define KE_ILLEGAL_THID (-406)
#define KE_UNKNOWN_THID (-407)
#define KE_UNKNOWN_SEMID (-408)
#define KE_UNKNOWN_EVFID (-409)
#define KE_DORMANT (-413)
#define KE_NOT_DORMANT (-414)
#define KE_NOT_WAIT (-416)
#define KE_RELEASE_WAIT (-418)
#define KE_SEMA_ZERO (-419)
#define KE_SEMA_OVF (-420)
#define KE_EVF_COND (-421)
#define KE_EVF_MULTI (-422)
#define KE_EVF_ILPAT (-423)
#define KE_WAIT_DELETE (-425)

typedef struct Sim Sim;

/* ---- processor ---- */

typedef struct {
    u32 r[32];
    u32 hi, lo;
    u32 pc, npc;        /* the next instruction and the one after it */
} Regs;

/* What to do when a guest function the simulator called returns with v0. */
typedef void (*ReturnFn)(Sim *s, u32 v0, u32 a, u32 b);
typedef struct {
    ReturnFn fn;
    u32 a, b;
    u32 ra, sp;         /* the state to go on with */
} Frame;

#define MAX_FRAMES 8
typedef struct {
    Regs regs;
    Frame frames[MAX_FRAMES];
    int depth;
    int intr_on;
    u32 quiet_calls;    /* host functions called since it last waited or asked how something is getting on */
} Context;

/* A host function: `a` is the first four arguments, HARG(n) any of them. The result goes to v0. */
typedef u32 (*HostFn)(Sim *s, u32 *a);
typedef struct {
    const char *lib;
    int ordinal;
    const char *name;
    HostFn fn;
} HostEntry;

/* ---- kernel ---- */

enum { THS_RUN = 1, THS_READY = 2, THS_WAIT = 4, THS_DORMANT = 16 };
enum { TSW_SLEEP = 1, TSW_DELAY, TSW_SEMA, TSW_EVENTFLAG, TSW_CD = 100, TSW_SIF, TSW_VBLANK };

typedef struct {
    int used, status, priority, init_priority, wait_type, wait_id, wakeups;
    int host;           /* made by the host for a call: ends in a result */
    u32 attr, option, entry, stack, stack_size, gp;
    u32 wait_bits, wait_mode, wait_result;      /* event flags */
    s64 order;          /* among the ready threads of a priority, and among those that wait */
    Context ctx;
} Thread;
#define MAX_THREADS 64

typedef struct { int used; u32 attr, option; s32 initial, count, max; } Sema;
#define MAX_SEMAS 256
typedef struct { int used; u32 attr, option, initial, bits; } EventFlag;
#define MAX_EVENT_FLAGS 64

typedef struct {
    int allocated, users, running, source, prescale, mode;
    u32 compare, handler, handler_arg, overflow, overflow_arg;
    u64 base;           /* when the counter was 0 */
} HardTimer;
#define NUM_TIMERS 6

typedef struct { u32 addr, size; } MemBlock;
#define MAX_BLOCKS 1024

typedef void (*EventFn)(Sim *s, u32 a, u32 b);
typedef struct { u64 time, seq; EventFn fn; u32 a, b; } Event;
#define MAX_EVENTS 256

/* An interrupt: `enter` runs on the host when it is taken and returns the guest handler to call with args, or
 * 0; `leave` gets the handler's result. */
typedef struct Irq Irq;
struct Irq {
    u32 (*enter)(Sim *s, Irq *irq);
    ReturnFn leave;
    u32 a, b;
    u32 args[4];
};
#define MAX_IRQS 256

/* ---- sound chip ---- */

enum { ENV_OFF, ENV_ATTACK, ENV_DECAY, ENV_SUSTAIN, ENV_RELEASE };

typedef struct { u16 raw; s16 now; u32 counter; } Volume;
typedef struct {
    Volume vol[2];
    u16 pitch, adsr1, adsr2;
    u32 ssa, lsa, block;        /* byte addresses; block is the frame being played */
    int lsa_fixed;              /* the loop address was written: loop start flags do not move it */
    int phase, level;
    u32 counter;                /* the envelope's */
    u32 fraction;               /* 12 bits */
    int index, flags;           /* the sample within the frame */
    s16 pcm[28];
    int decoded;
    s32 old1, old2, previous;
    s16 out;
    u32 starts;                 /* key-ons so far */
    u64 start_time, end_time;
} Voice;

typedef struct {
    int active, loop, half, armed;
    u32 base, size, pos;        /* the half's size and how much of it has been fetched */
    u64 start;                  /* when the first sample played, in samples */
    u32 fetched;                /* blocks of 256 samples since then for which the input has data */
} BlockTransfer;

typedef struct {
    u32 pmon, non, kon, koff, endx, vmixl, vmixel, vmixr, vmixer;
    u16 mmix, attr, evol[2], avol[2], bvol[2];
    Volume mvol[2];
    u32 esa, eea, tsa, irqa;
    s32 effect[6];              /* core, mode, depths, delay, feedback */
    u32 noise_counter;
    s16 noise;
    int irq_flag;
    /* transfers */
    int voice_busy, voice_done, voice_read, voice_clears;
    u32 voice_iop, voice_spu, voice_size, voice_crc;
    u32 callback, handler, handler_arg;
    BlockTransfer block;
} Core;

/* ---- trace ---- */

enum {
    T_SD_INIT = 1,
    T_SET_PARAM,
    T_SET_SWITCH,
    T_SET_ADDR,
    T_CORE_ATTR,
    T_EFFECT,
    T_CLEAR_EFFECT,
    T_CLEAN_EFFECT,
    T_VOICE_TRANS,
    T_BLOCK_TRANS,
    T_VOICE_END,
    T_CD_READ,
    T_CD_COMMAND,
    T_CD_DONE,
    T_SIF_DMA,
    T_RPC_CALL,
    T_RPC_REPLY,
    T_PRINTF,
    T_CALLBACK,
    T_HOOK,
    T_LOW_MEMORY,
    T_OTHER_DATA,
    T_HANDLER,
    T_TIMER,
    T_FILE,
    T_RACE,
    T_DMA_DONE,
    T_SIF_COMMAND
};

typedef struct {
    u64 time;
    u32 tick;
    u16 kind;
    s16 context;        /* the thread that did it, 0 for an interrupt, -1 for the hardware */
    u32 a[6];
    u32 crc;
    u32 data, size;     /* place in the data the trace holds */
} Record;

/* ---- other modules ---- */

typedef struct {
    int used;
    u32 sd, sid, fno, size, reply_size, reply_ee, got;
    u8 *payload, *reply;
    int done;
    u64 start, end;
} RpcCall;
#define MAX_CALLS 64

typedef struct {
    u32 ee, iop, size, attr, crc;
    int id, last;
    u8 *data;
    u32 callback, callback_arg;
} SifDma;
#define MAX_SIF_DMA 64

typedef struct { int used; FILE *f; u64 base; u32 size, pos; } File;
#define MAX_FILES 32

typedef struct { u32 lbn, count, error; int times; } CdFault;
#define MAX_CD_FAULTS 32

typedef struct {
    char name[9];
    u16 version;
    int count;
    u32 *functions;
    u32 table;
} Library;
#define MAX_LIBRARIES 32

typedef struct {
    char name[64];
    u32 version, base, size, text_size, entry, gp;
} Module;
#define MAX_MODULES 16

struct Sim {
    u8 *ram, *ee, *spu;
    u64 now, limit;
    u32 tick;

    /* options */
    u64 poll_step, sif_latency, cd_seek, cd_stop, guard;
    u64 sif_rate, spu_rate, cd_rate;    /* bytes a second */
    u64 tick_after, tick_at;    /* after how many more calls or instructions of threads 1/240 s goes by, 0 for never */
    u32 other_fault;    /* an address of the main processor whose reads by sceSifGetOtherData are refused */
    int strict, pal, mix;
    u32 low_memory;
    int clear_filler;           /* whether what a transfer takes along to fill 64 bytes counts as zeros */
    int crc_to_end;             /* whether the crc of a stream's piece leaves out what is behind its end */
    int clear_memory;           /* whether AllocSysMemory gives out zeros */

    /* processor and scheduler */
    int leave, stop, fault;
    char message[4096];
    u64 instructions, guard_start;
    Thread threads[MAX_THREADS];
    Thread *current;
    s64 order_front, order_back;
    Context intr;
    int in_intr, in_event;
    Irq irqs[MAX_IRQS];
    int irq_head, irq_count;
    Event events[MAX_EVENTS];
    int event_count;
    u64 event_seq;
    HostEntry host[MAX_HOST];
    int host_count;
    u32 host_call;      /* the address of the host function that runs */
    u32 gp;
    u32 *hooks;         /* a bit a word of RAM, or NULL */
    u32 *reached;       /* the same for the instructions that have run */

    Sema semas[MAX_SEMAS];
    EventFlag flags[MAX_EVENT_FLAGS];
    HardTimer timers[NUM_TIMERS];
    MemBlock blocks[MAX_BLOCKS];
    int block_count;
    u32 heap_start, heap_end, intr_stack;

    Module modules[MAX_MODULES];
    int module_count;
    Library libraries[MAX_LIBRARIES];
    int library_count;

    /* sound chip */
    Core cores[2];
    Voice voices[48];
    u64 samples;        /* made so far */
    int spu_busy, spdif_mode;
    u32 irq_callback, irq_handler, irq_handler_arg;
    s16 *wav;
    u64 wav_count, wav_room;
    int wav_on;
    s16 spu_out[48][256], spu_noise[2][256];

    /* main processor */
    u32 rpc_queue;
    RpcCall calls[MAX_CALLS];
    SifDma dmas[MAX_SIF_DMA];
    int dma_head, dma_count, dma_next_id;
    u64 dma_free;

    /* disc */
    FILE *iso;
    char root[1024];
    u32 iso_sectors;
    int cd_busy, cd_function, cd_error, cd_next_error;
    u32 cd_lbn, cd_count, cd_buffer, cd_head, cd_callback, cd_copied;
    u64 cd_start;       /* when the first sector begins to arrive */
    CdFault cd_faults[MAX_CD_FAULTS];
    File files[MAX_FILES];

    /* trace */
    Record *trace;
    u32 trace_count, trace_room;
    u8 *data;
    u32 data_count, data_room;
};

#define S(n) ((s32)(n))
#define HARG(n) host_arg(s, a, n)

/* core.c */
void sim_fault(Sim *s, const char *format, ...) __attribute__((format(printf, 2, 3)));
u8 *mem_range(Sim *s, u32 addr, u32 size, int write);
u32 mem_read32(Sim *s, u32 addr);
void mem_write32(Sim *s, u32 addr, u32 value);
void mem_write16(Sim *s, u32 addr, u32 value);
int mem_string(Sim *s, u32 addr, char *out, int room);
u32 crc32_of(const u8 *p, u32 size);
Record *trace_add(Sim *s, int kind, int n, ...);
void trace_data(Sim *s, Record *r, const void *data, u32 size);
void event_add(Sim *s, u64 time, EventFn fn, u32 a, u32 b);
void event_cancel(Sim *s, EventFn fn, u32 a);
u64 event_next(const Sim *s);
void irq_raise(Sim *s, u32 (*enter)(Sim *, Irq *), ReturnFn leave, u32 a, u32 b);
void time_step(Sim *s, u64 step);
void wait_busy(Sim *s);
void poll_call(Sim *s);
Context *context_now(Sim *s);
void guest_call(Sim *s, Context *c, u32 fn, const u32 *args, int nargs, ReturnFn done, u32 a, u32 b);
u32 host_arg(Sim *s, const u32 *a, int n);
u32 host_add(Sim *s, const char *lib, int ordinal, const char *name, HostFn fn);
u32 host_find(Sim *s, const char *lib, int ordinal);
u32 import_find(Sim *s, const char *lib, int ordinal);
void host_retry(Sim *s);

/* cpu.c */
void cpu_run(Sim *s, Context *c);

/* kernel.c */
void kernel_init(Sim *s);
u32 mem_alloc(Sim *s, int mode, u32 size, u32 addr);
int mem_free(Sim *s, u32 addr);
void thread_ready(Sim *s, Thread *t, int front);
void thread_wait(Sim *s, int type, int id);
void thread_wake_all(Sim *s, int type, int id, u32 v0);
Thread *thread_first_waiting(Sim *s, int type, int id);
int thread_id(const Sim *s, const Thread *t);
int thread_wakeup(Sim *s, int id);
void thread_exit(Sim *s, Thread *t);
Thread *thread_new(Sim *s, u32 entry, int priority, u32 stack_size, u32 gp);
void thread_start(Sim *s, Thread *t, const u32 *args, int nargs);

/* lib.c, sif.c, cdvd.c, spu2.c, libsd.c */
void lib_init(Sim *s);
void sif_init(Sim *s);
void cdvd_init(Sim *s);
void libsd_init(Sim *s);
int cd_find_file(Sim *s, const char *path, u32 *lbn, u32 *size);
void spu_reset(Sim *s);
void spu_sync(Sim *s);
void spu_key_on(Sim *s, int core, u32 mask);
void spu_key_off(Sim *s, int core, u32 mask);
void spu_set_volume(Volume *v, u16 raw);
u32 spu_nax(const Voice *v);
void spu_set_nax(Sim *s, int n, u32 address);
void sif_free(Sim *s);

#endif
