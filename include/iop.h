/* SPDX-License-Identifier: MIT
 *
 * What the driver uses of the console's own modules. Names, numbers and structures are the public ones, as in
 * ps2sdk's headers; src/imports.S has the table that connects them. */
#ifndef IOP_H
#define IOP_H

#include "types.h"

/* sysmem */
enum { ALLOC_FIRST = 0, ALLOC_LAST = 1 };
void *AllocSysMemory(int mode, int size, void *at);
int FreeSysMemory(void *memory);
u32 QueryMaxFreeMemSize(void);

/* intrman; CpuSuspendIntr returns an error, and does its work, when interrupts are off already */
enum { KE_CPUDI = -102 };
int CpuDisableIntr(void);
int CpuEnableIntr(void);
int CpuSuspendIntr(int *state);
int CpuResumeIntr(int state);

/* ioman */
enum { O_RDONLY = 1, SEEK_SET = 0 };
int open(const char *name, int flags);
int close(int file);
int read(int file, void *to, int size);
int lseek(int file, int offset, int whence);

/* loadcore */
struct export_table;
int RegisterLibraryEntries(struct export_table *table);

/* sifman */
struct sif_dma {
    void *from, *to;
    int size, attr;
};
int sceSifInit(void);
int sceSifCheckInit(void);
int sceSifDmaStat(int id);          /* negative when it is over */
int sceSifSetDmaIntr(struct sif_dma *list, int count, void (*done)(void *arg), void *arg);

/* sifcmd */
typedef void *(*rpc_function)(int number, void *arguments, int size);
struct rpc_queue {
    int thread, active;
    void *link, *start, *end;
    struct rpc_queue *next;
};
struct rpc_server {
    int service;
    rpc_function function;
    void *buffer;
    int size;
    rpc_function cancel;
    void *cancel_buffer;
    int words[11];
};
struct sif_receive {
    void *packet;
    u32 rpc_id;
    int semaphore;
    u32 mode;
    void *from, *to;
    int size;
};
void sceSifInitRpc(int mode);
void sceSifRegisterRpc(struct rpc_server *server, int service, rpc_function function, void *buffer,
                       rpc_function cancel, void *cancel_buffer, struct rpc_queue *queue);
void sceSifSetRpcQueue(struct rpc_queue *queue, int thread);
void sceSifRpcLoop(struct rpc_queue *queue);
int sceSifGetOtherData(struct sif_receive *state, const void *from, void *to, int size, int mode);

/* stdio */
int printf(const char *format, ...) __attribute__((format(printf, 1, 2)));

/* sysclib */
void *memcpy(void *to, const void *from, size_t size);
void *memmove(void *to, const void *from, size_t size);
void *memset(void *to, int value, size_t size);
int strncmp(const char *a, const char *b, size_t size);
long strtol(const char *text, char **end, int base);

/* thbase */
#define TH_C 0x02000000
struct thread_param {
    u32 attr, option;
    void (*entry)(void *arg);
    u32 stack_size;
    u32 priority;
};
struct sys_clock {
    u32 low, high;
};
int CreateThread(struct thread_param *param);
int DeleteThread(int thread);
int StartThread(int thread, void *arg);
int TerminateThread(int thread);
int GetThreadId(void);
int SleepThread(void);
int WakeupThread(int thread);
int iWakeupThread(int thread);
int DelayThread(int microseconds);
void USec2SysClock(u32 microseconds, struct sys_clock *clock);

/* thsemap */
enum { SA_THPRI = 1 };                  /* the most urgent thread first, not the one that has waited longest */
struct sema_param {
    u32 attr, option;
    int initial, max;
};
int CreateSema(struct sema_param *param);
int DeleteSema(int sema);
int SignalSema(int sema);
int iSignalSema(int sema);
int WaitSema(int sema);
int PollSema(int sema);

