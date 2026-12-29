/* SPDX-License-Identifier: MIT
 *
 * The library that other modules on the IOP can use. A function's place in the table is its number. */
#if !STREAMS
#define snd_start_streaming             nothing
#define snd_play_stream                 nothing
#define snd_pause_stream                nothing
#define snd_pause_streams               nothing
#define snd_continue_stream             nothing
#define snd_stream_files_left           nothing
#define snd_set_stream_volume_pan       nothing
#define snd_stop_stream                 nothing
#define snd_end_streaming               nothing
#define snd_stop_streams                nothing
#define snd_stream_position             nothing
#define snd_stream_time_left            nothing
#define snd_stream_length               nothing
#define snd_is_disc_idle                left_out
#define snd_read_to_iop                 left_out
#define snd_read_to_main                left_out
#define snd_read_sync                   left_out
#define snd_break_read                  left_out
#define snd_read_error                  left_out
#define snd_has_stream_begun            nothing
#define snd_set_buffer_range            nothing
#define snd_set_stream_part             nothing
#define snd_find_file                   left_out
#define snd_function_gone               nothing
#endif
#if BANKS_ONLY
#define snd_set_reverb_type             nothing
#define snd_set_reverb_depth            nothing
#define snd_fade_reverb_depth           nothing
#define snd_set_reverb                  nothing
#define snd_reserve_reverb              nothing
#define snd_feed_reverb                 nothing
#define snd_set_ring_volume             nothing
#endif
        .data
        .p2align 2
        .globl  exports
exports:
        .word   0x41C00000, 0
        .2byte  0x0108, 0
        .ascii  "snd989\0\0"

        .word   snd_register_library            /* 0 */
        .word   nothing
        .word   nothing
        .word   nothing
        .word   snd_start
        .word   snd_stop                        /* 5 */
        .word   snd_has_started
        .word   snd_start_ticks
        .word   snd_stop_ticks
        .word   snd_load_bank_file
        .word   snd_load_bank_disc              /* 10 */
        .word   snd_unload_bank
        .word   nothing
        .word   nothing
        .word   nothing
        .word   snd_link_banks                  /* 15 */
        .word   snd_set_channel_volume
        .word   snd_get_channel_volume
        .word   snd_set_output_mode
        .word   snd_get_output_mode
        .word   snd_split_cores                 /* 20 */
        .word   snd_set_reverb_type
        .word   snd_set_reverb_depth
        .word   snd_fade_reverb_depth
        .word   snd_play
        .word   snd_is_playing                  /* 25 */
        .word   snd_does_loop
        .word   snd_pause
        .word   snd_continue
        .word   snd_stop_sound
        .word   snd_stop_bank_sounds            /* 30 */
        .word   snd_stop_all
        .word   snd_set_volume_pan
        .word   snd_set_note
        .word   snd_bank_note
        .word   snd_get_note                    /* 35 */
        .word   snd_set_bend
        .word   snd_get_bend
        .word   snd_set_modifier
        .word   nothing
        .word   snd_ramp_volume                 /* 40 */
        .word   snd_ramp_pan
        .word   snd_ramp_note
        .word   snd_ramp_bend
        .word   nothing
        .word   nothing                         /* 45 */
        .word   snd_set_level
        .word   snd_get_level
        .word   snd_start_streaming
        .word   snd_play_stream
        .word   snd_pause_stream                /* 50 */
        .word   snd_pause_streams
        .word   snd_continue_stream
        .word   snd_stream_files_left
        .word   snd_set_stream_volume_pan
        .word   snd_stop_stream                 /* 55 */
        .word   snd_end_streaming
        .word   snd_stop_streams
        .word   snd_stream_position
        .word   snd_stream_time_left
        .word   snd_stream_length               /* 60 */
        .word   snd_is_disc_idle
        .word   snd_read_to_iop
        .word   snd_read_to_main
        .word   snd_read_sync
        .word   snd_break_read                  /* 65 */
        .word   snd_read_error
        .word   snd_pause_channels
        .word   snd_continue_channels
        .word   snd_voice_state
        .word   snd_get_ticks                   /* 70 */
        .word   snd_lock_voices
        .word   snd_reserve_voice
        .word   snd_free_voice
        .word   snd_unlock_voices
        .word   snd_spu_alloc                   /* 75 */
        .word   snd_spu_alloc_at
        .word   snd_spu_free
        .word   snd_spu_total_free
        .word   snd_spu_largest_free
        .word   snd_speed_modifier              /* 80 */
        .word   nothing
        .word   nothing
        .word   nothing
        .word   snd_midi_pan
        .word   nothing                         /* 85 */
        .word   nothing
        .word   snd_play_grain
        .word   snd_take_transfer_channel
        .word   snd_give_transfer_channel
        .word   snd_key_on                      /* 90 */
        .word   snd_key_off
        .word   snd_set_pan_table
        .word   snd_add_extension
        .word   snd_remove_extension
        .word   snd_find_extension              /* 95 */
        .word   snd_set_voice_range
        .word   snd_set_memory_functions
        .word   snd_read_bytes
        .word   snd_has_stream_begun
        .word   snd_set_error_handler           /* 100 */
        .word   snd_set_reverb
        .word   snd_reserve_reverb
        .word   snd_load_error
        .word   snd_print_spu_memory
        .word   snd_play_named                  /* 105 */
        .word   snd_find_sound_data
        .word   snd_set_callbacks
        .word   snd_spu_free_piece
        .word   snd_record_changed
        .word   snd_announce_banks              /* 110 */
        .word   snd_load_bank_main
        .word   snd_set_ring_volume
        .word   snd_load_bank_iop
        .word   snd_play_with
        .word   snd_get_register                /* 115 */
        .word   snd_set_register
        .word   snd_set_registers
        .word   snd_bank_spu_size
        .word   snd_set_ducker
        .word   snd_function_gone               /* 120 */
        .word   snd_set_buffer_range
        .word   snd_set_stream_part
        .word   snd_feed_reverb
        .word   snd_get_global_register
        .word   snd_set_global_register         /* 125 */
        .word   snd_set_several
        .word   snd_find_file
        .word   snd_end_grains
        .word   snd_load_bank_piece
        .word   snd_get_pan_table               /* 130 */
        .word   snd_make_volume_pair
        .word   snd_scale_volume
        .word   0

        .set    noreorder
        .text
        .ent    nothing
nothing:
        jr      $ra
        move    $v0, $zero
        .end    nothing
