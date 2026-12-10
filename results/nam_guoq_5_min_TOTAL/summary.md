# nam basis ['h', 'x', 'rz', 'cx']

Budgets per circuit: guoq: 300 s. Jobs per tool: 4. Configured seed: 0.
Qiskit level: 3. TKET level: 2.

Cells: optimised 2q count / T count (total gates); T count includes `t` and `tdg`; `-` = no valid result.

| circuit | qubits | input 2q / T (gates) | guoq |
|---|---:|---:|---:|
| mod5_4 | 5 | 28 / 0 (79) | 18 / 0 (40) |
| barenco_tof_3 | 5 | 24 / 0 (76) | 20 / 0 (48) |
| barenco_tof_10 | 19 | 192 / 0 (578) | 146 / 0 (337) |
| vbe_adder_3 | 10 | 70 / 0 (190) | 46 / 0 (95) |
| rc_adder_6 | 14 | 93 / 0 (244) | 82 / 0 (182) |
| csla_mux_3 | 15 | 80 / 0 (210) | 69 / 0 (147) |
| qcla_adder_10 | 36 | 233 / 0 (657) | 182 / 0 (415) |
| tof_10 | 19 | 102 / 0 (323) | 86 / 0 (215) |
| gf2_5_mult | 15 | 154 / 0 (447) | 144 / 0 (277) |
| gf2_6_mult | 18 | 221 / 0 (639) | 210 / 0 (402) |
| gf2_7_mult | 21 | 300 / 0 (865) | 289 / 0 (547) |
| qft_4 | 4 | 18 / 0 (68) | 14 / 0 (55) |
| qft_10 | 10 | 105 / 0 (320) | 92 / 0 (226) |
| ham_15 | 17 | 236 / 0 (535) | 207 / 0 (365) |
| heisenberg_9 | 9 | 144 / 0 (1281) | 41 / 0 (349) |
| qaoa_6_3reps | 6 | 48 / 0 (174) | 39 / 0 (159) |
| qaoa_10_3reps | 10 | 96 / 0 (314) | 82 / 0 (300) |
| qaoa_15_3reps | 15 | 156 / 0 (489) | 128 / 0 (461) |
| ising_10 | 10 | 90 / 0 (920) | 72 / 0 (288) |
| ising_13 | 13 | 120 / 0 (1205) | 96 / 0 (378) |

| tool | ok | mean 2q reduction % | mean gate reduction % | mean T reduction % |
|---|---:|---:|---:|---:|
| guoq | 20/20 | 19.9 | 36.2 | - |
