import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.PriorityQueue;
import java.util.Random;
import java.util.Set;
import java.util.concurrent.TimeUnit;
import java.util.stream.Collectors;
import org.apache.commons.lang3.StringUtils;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

public class QALMOptimizer {
    private static final Logger logger = LoggerFactory.getLogger(QALMOptimizer.class);
    private final Optimizer optimizer;

    private List<String> validLongRules = List.of();
    private List<MatrixConstrainedRule> validMatrixRules = List.of();
    private List<MononialRule> validMonomialRules = List.of();
    private Random chunkRandom;
    private int depthCeiling;
    private boolean depthFrozen;
    private CircuitComparator order;
    private CircuitDAG cBest;
    private EggGen egg;
    private SymbolicThread symbolicThread;
    private Random random;
    private long started, budget;
    private boolean ilp;
    private int depthCap;
    private boolean usesymb;
    private int minsymb, maxsymb;
    private Random symbRandom;

    public QALMOptimizer() { 
        this(new Optimizer()); 
    }
    public QALMOptimizer(Optimizer optimizer) {
        this.optimizer = optimizer; 
    }

  
    public void optimize(EggGen.ConstrainedCircuit circuit, List<String> rules, List<String> longrules,
                         List<MatrixConstrainedRule> symbRules, List<MononialRule> symbMonomialRules,
                         int rule_limit, int symb_rule_limit, int minSymb, int maxSymb,
                         int timeout, boolean useSymb, List<String> commutative, boolean ilp, String gateset) {

        started = System.nanoTime();
        usesymb = useSymb;
        minsymb = minSymb;
        maxsymb = maxSymb;
        budget = TimeUnit.SECONDS.toNanos(Math.max(0, timeout));
        this.ilp = ilp;
        order = new CircuitComparator(Params.OPTIMIZATION_OBJECTIVE);
        random = new Random(Integer.getInteger("qalm.seed", Params.SEED));
        chunkRandom = new Random(32);
        depthCap = 1;
        cBest = QASMToDAGVisitor.parse(circuit.circuit.instantiate(new HashMap<>()).toQASM());
        depthCeiling = Math.max(1, Integer.getInteger("egraph.depth.ceiling", 5));
        depthFrozen = false;
        CircuitDAG currC = cBest;
        optimizer.bestCircuitOverall = cBest;

        validLongRules = Optimizer.LONGRULE_REVERSE
                ? optimizer.filterValidLongRules(longrules, gateset)
                : optimizer.filterValidRules(longrules);
        logger.info("QALM: {} valid long rules", validLongRules.size());

        validMonomialRules = optimizer.filterValidMonomialRules(symbMonomialRules);
        validMonomialRules.clear();
        validMatrixRules = useSymb
                ? optimizer.filterValidMatrixRules(symbRules)
                : List.of();
        symbRandom = new Random(Integer.getInteger("qalm.symb.seed", 31));
        symbolicThread = null;
        logger.info("QALM: {} valid symbolic matrix rules", validMatrixRules.size());

        egg = new EggGen();
        try {
            registerRules(rules, commutative, gateset);
            egg.markSetupEnd();
            logger.info("[QALM] Egglog setup complete: concrete inputs={}, commutative inputs={}, depth ceiling={}",
                    rules.size(), commutative.size(), depthCeiling);
            for (int k = 1; k <= Params.QALM_MAX_K && !expired(); k++) {
                logger.info("[QALM] Starting pass k={}, depth={}", k, depthCap);
                if (Params.QALM_GREEDY && k <= Params.QALM_GREEDY_STEPS) {
                    currC = optimizeGreedy(currC, k);
                    if (checkBest(currC, optimizer.bestCircuitOverall)) {
                        optimizer.bestCircuitOverall = currC;
                    }
                } else {
                    currC = searchPass(currC, k);
                    if (checkBest(currC, optimizer.bestCircuitOverall)) {
                        optimizer.bestCircuitOverall = currC;
                    }
                }
            }
        } catch (RuntimeException ex) {
            logger.error("[QALM] Setup or search failed", ex);
            throw ex;
        } finally {
            egg.stopEgglogREPL();
            CircuitDAG bestOverall = optimizer.bestCircuitOverall;
            logger.info("Final Gate Size: {}", bestOverall.totalGateCount());
            logger.info("Final 2q: {}", bestOverall.twoQGateCount());
            logger.info("Final T gate count: {}", bestOverall.tGateCount());
            logger.info("Final Fidelity: {}", bestOverall.fidelity());
            logger.info("QALM finished in {} seconds", String.format("%.3f", (System.nanoTime() - started) / 1e9));
        }
    }

