from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import datetime as dt
import importlib.util
import json
import math
import os
import queue
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

GATESETS = {
    # name: Qiskit basis, 2q gate, QSymb -g, GUOQ/QUESO -g, QSymb paper rule sizes
    "nam": dict(basis=["h", "x", "rz", "cx"], qsymb="nam", guoq="NAM"),
    "ibmnew": dict(basis=["rz", "sx", "x", "cx"], qsymb="ibmnew", guoq="IBMN"),
    "clifford_t": dict(basis=["h", "x", "s", "sdg", "t", "tdg", "cx"], qsymb="clifford_t", guoq="CLIFFORDT"),
    "ion": dict(basis=["rx", "ry", "rz", "rxx"], qsymb="ion", guoq="ION"),
}

ALL_TOOLS = ["qiskit", "tket", "qsymb", "queso", "guoq"]
PY_TOOLS = {"qiskit", "tket"}

SINGLE_THREAD_ENV = {
     "RAYON_NUM_THREADS": "1",
     "QISKIT_PARALLEL": "FALSE",
     "QISKIT_NUM_PROCS": "1",
     "PYTHONUNBUFFERED": "1",
}

def load_qasm(path: Path, default_qubits: int | None = None):
    from qiskit import qasm2
    if default_qubits is not None:
        text = path.read_text(encoding="utf-8")
        if not text.lstrip().startswith("OPENQASM"):
            text = f'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[{default_qubits}];\n' + text
        return qasm2.loads(
            text,
            custom_instructions=qasm2.LEGACY_CUSTOM_INSTRUCTIONS,
            include_path=(str(Path(path).parent),),
        )
    return qasm2.load(
        str(path),
        custom_instructions=qasm2.LEGACY_CUSTOM_INSTRUCTIONS,
        include_path=(str(Path(path).parent),),
    )


def _fmt_param(value) -> str:
    from qiskit.circuit.tools import pi_check
    # pi_check gives "pi/4", "-3*pi/4", or a plain float: all parse in QSymb,
    # QUESO/GUOQ and Qiskit. Exact pi fractions matter for rewrite rules.
    return pi_check(float(value), output="qasm", eps=1e-14)


def dump_basic_qasm(qc, path: Path) -> None:
    """Write a minimal OpenQASM 2 file: one `q` register, no creg, no barriers,
    no gate definitions; only the basis gates that are actually present."""
    lines = ['OPENQASM 2.0;', 'include "qelib1.inc";', f"qreg q[{qc.num_qubits}];"]
    for inst in qc.data:
        op = inst.operation
        qubits = ",".join(f"q[{qc.find_bit(b).index}]" for b in inst.qubits)
        params = ""
        if op.params:
            params = "(" + ",".join(_fmt_param(p) for p in op.params) + ")"
        lines.append(f"{op.name}{params} {qubits};")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def gate_stats(qc) -> tuple[int, int]:
    from qiskit.circuit import Gate
    ops = [i for i in qc.data if isinstance(i.operation, Gate)]
    return (len(ops), sum(1 for i in ops if len(i.qubits) == 2),
            sum(1 for i in ops if i.operation.name in {"t", "tdg"}))


def convert_to_basis(src: Path, basis: list[str]):
    from qiskit import QuantumCircuit, transpile
    from qiskit.circuit import ControlFlowOp

    qc = load_qasm(src)
    qc.remove_final_measurements(inplace=True)
    for inst in qc.data:
        op = inst.operation
        if op.name in ("measure", "reset") or isinstance(op, ControlFlowOp):
            return None, f"contains mid-circuit {op.name}"

    active_qubit_indices = sorted({
        qc.find_bit(bit).index
        for inst in qc.data
        if inst.operation.name not in ("barrier", "delay")
        for bit in inst.qubits
    })
    qubit_map = {old: new for new, old in enumerate(active_qubit_indices)}
    stripped = QuantumCircuit(len(active_qubit_indices))
    for inst in qc.data:
        if inst.operation.name in ("barrier", "delay"):
            continue
        stripped.append(
            inst.operation,
            [qubit_map[qc.find_bit(bit).index] for bit in inst.qubits],
        )

    conv = transpile(stripped, basis_gates=basis, optimization_level=0,
                     qubits_initially_zero=False)
    flat = QuantumCircuit(conv.num_qubits)
    for inst in conv.data:
        flat.append(inst.operation, [conv.find_bit(b).index for b in inst.qubits])
    bad = {i.operation.name for i in flat.data} - set(basis)
    if bad:
        return None, f"could not translate {sorted(bad)}"
    return flat, ""

