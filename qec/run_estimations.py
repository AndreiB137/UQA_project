from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

from qiskit import qasm2, qasm3
from qdk.qre import (
    Architecture,
    Encoding,
    ISA,
    ISAContext,
    TechnologyFamily,
    estimate,
    instruction_name,
)
from qdk.qre.application import OpenQASMApplication
from qdk.qre.instruction_ids import (
    CNOT,
    CZ,
    H,
    MEAS_X,
    MEAS_Y,
    MEAS_Z,
    PAULI_I,
    PAULI_X,
    PAULI_Y,
    PAULI_Z,
    RX,
    RY,
    RZ,
    S,
    S_DAG,
    SQRT_SQRT_X,
    SQRT_SQRT_X_DAG,
    SQRT_SQRT_Y,
    SQRT_SQRT_Y_DAG,
    SQRT_X,
    SQRT_X_DAG,
    SQRT_Y,
    SQRT_Y_DAG,
    T,
    T_DAG,
)
from qdk.qre.models import Litinski19Factory, SurfaceCode
from qdk.qre.property_keys import (
    ALGORITHM_COMPUTE_QUBITS,
    ALGORITHM_MEMORY_QUBITS,
    EVALUATION_TIME,
    LOGICAL_COMPUTE_QUBITS,
    LOGICAL_MEMORY_QUBITS,
    NUM_TS_PER_ROTATION,
    PHYSICAL_COMPUTE_QUBITS,
    PHYSICAL_FACTORY_QUBITS,
    PHYSICAL_MEMORY_QUBITS,
)


GATES = frozenset({"x", "y", "z", "h", "s", "sdg", "cx", "t", "tdg"})
MAGIC_REQUEST = re.compile(r"\bRequestMagicState\b")

# Representative superconducting-transmon values, not a calibration for a
# particular processor. Errors are per operation, before surface-code QEC.
PHYSICAL_GATE_PROFILE = {
    "i": {"error": 1e-5, "time_ns": 0},
    "x": {"error": 1e-4, "time_ns": 25},
    "y": {"error": 1e-4, "time_ns": 25},
    "z": {"error": 1e-4, "time_ns": 25},
    "h": {"error": 2e-4, "time_ns": 35},
    "sx": {"error": 1e-4, "time_ns": 25},
    "sxdg": {"error": 1e-4, "time_ns": 25},
    "sy": {"error": 1e-4, "time_ns": 25},
    "sydg": {"error": 1e-4, "time_ns": 25},
    "s": {"error": 1e-4, "time_ns": 40},
    "sdg": {"error": 1e-4, "time_ns": 40},
    "sxsx": {"error": 1e-4, "time_ns": 50},
    "sxsxdg": {"error": 1e-4, "time_ns": 50},
    "sysy": {"error": 1e-4, "time_ns": 50},
    "sysydg": {"error": 1e-4, "time_ns": 50},
    "t": {"error": 2e-4, "time_ns": 40},
    "tdg": {"error": 2e-4, "time_ns": 40},
    "rx": {"error": 2e-4, "time_ns": 35},
    "ry": {"error": 2e-4, "time_ns": 35},
    "rz": {"error": 2e-4, "time_ns": 35},
    "measure_x": {"error": 1e-3, "time_ns": 500},
    "measure_y": {"error": 1e-3, "time_ns": 500},
    "measure_z": {"error": 1e-3, "time_ns": 500},
    "cx": {"error": 1e-3, "time_ns": 300},
    "cz": {"error": 1e-3, "time_ns": 300},
}

FACTORY_ASSUMPTIONS = [
    "Litinski (2019) precomputed magic-state distillation protocol table.",
    "Physical H, CNOT, and Z-measurement error rates are at most 1e-3.",
    "Physical T-gate error rate is at most 1e-2; table selection uses the modeled rates.",
]


class RepresentativeSuperconducting(Architecture):
    family = TechnologyFamily.SUPERCONDUCTING

    def provided_isa(self, ctx: ISAContext) -> ISA:
        instruction_ids = {
            PAULI_I: "i",
            PAULI_X: "x",
            PAULI_Y: "y",
            PAULI_Z: "z",
            H: "h",
            SQRT_X: "sx",
            SQRT_X_DAG: "sxdg",
            SQRT_Y: "sy",
            SQRT_Y_DAG: "sydg",
            S: "s",
            S_DAG: "sdg",
            SQRT_SQRT_X: "sxsx",
            SQRT_SQRT_X_DAG: "sxsxdg",
            SQRT_SQRT_Y: "sysy",
            SQRT_SQRT_Y_DAG: "sysydg",
            T: "t",
            T_DAG: "tdg",
            RX: "rx",
            RY: "ry",
            RZ: "rz",
            MEAS_X: "measure_x",
            MEAS_Y: "measure_y",
            MEAS_Z: "measure_z",
            CNOT: "cx",
            CZ: "cz",
        }
        instructions = []
        for instruction_id, name in instruction_ids.items():
            profile = PHYSICAL_GATE_PROFILE[name]
            arity = 2 if instruction_id in (CNOT, CZ) else 1
            instructions.append(
                ctx.add_instruction(
                    instruction_id,
                    encoding=Encoding.PHYSICAL,
                    arity=arity,
                    time=profile["time_ns"],
                    error_rate=profile["error"],
                )
            )
        return ctx.make_isa(*instructions)

    @property
    def assumptions(self) -> list[str]:
        return [
            "Representative superconducting-transmon profile; not a device calibration.",
            "Independent per-operation error probabilities are used.",
            "No connectivity, crosstalk, leakage, drift, or correlated noise is modeled.",
            *FACTORY_ASSUMPTIONS,
        ]

