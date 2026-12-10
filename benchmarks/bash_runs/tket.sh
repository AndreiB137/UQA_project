args=(
  # General
  # benchmarks/benchmarks_selected.tsv
  benchmarks/clifford_t_bench.tsv
  --benchpress-root benchpress
  --tools tket
  --basis clifford_t
  --timeout 120
  # --tool-timeout tket=30
  --jobs 1
  # --out-dir runs/tket
  --seed 0
  # --verify-max-qubits 10
  # --dry-run

  # TKET
  # --tket-level 2  # Unset: use Benchpress default.conf.
)

python -m benchmarks.run_optimizers "${args[@]}"