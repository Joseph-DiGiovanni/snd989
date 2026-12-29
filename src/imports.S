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

        library "sysmem", 0x102
        function AllocSysMemory, 4
        function FreeSysMemory, 5
        function QueryMaxFreeMemSize, 7
        end_library

        library "intrman", 0x102
        function CpuDisableIntr, 8
        function CpuEnableIntr, 9
        function CpuSuspendIntr, 17
        function CpuResumeIntr, 18
        end_library

        library "ioman", 0x104
        function open, 4
        function close, 5
        function read, 6
        function lseek, 8
        end_library

        library "loadcore", 0x103
        function RegisterLibraryEntries, 6
        end_library

        library "sifman", 0x101
        function sceSifInit, 5
        function sceSifDmaStat, 8
        function sceSifCheckInit, 29
        function sceSifSetDmaIntr, 32
        end_library

        library "sifcmd", 0x101
        function sceSifInitRpc, 14
        function sceSifRegisterRpc, 17
        function sceSifSetRpcQueue, 19
        function sceSifRpcLoop, 22
        function sceSifGetOtherData, 23
        end_library

        library "stdio", 0x103
        function printf, 4
        end_library

        library "sysclib", 0x104
        function memcpy, 12
        function memmove, 13
        function memset, 14
        function strncmp, 29
        function strtol, 36
        end_library

        library "thbase", 0x102
        function CreateThread, 4
        function DeleteThread, 5
        function StartThread, 6
        function TerminateThread, 10
        function GetThreadId, 20
        function SleepThread, 24
        function WakeupThread, 25
        function iWakeupThread, 26
        function DelayThread, 33
        function USec2SysClock, 39
        end_library

        library "thsemap", 0x101
        function CreateSema, 4
        function DeleteSema, 5
        function SignalSema, 6
        function iSignalSema, 7
        function WaitSema, 8
        function PollSema, 9
        end_library

        library "timrman", 0x103
        function AllocHardTimer, 4
        function FreeHardTimer, 6
        function SetTimerHandler, 20
        function SetupHardTimer, 22
        function StartHardTimer, 23
        function StopHardTimer, 24
        end_library

        library "libsd", 0x105
        function sceSdInit, 4
        function sceSdSetParam, 5
        function sceSdGetParam, 6
        function sceSdSetSwitch, 7
        function sceSdGetSwitch, 8
        function sceSdSetAddr, 9
        function sceSdGetAddr, 10
        function sceSdSetCoreAttr, 11
        function sceSdNote2Pitch, 13
        function sceSdVoiceTrans, 17
        function sceSdBlockTrans, 18
        function sceSdVoiceTransStatus, 19
        function sceSdBlockTransStatus, 20
        function sceSdSetEffectAttr, 23
        function sceSdSetTransIntrHandler, 26
        function sceSdCleanEffectWorkArea, 31
        end_library

        library "cdvdman", 0x101
        function sceCdRead, 6
        function sceCdGetError, 8
        function sceCdSync, 11
        function sceCdSearchFile, 10
        function sceCdStop, 15
        function sceCdStatus, 28
        function sceCdCallback, 37
        function sceCdBreak, 39
        end_library
