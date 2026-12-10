# nam basis ['h', 'x', 'rz', 'cx']

Budgets per circuit: queso: 300 s. Jobs per tool: 4. Configured seed: 0.
Qiskit level: 3. TKET level: 2.

Cells: optimised 2q count (total gates); `-` = no valid result.

| circuit | qubits | input 2q (gates) | queso |
|---|---:|---:|---:|
| mod5_4 | 5 | 28 (79) | 27 (58) |
| barenco_tof_3 | 5 | 24 (76) | 22 (53) |
| barenco_tof_10 | 19 | 192 (578) | 192 (437) |
| vbe_adder_3 | 10 | 70 (190) | 44 (93) |
| rc_adder_6 | 14 | 93 (244) | 89 (190) |
| csla_mux_3 | 15 | 80 (210) | 70 (148) |
| qcla_adder_10 | 36 | 233 (657) | 211 (473) |
| tof_10 | 19 | 102 (323) | 86 (223) |
| gf2_5_mult | 15 | 154 (447) | 154 (319) |
| gf2_6_mult | 18 | 221 (639) | 221 (452) |
| gf2_7_mult | 21 | 300 (865) | 300 (624) |
| qft_4 | 4 | 18 (68) | 17 (58) |
| qft_10 | 10 | 105 (320) | 105 (242) |
| ham_15 | 17 | 236 (535) | 217 (389) |
| heisenberg_9 | 9 | 144 (1281) | 144 (1201) |
| qaoa_6_3reps | 6 | 48 (174) | 41 (167) |
| qaoa_10_3reps | 10 | 96 (314) | 83 (301) |
| qaoa_15_3reps | 15 | 156 (489) | 147 (480) |
| ising_10 | 16 | 90 (920) | 72 (292) |
| ising_13 | 16 | 120 (1205) | 108 (398) |

| tool | ok | mean 2q reduction % | mean gate reduction % |
|---|---:|---:|---:|
| queso | 20/20 | 8.4 | 27.3 |