def _tket_gateset(gateset: str):
    from pytket.circuit import OpType as T
    return {
        "nam": {T.H, T.X, T.Rz, T.CX},
        "ibmnew": {T.Rz, T.SX, T.X, T.CX},
        "clifford_t": {T.H, T.X, T.S, T.Sdg, T.T, T.Tdg, T.CX},
        "ion": {T.Rx, T.Ry, T.Rz, T.XXPhase},
    }[gateset]


def worker_main(argv: list[str]) -> int:
    """`--_worker <tool> <in.qasm> <out.qasm> <json-config>`"""
    tool, in_path, out_path, cfg_json = argv
    cfg = json.loads(cfg_json)
    basis = GATESETS[cfg["gateset"]]["basis"]
    print(f"[{tool}] loading {in_path}", flush=True)
    qc = load_qasm(Path(in_path))

    if tool == "qiskit":
        from qiskit.transpiler import generate_preset_pass_manager
        pm = generate_preset_pass_manager(
            optimization_level=cfg["qiskit_level"], basis_gates=basis,
            seed_transpiler=cfg["seed"], qubits_initially_zero=False)
        print("[qiskit] running preset pass manager", flush=True)
        t0 = time.perf_counter()
        out = pm.run(qc)
        elapsed = time.perf_counter() - t0

    elif tool == "tket":
        from pytket.extensions.qiskit import qiskit_to_tk, tk_to_qiskit
        from pytket.passes import (AutoRebase, DecomposeBoxes, FullPeepholeOptimise,
                                   RemoveRedundancies, SequencePass, SynthesiseTket)
        from qiskit import transpile

        clifford_t = cfg["gateset"] == "clifford_t"
        level = cfg["tket_level"]

        passes = [DecomposeBoxes()]
        if level == 1:
            passes.append(SynthesiseTket())
        elif level == 2:
            passes.append(FullPeepholeOptimise(allow_swaps=False))

        if not clifford_t:
            rebase = AutoRebase(_tket_gateset(cfg["gateset"]))
            passes.append(rebase)
            if level >= 1:
                passes.extend([RemoveRedundancies(), rebase])

        tk = qiskit_to_tk(qc)
        print("[tket] running optimization pass sequence", flush=True)
        t0 = time.perf_counter()
        SequencePass(passes).apply(tk)
        out = tk_to_qiskit(tk, replace_implicit_swaps=True)

        if clifford_t:
            out = transpile(
                out,
                basis_gates=basis,
                optimization_level=0,
                seed_transpiler=cfg["seed"],
                qubits_initially_zero=False,
            )

        elapsed = time.perf_counter() - t0
    else:
        raise SystemExit(f"unknown in-process tool {tool}")

    print(f"[{tool}] optimization finished; writing {out_path}", flush=True)
    dump_basic_qasm(out, Path(out_path))
    print(json.dumps({"tool_time_s": elapsed}))
    return 0


@dataclass
class ProcResult:
    returncode: int | None
    wall_s: float
    killed: bool
    stdout_tail: str = ""


_ACTIVE_PROCS: set[subprocess.Popen] = set()
_ACTIVE_LOCK = threading.Lock()
_STOP_EVENT = threading.Event()


def _register_proc(proc: subprocess.Popen) -> bool:
    """Track an active subprocess; return False if shutdown was already requested."""
    with _ACTIVE_LOCK:
        _ACTIVE_PROCS.add(proc)
        return not _STOP_EVENT.is_set()


def _unregister_proc(proc: subprocess.Popen) -> None:
    with _ACTIVE_LOCK:
        _ACTIVE_PROCS.discard(proc)


def _kill_all_active_procs() -> None:
    _STOP_EVENT.set()
    with _ACTIVE_LOCK:
        procs = list(_ACTIVE_PROCS)
    for proc in procs:
        _kill_group(proc)


