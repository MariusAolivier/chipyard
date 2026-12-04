# NE16 in Chipyard

This directory adds the PULP NE16 neural engine to Chipyard as a TileLink
peripheral of a Rocket SoC, and holds the scripts used to compare it with
Gemmini. The upstream NE16 RTL is used unchanged.

## Pinned inputs

- Chipyard: `e602d917dcc495c58cabe906535e411707096c9c`
- NE16 (`upstream/`): `6bd727206d49e5febbe4d1037eda91d064d203e1`
- PULP-NNX software reference (`pulp-nnx/`): `c4f6ba351e30b31125baba35896db394804d819d`
- Bender: `v0.32.1`

`Bender.lock` records the revisions of NE16's RTL dependencies. `Bender.local`
pins HCI to `v1.0.6`, HWPE Stream to `v1.6.4` and HWPE Control to `v1.6.2`;
later HCI `1.0.x` releases changed interface types and do not compile with
this NE16 RTL.

## Layout

| Path | Contents |
|---|---|
| `generators/chipyard/src/main/scala/ne16/NE16.scala` | `NE16TL` wrapper, `NE16BlackBox`, control registers, `WithNE16` config fragment |
| `generators/chipyard/src/main/scala/ne16/NE16DMA.scala` | DMA engine: 2D transfers, bursts, several TileLink requests in flight |
| `generators/chipyard/src/main/scala/ne16/NE16Scratchpad.scala` | 64 KiB banked scratchpad shared by NE16, the DMA and the CPU |
| `generators/chipyard/src/test/scala/ne16/` | Unit tests for the DMA and the scratchpad |
| `generators/chipyard/src/main/scala/config/MMIOAcceleratorConfigs.scala` | `NE16RocketConfig` and the four DMA ablation configs |
| `generators/chipyard/src/main/scala/config/RoCCAcceleratorConfigs.scala` | `SmallMemGemminiRocketConfig`, the Gemmini used in the comparison |
| `rtl/ne16_chipyard_wrapper.sv` | Flattens NE16's TCDM and control interfaces for the Chisel BlackBox |
| `fpga/ne16_storage.sv` | Replaces NE16's clock-gated latch memories for Vivado synthesis |
| `patches/hci-fifo-interface.patch` | Selects HCI's width-parameterised FIFO on the 288-bit path |
| `patches/testchipip-simdram-valid-write-data.patch` | Fixes TestChipIP's Verilator DRAM model on inactive writes |
| `tests/ne16_driver.*`, `tests/ne16_dma.*` | Bare-metal drivers for NE16 and the DMA engine |
| `tests/dory_ne16_compat/` | The PULP-NNX/DORY runtime calls DORY's code expects, mapped to this SoC |
| `tests/ne16-conv.c`, `tests/ne16-conv3x3.c` | Smoke tests: 1x1 and 3x3 convolutions |
| `tests/ne16-dory-suite.c`, `tests/ne16-dory-suite/` | The 12-layer NE16 benchmark, run with DORY's own tiling |
| `tests/gemmini-compare.c`, `tests/accel-compare/` | The same layers on Gemmini with its own tiler |

Memory map: NE16 control registers at `0x10030000`, DMA registers at
`0x10031000`, scratchpad at `0x20000000`.

## Building the simulators

After sourcing Chipyard's `env.sh`:

```sh
scripts/fetch-bender.sh
scripts/fetch-deps.sh
export BENDER=$(scripts/fetch-bender.sh)
CONFIG=NE16RocketConfig scripts/build-chipyard-sim.sh
```

`build-chipyard-sim.sh` prepares the NE16 file list (`prepare-rtl.sh`),
applies the TestChipIP patch and builds the Verilator simulator. Gemmini uses
the normal Chipyard flow:

```sh
make -C sims/verilator CONFIG=SmallMemGemminiRocketConfig
```

## Building and running the tests

```sh
cmake -S tests -B tests/build
cmake --build tests/build --target ne16-conv ne16-conv3x3
cmake --build tests/build --target ne16-dory-suite-dory48-load-first gemmini-compare-dory48
sims/verilator/simulator-chipyard.harness-NE16RocketConfig \
    +permissive +loadmem=tests/build/ne16-conv.riscv +permissive-off tests/build/ne16-conv.riscv
```

Each layer of the suite has three binaries:

- `ne16-dory-suite-<layer>-serial`: the DMA waits while NE16 computes. Gives NE16's compute time (`ne16_busy`).
- `ne16-dory-suite-<layer>-load-first`: loads overlap with computation (double buffering). Gives the end-to-end time.
- `gemmini-compare-<layer>`: Gemmini with `tiled_conv_auto`/`tiled_matmul_auto`. Gives end-to-end time and `ex_busy`.

Every binary checks its output bit by bit and prints one `RESULT ... PASS`
line. Layers: `dory48`, `r8_conv1`, `r8_stack1`, `r8_stack2`, `r8_widen`,
`r8_stack3`, `mn_pw2`, `mn_pw5`, `mn_pw7`, `ad_fc_in`, `ad_fc_out`, `fc_768`.

## Regenerating the layers

1. `scripts/dory-tiling-survey.py --dory-root DORY --out DIR` runs DORY's
   GAP9_NE16 generator for every layer. DORY's `HW_description.json` must give
   a 64 KiB L1 so DORY tiles for this scratchpad.
2. `scripts/import-dory-ne16-suite.py --survey DIR` copies DORY's generated
   layer code unchanged into `tests/ne16-dory-suite/` and writes the data.
3. `scripts/generate-accel-compare-data.py --output-dir tests/accel-compare`
   writes the Gemmini side of the same layers.

## Experiments

- `scripts/summarise-dory-suite.py` prints the NE16 and Gemmini results from
  `logs/dory-suite` and `logs/accel-compare`.
- `scripts/run-dma-ablation.sh` runs `dory48` on the four DMA configs
  (single beat or 64-byte bursts, one or four requests in flight).
- `scripts/area-synth.sh submit` synthesises Rocket, NE16 and Gemmini SoCs
  out of context in Vivado 2024.2, with and without DSP blocks;
  `scripts/area-summary.py` prints the per-module area.

The Slurm scripts contain paths and accounts for NTNU's Idun cluster; change
them for another machine.
