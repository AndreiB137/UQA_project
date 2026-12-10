"""Pre-compute QSymb concrete/symbolic/anchored rulesets and run parallel Simulated
Annealing (SA) benchmarks, producing CSV summaries, failure lists, and tables
matching kick_start.sh and optimize.sh.

Examples:
    # Quick single-circuit test (nam gateset, q=2, s_c=3, s_s=2)
    python benchmarks/test_qsymb.py

    # Run multiple benchmarks in parallel with auto thread/memory splitting
    python benchmarks/test_qsymb.py --benchmark-list my_benches.txt --timeout 120

    # Explicit threads, heap split, paper rule sizes, and quiet mode
    python benchmarks/test_qsymb.py -n 4 --paper-sizes --quiet -t 300 \
        --benchmark QSymb/SymbolicOptimizer/benchmarks/decomp0_barenco_tof_3.qasm \
                    QSymb/SymbolicOptimizer/benchmarks/decomp0_mod5_4.qasm
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

# QSymb/qsymb_benchmarks/nam_rz/barenco_tof_3.qasm
REPO_ROOT = Path(__file__).resolve().parent.parent
QSYMB_DIR = REPO_ROOT / "QSymb"
SYMBOLIC_OPT_DIR = QSYMB_DIR / "SymbolicOptimizer"
GRAMMARS_DIR = SYMBOLIC_OPT_DIR / "grammars"
DEFAULT_BENCHMARK = QSYMB_DIR / "qsymb_benchmarks" / "nam_rz" / "barenco_tof_3.qasm"
DEFAULT_BENCHMARK_DIR = SYMBOLIC_OPT_DIR / "benchmarks"
CALC_FIDELITY_PY = QSYMB_DIR / "qsymb_plot_tools" / "calc_fidelity.py"
PRECOMPUTED_DIR = Path(__file__).resolve().parent / "precomputed"
RESULTS_DIR = Path(__file__).resolve().parent / "results"
LOGS_DIR = Path(__file__).resolve().parent / "logs"
JAR_PATH = SYMBOLIC_OPT_DIR / "target" / "SymbolicOptimizer-1.0-SNAPSHOT-jar-with-dependencies.jar"

@dataclass
class QSymbConfig:
    gateset: str
    max_qubits: int
    concrete_size: int
    symb_size: int
    benchmarks: list[Path]
    out_dir: Path
    timeout: int
    threads: int
    xmx_gb: int
    min_symb: int
    max_symb: int
    use_ilp: bool
    use_longrules: bool
    quiet: bool
    approx_eps: float | None
    pool_size: int
    force_resynthesize: bool
    precompute_only: bool

    @property
    def cache_dir(self) -> Path:
        return PRECOMPUTED_DIR / self.gateset

    @property
    def concrete_rules_path(self) -> Path:
        return self.cache_dir / f"rules_{self.gateset}_q{self.max_qubits}_{self.concrete_size}.txt"

    @property
    def reversed_longrules_path(self) -> Path:
        return self.cache_dir / f"rules_{self.gateset}_q{self.max_qubits}_{self.concrete_size}_reversed.txt"

    @property
    def symbolic_rules_path(self) -> Path:
        return self.cache_dir / f"rules_{self.gateset}_q{self.max_qubits}_{self.symb_size}_symb_nm.txt"

    @property
    def anchored_rules_path(self) -> Path:
        return self.cache_dir / f"anchored_{self.gateset}_q{self.max_qubits}.txt"

    @property
    def synthesis_csv_path(self) -> Path:
        return self.cache_dir / f"synthesis_q{self.max_qubits}_summary.csv"

    @property
    def concrete_grammar_path(self) -> Path:
        return GRAMMARS_DIR / f"{self.gateset}.grammar"

    @property
    def symbolic_grammar_path(self) -> Path:
        if self.gateset == "clifford_t":
            return self.concrete_grammar_path
        else:
            return GRAMMARS_DIR / f"{self.gateset}_symb.grammar"


def get_total_memory_gb() -> int:
    """Return total physical RAM in GiB (portable across macOS and Linux)."""
    try:
        page_size = os.sysconf("SC_PAGE_SIZE")
        phys_pages = os.sysconf("SC_PHYS_PAGES")
        return max(1, (page_size * phys_pages) // (1024 ** 3))
    except (ValueError, OSError):
        return 16


def compute_threads_and_heap(requested_threads: int | None, requested_xmx_gb: int | None, num_tasks: int) -> tuple[int, int]:
    """Mimic optimize.sh thread/memory sizing and split JVM heap across parallel workers."""
    mem_gb = get_total_memory_gb()
    cores = os.cpu_count() or 2
    if requested_threads is None:
        threads = max(1, min(cores // 2, mem_gb // 8))
    else:
        threads = max(1, requested_threads)
    effective_concurrency = max(1, min(threads, max(1, num_tasks)))
    if requested_xmx_gb is not None:
        xmx_gb = max(1, requested_xmx_gb)
    else:
        xmx_gb = max(1, min(8, mem_gb // effective_concurrency))
    return threads, xmx_gb


def check_prerequisites(use_ilp: bool) -> None:
    """Verify external tools and Python packages required by QSymb."""
    missing: list[str] = []
    if shutil.which("java") is None:
        missing.append("java (JDK 17 required)")
    if shutil.which("egglog-experimental") is None:
        missing.append("egglog-experimental (must be on PATH)")

    required_py = ["sympy", "z3", "numpy"]
    if use_ilp:
        required_py.append("pulp")
    for pkg in required_py:
        if importlib.util.find_spec(pkg) is None:
            missing.append(f"python package '{pkg}' (see QSymb/requirements.txt)")

    if missing:
        joined = "\n  - ".join(missing)
        raise RuntimeError(f"Missing QSymb runtime prerequisites:\n  - {joined}")


def ensure_jar() -> Path:
    """Build the shaded SymbolicOptimizer jar if it does not already exist."""
    if JAR_PATH.is_file():
        return JAR_PATH
    if shutil.which("mvn") is None:
        raise RuntimeError(f"JAR not found at {JAR_PATH} and 'mvn' is not on PATH.")
    print(f"[build] Building {JAR_PATH.name} via Maven...")
    subprocess.run(["mvn", "package", "-Dmaven.test.skip"], cwd=SYMBOLIC_OPT_DIR, check=True)
    if not JAR_PATH.is_file():
        raise FileNotFoundError(f"Expected shaded JAR was not produced at {JAR_PATH}")
    return JAR_PATH


def ensure_base_rules_file(gateset: str) -> Path:
    """Ensure QSymb/rules_<gateset>.txt exists (required by EnumeratorPrune and Optimizer)."""
    base_rules = QSYMB_DIR / f"rules_{gateset}.txt"
    if not base_rules.exists():
        base_rules.touch()
        print(f"[setup] Created empty placeholder {base_rules} (no hand-written egglog merge rules found).")
    return base_rules


def _java_env() -> dict[str, str]:
    """Ensure `python3` inside Java subprocesses resolves to sys.executable's environment."""
    env = os.environ.copy()
    py_dir = str(Path(sys.executable).resolve().parent)
    env["PATH"] = py_dir + os.pathsep + env.get("PATH", "")
    return env


