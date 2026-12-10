# nam basis ['h', 'x', 'rz', 'cx']

Budgets per circuit: qsymb: 300 s. Jobs per tool: 4. Configured seed: 0.
Qiskit level: 3. TKET level: 2. QSymb mode: `QALM`.

Cells: optimised 2q count / T count (total gates); T count includes `t` and `tdg`; `-` = no valid result.

| circuit | qubits | input 2q / T (gates) | qsymb |
|---|---:|---:|---:|
| mod5_4 | 5 | 28 / 0 (79) | 16 / 0 (34) |
| barenco_tof_3 | 5 | 24 / 0 (76) | 19 / 0 (48) |
| barenco_tof_10 | 19 | 192 / 0 (578) | 188 / 0 (445) |
| vbe_adder_3 | 10 | 70 / 0 (190) | 47 / 0 (123) |
| rc_adder_6 | 14 | 93 / 0 (244) | 81 / 0 (186) |
| csla_mux_3 | 15 | 80 / 0 (210) | 67 / 0 (150) |
| qcla_adder_10 | 36 | 233 / 0 (657) | 214 / 0 (526) |
| tof_10 | 19 | 102 / 0 (323) | 94 / 0 (244) |
| gf2_5_mult | 15 | 154 / 0 (447) | 153 / 0 (338) |
| gf2_6_mult | 18 | 221 / 0 (639) | 221 / 0 (485) |
| gf2_7_mult | 21 | 300 / 0 (865) | 300 / 0 (657) |
| qft_4 | 4 | 18 / 0 (68) | 14 / 0 (37) |
| qft_10 | 10 | 105 / 0 (320) | 104 / 0 (270) |
| ham_15 | 17 | 236 / 0 (535) | 228 / 0 (425) |
| heisenberg_9 | 9 | 144 / 0 (1281) | 106 / 0 (645) |
| qaoa_6_3reps | 6 | 48 / 0 (174) | 39 / 0 (136) |
| qaoa_10_3reps | 10 | 96 / 0 (314) | 89 / 0 (294) |
| qaoa_15_3reps | 15 | 156 / 0 (489) | 150 / 0 (479) |
| ising_10 | 10 | 90 / 0 (920) | 90 / 0 (900) |
| ising_13 | 13 | 120 / 0 (1205) | 120 / 0 (1182) |

| tool | ok | mean 2q reduction % | mean gate reduction % | mean T reduction % |
|---|---:|---:|---:|---:|
| qsymb | 20/20 | 11.4 | 24.4 | - |
