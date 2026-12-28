# SPDX-License-Identifier: MIT
"""What only 2.9.13 has of docs/spec/10-module.md."""
from harness import scenario


@scenario(versions=("2.9.13", "3.0.0", "3.0.1"))
def commands_up_to_67(d):
    """The numbers from 0x68 on are not known, and the library ends with 125."""
    d.start()
    d.check("removed", d.cmd(0x28), 0)
    d.check("state of the drive", d.cmd(0x65))
    d.check("exports", len(d.sim.exports("snd989")), 126)
    d.sim.call("snd989", 125, 7, -5)
    d.check("a register", (d.sim.call("snd989", 124, 7), d.sim.call("snd989", 124, 33)), (0xFFFFFFFB, 0))