def run_proc(cmd, *, cwd, env, deadline_s, log_path: Path, core: int | None) -> ProcResult:
    if _STOP_EVENT.is_set():
        return ProcResult(130, 0.0, True, "interrupted")

    log_path.parent.mkdir(parents=True, exist_ok=True)

    if core is not None and sys.platform.startswith("linux") and shutil.which("taskset"):
        cmd = ["taskset", "-c", str(core)] + list(cmd)

    t0 = time.monotonic()
    killed = False
    with log_path.open("w", encoding="utf-8") as log:
        log.write("$ " + " ".join(shlex.quote(str(c)) for c in cmd) + "\n\n")
        log.flush()
        try:
            proc = subprocess.Popen([str(c) for c in cmd], cwd=cwd, env=env, stdout=log,
                                    stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as exc:
            log.write(f"[runner] could not start process: {exc}\n")
            return ProcResult(127, time.monotonic() - t0, False, str(exc))
        try:
            if not _register_proc(proc):
                killed = True
                _kill_group(proc)
            else:
                try:
                    proc.wait(timeout=deadline_s)
                except subprocess.TimeoutExpired:
                    killed = True
                    _kill_group(proc)
        finally:
            _unregister_proc(proc)

        wall = time.monotonic() - t0
        log.write(f"\n[runner] {'deadline reached; ' if killed else ''}"
                f"exit={proc.returncode}, wall={wall:.3f}s\n")
        
    with log_path.open("rb") as log:
        log.seek(max(0, log_path.stat().st_size - 4000))
        tail = log.read().decode("utf-8", errors="replace")
    return ProcResult(proc.returncode, wall, killed, tail)


def _kill_group(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    proc.wait()

@dataclass
class Task:
    tool: str
    circuit: str
    in_qasm: Path
    run_dir: Path
    cmd: list = field(default_factory=list)
    cwd: Path | None = None
    deadline_s: float = 0.0
    expected_output: str = ""      # glob inside run_dir
    killed_is_normal: bool = False


def java_base(args, heap_gb: int) -> list[str]:
    return ["java", "--enable-preview", "-Xss256m", f"-Xmx{heap_gb}g"]


def import_qsymb_script(path: Path):
    spec = importlib.util.spec_from_file_location("user_test_qsymb", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclasses resolve postponed annotations here
    spec.loader.exec_module(mod)
    return mod


def qsymb_paths(args):
    """Resolve jar, QSymb dir and rule files."""
    gs = GATESETS[args.gateset]
    q = args.qsymb_max_qubits
    c_size, s_size = gs["rule_sizes"]
    c_size = args.qsymb_concrete_size or c_size
    s_size = args.qsymb_symb_size or s_size
    if args.qsymb_script:
        mod = import_qsymb_script(args.qsymb_script)
        jar, qdir, pre = Path(mod.JAR_PATH), Path(mod.QSYMB_DIR), Path(mod.PRECOMPUTED_DIR)
    else:
        if not args.qsymb_dir:
            raise SystemExit("qsymb needs --qsymb-script or --qsymb-dir")
        qdir = args.qsymb_dir.resolve()
        jar = qdir / "SymbolicOptimizer/target/SymbolicOptimizer-1.0-SNAPSHOT-jar-with-dependencies.jar"
        pre = qdir / "precomputed"
    pre = args.qsymb_precomputed or pre
    name = gs["qsymb"]
    cache = pre / name
    concrete = args.qsymb_rules or cache / f"rules_{name}_q{q}_{c_size}.txt"
    if args.qsymb_symb_rules:
        symb = args.qsymb_symb_rules
    else:
        anchored = cache / f"anchored_{name}_q{q}.txt"
        symb = anchored if anchored.is_file() and anchored.stat().st_size else \
            cache / f"rules_{name}_q{q}_{s_size}_symb_nm.txt"
    longrules = None
    if not args.qsymb_no_longrules and name in ("nam", "ibmnew"):
        lr = cache / f"rules_{name}_q{q}_{c_size}_reversed.txt"
        longrules = lr if lr.is_file() else None
    return tuple(x.expanduser().resolve() if x is not None else None
                 for x in (jar, qdir, concrete, symb, longrules))


def build_qsymb_task(t: Task, args) -> None:
    gs = GATESETS[args.gateset]
    cmd_args = ["-b", t.in_qasm,
                "-r", args.qsymb_concrete_rules,
                "-lr", args.qsymb_reversed_rules,
                "-sr", args.qsymb_anchored_rules,
                "-m", args.qsymb_mode,
                "-opt", args.objective,
                "-t", str(int(args.budgets[t.tool])), "-symb", "true", "-g", gs["qsymb"],
                "-ilp", "true" if args.qsymb_ilp else "false", "-minsymb", str(args.qsymb_min_symb), "-maxsymb", str(args.qsymb_max_symb),
                "-o", t.run_dir, "-q" if args.qsymb_quiet else ""]
    t.cmd = java_base(args, args.heap_gb) + [
        f"-Dsemantics.pool.size={args.qsymb_pool_size}", "-Dlongrule.reverse=true", "-Dqalm.greedy=true", "-cp", args.qsymb_jar, "Optimizer",
    ] + cmd_args
    t.cwd = args.qsymb_dir
    t.deadline_s = args.budgets[t.tool] + args.grace
    t.expected_output = f"{t.in_qasm.stem}_optimized.qasm"


def build_guoq_task(t: Task, args, queso: bool) -> None:
    gdir = args.guoq_dir.resolve()
    jar = gdir / "target/GUOQ-1.0-jar-with-dependencies.jar"
    gs = GATESETS[args.gateset]
    common = ["-g", gs["guoq"], "-opt", args.objective, "--seed", str(args.seed),
              "-out", t.run_dir, "--rules-dir", gdir / "rules"]
    if queso:
        flags = ["-search", "BEAM", "-temp", "0", "-q", "8000", "-resynth", "NONE"]
        extra = shlex.split(args.queso_extra_args)
    else:
        flags = ["-resynth", args.guoq_resynth]
        extra = shlex.split(args.guoq_extra_args)
    t.cmd = java_base(args, args.heap_gb) + ["-cp", jar, "qoptimizer.Optimizer"] + \
        common + flags + extra + [t.in_qasm]
    t.cwd = gdir
    t.deadline_s = args.budgets[t.tool]
    t.expected_output = f"latest_sol_*{t.in_qasm.name}"
    t.killed_is_normal = True

def start_guoq_server(args, log_dir: Path):
    gdir = args.guoq_dir.resolve()
    resynth_py = gdir / "resynth.py"
    if not resynth_py.is_file():
        raise SystemExit(f"GUOQ resynth.py not found: {resynth_py}")

    cmd = [sys.executable, str(resynth_py), *shlex.split(args.guoq_server_args)]
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"

    with socket.socket() as check:
        if check.connect_ex(("127.0.0.1", 8080)) == 0:
            raise SystemExit(
                "Port 8080 is already in use; use --guoq-no-server only if it is your resynthesis server"
            )

    log_path = log_dir / "guoq_resynth_server.log"
    with log_path.open("w", encoding="utf-8") as log:
        log.write("$ " + " ".join(shlex.quote(str(c)) for c in cmd) + "\n\n")
        log.flush()
        proc = subprocess.Popen(
            cmd,
            cwd=gdir,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    _register_proc(proc)
    try:
        for _ in range(120):
            if proc.poll() is not None:
                raise SystemExit(f"GUOQ resynthesis server exited (code {proc.returncode}); see {log_path}")
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", 8080)) == 0:
                    return proc
            time.sleep(0.5)
    except BaseException:
        _kill_group(proc)
        _unregister_proc(proc)
        raise

    _kill_group(proc)
    _unregister_proc(proc)
    raise SystemExit("GUOQ resynthesis server did not open port 8080 within 60 s")

def read_benchmark(path: Path, checkout: Path) -> list[tuple[str, Path]]:
    cases, seen = [], set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, _, p = line.partition("\t") if "\t" in line else ("", "", line)
        p = Path(p.strip())
        candidates = [path.parent / p, p, checkout / p, checkout / "benchpress" / "qasm" / p]
        hit = next((c for c in candidates if c.is_file()), None)
        if hit is None:
            raise SystemExit(f"benchmark circuit file not found: {p}")
        name = name.strip() or hit.stem
        if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.^+-]*", name):
            raise SystemExit(f"invalid circuit name in benchmark file: {name!r}")
        if name in seen:
            raise SystemExit(f"duplicate circuit name in benchmark file: {name}")
        seen.add(name)
        cases.append((name, hit.resolve()))
    if not cases:
        raise SystemExit(f"no circuits in {path}")
    return cases

def score(task: Task, pr: ProcResult | None, src_qc, basis) -> dict:
    row = {"status": "", "opt_gates": "", "opt_2q": "", "opt_t": "", "note": ""}
    outs = sorted(task.run_dir.glob(task.expected_output)) if task.expected_output else []
    if pr.killed and (not task.killed_is_normal or not outs):
        row["status"] = "timeout"
        return row
    if not pr.killed and pr.returncode != 0:
        row["status"] = "error"
        row["note"] = (pr.stdout_tail.strip().splitlines() or [""])[-1][:200]
        return row
    if not outs:
        row["status"] = "no_output" if pr is None or pr.returncode == 0 or pr.killed else "error"
        row["note"] = (pr.stdout_tail.strip().splitlines() or [""])[-1][:200] if pr else ""
        return row
    try:
        out_qc = load_qasm(outs[-1], default_qubits=src_qc.num_qubits)
    except Exception as exc:  # truncated file, unknown gate, ...
        row["status"], row["note"] = "bad_output", str(exc)[:200]
        return row
    bad = {i.operation.name for i in out_qc.data} - set(basis) - {"barrier"}
    if bad:
        row["status"], row["note"] = "wrong_basis", f"gates outside basis: {sorted(bad)}"
        return row
    if out_qc.num_qubits != src_qc.num_qubits:
        row["status"], row["note"] = "qubit_mismatch", f"{out_qc.num_qubits} vs {src_qc.num_qubits}"
        return row

    row["status"] = "ok"
    row["opt_gates"], row["opt_2q"], row["opt_t"] = gate_stats(out_qc)
    if pr is not None and pr.killed and task.killed_is_normal:
        row["note"] = "budget reached; best-so-far scored"
    return row


def pct(before, after):
    return "" if after == "" or before == 0 else f"{100.0 * (before - after) / before:.1f}"


def main(argv=None) -> int:
    if argv is None and len(sys.argv) > 1 and sys.argv[1] == "--_worker":
        return worker_main(sys.argv[2:])

    # qiskit_def, tket_def, qasm_root = benchpress_defaults()
    p = argparse.ArgumentParser(description="Run Qiskit, TKET, QSymb, QUESO and GUOQ on a benchmark of circuits",
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("benchmark_path", nargs="?", type=Path, metavar="BENCHMARK",
                   help="benchmark file with one QASM path or name<TAB>path per line")
    p.add_argument("--benchpress-root", type=Path, metavar="DIR",
                   help="Benchpress checkout (default: ./benchpress or parent of this script)")
    p.add_argument("--benchmark", type=Path, metavar="FILE",
                   help="alternative to positional BENCHMARK (default: benchpress-selected.tsv)")
    p.add_argument("--tools", default="qiskit,tket,qsymb,queso,guoq",
                   help=f"comma-separated, run in this order; choose from {','.join(ALL_TOOLS)}")
    p.add_argument("-g", "--gateset", "--basis", choices=["nam_rz", "ibmnew", "ion", "clifford_t"], default="nam_rz",
                   help="common input/output basis (default and tested configuration: nam_rz)")
    p.add_argument("-t", "--timeout", type=float, default=60.0, help="per-circuit budget (s)")
    p.add_argument("--tool-timeout", action="append", default=[], metavar="TOOL=SECONDS",
                   help="override a tool's per-circuit budget; repeat as needed")
    p.add_argument("--grace", type=float, default=10.0,
                   help="extra seconds before hard-killing QSymb (JVM start, rule loading, writing)")
    p.add_argument("-j", "--jobs", type=int, default=1,
                   help="concurrent circuits per tool (default: 1, serial)")
    p.add_argument("-o", "--out-dir", type=Path, default=None)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--objective", default="TWO_Q", choices=["TWO_Q", "TOTAL", "T", "FT"],
                   help="GUOQ/QUESO/QSymb cost function (QSymb's default is TWO_Q)")
    p.add_argument("--heap-gb", type=int, default=2, help="JVM -Xmx per circuit")
    p.add_argument("--dry-run", action="store_true",
                   help="normalise inputs and print the commands, but do not optimise")

    g = p.add_argument_group("Qiskit / TKET (defaults come from Benchpress default.conf)")
    g.add_argument("--qiskit-level", type=int, default=3, choices=[0, 1, 2, 3])
    g.add_argument("--tket-level", type=int, default=2, choices=[0, 1, 2])

    g = p.add_argument_group("QSymb")
    g.add_argument("--qsymb-script", type=Path, default=None,
                   help="your test_qsymb.py; its JAR_PATH, QSYMB_DIR, PRECOMPUTED_DIR are reused")
    g.add_argument("--qsymb-dir", type=Path, default=None, help="QSymb checkout (if no --qsymb-script)")
    g.add_argument("--qsymb-mode", default="SA", choices=["SA", "BEAM", "QALM"], help="QSymb search mode")
    g.add_argument("--qsymb-concrete-rules", type=Path, help="concrete rules file (-r)")
    g.add_argument("--qsymb-reversed-rules", type=Path, help="reversed rules file (-lr)")
    g.add_argument("--qsymb-anchored-rules", type=Path, help="anchored rules file (-sr)")
    g.add_argument("--qsymb-min-symb", type=int, default=5)
    g.add_argument("--qsymb-max-symb", type=int, default=20)
    g.add_argument("--qsymb-ilp", action="store_true")
    g.add_argument("--qsymb-pool-size", type=int, default=2)
    g.add_argument("--qsymb-quiet", action="store_true")

    g = p.add_argument_group("QUESO and GUOQ (both run from the GUOQ jar)")
    g.add_argument("--guoq-dir", type=Path, default=None, help="GUOQ checkout, built with mvn package")
    g.add_argument("--guoq-resynth", default="BQSKIT", choices=["BQSKIT", "SYNTHETIQ", "NONE"])
    g.add_argument("--guoq-server-args", default="--bqskit --bqskit_auto_workers",
                   help="arguments passed to GUOQ's resynth.py server")
    g.add_argument("--guoq-no-server", action="store_true",
                   help="do not start the BQSKit server; use one you already run on :8080")
    g.add_argument("--guoq-extra-args", default="")
    g.add_argument("--queso-extra-args", default="")
    args = p.parse_args(argv)
    if args.benchmark_path and args.benchmark:
        p.error("specify either positional BENCHMARK or --benchmark, not both")
    benchmark = (args.benchmark or args.benchmark_path or Path("benchpress-selected.tsv")).expanduser()
    if not benchmark.is_file():
        p.error(f"benchmark file not found: {benchmark}")
    checkout = (args.benchpress_root or
                (Path(".") if Path("benchpress/config.py").is_file() else Path("benchpress")))
    checkout = checkout.expanduser().resolve()
    if not (checkout / "benchpress" / "config.py").is_file():
        p.error(f"not a Benchpress checkout: {checkout} (set --benchpress-root)")
    if args.gateset in {"nam_rz", "nam-rz"}:
        args.gateset = "nam"

    tools = [t.strip() for t in args.tools.split(",") if t.strip()]
    unknown = set(tools) - set(ALL_TOOLS)
    if unknown:
        p.error(f"unknown tools: {sorted(unknown)}")
    if not tools or len(tools) != len(set(tools)):
        p.error("--tools must contain unique tools")
    if (args.jobs < 1 or args.heap_gb < 1
        or not math.isfinite(args.timeout) or args.timeout <= 0
        or not math.isfinite(args.grace) or args.grace < 0):
        p.error("invalid jobs, verification limit, heap, timeout or grace")
    args.budgets = dict.fromkeys(tools, args.timeout)
    for pair in args.tool_timeout:
        tool, _, value = pair.partition("=")
        try:
            budget = float(value)
            if tool not in tools or not math.isfinite(budget) or budget <= 0:
                raise ValueError
        except ValueError:
            p.error(f"invalid --tool-timeout {pair!r}; expected a selected TOOL and positive seconds")
        args.budgets[tool] = budget
    if "qsymb" in tools:
        if not args.budgets["qsymb"].is_integer():
            p.error("QSymb's Java optimizer requires an integer timeout")
        for kind in ("concrete", "reversed", "anchored"):
            attr = f"qsymb_{kind}_rules"
            flag = f"--qsymb-{kind}-rules"
            rule_path = getattr(args, attr)
            if rule_path is None:
                p.error(f"{flag} is required with --tools qsymb")
            rule_path = rule_path.expanduser().resolve()
            if not rule_path.is_file():
                p.error(f"{flag}: file not found: {rule_path}")
            setattr(args, attr, rule_path)
        args.qsymb_dir = args.qsymb_dir.expanduser().resolve()
        args.qsymb_jar = (args.qsymb_dir /
                          "SymbolicOptimizer/target/SymbolicOptimizer-1.0-SNAPSHOT-jar-with-dependencies.jar")
        if not args.dry_run and not args.qsymb_jar.is_file():
            p.error(f"QSymb JAR not found: {args.qsymb_jar}")
    if {"queso", "guoq"} & set(tools) and not args.guoq_dir:
        p.error("queso/guoq need --guoq-dir")
    if not args.dry_run:
        if {"qsymb", "queso", "guoq"} & set(tools) and not shutil.which("java"):
            p.error("Java is required for the selected optimizer(s)")
        if {"queso", "guoq"} & set(tools) and not (
            args.guoq_dir / "target/GUOQ-1.0-jar-with-dependencies.jar"
        ).is_file():
            p.error("GUOQ JAR not found; build the GUOQ checkout first")
    gs = GATESETS[args.gateset]
    basis = gs["basis"]

    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    out = (args.out_dir or Path("results") / f"{args.gateset}_{stamp}").resolve()
    if out.exists() and any(out.iterdir()):
        p.error(f"output directory must be empty: {out}")
    out.mkdir(parents=True, exist_ok=True)

    
    cases = read_benchmark(benchmark, checkout)
    inputs = {}   # name -> (path, qc, gates, 2q, raw, src)
    skipped = []
    rows = []

    def _on_sigterm(_signum, _frame):
        raise SystemExit(128 + signal.SIGTERM)

    signal.signal(signal.SIGTERM, _on_sigterm)

    tmp_dir = Path(tempfile.mkdtemp(prefix="inputs_"))
    try:
        inputs_dir = Path(tmp_dir)
        print(f"[convert_to_basis] {len(cases)} circuits -> basis {basis}")
        for name, src in cases:
            try:
                qc, why = convert_to_basis(src, basis)
            except Exception as exc:
                skipped.append((name, src, f"{type(exc).__name__}: {exc}", "input_error"))
                print(f"  input error {name}: {exc}")
                continue
            if qc is None:
                status = "skipped_nonunitary" if why.startswith("contains ") else "input_error"
                skipped.append((name, src, why, status))
                print(f"  skip {name}: {why}")
                continue
            dst = inputs_dir / f"{name}.qasm"
            dump_basic_qasm(qc, dst)
            qc = load_qasm(dst)  # score against exactly what the tools read
            g_, g2, gt = gate_stats(qc)
            inputs[name] = (dst, qc, g_, g2, gt, src)
            print(f"  {name:18} q={qc.num_qubits:<3} gates={g_:<5} 2q={g2} T={gt}")


        env = os.environ.copy()
        env.update(SINGLE_THREAD_ENV)
        worker_cfg = json.dumps({"gateset": args.gateset, "seed": args.seed,
                                    "qiskit_level": args.qiskit_level, "tket_level": args.tket_level})
        env_q = env.copy()
        env_q["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env_q.get("PATH", "")
    
        rows = []
        allowed_cores = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else list(range(os.cpu_count() or 1))
        jobs = min(args.jobs, len(allowed_cores))
        cores = queue.Queue()
        for c in allowed_cores[:jobs]:
            cores.put(c)
        
        for tool in tools:
            tasks = []
            for name, (dst, *_rest) in inputs.items():
                t = Task(tool, name, dst, out / tool / name)
                t.run_dir.mkdir(parents=True, exist_ok=True)
                if tool in PY_TOOLS:
                    t.cmd = [sys.executable, Path(__file__).resolve(), "--_worker", tool, dst,
                                t.run_dir / f"{name}_optimized.qasm", worker_cfg]
                    t.cwd = Path.cwd()
                    t.deadline_s = args.budgets[tool]
                    t.expected_output = f"{name}_optimized.qasm"
                elif tool == "qsymb":
                    build_qsymb_task(t, args)
                else:
                    build_guoq_task(t, args, queso=(tool == "queso"))
                tasks.append(t)
    
            if args.dry_run:
                print(f"\n[{tool}] example command:")
                if tasks:
                    print("  (cwd " + str(tasks[0].cwd) + ")\n  " +
                            " ".join(shlex.quote(str(c)) for c in tasks[0].cmd))
                continue

            server = None
            if tool == "guoq" and (args.guoq_resynth == "BQSKIT" or args.guoq_resynth == "SYNTHETIQ") and not args.guoq_no_server:
                print("[guoq] starting BQSKit resynthesis server on :8080")
                server = start_guoq_server(args, out)
    
            print(f"\n[{tool}] {len(tasks)} circuits, {jobs} at a time, budget {args.budgets[tool]:g}s")
            run_env = env_q if tool == "qsymb" else env

            def run_one(t: Task):
                core = cores.get()
                log_path = t.run_dir / f"{t.circuit}.log"
                print(f"[{t.tool}/{t.circuit}] log: {log_path}", flush=True)
                try:
                    pr = run_proc(t.cmd, cwd=t.cwd, env=run_env, deadline_s=t.deadline_s,
                                    log_path=log_path, core=core if jobs > 1 else None)
                except OSError as exc:
                    pr = ProcResult(127, 0.0, False, str(exc))
                finally:
                    cores.put(core)
                return t, pr
            try:
                with cf.ThreadPoolExecutor(max_workers=jobs) as pool:
                    try:
                        for t, pr in (f.result() for f in cf.as_completed(
                                [pool.submit(run_one, t) for t in tasks])):
                            _, src_qc, g0, g20, gt0, src = inputs[t.circuit]
                            r = score(t, pr, src_qc, basis)
                            tool_time = ""
                            if t.tool in PY_TOOLS and r["status"].startswith("ok"):
                                try:
                                    timing_line = next(line for line in reversed(pr.stdout_tail.splitlines())
                                                    if line.startswith('{"tool_time_s":'))
                                    tool_time = json.loads(timing_line)["tool_time_s"]
                                except (StopIteration, ValueError, KeyError):
                                    pass
                            rows.append({
                                "circuit": t.circuit, "tool": t.tool, "gateset": args.gateset,
                                "status": r["status"], "qubits": src_qc.num_qubits,
                                "orig_gates": g0, "orig_2q": g20, "orig_t": gt0,
                                "opt_gates": r["opt_gates"], "opt_2q": r["opt_2q"], "opt_t": r["opt_t"],
                                "gates_reduction": "" if r["opt_gates"] == "" else g0 - r["opt_gates"],
                                "gates_reduction_pct": pct(g0, r["opt_gates"]),
                                "2q_reduction": "" if r["opt_2q"] == "" else g20 - r["opt_2q"],
                                "2q_reduction_pct": pct(g20, r["opt_2q"]),
                                "t_reduction": "" if r["opt_t"] == "" else gt0 - r["opt_t"],
                                "t_reduction_pct": pct(gt0, r["opt_t"]),
                                "wall_s": f"{pr.wall_s:.2f}",
                                "budget_s": args.budgets[t.tool], "exit_code": pr.returncode,
                                "tool_s": f"{tool_time:.4f}" if tool_time != "" else "",
                                "note": r["note"],
                                "source_qasm": str(src),
                                "mode": args.qsymb_mode if t.tool == "qsymb" else "",
                            })
                            print(f"  {t.circuit:18} {r['status']:15} gates {g0}->{r['opt_gates']}"
                                    f"  2q {g20}->{r['opt_2q']}  T {gt0}->{r['opt_t']}  ({pr.wall_s:.1f}s)")
                    except (KeyboardInterrupt, SystemExit):
                        print("\n[runner] interrupted; killing active subprocesses", file=sys.stderr, flush=True)
                        pool.shutdown(wait=False, cancel_futures=True)
                        _kill_all_active_procs()
                        raise
            finally:
                if server is not None:
                    _kill_group(server)
                    _unregister_proc(server)

        if args.dry_run:
            print("\n[dry-run] done")
            return 0

    except KeyboardInterrupt:
        _kill_all_active_procs()
        return 130
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    for name, src, why, status in skipped:
        for tool in tools:
            rows.append({"circuit": name, "tool": tool, "gateset": args.gateset,
                         "status": status,
                         "budget_s": args.budgets[tool],
                         "mode": args.qsymb_mode if tool == "qsymb" else "",
                         "note": why, "source_qasm": str(src)})

   
    order = {n: i for i, (n, _) in enumerate(cases)}
    rows.sort(key=lambda r: (order.get(r["circuit"], 1e9), ALL_TOOLS.index(r["tool"])
                             if r["tool"] in ALL_TOOLS else -1))
    fields = ["circuit", "tool", "gateset", "status", "qubits", "orig_gates", "orig_2q", "orig_t",
              "opt_gates", "opt_2q", "opt_t", "gates_reduction", "gates_reduction_pct",
              "2q_reduction", "2q_reduction_pct", "t_reduction", "t_reduction_pct", "budget_s", "wall_s", "tool_s", "exit_code",
              "note", "source_qasm", "mode"]
    with (out / "results.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, restval="")
        w.writeheader()
        w.writerows(rows)

    by = {(r["circuit"], r["tool"]): r for r in rows}
    budget_text = ", ".join(f"{tool}: {args.budgets[tool]:g} s" for tool in tools)
    md = [f"# {args.gateset} basis {basis}",
      "", f"Budgets per circuit: {budget_text}. Jobs per tool: {jobs}. Configured seed: {args.seed}.",
      f"Qiskit level: {args.qiskit_level}. TKET level: {args.tket_level}."
      + (f" QSymb mode: `{args.qsymb_mode}`." if "qsymb" in tools else ""),
      "", "Cells: optimised 2q count / T count (total gates); T count includes `t` and `tdg`; `-` = no valid result.", "",
      "| circuit | qubits | input 2q / T (gates) | " + " | ".join(tools) + " |",
      "|---|---:|---:|" + "---:|" * len(tools)]
    
    for name in inputs:
        _, qc, g0, g20, gt0, *_ = inputs[name]
        cells = []
        for tool in tools:
            r = by.get((name, tool), {})
            ok = str(r.get("status", "")).startswith("ok")
            cells.append(f"{r['opt_2q']} / {r['opt_t']} ({r['opt_gates']})" if ok else "-")
        md.append(f"| {name} | {qc.num_qubits} | {g20} / {gt0} ({g0}) | " + " | ".join(cells) + " |")

    md += ["", "| tool | ok | mean 2q reduction % | mean gate reduction % | mean T reduction % |", "|---|---:|---:|---:|---:|"]

    for tool in tools:
        ok = [r for r in rows if r["tool"] == tool and r["status"].startswith("ok")]
        def mean(key):
            vals = [float(r[key]) for r in ok if r[key] != ""]
            return f"{sum(vals) / len(vals):.1f}" if vals else "-"
        md.append(f"| {tool} | {len(ok)}/{len(inputs)} | {mean('2q_reduction_pct')} | "
                  f"{mean('gates_reduction_pct')} | {mean('t_reduction_pct')} |")
        
    if skipped:
        md += ["", "Skipped: " + ", ".join(f"{n} ({w})" for n, _, w, _ in skipped)]
        
    (out / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"\nresults : {out / 'results.csv'}\nsummary : {out / 'summary.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
