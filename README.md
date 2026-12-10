# UQA Project

Run commands below from the repository root.

## Setup

Activate your Python environment, then install the pinned dependencies:

```bash
python -m pip install -r requirements.txt
```

Java 17 and Maven are required for the Java optimizers.

QSymb rule synthesis also requires the `egglog-experimental` executable on
`PATH`; QSymb's [setup notes](QSymb/README.md) specify the required version.
For the current work, egglog-experimental 3.0.0 was used without any issues.

## External tools

Clone these official repositories into the root only if their folders are not
already present:

```bash
git clone --recursive https://github.com/latticesurgery-com/liblsqecc.git
git clone https://github.com/Qiskit/benchpress.git
```

Build `liblsqecc` and install Benchpress's base requirements:

```bash
cmake -S liblsqecc -B liblsqecc/build
cmake --build liblsqecc/build --parallel
python -m pip install -r benchpress/requirements.txt
```

See the [official `liblsqecc` build instructions](https://github.com/latticesurgery-com/liblsqecc/blob/main/README.md)
for platform-specific native dependencies.

## Optimizer runs

`benchmarks/run_optimizers.py` takes a benchmark manifest: one QASM path per
line, or `name<TAB>path`. Paths may be relative to the repository root.
Generate QSymb rules first.

```bash
python benchmarks/test_qsymb.py --precompute-only
```

Then run selected optimizers. QSymb requires the three generated rule files:

```bash
python benchmarks/run_optimizers.py benchmarks/test_bench.tsv \
  --tools qiskit,tket,qsymb --basis nam_rz \
  --qsymb-dir QSymb \
  --qsymb-concrete-rules benchmarks/precomputed/nam/rules_nam_q3_5.txt \
  --qsymb-reversed-rules benchmarks/precomputed/nam/rules_nam_q3_5_reversed.txt \
  --qsymb-anchored-rules benchmarks/precomputed/nam/anchored_nam_q3.txt
```

Useful options:

| Option | Purpose (default) |
|---|---|
| `--tools` | Comma-separated `qiskit,tket,qsymb,queso,guoq` (all five) |
| `--basis` / `--gateset` | `nam_rz`, `ibmnew`, `ion`, or `clifford_t` (`nam_rz`) |
| `--timeout` / `--tool-timeout` | Per-circuit seconds (60); override individual tools with e.g. `--tool-timeout qsymb=600` |
| `--grace` | Extra QSymb shutdown allowance in seconds (10) |
| `--jobs` | Concurrent circuits (1) |
| `--out-dir` | Results directory (`results/<gateset>_<timestamp>`) |
| `--objective` | Cost metric `TWO_Q`, `TOTAL`, `T`, or `FT` (`TWO_Q`) |
| `--heap-gb` / `--seed` | JVM heap per circuit (2 GB) / random seed (0) |
| `--dry-run` | Normalize inputs and print commands without optimization |

Input options are `--benchmark FILE` (alternative to the positional manifest)
and `--benchpress-root DIR` (defaults to `./benchpress`). Qiskit/TKET levels
are set with `--qiskit-level 0..3` (3) and `--tket-level 0..2` (2).

For QSymb, `--qsymb-dir` or `--qsymb-script` selects the checkout; when using
`--tools qsymb`, provide the three rule-file options shown above.
`--qsymb-mode` selects `SA|BEAM|QALM` (SA by default);
`--qsymb-min-symb`/`--qsymb-max-symb` set symbol bounds (5/20),
`--qsymb-pool-size` sets the worker pool (2), and `--qsymb-ilp` and
`--qsymb-quiet` enable optional modes.

QUESO/GUOQ need `--guoq-dir guoq` and a built GUOQ JAR. Configure resynthesis
with `--guoq-resynth BQSKIT|SYNTHETIQ|NONE`; `--guoq-server-args`,
`--guoq-no-server`, `--guoq-extra-args`, and `--queso-extra-args` control
their server and optimizer arguments. Run
`python benchmarks/run_optimizers.py --help` for the full parser help.

The per-tool launch scripts are [qiskit.sh](benchmarks/bash_runs/qiskit.sh),
[tket.sh](benchmarks/bash_runs/tket.sh), [qsymb.sh](benchmarks/bash_runs/qsymb.sh),
[queso.sh](benchmarks/bash_runs/queso.sh), and [guoq.sh](benchmarks/bash_runs/guoq.sh).
From the root, run one with e.g. `bash benchmarks/bash_runs/qsymb.sh`. Each
currently selects `benchmarks/clifford_t_bench.tsv` and the `clifford_t` basis;
each wrapper runs its named tool. Edit its `args` block to change the manifest,
basis, or run settings. QSymb's older `kick_start.sh` and `optimize.sh` scripts
assume `/root` container paths; use `test_qsymb.py` for local rule generation
and optimization.

## Resource estimation and lattice surgery

`qec/run_estimations.py` recursively processes measurement-free QASM files
using the gate subset `x,y,z,h,s,sdg,cx,t,tdg`. For each circuit it runs:

- **Microsoft QDK:** a representative superconducting architecture, a
  `SurfaceCode` model at each requested distance, and the `Litinski19Factory`
  magic-state factory. Defaults are `--distances 11` and `--max-error 0.01`.
  The Litinski (2019) factory table assumes H/CNOT/Z-measurement errors at
  most `1e-3` and T-gate errors at most `1e-2`. The representative independent
  gate profile uses `1e-3` error and 300 ns for CX/CZ, `1e-3` and 500 ns for
  measurement, and `2e-4` and 40 ns for T. It is not a device calibration and
  does not model connectivity, crosstalk, leakage, drift, or correlated noise.
- **Lattice surgery (`liblsqecc_slicer`):** EDPC layout, wave scheduling,
  local compilation, `--nostagger`, and `--notwists`. The default
  `--disttimes 1` is passed as `--disttime`; the slicer emits sliced LLI and
  volume statistics.

For example, vary the surface-code distances and distillation times:

```bash
python qec/run_estimations.py path/to/qasm-directory results/estimates \
  --slicer ./liblsqecc/build/lsqecc_slicer \
  --distances 11 13 --disttimes 1 5 --max-error 0.01
```

Distances must be odd integers of at least 3; distillation times must be
positive. Outputs are organized by input circuit and include QDK estimates,
the scheduled LLI, slicer statistics, magic-state request counts, and a
`summary.json`.