    private void registerRules(List<String> rules, List<String> commutative, String gateset) {
        for (String rule : commutative) egg.addRewrite(rule.replace(":ruleset wire", ":ruleset opt1"));
        int[] counts = new int[3]; 
        for (String line : rules) {
            Rule r = QASMAstBuilder.parseRule(line);
            int delta = Integer.compare(r.rhs.gates.size(), r.lhs.gates.size());
            if (delta == 0) {
                addRule(r, 0, counts); 
                continue; 
            }
            RuleReverser.Direction d = RuleReverser.decide(r, gateset);
            if (d == RuleReverser.Direction.BOTH || d == RuleReverser.Direction.FORWARD_ONLY)
                addRule(r, delta, counts);
            if ((d == RuleReverser.Direction.BOTH || d == RuleReverser.Direction.REVERSE_ONLY)
                    && RuleReverser.reverseIsFireable(r))
                addRule(new Rule(r.rhs, r.lhs, r.conditions), -delta, counts);
        }
    }

    private void addRule(Rule r, int delta, int[] counts) {
        if (counts[delta + 1]++ >= 700) return;
        String guard = r.getEqualities().stream().map(e ->
                String.format("(%s %s %s)", e.isEqual ? "=" : "!=", e.qubit1, e.qubit2))
                .collect(Collectors.joining(" "));
        egg.addRewrite(String.format("(%s %s %s :when (%s) :ruleset opt1)",
                delta == 0 ? "birewrite" : "rewrite",
                EggGen.circuitToGeneralizedOnlyRemoveQ(r.lhs, "c"),
                EggGen.circuitToGeneralizedOnlyRemoveQ(r.rhs, "c"), guard));
    }

    private boolean expired() { return System.nanoTime() - started >= budget; }

    private boolean checkBest(CircuitDAG c, CircuitDAG currBest) {
        if (c == null || !optimizer.bestSol(c, currBest, Params.OPTIMIZATION_OBJECTIVE)) return false;
        return true;
    }

    private CircuitDAG optimizeGreedy(CircuitDAG c, int k) {
        cBest = c;
        for (String rule : validLongRules) {
            while (true) {
                Set<String> banned = new HashSet<>();
                CircuitDAG next = applyLongRule(cBest, rule, banned);
                if (next == cBest) {
                    break;
                }
                boolean found_improvement = greedyStep(next, k - 1, banned);
                if (found_improvement) {
                    return cBest;
                }
                else {
                    break;
                }
            }
        }
        return cBest;
    }

    private boolean greedyStep(CircuitDAG current, int remaining, Set<String> banned) {
        if (remaining == 0) {
            CircuitDAG result = ApplyConcreteRules(current, depthCap);
            if (checkBest(result, cBest)) {
                cBest = result;
                return true;
            }
            return false;
        }
        for (String rule : validLongRules) {
            Set<String> branchBanned = new HashSet<>(banned);
            CircuitDAG next = applyLongRule(current, rule, branchBanned);
            if (next == current)
                continue;

            boolean found_improvement = greedyStep(next, remaining - 1, branchBanned);
            if (found_improvement) {
                return true;
            }
        }
        return false;
    }

    private CircuitDAG applyLongRule(CircuitDAG current, String rule, Set<String> banned) {
        if (Optimizer.LONGRULE_REVERSE && banned.contains(rule)) return current;
        String[] parts = rule.split(" \\| ");
        CircuitDAG next = optimizer.applyRule(current, QASMToDAGVisitor.parse(parts[1]),
                parts[0], Optimizer.LONGRULE_REVERSE, random);
        if (next == current) return current;
        if (Optimizer.LONGRULE_REVERSE
                && StringUtils.countMatches(parts[0], ";") == StringUtils.countMatches(parts[1], ";")) {
            banned.add(Optimizer.reverseRuleString(rule));
        }
        List<String> history = new ArrayList<>(current.getRulesApplied());
        history.add(rule);
        next.setRulesApplied(history);
        return next;
    }

