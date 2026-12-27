# snd989

A sound driver for the PlayStation 2's I/O processor that is to take the place of `989SND.IRX`, the driver in
*Jak and Daxter: The Precursor Legacy*, with the same remote calls, the same exported library and the same
file formats.

It is new code. The original is described in prose and tables, and the driver is written from that
description by people and agents that have not seen the original's code. [docs/CLEANROOM.md](docs/CLEANROOM.md)
has the rules, and [docs/spec/](docs/spec/README.md) the description.

## Where things are

| | |
|---|---|
| `docs/spec/` | what the original does |
| `tools/iopsim/` | the simulator |

## License

[MIT](LICENSE).
