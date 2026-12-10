# clifford_t basis ['h', 'x', 's', 'sdg', 't', 'tdg', 'cx']

Budgets per circuit: tket: 120 s. Jobs per tool: 1. Configured seed: 0.
Qiskit level: 3. TKET level: 2.

Cells: optimised 2q count / T count (total gates); T count includes `t` and `tdg`; `-` = no valid result.

| circuit | qubits | input 2q / T (gates) | tket |
|---|---:|---:|---:|
| adder_8 | 24 | 409 / 399 (1128) | 383 / 361 (4404) |

| tool | ok | mean 2q reduction % | mean gate reduction % | mean T reduction % |
|---|---:|---:|---:|---:|
| tket | 1/1 | 6.4 | -290.4 | 9.5 |