    private CircuitDAG searchPass(CircuitDAG c, int k) {
        PriorityQueue<CircuitDAG> queue = new PriorityQueue<>(order);
        Set<String> visited = new HashSet<>();
        CircuitDAG optimized = c;
        if(ilp) {
            logger.debug("Performing initial ILP compaction...");
            optimized = IlpCompactor.compact(c);
            logger.debug("Initial ILP compaction done.");
        }
        cBest = c;
        queue.add(optimized);
        visited.add(optimized.toQASM());
        int n_pool = Math.max(1, Math.min(k, Params.QALM_MAX_POOL));
        int branches = Math.max(1, Math.min(k + 1, Params.QALM_MAX_BRANCH));
        int cap = Math.max(1, Params.QALM_QUEUE_CAP);
        for (int passIter = 0; !queue.isEmpty() && !expired()
                && (Params.QALM_ITERS_PER_K <= 0 || passIter < Params.QALM_ITERS_PER_K); passIter++) {
            List<CircuitDAG> p = new ArrayList<>();
            for (int i = 0; i < n_pool && !queue.isEmpty(); i++) {
                CircuitDAG parent = queue.remove();
                if (checkBest(parent, cBest)) {
                    cBest = parent;
                    if (checkBest(cBest, optimizer.bestCircuitOverall)) {
                        optimizer.bestCircuitOverall = cBest;
                    }
                }
                p.add(parent);
            }
            if (usesymb && !validMatrixRules.isEmpty()) {
                if (symbolicThread != null && !symbolicThread.isAlive()) {
                    CircuitDAG symbResult = symbolicThread.getResult();
                    symbolicThread = null;
                    if (symbResult != null) {
                        CircuitDAG extractedSymb = ApplyConcreteRules(symbResult, depthCap);
                        // logger.info("[QALM-SYMB] post-eqsat: 2q {} -> {}, total {} -> {}",
                        //         cBest.twoQGateCount(), extractedSymb.twoQGateCount(),
                        //         cBest.totalGateCount(), extractedSymb.totalGateCount());
                        if (checkBest(extractedSymb, cBest)) {
                            cBest = extractedSymb;
                            if (checkBest(cBest, optimizer.bestCircuitOverall)) {
                                optimizer.bestCircuitOverall = cBest;
                            }
                        }
                        p.add(extractedSymb);
                    }
                }
                if (symbolicThread == null) {
                    CircuitDAG candidate = p.isEmpty() ? cBest : p.get(0);
                    symbolicThread = new SymbolicThread(
                            candidate, validMatrixRules, validMonomialRules,
                            minsymb, maxsymb, symbRandom, optimizer);
                    symbolicThread.setDaemon(true);
                    symbolicThread.start();
                }
            }
            if (ilp && Params.ILP_PERIOD > 0 && passIter % Params.ILP_PERIOD == 0) {
                for (int i = 0; i < p.size(); i++) {
                    CircuitDAG compact = IlpCompactor.compact(p.get(i));
                    p.set(i, compact);
                    visited.add(compact.toQASM());
                }
            }
            for (CircuitDAG parent : p) {
                for (int b = 0; b < branches; b++) {
                    logger.debug("[QALM] k={} iteration={} branch={}/{} depth={} expired={}",
                            k, passIter, b + 1, branches, depthCap, expired());
                    CircuitDAG child = explore(parent, k);
                    child = ApplyConcreteRules(child, depthCap);
                    if (!visited.contains(child.toQASM())) {
                        queue.add(child);
                        visited.add(child.toQASM());
                    } 
                }
            }
            if (queue.size() > cap) {
                PriorityQueue<CircuitDAG> keep = new PriorityQueue<>(order);
                while (keep.size() < cap) keep.add(queue.remove());
                queue = keep;
            }
        }

        return cBest;
    }

