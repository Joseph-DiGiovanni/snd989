/* SPDX-License-Identifier: MIT
 * One section of each kind for the program that makes the module. */
SECTIONS
{
    .text : { *(.text .text.*) }
    .rodata : { *(.rodata .rodata.*) }
    .data : { *(.data .data.*) }
    .bss : { *(.bss .bss.*) *(COMMON) }
    /DISCARD/ : { *(.MIPS.abiflags .reginfo .pdr .comment .note* .llvm_addrsig .mdebug*) }
}