def write_json(path: Path, data: dict | list) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def load_circuit(path: Path):
    circuit = qasm2.load(str(path))
    unsupported = set(circuit.count_ops()) - GATES
    if unsupported:
        raise ValueError(
            f"{path}: unsupported operations: {', '.join(sorted(unsupported))}. "
            "Supply a measurement-free circuit in the common gate subset."
        )
    return circuit


def run_qdk(circuit, out: Path, args: argparse.Namespace) -> None:
    source = qasm3.dumps(circuit)
    (out / "qdk_input.qasm3").write_text(source, encoding="utf-8")
    app = OpenQASMApplication(source)
    arch = RepresentativeSuperconducting()

    with (out / "qdk.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow([
            "data_code_distance", "status", "physical_qubits",
            "physical_compute_qubits", "physical_factory_qubits",
            "physical_memory_qubits", "logical_compute_qubits",
            "logical_memory_qubits", "algorithm_compute_qubits",
            "algorithm_memory_qubits", "runtime_ns", "modeled_error",
            "evaluation_time_ns", "t_states_per_rotation", "factories",
            "trace_count", "isa_count", "candidate_jobs",
            "successful_estimates", "pareto_results",
        ])
        for d in dict.fromkeys(args.distances):
            points = estimate(
                app,
                arch,
                isa_query=SurfaceCode.q(distance=d) * Litinski19Factory.q(),
                max_error=args.max_error,
            )
            stats = points.stats
            if not points:
                writer.writerow([
                    d, "no_point_returned", *([""] * 13),
                    stats.num_traces, stats.num_isas, stats.total_jobs,
                    stats.successful_estimates, stats.pareto_results,
                ])
                continue
            for point in points:
                factories = ", ".join(
                    f"{instruction_name(instruction_id)}:{result.copies} copies/"
                    f"{result.runs} runs (error={result.error_rate:g})"
                    for instruction_id, result in point.factories.items()
                )
                writer.writerow([
                    d,
                    "ok",
                    point.qubits,
                    point.properties.get(PHYSICAL_COMPUTE_QUBITS, 0),
                    point.properties.get(PHYSICAL_FACTORY_QUBITS, 0),
                    point.properties.get(PHYSICAL_MEMORY_QUBITS, 0),
                    point.properties.get(LOGICAL_COMPUTE_QUBITS, 0),
                    point.properties.get(LOGICAL_MEMORY_QUBITS, 0),
                    point.properties.get(ALGORITHM_COMPUTE_QUBITS, 0),
                    point.properties.get(ALGORITHM_MEMORY_QUBITS, 0),
                    point.runtime,
                    point.error,
                    point.properties.get(EVALUATION_TIME, ""),
                    point.properties.get(NUM_TS_PER_ROTATION, ""),
                    factories,
                    stats.num_traces,
                    stats.num_isas,
                    stats.total_jobs,
                    stats.successful_estimates,
                    stats.pareto_results,
                ])


def extract_magic_requests(schedule: Path, output: Path) -> dict:
    total = peak = n_lines = 0
    with schedule.open(encoding="utf-8") as lli, output.open(
        "w", newline="", encoding="utf-8"
    ) as file:
        writer = csv.writer(file)
        writer.writerow(["slice_1_based", "magic_state_requests"])
   
        for n_lines, line in enumerate(lli, start=1):
            count = len(MAGIC_REQUEST.findall(line))
            writer.writerow([n_lines, count])
            total += count
            peak = max(peak, count)

    return {
        "sliced_lli_lines": n_lines,
        "magic_state_requests": total,
        "peak_requests_per_slice": peak,
    }