    private CircuitDAG explore(CircuitDAG current, int k) {
        if (validLongRules.isEmpty()) return current;
        Set<String> bannedReverses = new HashSet<>();
        for (int j = 0; j < k; j++) {
            while (true) {
                if ((Optimizer.LONGRULE_REVERSE
                        && bannedReverses.containsAll(validLongRules))) return current;
                int index = random.nextInt(validLongRules.size());
                String rule = validLongRules.get(index);
                if (Optimizer.LONGRULE_REVERSE && bannedReverses.contains(rule)) {
                    continue;
                }
                String[] splitRule = rule.split(" \\| ");
                CircuitDAG candidate = optimizer.applyRule(current, QASMToDAGVisitor.parse(splitRule[1]), splitRule[0], Optimizer.LONGRULE_REVERSE, random);
                if(candidate != current) {
                    if (Optimizer.LONGRULE_REVERSE && StringUtils.countMatches(splitRule[0], ";")
                            == StringUtils.countMatches(splitRule[1], ";")) {
                        bannedReverses.add(Optimizer.reverseRuleString(rule));
                    }
                    String shortRule = rule.length() > 100 ? rule.substring(0, 100) + "..." : rule;
                    logger.info("[LONGRULE idx={}] {}", index, shortRule);
                    List<String> rulesApplied = new ArrayList<>(current.getRulesApplied());
                    rulesApplied.add(rule);
                    candidate.setRulesApplied(rulesApplied);
                    current = candidate;
                    break;
                }
            }
        }
        return current;
    }

    private CircuitDAG ApplyConcreteRules(CircuitDAG input, int depth) {
        if (input.totalGateCount() == 0) return input;
        EggGen.Circuit whole = QASMAstBuilder.parse(input.toQASM());
        int n = whole.gates.size();
        int size = n <= Params.EGRAPH_CHUNK_THRESHOLD ? n : Math.min(n, Math.max(1, Params.EGRAPH_CHUNK_SIZE));
        int start = size == n ? 0 : chunkRandom.nextInt(n - size + 1);
        EggGen.Circuit part = new EggGen.Circuit(new ArrayList<>(whole.gates.subList(start, start + size)));
        egg.resetTimeoutFlag();
        try {
            logger.debug("[QALM] Exploit start: depth={} window=[{}, {}) total={}", depth, start, start + size, n);
            EggGen.Circuit merged = extractStage(part, true, depth);
            if (merged == null) return input;
            EggGen.Circuit extracted = extractStage(merged, false, depth);
            if (extracted == null) return input;
            List<EggGen.Gate> gates = new ArrayList<>(whole.gates);
            gates.subList(start, start + size).clear();
            gates.addAll(start, extracted.gates);
            CircuitDAG result = QASMToDAGVisitor.parse(new EggGen.Circuit(gates).toQASM());
            if (!depthFrozen) {
                if (depthCap < depthCeiling) depthCap++;
                else depthFrozen = true;
            }
            return result;
        } catch (Exception ex) {
            logger.warn("QALM equality saturation failed; keeping input", ex);
            return input;
        } finally {
            if (egg.timedOut()) {
                if (depthCap > 1) 
                    depthCap--;
                else 
                    depthFrozen = true;
 
                logger.warn("[QALM] Egglog timeout flag set: attempted depth={}, next depth={}, frozen={}",
                        depth, depthCap, depthFrozen);
            }
        }
    }
    private EggGen.Circuit extractStage(EggGen.Circuit input, boolean normalize, int depth) {
        String stage = normalize ? "const/merge" : "opt1";
        String step = "push";
        try {
            logger.debug("[QALM] Starting egglog stage {} at depth {}", stage, depth);
            egg.push();
            if (egg.timedOut()) return null;
            step = "addCircuit";
            String name = egg.addCircuit(input);
            if (egg.timedOut()) return null;
            if (normalize) {
                step = "const";
                egg.runN("const", 1);
                if (!egg.timedOut()) {
                    step = "merge";
                    egg.runN("merge", 1);
                }
            } else {
                step = "opt1";
                egg.runN("opt1", depth);
                egg.runN("merge", 1);
            }
            if (egg.timedOut()) return null;
            step = "extract " + name;
            logger.debug("[QALM] {}: {}", stage, step);
            EggGen.Circuit result = egg.extractCircuit(name);
            if (!egg.timedOut() && (result == null || result.gates == null)) {
                logger.warn("[QALM] {} returned no circuit for {} at depth {}", stage, name, depth);
            }
            return egg.timedOut() || result == null || result.gates == null ? null : result;
        } catch (RuntimeException ex) {
            logger.warn("[QALM] Egglog stage " + stage + " failed during " + step + " at depth " + depth, ex);
            throw ex;
        } finally {
            if (egg.timedOut()) {
                logger.warn("[QALM] Egglog stage {} failed during {} at depth {}", stage, step, depth);
            } else if (!step.equals("push")) {
                egg.pop();
            }
        }
    }
}