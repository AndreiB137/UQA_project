args=(
  # General
  # benchmarks/benchmarks_selected.tsv
  benchmarks/clifford_t_bench.tsv
  --benchpress-root benchpress
  --tools qiskit
  --basis clifford_t
  --timeout 60
  # --tool-timeout qiskit=30
  --jobs 1
  # --out-dir runs/qiskit
  --seed 0
  # --dry-run

  # Qiskit
  # --qiskit-level 3  # Unset: use Benchpress default.conf.
)

python -m benchmarks.run_optimizers "${args[@]}"