def parse_slicer_stats(stats_path: Path) -> dict:
    text = stats_path.read_text(encoding="utf-8")
    patterns = {
        "liblsqecc_instruction_count": r"^LS Instructions read\s+(\d+)$",
        "patch_computation_seconds": r"^Made patch computation\. Took\s+([\d.]+)s\.$",
        "total_volume": r"^Total volume:\s+(\d+)$",
        "distillation_volume": r"^Distillation volume:\s+(\d+)\s+\(([\d.]+)%\)$",
        "unused_routing_volume": r"^Unused routing volume:\s+(\d+)\s+\(([\d.]+)%\)$",
        "dead_volume": r"^Dead volume:\s+(\d+)\s+\(([\d.]+)%\)$",
        "other_active_volume": r"^Other active volume:\s+(\d+)\s+\(([\d.]+)%\)$",
    }
    matches = {
        name: re.search(pattern, text, re.MULTILINE)
        for name, pattern in patterns.items()
    }
    missing = [name for name, match in matches.items() if match is None]
    if missing:
        raise ValueError(
            f"{stats_path}: missing liblsqecc statistics: {', '.join(missing)}"
        )

    values = {}
    for name, match in matches.items():
        assert match is not None
        groups = match.groups()
        if name in {"patch_computation_seconds"}:
            values[name] = float(groups[0])
        elif name in {
            "distillation_volume",
            "unused_routing_volume",
            "dead_volume",
            "other_active_volume",
        }:
            values[name] = int(groups[0])
            values[f"{name}_percent"] = float(groups[1])
        else:
            values[name] = int(groups[0])
    return values


def run_slicer(qasm: Path, out: Path, disttime: int, slicer: str) -> dict:
    out.mkdir()
    schedule = out / "scheduled.lli"
    command = [
        slicer, "-I", "qasm", "-i", str(qasm.resolve()),
        "-L", "edpc", "--disttime", str(disttime),
        "--nostagger", "--notwists", "--local",
        "-P", "wave", "--printlli", "sliced",
        "-o", str(schedule.resolve()), "-f", "stats",
    ]
    write_json(out / "command.json", command)

    stats_path = out / "stats.txt"
    with stats_path.open("w", encoding="utf-8") as stdout, (
        out / "stderr.txt"
    ).open("w", encoding="utf-8") as stderr:
        subprocess.run(command, stdout=stdout, stderr=stderr, check=True)

    return {
        "disttime": disttime,
        **parse_slicer_stats(stats_path),
        **extract_magic_requests(schedule, out / "magic_requests.csv"),
    }


def benchmark(qasm: Path, out: Path, args: argparse.Namespace) -> bool:
    circuit = load_circuit(qasm)
    counts = dict(circuit.count_ops())
    out.mkdir(parents=True, exist_ok=False)

    summary = {
        "input": str(qasm.resolve()),
        "logical_qubits": circuit.num_qubits,
        "gate_counts": counts,
        "t_count_including_tdg": counts.get("t", 0) + counts.get("tdg", 0),
        "qdk_settings": {
            "version": version("qdk"),
            "qiskit_version": version("qiskit"),
            "distances": args.distances,
            "architecture": RepresentativeSuperconducting.__name__,
            "magic_state_factory": Litinski19Factory.__name__,
            "physical_gate_profile": PHYSICAL_GATE_PROFILE,
            "architecture_assumptions": RepresentativeSuperconducting().assumptions,
            "factory_assumptions": FACTORY_ASSUMPTIONS,
            "max_error": args.max_error,
        },
        "slicer_runs": [],
        "errors": {},
    }

    for dt in dict.fromkeys(args.disttimes):
        run_dir = out / f"slicer_disttime_{dt}"
        try:
            summary["slicer_runs"].append(
                run_slicer(qasm, run_dir, dt, args.slicer)
            )
        except (OSError, subprocess.CalledProcessError) as exc:
            summary["errors"][f"slicer_disttime_{dt}"] = str(exc)

    try:
        run_qdk(circuit, out, args)
    except Exception as exc:
        # Keep the independent slicer results even if QDK rejects a run.
        summary["errors"]["qdk"] = f"{type(exc).__name__}: {exc}"

    write_json(out / "summary.json", summary)
    return not summary["errors"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_dir", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--slicer", default="lsqecc_slicer")
    parser.add_argument("--distances", nargs="+", type=int, default=[11])
    parser.add_argument("--disttimes", nargs="+", type=int, default=[1])
    parser.add_argument("--max-error", type=float, default=0.01)
    args = parser.parse_args()

    if any(d < 3 or d % 2 == 0 for d in args.distances):
        parser.error("--distances must be odd integers >= 3")
    if min(args.disttimes) < 1:
        parser.error("distillation times must be positive")
    if not (0 < args.max_error <= 1):
        parser.error("error probabilities must be in (0, 1)")

    inputs = sorted(args.input_dir.rglob("*.qasm"))
    if not inputs:
        parser.error("no .qasm files found")

    failures = 0
    for qasm in inputs:
        relative = qasm.relative_to(args.input_dir).with_suffix("")
        out = args.output_dir / relative
        try:
            if not benchmark(qasm, out, args):
                failures += 1
                print(f"{qasm}: see {out / 'summary.json'}", file=sys.stderr)
        except Exception as exc:
            failures += 1
            print(f"{qasm}: {type(exc).__name__}: {exc}", file=sys.stderr)

    if failures:
        raise SystemExit(f"{failures} circuit(s) had errors")


if __name__ == "__main__":
    main()