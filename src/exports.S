/* SPDX-License-Identifier: MIT
 *
 * The library that other modules on the IOP can use. A function's place in the table is its number. */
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
        .word   0

        .set    noreorder
        .text
        .ent    nothing
nothing:
        jr      $ra
        move    $v0, $zero
        .end    nothing
