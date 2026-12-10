# nam basis ['h', 'x', 'rz', 'cx']

Budgets per circuit: qsymb: 300 s. Jobs per tool: 4. Configured seed: 0.
Qiskit level: 3. TKET level: 2. QSymb mode: `QALM`.

Cells: optimised 2q count / T count (total gates); T count includes `t` and `tdg`; `-` = no valid result.

| circuit | qubits | input 2q / T (gates) | qsymb |
|---|---:|---:|---:|
| mod5_4 | 5 | 28 / 0 (79) | 16 / 0 (30) |
| barenco_tof_3 | 5 | 24 / 0 (76) | 16 / 0 (39) |
| barenco_tof_10 | 19 | 192 / 0 (578) | 182 / 0 (431) |
| vbe_adder_3 | 10 | 70 / 0 (190) | 44 / 0 (95) |
| rc_adder_6 | 14 | 93 / 0 (244) | 79 / 0 (179) |
| csla_mux_3 | 15 | 80 / 0 (210) | 68 / 0 (146) |
| qcla_adder_10 | 36 | 233 / 0 (657) | 215 / 0 (547) |
| tof_10 | 19 | 102 / 0 (323) | 86 / 0 (215) |
| gf2_5_mult | 15 | 154 / 0 (447) | 154 / 0 (331) |
| gf2_6_mult | 18 | 221 / 0 (639) | 221 / 0 (479) |
| gf2_7_mult | 21 | 300 / 0 (865) | 300 / 0 (654) |
| qft_4 | 4 | 18 / 0 (68) | 14 / 0 (30) |
| qft_10 | 10 | 105 / 0 (320) | 104 / 0 (208) |
| ham_15 | 17 | 236 / 0 (535) | 229 / 0 (421) |
| heisenberg_9 | 9 | 144 / 0 (1281) | 98 / 0 (508) |
| qaoa_6_3reps | 6 | 48 / 0 (174) | 41 / 0 (158) |
| qaoa_10_3reps | 10 | 96 / 0 (314) | 89 / 0 (296) |
| qaoa_15_3reps | 15 | 156 / 0 (489) | 150 / 0 (481) |
| ising_10 | 10 | 90 / 0 (920) | 88 / 0 (364) |
| ising_13 | 13 | 120 / 0 (1205) | 120 / 0 (749) |

| tool | ok | mean 2q reduction % | mean gate reduction % | mean T reduction % |
|---|---:|---:|---:|---:|
| qsymb | 20/20 | 12.9 | 32.8 | - |
