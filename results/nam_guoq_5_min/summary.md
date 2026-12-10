# nam basis ['h', 'x', 'rz', 'cx']

Budgets per circuit: guoq: 300 s. Jobs per tool: 4. Configured seed: 0.
Qiskit level: 3. TKET level: 2.

Cells: optimised 2q count (total gates); `-` = no valid result.

| circuit | qubits | input 2q (gates) | guoq |
|---|---:|---:|---:|
| mod5_4 | 5 | 28 (79) | 14 (87) |
| barenco_tof_3 | 5 | 24 (76) | 20 (48) |
| barenco_tof_10 | 19 | 192 (578) | 146 (698) |
| vbe_adder_3 | 10 | 70 (190) | 43 (92) |
| rc_adder_6 | 14 | 93 (244) | 78 (323) |
| csla_mux_3 | 15 | 80 (210) | 65 (392) |
| qcla_adder_10 | 36 | 233 (657) | 183 (558) |
| tof_10 | 19 | 102 (323) | 86 (215) |
| gf2_5_mult | 15 | 154 (447) | 148 (579) |
| gf2_6_mult | 18 | 221 (639) | 211 (741) |
| gf2_7_mult | 21 | 300 (865) | 289 (1007) |
| qft_4 | 4 | 18 (68) | 10 (91) |
| qft_10 | 10 | 105 (320) | 98 (330) |
| ham_15 | 17 | 236 (535) | 204 (434) |
| heisenberg_9 | 9 | 144 (1281) | 36 (277) |
| qaoa_6_3reps | 6 | 48 (174) | 38 (301) |
| qaoa_10_3reps | 10 | 96 (314) | 77 (419) |
| qaoa_15_3reps | 15 | 156 (489) | 133 (487) |
| ising_10 | 16 | 90 (920) | 63 (456) |
| ising_13 | 16 | 120 (1205) | 96 (378) |

| tool | ok | mean 2q reduction % | mean gate reduction % |
|---|---:|---:|---:|
| guoq | 20/20 | 22.9 | -0.1 |
