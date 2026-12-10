from __future__ import annotations
from typing import Dict, List, Tuple, Set
import math
import networkx as nx
from qiskit import QuantumCircuit
from qiskit.dagcircuit import DAGCircuit, DAGOpNode

# ---------- build op-only DAG ----------
def _op_nodes_in_topo(dag: DAGCircuit) -> List[DAGOpNode]:
    return [n for n in dag.topological_op_nodes()]

def _succ_ops(dag: DAGCircuit, n: DAGOpNode) -> List[DAGOpNode]:
    return [s for s in dag.successors(n) if isinstance(s, DAGOpNode)]

def _build_op_dag(dag: DAGCircuit) -> nx.DiGraph:
    G = nx.DiGraph()
    nodes = _op_nodes_in_topo(dag)
    G.add_nodes_from(nodes)
    for u in nodes:
        for v in _succ_ops(dag, u):
            G.add_edge(u, v)
    assert nx.is_directed_acyclic_graph(G), "Input must be a DAG."
    return G

# ---------- safe Kahn fallback (always produces a valid topo order) ----------
def _kahn_topo_order(G: nx.DiGraph) -> List[DAGOpNode]:
    indeg = {n: G.in_degree(n) for n in G.nodes()}
    ready = [n for n, d in indeg.items() if d == 0]
    order = []
    while ready:
        n = ready.pop()
        order.append(n)
        for s in G.successors(n):
            indeg[s] -= 1
            if indeg[s] == 0:
                ready.append(s)
    return order

# ---------- ILP MinLA with robust validation & fallback ----------
def _ilp_minla_topo_order(G: nx.DiGraph, time_limit_sec: int | None = 120) -> List[DAGOpNode]:
    nodes = list(G.nodes())
    n = len(nodes)
    if n <= 1:
        return nodes

    try:
        import numpy as np
        from scipy.optimize import Bounds, LinearConstraint, milp
        from scipy.sparse import coo_matrix
    except ModuleNotFoundError:
        return _kahn_topo_order(G)

    idx_of = {nodes[i]: i for i in range(n)}
    k_vals = np.arange(1, n + 1, dtype=float)

    # objective: sum_{(u->v)} (sum k*X[v,k] - sum k*X[u,k])
    net_deg = np.array([G.in_degree(u) - G.out_degree(u) for u in nodes], dtype=float)
    c = (net_deg[:, None] * k_vals[None, :]).ravel()

    rows, cols, data = [], [], []

    # each node exactly one position: rows 0 .. n-1
    r_node = np.repeat(np.arange(n), n)
    c_node = np.arange(n * n)
    rows.append(r_node)
    cols.append(c_node)
    data.append(np.ones(n * n, dtype=float))

    # each position taken by exactly one node: rows n .. 2n-1
    r_pos = n + np.tile(np.arange(n), n)
    rows.append(r_pos)
    cols.append(c_node)
    data.append(np.ones(n * n, dtype=float))

    # precedence: p[v] - p[u] >= 1
    edges = [(idx_of[u], idx_of[v]) for u, v in G.edges()]
    m = len(edges)
    if m > 0:
        edge_idx = np.arange(m)
        iu = np.array([e[0] for e in edges])
        iv = np.array([e[1] for e in edges])

        r_e = 2 * n + np.repeat(edge_idx, n)
        rows.append(r_e)
        cols.append((iv[:, None] * n + np.arange(n)[None, :]).ravel())
        data.append(np.tile(k_vals, m))

        rows.append(r_e)
        cols.append((iu[:, None] * n + np.arange(n)[None, :]).ravel())
        data.append(np.tile(-k_vals, m))

    A = coo_matrix(
        (np.concatenate(data), (np.concatenate(rows), np.concatenate(cols))),
        shape=(2 * n + m, n * n),
    ).tocsc()

    lb = np.concatenate([np.ones(2 * n), np.ones(m)])
    ub = np.concatenate([np.ones(2 * n), np.full(m, np.inf)])

    options = {"time_limit": float(time_limit_sec)} if time_limit_sec is not None else {}
    res = milp(
        c=c,
        integrality=np.ones(n * n, dtype=int),
        bounds=Bounds(0, 1),
        constraints=LinearConstraint(A, lb, ub),
        options=options,
    )

    if res.x is None:
        return _kahn_topo_order(G)

    x_val = res.x.reshape((n, n))
    pos_of: Dict[int, int] = {}
    feasible = True

    for i in range(n):
        j_star = int(np.argmax(x_val[i]))
        v_star = float(x_val[i, j_star])
        if v_star < 0.5 - 1e-6:
            feasible = False
            break
        pos_of[i] = j_star + 1

    if feasible:
        used = set()
        for i in range(n):
            k = pos_of[i]
            if k not in used:
                used.add(k)
                continue
            alts = sorted(
                [(j + 1, float(x_val[i, j])) for j in range(n) if (j + 1) not in used],
                key=lambda kv: kv[1], reverse=True
            )
            if not alts:
                feasible = False
                break
            pos_of[i] = alts[0][0]
            used.add(pos_of[i])

    if feasible:
        for (u, v) in G.edges():
            iu, iv = idx_of[u], idx_of[v]
            if pos_of[iv] <= pos_of[iu]:
                feasible = False
                break

    if not feasible:
        return _kahn_topo_order(G)

    order_idx = sorted(range(n), key=lambda i: pos_of[i])
    return [nodes[i] for i in order_idx]

def linearized_circuit_from_dag(
    dag: DAGCircuit,
    ilp_time_limit_sec: int | None = 10,
) -> QuantumCircuit:
    G = _build_op_dag(dag)
    node_order = _ilp_minla_topo_order(G, time_limit_sec=ilp_time_limit_sec)

    qc = QuantumCircuit(*dag.qregs.values(), *dag.cregs.values())
    qc.global_phase = dag.global_phase
    for n in node_order:
        qc.append(n.op.copy(), n.qargs, n.cargs)
    return qc
