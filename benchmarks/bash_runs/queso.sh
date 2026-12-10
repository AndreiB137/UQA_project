args=(
  # General
  # benchmarks/benchmarks_selected.tsv
  benchmarks/clifford_t_bench.tsv
  --benchpress-root benchpress
  --tools queso
  --basis clifford_t
  --timeout 600
  --grace 3600
  # --tool-timeout queso=10
  --jobs 1
  # --out-dir runs/queso
  --seed 0
  --objective T
  # --verify-max-qubits 10
  --heap-gb 4
  # --dry-run

  # QUESO
  --guoq-dir guoq
  # --queso-extra-args='--your-option value'
)

python -m benchmarks.run_optimizers "${args[@]}"