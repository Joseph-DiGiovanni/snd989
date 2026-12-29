/* SPDX-License-Identifier: MIT */
#ifndef STREAM_H
#define STREAM_H

#include "disc.h"
#include "feed.h"
#include "sound.h"
#include "transfer.h"

enum { LEFT_PAN = 270, RIGHT_PAN = 90 };        /* of the two channels of a stereo pair */

/* A stream plays files, one after another. A file has a buffer for each of its channels. A buffer has two
 * halves in the sound chip's memory, which its voice plays in turn, and two in the IOP's, in which the next
 * pieces wait. */

enum { HALVES = 2, STREAM_PARTS = 16 };

struct stream_buffer;

/* A half of a buffer, and the piece of the file that is on its way through it */
struct stream_half {
    struct disc_request read;
    struct transfer send;
    struct stream_buffer *buffer;
    u8 *data;                   /* in the IOP's memory */
    u8 *piece;                  /* what is sent: there, or where the file itself lies in the IOP's memory */
    u8 *flagged[3];             /* blocks' flags that are changed there while the piece is sent, */
    u8 kept_flags[3];           /* and what they were */
    u8 flag_count;
    u8 row;                     /* buffers from this one on that the read or transfer is for */
    u32 chip;                   /* in the chip's */
    s32 length;                 /* bytes of sound of the piece in the IOP, below 0 for the end of a loop */
    volatile u8 state;
    bool in_chip;               /* there is a piece of the file in the chip */
    bool last;                  /* the piece ends the file */
    bool ends_round;            /* or, of a file that is joined, this time around */
    volatile bool read_due;     /* the next piece is to be read as soon as this one has gone */
    u16 cut;                    /* bytes to leave out at the beginning, where a loop starts over */
    u16 joined_sectors;         /* the start of the file is read behind its end, so many sectors of it */
    u8 behind[16];              /* what the half has held there, if the end is less than a block */
};
enum half_state { HALF_FREE, HALF_READING, HALF_FULL, HALF_SENDING };

struct stream_buffer {
    struct stream_buffer *next;         /* the next channel of the file */
    struct stream_file *file;           /* NULL while nobody has it */
    struct stream *stream;              /* that has it, or had it last */
    struct stream_half halves[HALVES];
    u32 place;                          /* of the first sector */
    struct feed feed;                   /* where it comes from if not from there */
    u32 head;                           /* bytes in front of the sound: the offset and the file's header; none
                                         * in a VPK, which has a sector for them */
    u32 total;                          /* bytes up to the end of the sound */
    u32 next_offset;                    /* of the next piece to read */
    bool cut_next;                      /* the next piece is the start of the file again */
    volatile bool last_in_chip;
    /* its own part of the volume */
    u8 volume, part;
    s16 pan;                            /* like the two before it the last one's until the header is known */
    /* The file's own ones, on the scale of 127, count in its first buffer. They stay there when a buffer is
     * given back, and a VPK that begins with another buffer than the one its header was read into has those of
     * the file before. */
    s8 file_volume;
    s16 file_pan;
    /* what the voice does */
    u8 playing_half;
    bool watched;
    bool seen_incomplete;               /* it has been looked at while pieces of the file were to come */
    u8 early_ticks;                     /* in which it was in the other half too soon after a change, or in neither */
    u8 idle_ticks;                      /* for which all is in the chip, but the voice has not got on */
    u32 last_address;                   /* in the chip */
    u32 last_seen;                      /* the same, but a new start of the voice does not set it back */
    u32 played;                         /* bytes since the start, by the original's count */
    u32 changed_at;                     /* tick of the last change of halves */
};

/* READY is for a file behind a VPK: its voices have begun, silent and without pitch, and wait for its turn.
 * SPENT is a file that never plays, though it has its turn; see stream_piece_arrived. */
enum file_state { FILE_NONE, FILE_LOADING, FILE_READY, FILE_SPENT, FILE_PLAYING, FILE_ENDED };
struct stream_file {
    volatile u8 state;
    volatile bool reads_header;
    bool row_moved;                     /* a VPK whose header was read into another buffer than its first */
    bool interleaved;                   /* a VPK, whose channels are read together */
    bool loop, joined;                  /* joined: the end goes on into the start */
    bool endless;                       /* it goes on in the same way, whatever its header says */
    bool reverb;
    bool ignore_errors;
    u8 medium;
    u8 channel_count;
    u8 tag;
    u32 rate, size;                     /* bytes of sound of a channel */
    struct stream_buffer *buffers;      /* the first channel's */
    struct stream *stream;
    u8 voice_count;                     /* none for a file that takes over those of the one before it */
    u8 voices[VOICES];                  /* numbers */
};

/* A file that waits; the two of a stereo pair are neighbors. */
struct queued_file {
    struct queued_file *next;
    u32 place;
    u16 offset;
    bool has_right;                     /* the next one is the right channel */
    u8 tag;
    s32 volume;
    s16 pan;
    u32 flags;
};

/* A part of a VPK, which the game can change by its number */
struct stream_part {
    s8 volume;
    s16 pan;
};

struct stream {
    struct sound sound;
    struct stream_file files[2];        /* the present one and the next one */
    u8 present;
    u8 channel_count;                   /* that files queued now may have */
    bool has_begun;
    bool settled;                       /* the voices of the present file have had a tick for their key-ons */
    bool twin;                          /* a second voice plays the first one's data */
    bool not_ahead, own_volumes;        /* flags that hold for all of its files once one has them */
    struct stream_part parts[STREAM_PARTS];
    struct queued_file *queue;
};

/* The memory for all streams */
struct stream_memory {
    s32 count;                          /* of buffers, and of streams */
    u32 half_bytes;
    struct stream *streams;
    struct stream_buffer *buffers;
    u8 *data;
    u32 chip;
};
extern struct stream_memory stream_memory;

/* It only waits for what is under way. */
static inline bool stream_is_ending(const struct stream *s) { return s->sound.stopping; }
static inline struct stream_file *present_file(struct stream *s) { return &s->files[s->present]; }
static inline struct stream_file *next_file(struct stream *s) { return &s->files[s->present ^ 1]; }

/* stream_file.c: getting files into the chip. The buffers have been taken; the left channel's comes first. */
void file_load(struct stream_file *f);
/* A VPK again from its beginning, which has played to its end */
void file_reload(struct stream_file *f);
bool file_is_loaded(const struct stream_file *f);
/* No read and no transfer is under way. */
bool file_is_quiet(const struct stream_file *f);
/* Take back what has been asked for and has not begun. */
void file_cancel_reads(struct stream_file *f);
void file_cancel_transfers(struct stream_file *f);
/* The voice has left a half. False if the piece that is to follow is not there. */
bool file_refill(struct stream_buffer *b, int half);
void file_give_back(struct stream_file *f);

bool buffers_take(struct stream_file *f, s32 count);

/* stream.c */
/* A piece of a file has arrived where it was to go: lets the file begin if it can. */
void stream_piece_arrived(struct stream_file *f);
/* A stream whose file has channels of its own can not play on two voices. */
void stream_give_up_twin(struct stream *s);
/* Takes voices for all channels of the file that plays or is to play. False when there are not enough. */
bool stream_take_voices(struct stream_file *f);
struct voice *voice_of_buffer(const struct stream_buffer *b);
/* Where the voice of a buffer is to go on from the end of a half */
void stream_set_loop_address(const struct stream_buffer *b, u32 chip);
bool buffer_is_in_range(s32 channel, s32 number);

#endif
