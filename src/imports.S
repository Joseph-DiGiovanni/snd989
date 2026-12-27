/* SPDX-License-Identifier: MIT
 *
 * The functions of other modules. The kernel looks for these tables in the text when it loads the module and puts
 * a jump to the function over the two instructions of each entry, whose second holds the function's number. */
        .set    noreorder
        .text
        .p2align 2

        .macro  library name, version
        .word   0x41E00000, 0
        .2byte  \version, 0
1:      .ascii  "\name"
        .fill   8 - (. - 1b)
        .endm

        .macro  function name, number
        .globl  \name
        .type   \name, @function
        .ent    \name
\name:  jr      $ra
        addiu   $0, $0, \number
        .end    \name
        .endm

        .macro  end_library
        .word   0, 0
        .endm

        library "loadcore", 0x103
        function RegisterLibraryEntries, 6
        end_library

        library "stdio", 0x103
        function printf, 4
        end_library
