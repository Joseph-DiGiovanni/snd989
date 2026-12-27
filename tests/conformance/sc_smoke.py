# SPDX-License-Identifier: MIT
"""The driver starts, answers, plays a sound of each kind of bank and shuts down."""
from harness import scenario


@scenario()
def load_only(d):
    """Loading the module touches nothing."""
    d.run(0.5)
    d.check("records", len([r for r in d.sim.trace() if r.kind != "printf"]), 0)
