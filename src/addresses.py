#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Puts the addresses in a linked object right: addresses.py OBJECT MAP

An address inside a file's own section is a distance from the section's start in the instructions, and ld.lld -r adds to
it where the section has come to lie. It does so for each half alone. The high half has to be one more when the low half
that goes with it is 0x8000 or above, and with a distance and a place that only together reach that, the linker leaves
the high half as it is: the address is then 0x10000 too low. So each of these addresses is worked out again here, from
the file and from the place that the linker's map gives."""
import re
import struct
import sys

R_MIPS_32, R_MIPS_26, R_MIPS_HI16, R_MIPS_LO16 = 2, 4, 5, 6
SHT_REL, STT_SECTION = 9, 3


class Object:
    def __init__(self, path):
        with open(path, "rb") as f:
            self.data = bytearray(f.read())
        start, = struct.unpack_from("<I", self.data, 32)
        count, names = struct.unpack_from("<2H", self.data, 48)
        # name, type, flags, address, offset, size, link, info, alignment, size of an entry
        self.headers = [struct.unpack_from("<10I", self.data, start + 40 * i) for i in range(count)]
        self.names = [self.string(self.headers[names][4] + h[0]) for h in self.headers]

    def string(self, at):
        return self.data[at:self.data.index(b"\0", at)].decode()

    def word(self, section, offset):
        return struct.unpack_from("<I", self.data, self.headers[section][4] + offset)[0]

    def replace(self, section, offset, bits, value):
        """Puts a value into those bits of a word."""
        word = self.word(section, offset) & ~bits | value & bits
        struct.pack_into("<I", self.data, self.headers[section][4] + offset, word)

    def relocations(self):
        """section, offset, the section that the address is in, and kind, of those against a section"""
        for h in self.headers:
            if h[1] == SHT_REL:
                for offset, info in struct.iter_unpack("<II", self.data[h[4]:h[4] + h[5]]):
                    symbol = self.headers[h[6]][4] + 16 * (info >> 8)
                    if self.data[symbol + 12] & 15 == STT_SECTION:
                        yield h[7], offset, struct.unpack_from("<H", self.data, symbol + 14)[0], info & 255


def places(path):
    """Where each section of a file is: {file: {section: (section of the object, offset)}}"""
    files, into = {}, None
    with open(path) as f:
        for line in f:
            if m := re.match(r" *([0-9a-f]+) +[0-9a-f]+ +[0-9a-f]+ +\d+ (\.\S+)$", line):
                into, start = m[2], int(m[1], 16)
            elif m := re.match(r" *([0-9a-f]+) +[0-9a-f]+ +[0-9a-f]+ +\d+ {9}(\S+):\((\S+)\)$", line):
                files.setdefault(m[2], {})[m[3]] = into, int(m[1], 16) - start
    files.pop("<internal>", None)
    return files


def low(word):
    return (word & 0x7FFF) - (word & 0x8000)


def correct(path, where, linked):
    """Works out the addresses of a file and puts them into the linked object."""
    o = Object(path)
    relocations = list(o.relocations())
    for i, (section, offset, target, kind) in enumerate(relocations):
        if o.names[section] not in where:
            continue
        into, at = where[o.names[section]]
        if into not in linked.names:        # line numbers that have been stripped
            continue
        into, at = linked.names.index(into), at + offset
        _, place = where[o.names[target]]
        word = o.word(section, offset)
        if kind == R_MIPS_HI16:
            partner = next(r for r in relocations[i:] if r[0] == section and r[2:] == (target, R_MIPS_LO16))
            address = ((word & 0xFFFF) << 16) + low(o.word(section, partner[1])) + place
            linked.replace(into, at, 0xFFFF, address + 0x8000 >> 16)
        elif kind == R_MIPS_LO16:
            linked.replace(into, at, 0xFFFF, low(word) + place)
        elif kind == R_MIPS_26:
            linked.replace(into, at, 0x3FFFFFF, ((word & 0x3FFFFFF) << 2) + place >> 2)
        elif kind == R_MIPS_32:
            linked.replace(into, at, 0xFFFFFFFF, word + place)
        else:
            sys.exit(f"{path}: relocation of kind {kind}")


def main(path, map_path):
    linked = Object(path)
    for file, where in places(map_path).items():
        correct(file, where, linked)
    with open(path, "wb") as f:
        f.write(linked.data)


main(*sys.argv[1:])
