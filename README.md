# UQA Project

Run commands below from the repository root.

## Setup

Use the `QuantumC` environment, then install the pinned Python dependencies:

```bash
conda activate QuantumC
python -m pip install -r requirements.txt
```

Java 17 and Maven are required for the Java optimizers. On macOS:

```bash
brew install openjdk@17 maven cmake
export JAVA_HOME="$(brew --prefix openjdk@17)/libexec/openjdk.jdk/Contents/Home"
export PATH="$JAVA_HOME/bin:$PATH"
java -version
```

QSymb rule synthesis also requires the `egglog-experimental` executable on
`PATH`; QSymb's [setup notes](QSymb/README.md) specify the required version.
This executable is not part of the Python requirements.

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

See the [official `liblsqecc` build instructions](https://github.com/latticesurgery-com/liblsqecc#build)
for platform-specific native dependencies.

## Run

Generate QSymb rules (add `--force-resynthesize` to regenerate cached rules):

```bash
python benchmarks/test_qsymb.py --precompute-only
```

Run the selected Qiskit, TKET, and QSymb optimizers:

```bash
python benchmarks/run_optimizers.py benchmarks/test_bench.tsv \
  --tools qiskit,tket,qsymb
```

Estimate resources for every QASM circuit in an input directory:

```bash
python qec/run_estimations.py path/to/qasm-directory results/estimates \
  --slicer ./liblsqecc/build/lsqecc_slicer
```
