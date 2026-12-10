# nam basis ['h', 'x', 'rz', 'cx']

Budgets per circuit: tket: 15 s. Jobs per tool: 4. Configured seed: 0.
Qiskit level: 3. TKET level: 2.

Cells: optimised 2q count (total gates); `-` = no valid result.

| circuit | qubits | input 2q (gates) | tket |
|---|---:|---:|---:|
| mod5_4 | 5 | 28 (79) | 28 (60) |
| barenco_tof_3 | 5 | 24 (76) | 24 (56) |
| barenco_tof_10 | 19 | 192 (578) | 178 (518) |
| vbe_adder_3 | 10 | 70 (190) | 58 (130) |
| rc_adder_6 | 14 | 93 (244) | 81 (246) |
| csla_mux_3 | 15 | 80 (210) | 69 (180) |
| qcla_adder_10 | 36 | 233 (657) | 213 (499) |
| tof_10 | 19 | 102 (323) | 102 (247) |
| gf2_5_mult | 15 | 154 (447) | 154 (331) |
| gf2_6_mult | 18 | 221 (639) | 221 (467) |
| gf2_7_mult | 21 | 300 (865) | 300 (629) |
| qft_4 | 4 | 18 (68) | 18 (37) |
| qft_10 | 10 | 105 (320) | 105 (214) |
| ham_15 | 17 | 236 (535) | 234 (469) |
| heisenberg_9 | 9 | 144 (1281) | 36 (223) |
| qaoa_6_3reps | 6 | 48 (174) | 48 (132) |
| qaoa_10_3reps | 10 | 96 (314) | 96 (244) |
| qaoa_15_3reps | 15 | 156 (489) | 156 (384) |
| ising_10 | 16 | 90 (920) | 90 (340) |
| ising_13 | 16 | 120 (1205) | 120 (450) |

| tool | ok | mean 2q reduction % | mean gate reduction % |
|---|---:|---:|---:|
| tket | 20/20 | 6.8 | 30.0 |