def _run_java_to_log(
    jar: Path,
    main_class: str,
    args: list[str],
    log_path: Path,
    xmx_gb: int,
    extra_props: list[str] | None = None,
) -> tuple[int, str, float]:
    """Run a Java class, writing stdout/stderr + exit code to <log_path> and <log_path>.exit."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "java",
        "--enable-preview",
        "-Xss256m",
        f"-Xmx{xmx_gb}g",
        *(extra_props or []),
        "-cp",
        str(jar),
        main_class,
        *args,
    ]
    t0 = time.monotonic()
    with log_path.open("w", encoding="utf-8") as log_file:
        log_file.write(f"$ {' '.join(cmd)}\n\n")
        log_file.flush()
        proc = subprocess.run(
            cmd,
            cwd=QSYMB_DIR,
            env=_java_env(),
            stdout=log_file,
            stderr=subprocess.STDOUT,
            text=True,
        )
    elapsed = time.monotonic() - t0
    Path(f"{log_path}.exit").write_text(f"{proc.returncode}\n", encoding="utf-8")
    return proc.returncode, log_path.read_text(encoding="utf-8", errors="replace"), elapsed


def _count_lines(path: Path) -> int:
    if not path.is_file():
        return 0
    with path.open("r", encoding="utf-8", errors="replace") as f:
        return sum(1 for line in f if line.strip())


def build_reversed_longrules(concrete_rules: Path, reversed_out: Path) -> int:
    """Reverse concrete rules (LHS | RHS [when cond] -> RHS | LHS [when cond]) for -lr."""
    reversed_lines: list[str] = []
    with concrete_rules.open("r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line:
                continue
            cond = ""
            body = line
            if " when " in line:
                body, cond_part = line.split(" when ", 1)
                cond = f" when {cond_part}"
            if " | " not in body:
                continue
            lhs, rhs = body.split(" | ", 1)
            reversed_lines.append(f"{rhs} | {lhs}{cond}\n")
    reversed_out.write_text("".join(reversed_lines), encoding="utf-8")
    return len(reversed_lines)


def precompute_rules(cfg: QSymbConfig, jar: Path) -> tuple[Path, Path, Path | None]:
    """Pre-compute concrete, symbolic, anchored, and reversed rulesets + CSV/tables."""
    cfg.cache_dir.mkdir(parents=True, exist_ok=True)
    ensure_base_rules_file(cfg.gateset)

    if not cfg.concrete_grammar_path.is_file():
        raise FileNotFoundError(f"Concrete grammar not found: {cfg.concrete_grammar_path}")
    # if not cfg.symbolic_grammar_path.is_file():
    #     raise FileNotFoundError(f"Symbolic grammar not found: {cfg.symbolic_grammar_path}")

    # if cfg.gateset == "clifford_t":
    #     cfg.symbolic_grammar_path = cfg.concrete_grammar_path

    c_log = LOGS_DIR / f"{cfg.gateset}_q{cfg.max_qubits}_s{cfg.concrete_size}_concrete.log"
    s_log = LOGS_DIR / f"{cfg.gateset}_q{cfg.max_qubits}_s{cfg.symb_size}_symb.log"
    a_log = LOGS_DIR / f"{cfg.gateset}_q{cfg.max_qubits}_anchor.log"

    c_exit, c_time = 0, 0.0
    s_exit, s_time = 0, 0.0
    a_exit, a_time = 0, 0.0

    extra_props = [
        "-Dsmt.check=false",
        "-Dgroup.symbeigen=true",
    ]

    # Phase 1: Concrete rules
    if cfg.force_resynthesize or _count_lines(cfg.concrete_rules_path) == 0:
        print(f"[phase 1/3 concrete] -> {c_log}", flush=True)
        c_exit, c_text, c_time = _run_java_to_log(
            jar,
            "EnumeratorPrune",
            [
                "-g", cfg.gateset,
                "-q", str(cfg.max_qubits),
                "-s", str(cfg.concrete_size),
                "-symb", "false",
                "--grammar", str(cfg.concrete_grammar_path),
            ],
            log_path=c_log,
            xmx_gb=cfg.xmx_gb,
            extra_props=extra_props
        )
        m = re.findall(r"(?:Concrete Rule generation time|total time) \(s\):\s*(\d+)", c_text)
        if m:
            c_time = float(m[-1])
        produced = QSYMB_DIR / cfg.concrete_rules_path.name
        if c_exit != 0 or _count_lines(produced) == 0:
            raise RuntimeError(f"Concrete synthesis failed (exit={c_exit}, see {c_log})")
        shutil.copy2(produced, cfg.concrete_rules_path)
    else:
        print(f"[cache] Reusing concrete rules: {cfg.concrete_rules_path}")

    # Phase 2: Symbolic rules
    if cfg.force_resynthesize or _count_lines(cfg.symbolic_rules_path) == 0:
        print(f"[phase 2/3 symbolic] -> {s_log}", flush=True)
        s_exit, _, s_time = _run_java_to_log(
            jar,
            "EnumeratorPrune",
            [
                "-g", cfg.gateset,
                "-q", str(cfg.max_qubits),
                "-s", str(cfg.symb_size),
                "-symb", "true",
                "--grammar", str(cfg.symbolic_grammar_path),
            ],
            log_path=s_log,
            xmx_gb=cfg.xmx_gb,
            extra_props=extra_props
        )
        produced = QSYMB_DIR / cfg.symbolic_rules_path.name
        if s_exit != 0 or _count_lines(produced) == 0:
            raise RuntimeError(f"Symbolic synthesis failed (exit={s_exit}, see {s_log})")
        shutil.copy2(produced, cfg.symbolic_rules_path)
    else:
        print(f"[cache] Reusing symbolic rules: {cfg.symbolic_rules_path}")

    # Phase 3: Anchored rules
    if cfg.force_resynthesize or _count_lines(cfg.anchored_rules_path) == 0:
        print(f"[phase 3/3 anchor]   -> {a_log}", flush=True)
        a_exit, _, a_time = _run_java_to_log(
            jar,
            "Anchor",
            [
                "-r", str(cfg.concrete_rules_path),
                "-sr", str(cfg.symbolic_rules_path),
                "-g", cfg.gateset,
                "-o", str(cfg.anchored_rules_path),
            ],
            log_path=a_log,
            xmx_gb=cfg.xmx_gb,
            extra_props=extra_props
        )
        # produced = QSYMB_DIR / cfg.anchored_rules_path.name
        if a_exit != 0 or _count_lines(cfg.anchored_rules_path) == 0:
            raise RuntimeError(f"Anchoring failed (exit={a_exit}, see {a_log})")
        # shutil.copy2(produced, cfg.anchored_rules_path)
    else:
        print(f"[cache] Reusing anchored rules: {cfg.anchored_rules_path}")

    # Reversed -lr rules (matching optimize.sh for nam/ibmnew)
    longrules_path: Path | None = None
    if cfg.use_longrules and cfg.gateset in ("nam", "clifford_t", "ibmnew"):
        rev_count = build_reversed_longrules(cfg.concrete_rules_path, cfg.reversed_longrules_path)
        print(f"[longrule] Reversed {rev_count} rules -> {cfg.reversed_longrules_path}")
        longrules_path = cfg.reversed_longrules_path

    # Save synthesis CSV and print Tables 1 & 2 (mimicking kick_start.sh)
    n_concrete = _count_lines(cfg.concrete_rules_path)
    n_symb = _count_lines(cfg.symbolic_rules_path)
    n_anchor = _count_lines(cfg.anchored_rules_path)

    with cfg.synthesis_csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "gateset", "max_qubits", "concrete_size", "concrete_rules", "concrete_time_s", "concrete_exit",
            "symb_size", "symb_rules", "symb_time_s", "symb_exit",
            "anchored_rules", "anchor_time_s", "anchor_exit",
        ])
        writer.writerow([
            cfg.gateset, cfg.max_qubits, cfg.concrete_size, n_concrete, f"{c_time:.1f}", c_exit,
            cfg.symb_size, n_symb, f"{s_time:.1f}", s_exit,
            n_anchor, f"{a_time:.1f}", a_exit,
        ])

    # spec = GATESET_SPECS[cfg.gateset]
    print("\n=== Table 1. Concrete rule-set size ===")
    print(f"{'Gateset':<10} {'#Concrete Rules (Prior)':<20} {'Time (s)':<8}")
    print(f"{cfg.gateset:<10} {n_concrete:<18} {c_time:<8.1f}")
    print("\n=== Table 2. Anchoring cost of symbolic rules ===")
    print(f"{'Gateset':<10} {'#Anchored Rules':<8} {'Time (s)':<9}")
    print(f"{cfg.gateset:<10} {n_anchor:<8} {a_time:<9.1f}")
    print(f"synthesis CSV: {cfg.synthesis_csv_path}\n")

    symb_for_sa = cfg.anchored_rules_path if n_anchor > 0 else cfg.symbolic_rules_path
    return cfg.concrete_rules_path, symb_for_sa, longrules_path


def resolve_benchmarks(
    explicit: list[Path],
    list_file: Path | None,
    bench_dir: Path,
) -> list[Path]:
    """Resolve explicit QASM paths and/or a benchmark-list file (like QSymb/benchmark.txt)."""
    resolved: list[Path] = []
    for p in explicit:
        resolved.append(p.resolve())

    if list_file is not None:
        if not list_file.is_file():
            raise FileNotFoundError(f"Benchmark list not found: {list_file}")
        for raw in list_file.read_text(encoding="utf-8").splitlines():
            name = raw.strip()
            if not name or name.startswith("#"):
                continue
            direct = Path(name)
            if direct.is_file():
                resolved.append(direct.resolve())
                continue
            stem = name[:-5] if name.endswith(".qasm") else name
            candidates = [
                bench_dir / f"{stem}.qasm",
                bench_dir / f"decomp0_{stem}.qasm",
                QSYMB_DIR / "qsymb_benchmarks" / "nam_rz" / f"{stem}.qasm",
                QSYMB_DIR / "qsymb_benchmarks" / "ibmnew" / f"{stem}.qasm",
            ]
            match = next((c for c in candidates if c.is_file()), candidates[0])
            resolved.append(match.resolve())

    if not resolved:
        resolved.append(DEFAULT_BENCHMARK.resolve())
    return resolved


def _run_one_benchmark(
    bench_qasm: Path,
    cfg: QSymbConfig,
    jar: Path,
    concrete_rules: Path,
    symb_rules: Path,
    longrules_path: Path | None,
) -> tuple[str, int, str]:
    """Run Optimizer -m SA on one benchmark into <out_dir>/<bench>/."""
    bench_name = bench_qasm.stem
    bench_out = cfg.out_dir / bench_name
    bench_out.mkdir(parents=True, exist_ok=True)
    log_path = bench_out / f"{bench_name}.log"

    if not bench_qasm.is_file():
        log_path.write_text(f"SKIP {bench_name}: {bench_qasm} not found\n", encoding="utf-8")
        Path(f"{log_path}.exit").write_text("2\n", encoding="utf-8")
        print(f"[skip] {bench_name}: {bench_qasm} not found", flush=True)
        return bench_name, 2, "?"

    args = [
        "-b", str(bench_qasm),
        "-r", str(concrete_rules.resolve()),
        "-sr", str(symb_rules.resolve()),
        "-m", "SA",
        "-t", str(cfg.timeout),
        "-symb", "true",
        "-g", cfg.gateset,
        "-ilp", "true" if cfg.use_ilp else "false",
        "-minsymb", str(cfg.min_symb),
        "-maxsymb", str(cfg.max_symb),
        "-o", str(bench_out.resolve()),
    ]
    props = [f"-Dsemantics.pool.size={cfg.pool_size}"]
    if longrules_path is not None and longrules_path.is_file():
        args.extend(["-lr", str(longrules_path.resolve())])
        props.append("-Dlongrule.reverse=true")
    if cfg.quiet:
        args.append("-q")
    if cfg.approx_eps is not None:
        args.extend(["-approx", str(cfg.approx_eps)])

    print(f"[launch] {bench_name} (heap={cfg.xmx_gb}g, log={log_path})", flush=True)
    rc, log_text, _ = _run_java_to_log(jar, "Optimizer", args, log_path=log_path, xmx_gb=cfg.xmx_gb, extra_props=props)
    f2_matches = re.findall(r"(?:Final 2q|Best Optimized 2q):\s*(\d+)", log_text)
    f2 = f2_matches[-1] if f2_matches else "?"
    print(f"[done]   {bench_name} (exit={rc}, final_2q={f2})", flush=True)
    return bench_name, rc, f2


def _extract_last_int(pattern: str, text: str) -> str:
    matches = re.findall(pattern, text)
    return matches[-1] if matches else ""


def _compute_ibmnew_fidelity(qasm_path: Path) -> str:
    if not qasm_path.is_file() or not CALC_FIDELITY_PY.is_file():
        return ""
    proc = subprocess.run(
        [sys.executable, str(CALC_FIDELITY_PY), "--qasm", str(qasm_path)],
        capture_output=True,
        text=True,
    )
    m = re.search(r"FIDELITY\s+([0-9.]+)", proc.stdout)
    return m.group(1) if m else ""


def aggregate_results(cfg: QSymbConfig) -> Path:
    """Aggregate all benchmark subdirs under cfg.out_dir into summary.csv & failed.txt."""
    summary_csv = cfg.out_dir / "summary.csv"
    failed_txt = cfg.out_dir / "failed.txt"
    if failed_txt.exists():
        failed_txt.unlink()

    rows: list[list[str]] = []
    failed_entries: list[tuple[str, str, str]] = []
    ok_count = 0
    fail_count = 0

    for sub in sorted(p for p in cfg.out_dir.iterdir() if p.is_dir()):
        bench = sub.name
        log_path = sub / f"{bench}.log"
        if not log_path.is_file():
            continue
        exit_file = Path(f"{log_path}.exit")
        ec = exit_file.read_text(encoding="utf-8").strip() if exit_file.is_file() else "?"
        log_text = log_path.read_text(encoding="utf-8", errors="replace")

        orig_size = _extract_last_int(r"Original (?:Gate )?Size:\s*(\d+)", log_text)
        orig_2q = _extract_last_int(r"Original 2q:\s*(\d+)", log_text)
        final_size = _extract_last_int(r"(?:Final Gate Size|Best Optimized Size):\s*(\d+)", log_text)
        final_2q = _extract_last_int(r"(?:Final 2q|Best Optimized 2q):\s*(\d+)", log_text)
        # symb_applied = _extract_last_int(r"Symbolic rules applied:\s*(\d+)", log_text)

        # opt_qasm = sub / f"{bench}_optimized.qasm"
        # fidelity = _compute_ibmnew_fidelity(opt_qasm) if cfg.gateset == "ibmnew" else ""

        rows.append([bench, ec, orig_size, orig_2q, final_size, final_2q])
        if ec == "0" and final_2q:
            ok_count += 1
        else:
            fail_count += 1
            why = ""
            if ec == "137":
                why = " (OOM-killed)"
            elif "OutOfMemoryError" in log_text:
                why = " (JVM OutOfMemoryError)"
            failed_entries.append((bench, ec, why))

    with summary_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "benchmark", "exit", "original_size", "original_2q",
            "final_size", "final_2q",
        ])
        writer.writerows(rows)

    if failed_entries:
        with failed_txt.open("w", encoding="utf-8") as f:
            for bench, ec, why in failed_entries:
                print(f"  FAILED {bench}: exit={ec}{why}")
                f.write(f"{bench}\n")
        print(f"failed benchmarks written to: {failed_txt}")

    print(f"\n=== QSymb SA Results ({ok_count} ok / {fail_count} fail) ===")
    print(f"{'Benchmark':<28} {'Exit':<5} {'Orig(2Q)':<12} {'Final(2Q)':<12}")
    for bench, ec, osz, o2, fsz, f2 in rows:
        orig_str = f"{osz or '?'}({o2 or '?'})"
        fin_str = f"{fsz or '?'}({f2 or '?'})"
        print(f"{bench:<28} {ec:<5} {orig_str:<12} {fin_str:<12}")
    print(f"\nsummary CSV : {summary_csv}")
    print(f"output dir  : {cfg.out_dir}")
    return summary_csv


def run_sa_benchmarks(cfg: QSymbConfig, jar: Path, concrete_rules: Path, symb_rules: Path, longrules_path: Path | None) -> Path:
    """Execute SA optimization across all benchmarks using a bounded thread pool."""
    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    print(
        f"[run] {len(cfg.benchmarks)} benchmark(s), gateset={cfg.gateset}, "
        f"timeout={cfg.timeout}s, threads={cfg.threads}, heap={cfg.xmx_gb}g/worker",
        flush=True,
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=cfg.threads) as pool:
        futures = [
            pool.submit(_run_one_benchmark, b, cfg, jar, concrete_rules, symb_rules, longrules_path)
            for b in cfg.benchmarks
        ]
        for fut in concurrent.futures.as_completed(futures):
            fut.result()

    return aggregate_results(cfg)


def parse_args() -> QSymbConfig:
    parser = argparse.ArgumentParser(description="Pre-compute QSymb rulesets and run parallel optimization benchmarks.")
    parser.add_argument(
        "-b", "--benchmark",
        nargs="+",
        type=Path,
        default=[],
        help="One or more input OpenQASM 2.0 benchmark paths.",
    )
    parser.add_argument(
        "--benchmark-list",
        type=Path,
        default=None,
        help="Text file with one benchmark name or path per line (like QSymb/benchmark.txt).",
    )
    parser.add_argument(
        "--benchmark-dir",
        type=Path,
        default=DEFAULT_BENCHMARK_DIR,
        help="Directory to search for relative names in --benchmark-list.",
    )
    parser.add_argument("-g", "--gateset", choices=["nam", "clifford_t", "ibmnew", "rigetti", "ion"], default="nam", help="Target gate set.")
    parser.add_argument("--paper-sizes", action="store_true", help="Use full paper rule synthesis bounds (q=3, s_c=5, s_s=3).")
    parser.add_argument("--max-qubits", type=int, default=3, help="Max qubits for rule synthesis (default: 2, or 3 with --paper-sizes).")
    parser.add_argument("--concrete-size", type=int, default=None, help="Max concrete rule size.")
    parser.add_argument("--symb-size", type=int, default=None, help="Max symbolic rule size.")
    parser.add_argument("-t", "--timeout", type=int, default=60, help="Optimization timeout per benchmark in seconds.")
    parser.add_argument("-n", "--threads", type=int, default=None, help="Parallel worker threads (default: auto from cores & RAM/8GB).")
    parser.add_argument("--xmx-gb", type=int, default=None, help="JVM -Xmx per worker in GB (default: auto-split RAM across threads, max 8g).")
    parser.add_argument("-o", "--out-dir", type=Path, default=None, help="Parent output directory (default: benchmarks/results/<gs>_<ts>).")
    parser.add_argument("--min-symb", type=int, default=5, help="Minimum symbolic subcircuit size.")
    parser.add_argument("--max-symb", type=int, default=20, help="Maximum symbolic subcircuit size.")
    parser.add_argument("--pool-size", type=int, default=2, help="semantics.py worker pool size per JVM.")
    parser.add_argument("--ilp", action="store_true", help="Enable ILP compaction during optimization.")
    parser.add_argument("--no-longrules", action="store_true", help="Disable reversed concrete -lr rules for nam/ibmnew.")
    parser.add_argument("-q", "--quiet", action="store_true", help="Pass -q quiet flag to Optimizer.")
    parser.add_argument("-approx", "--approx-eps", type=float, default=None, help="Approximate symbolic matching epsilon.")
    parser.add_argument("--force-resynthesize", action="store_true", help="Re-run rule synthesis even if cached.")
    parser.add_argument("--precompute-only", action="store_true", help="Only pre-compute and save rulesets + synthesis CSV.")
    args = parser.parse_args()

    # spec = GATESET_SPECS[args.gateset]
    max_qubits = args.max_qubits
    concrete_size = args.concrete_size
    symb_size = args.symb_size

    benchmarks = resolve_benchmarks(args.benchmark, args.benchmark_list, args.benchmark_dir)
    threads, xmx_gb = compute_threads_and_heap(args.threads, args.xmx_gb, len(benchmarks))
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = (RESULTS_DIR / f"{args.gateset}_{stamp}").resolve()

    return QSymbConfig(
        gateset=args.gateset,
        max_qubits=max_qubits,
        concrete_size=concrete_size,
        symb_size=symb_size,
        benchmarks=benchmarks,
        out_dir=out_dir,
        timeout=args.timeout,
        threads=threads,
        xmx_gb=xmx_gb,
        min_symb=args.min_symb,
        max_symb=args.max_symb,
        use_ilp=args.ilp,
        use_longrules=not args.no_longrules,
        quiet=args.quiet,
        approx_eps=args.approx_eps,
        pool_size=args.pool_size,
        force_resynthesize=args.force_resynthesize,
        precompute_only=args.precompute_only,
    )


def main() -> int:
    cfg = parse_args()
    check_prerequisites(cfg.use_ilp)
    jar = ensure_jar()
    concrete_rules, symb_rules, longrules_path = precompute_rules(cfg, jar)
    if not cfg.precompute_only:
        run_sa_benchmarks(cfg, jar, concrete_rules, symb_rules, longrules_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