/* timrman */
enum { TC_SYSCLOCK = 1 };
int AllocHardTimer(int source, int bits, int prescale);
int FreeHardTimer(int timer);
int SetTimerHandler(int timer, u32 compare, u32 (*handler)(void *arg), void *arg);
int SetupHardTimer(int timer, int source, int mode, int prescale);
int StartHardTimer(int timer);
int StopHardTimer(int timer);

/* cdvdman */
struct cd_mode {
    u8 tries, spin, pattern, unused;
};
enum { CD_READ_DONE = 1 };                                  /* what the callback gets after a read */
enum { CD_SYNC_WAIT = 0, CD_SYNC_POLL = 1, CD_SYNC_WAIT_COMMAND = 0x10, CD_SYNC_POLL_COMMAND = 0x11 };
int sceCdRead(u32 sector, u32 count, void *to, struct cd_mode *mode);
int sceCdGetError(void);
int sceCdSearchFile(void *file, const char *path);          /* 0 if there is none, else fills 36 bytes */
int sceCdStatus(void);
int sceCdSync(int mode);
int sceCdStop(void);
int sceCdBreak(void);
void *sceCdCallback(void (*function)(int reason));

/* libsd. An entry is a register's number, plus the core and twice the voice of the core for those of
 * voices. */
enum {
    SD_VOLL = 0x0000, SD_VOLR = 0x0100, SD_PITCH = 0x0200, SD_ADSR1 = 0x0300, SD_ADSR2 = 0x0400,
    SD_ENVX = 0x0500, SD_MMIX = 0x0800, SD_MVOLL = 0x0980, SD_MVOLR = 0x0A80, SD_EVOLL = 0x0B80,
    SD_EVOLR = 0x0C80, SD_AVOLL = 0x0D80, SD_AVOLR = 0x0E80, SD_BVOLL = 0x0F80, SD_BVOLR = 0x1080,
    SD_NON = 0x1400, SD_KON = 0x1500, SD_KOFF = 0x1600, SD_VMIXL = 0x1800, SD_VMIXEL = 0x1900,
    SD_VMIXR = 0x1A00, SD_VMIXER = 0x1B00, SD_EEA = 0x1D00, SD_SSA = 0x2040, SD_LSAX = 0x2140, SD_NAX = 0x2240
};
enum { SD_CORE_EFFECT_ENABLE = 2, SD_CORE_NOISE_CLOCK = 8, SD_CORE_SPDIF_MODE = 10 };
enum { SD_SPDIF_COPY_PROHIBIT = 0x80, SD_SPDIF_MEDIA_DVD = 0x800 };
enum { SD_TRANS_WRITE = 0, SD_TRANS_STOP = 2, SD_TRANS_WRITE_FROM = 3, SD_TRANS_LOOP = 0x10 };
struct sd_effect {
    int core, mode;
    s16 depth_left, depth_right;
    int delay, feedback;
};
typedef int (*sd_transfer_handler)(int channel, void *arg);
int sceSdInit(int flag);
void sceSdSetParam(u16 entry, u16 value);
u16 sceSdGetParam(u16 entry);
void sceSdSetSwitch(u16 entry, u32 value);
u32 sceSdGetSwitch(u16 entry);
void sceSdSetAddr(u16 entry, u32 value);
u32 sceSdGetAddr(u16 entry);
void sceSdSetCoreAttr(u16 entry, u16 value);
u16 sceSdNote2Pitch(u16 center_note, u16 center_fine, u16 note, s16 fine);
int sceSdVoiceTrans(s16 channel, u16 mode, void *iop, u32 spu, u32 size);
int sceSdBlockTrans(s16 channel, u16 mode, void *iop, u32 size, void *from);
u32 sceSdVoiceTransStatus(s16 channel, s16 wait);
u32 sceSdBlockTransStatus(s16 channel, s16 wait);
int sceSdSetEffectAttr(int core, const struct sd_effect *effect);
int sceSdClearEffectWorkArea(int core, int channel, int mode);
sd_transfer_handler sceSdSetTransIntrHandler(int channel, sd_transfer_handler handler, void *arg);

#endif
