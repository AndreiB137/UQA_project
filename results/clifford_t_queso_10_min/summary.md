# clifford_t basis ['h', 'x', 's', 'sdg', 't', 'tdg', 'cx']

Budgets per circuit: queso: 600 s. Jobs per tool: 1. Configured seed: 0.
Qiskit level: 3. TKET level: 2.

Cells: optimised 2q count / T count (total gates); T count includes `t` and `tdg`; `-` = no valid result.

| circuit | qubits | input 2q / T (gates) | queso |
|---|---:|---:|---:|
| adder_8 | 24 | 409 / 399 (1128) | 353 / 241 (758) |

| tool | ok | mean 2q reduction % | mean gate reduction % | mean T reduction % |
|---|---:|---:|---:|---:|
| queso | 1/1 | 13.7 | 32.8 | 39.6 |
