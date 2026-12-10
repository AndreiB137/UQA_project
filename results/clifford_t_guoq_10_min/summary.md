# clifford_t basis ['h', 'x', 's', 'sdg', 't', 'tdg', 'cx']

Budgets per circuit: guoq: 600 s. Jobs per tool: 1. Configured seed: 0.
Qiskit level: 3. TKET level: 2.

Cells: optimised 2q count / T count (total gates); T count includes `t` and `tdg`; `-` = no valid result.

| circuit | qubits | input 2q / T (gates) | guoq |
|---|---:|---:|---:|
| adder_8 | 24 | 409 / 399 (1128) | 332 / 241 (720) |

| tool | ok | mean 2q reduction % | mean gate reduction % | mean T reduction % |
|---|---:|---:|---:|---:|
| guoq | 1/1 | 18.8 | 36.2 | 39.6 |
