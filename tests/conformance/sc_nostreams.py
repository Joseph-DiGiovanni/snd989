# SPDX-License-Identifier: MIT
"""What is left of streams in 3.0.1, which has none (docs/spec/70-streams.md, "3.0.1")."""
from harness import scenario
from sc_streams import call


def errors(d):
    d.sim.call("snd989", 100, d.sim.callback(1, args=4))


def causes(d):
    return [(r.a0, r.a1) for r in d.sim.trace() if r.kind == "callback"]


def quiet(d, start):
    """Nothing is read, sent or written to the chip since a place in the trace."""
    return [r.kind for r in d.sim.trace()[start:] if r.kind in ("cd_read", "cd_command", "sif_dma", "voice_trans", "block_trans") or r.register]


@scenario(streams=False)
def transfer_channels(d):
    d.start()
    d.check("88", [call(d, 88) for _ in range(3)], [0, 1, -1])
    call(d, 89, 1)
    d.check("again", [call(d, 88), call(d, 88)], [1, -1])
    call(d, 89, 0)
    call(d, 89, 1)
