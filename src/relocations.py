#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Puts the relocations of a linked object into pairs: relocations.py OBJECT

clang uses the high half of an address with several low halves, and now and then loads it in several places for one low
half. The console's loader wants pairs of relocations, a high half and then its low half, and iopfixup refuses anything
else. So a half that is alone gets the other from a word behind the program's text that nothing uses: one word for all
the high halves that are missing, and one for each low half, which has to have the right contents."""
import struct
import sys

R_MIPS_HI16, R_MIPS_LO16 = 5, 6
SHT_REL = 9


class Object:
    def __init__(self, data):
        self.data = bytearray(data)
        self.headers, = struct.unpack_from("<I", data, 32)
        self.count, = struct.unpack_from("<H", data, 48)

    def header(self, i):
        """name, type, flags, address, offset, size, link, info, alignment, size of an entry"""
        return struct.unpack_from("<10I", self.data, self.headers + 40 * i)

    def contents(self, i):
        h = self.header(i)
        return bytes(self.data[h[4]:h[4] + h[5]])

    def sections(self, kind):
        return [i for i in range(self.count) if self.header(i)[1] == kind]

    def replace(self, i, contents):
        """New contents of a section, at the end of the file."""
        self.data += bytes(-len(self.data) % 4)
        struct.pack_into("<II", self.data, self.headers + 40 * i + 16, len(self.data), len(contents))
        self.data += contents


def pair(relocations, text):
    """The relocations of the text in pairs, and the text with the words that this takes."""
    relocations = [(offset, info >> 8, info & 255) for offset, info in struct.iter_unpack("<II", relocations)]
    text = bytearray(text)
    spare_high = len(text)
    text += bytes(4)
    out, after_high = [], False
    for i, (offset, symbol, kind) in enumerate(relocations):
        if kind == R_MIPS_LO16 and not after_high:
            out.append((spare_high, symbol, R_MIPS_HI16))
        out.append((offset, symbol, kind))
        after_high = kind == R_MIPS_HI16
        if after_high and relocations[i + 1][1:] != (symbol, R_MIPS_LO16):
            low = next(o for o, s, k in relocations[i:] if (s, k) == (symbol, R_MIPS_LO16))
            out.append((len(text), symbol, R_MIPS_LO16))
            text += text[low:low + 2] + bytes(2)
            after_high = False
    return b"".join(struct.pack("<II", offset, symbol << 8 | kind) for offset, symbol, kind in out), text


def main(path):
    with open(path, "rb") as f:
        o = Object(f.read())
    for i in o.sections(SHT_REL):
        target = o.header(i)[7]
        relocations = o.contents(i)
        if any(info & 255 == R_MIPS_HI16 for _, info in struct.iter_unpack("<II", relocations)):
            relocations, text = pair(relocations, o.contents(target))
            o.replace(i, relocations)
            o.replace(target, text)
    with open(path, "wb") as f:
        f.write(o.data)


main(sys.argv[1])
