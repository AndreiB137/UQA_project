args=(
  # General
  # benchmarks/benchmarks_selected.tsv
  benchmarks/clifford_t_bench.tsv
  # benchmarks/test_bench.tsv
  --benchpress-root benchpress
  --tools qsymb
  --basis clifford_t
  --timeout 600
  --objective T
  # --tool-timeout qsymb=10
  --grace 3600
  --jobs 1
  # --out-dir runs/qsymb
  --heap-gb 5
  # --dry-run

  # QSymb
  # --qsymb-script benchmarks/test_qsymb.py
  --qsymb-dir QSymb 
  --qsymb-concrete-rules benchmarks/precomputed/clifford_t/rules_clifford_t_q3_5.txt
  --qsymb-reversed-rules benchmarks/precomputed/clifford_t/rules_clifford_t_q3_5_reversed.txt
  --qsymb-anchored-rules benchmarks/precomputed/clifford_t/anchored_clifford_t_q3.txt
  # --qsymb-concrete-rules benchmarks/precomputed/nam/rules_nam_q3_5.txt
  # --qsymb-reversed-rules benchmarks/precomputed/nam/rules_nam_q3_5_reversed.txt
  # --qsymb-anchored-rules benchmarks/precomputed/nam/anchored_nam_q3.txt
  # --qsymb-max-qubits 3
  # --qsymb-concrete-size 5
  # --qsymb-symb-size 3
  --qsymb-min-symb 5
  --qsymb-max-symb 20
  # --qsymb-ilp
  # --qsymb-no-longrules
  # --qsymb-mode SA
  --qsymb-mode QALM
  --qsymb-quiet
)

python -m benchmarks.run_optimizers "${args[@]}"