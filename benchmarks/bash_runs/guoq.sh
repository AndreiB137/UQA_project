args=(
  # General
  # benchmarks/benchmarks_selected.tsv
  benchmarks/clifford_t_bench.tsv
  --benchpress-root benchpress
  --tools guoq
  --basis clifford_t
  --timeout 600
  --grace 3600
  # --tool-timeout guoq=10
  --jobs 1
  # --out-dir runs/guoq
  --seed 0
  --objective FT
  # --verify-max-qubits 10
  --heap-gb 4
  # --dry-run

  # GUOQ
  --guoq-dir guoq
  --guoq-resynth SYNTHETIQ
  # --guoq-no-server
  # --guoq-extra-args='--your-option value'
  --guoq-server-args ''
)

python -m benchmarks.run_optimizers "${args[@]}"