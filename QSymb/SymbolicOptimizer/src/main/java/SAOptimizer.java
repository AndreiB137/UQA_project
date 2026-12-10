import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.PriorityQueue;
import java.util.Random;
import java.util.stream.Collectors;

import org.apache.commons.lang3.StringUtils;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

public class SAOptimizer {
    private static final Logger logger = LoggerFactory.getLogger(SAOptimizer.class);
    private final Optimizer optimizer;

    public SAOptimizer() {
        this(new Optimizer());
    }

    public SAOptimizer(Optimizer optimizer) {
        this.optimizer = optimizer;
    }

    public void optimize(EggGen.ConstrainedCircuit circuit, List<String> rules, List<String> longrules,
                         List<MatrixConstrainedRule> symbRules, List<MononialRule> symbMonomialRules,
                         int rule_limit, int symb_rule_limit, int min_symb_size, int max_symb_size,
                         int timeout, boolean useSymb, List<String> commutative, boolean ilp, String gateset) {
        EggGen egraph = new EggGen();
        List<Rule> parsedRules = new ArrayList<>();
        for(String rule: rules) {
            logger.debug("Parsing rule: {}", rule);
            Rule parsedRule = QASMAstBuilder.parseRule(rule);
            logger.debug("Parsed rule: {}", parsedRule.toString());
            parsedRules.add(parsedRule);
        }
        for(String rule: commutative) {
            String merged = rule.replace(":ruleset wire", ":ruleset opt1");
            egraph.addRewrite(merged);
        }
        List<Rule> sizeDecreasingRules = new ArrayList<>();
        List<Rule> sizePreservingRules = new ArrayList<>();
        List<Rule> sizeIncreasingRules = new ArrayList<>();
        int k = Integer.getInteger("longrule.k", 1);
        int droppedIncreasing = 0;
        int keptIncreasingPattern = 0;
        for(Rule rule: parsedRules) {
            int lhssize = rule.lhs.gates.size();
            int rhssize = rule.rhs.gates.size();

            RuleReverser.Direction decision = RuleReverser.decide(rule, gateset);

            if (lhssize == rhssize) {
                sizePreservingRules.add(rule);
                continue;
            }
            if (decision == RuleReverser.Direction.DROP) {
                droppedIncreasing++;
                continue;
            }

            boolean forwardIsDec = lhssize > rhssize;
            if (decision == RuleReverser.Direction.FORWARD_ONLY
                    || decision == RuleReverser.Direction.BOTH) {
                if (forwardIsDec) sizeDecreasingRules.add(rule);
                else { sizeIncreasingRules.add(rule); keptIncreasingPattern++; }
            }

            if (decision == RuleReverser.Direction.REVERSE_ONLY
                    || decision == RuleReverser.Direction.BOTH) {
                if (RuleReverser.reverseIsFireable(rule)) {
                    Rule reversed = new Rule(rule.rhs, rule.lhs, rule.conditions);
                    if (forwardIsDec) sizeIncreasingRules.add(reversed);
                    else sizeDecreasingRules.add(reversed);
                }
            }
        }
        logger.debug("Rule selection (gateset={}): kept_increasing_pattern={} dropped_non_pattern_increasing={}",
                gateset, keptIncreasingPattern, droppedIncreasing);
        logger.debug("Size increasing rules: {}", sizeIncreasingRules.size());
        logger.debug("Size preserving rules: {}", sizePreservingRules.size());
        logger.debug("Size decreasing rules: {}", sizeDecreasingRules.size());
        logger.debug("Filtering Valid Long Rules.txt (reverse={})", Optimizer.LONGRULE_REVERSE);
        List<String> validLongRules = Optimizer.LONGRULE_REVERSE
                ? optimizer.filterValidLongRules(longrules, gateset)
                : optimizer.filterValidRules(longrules);
        logger.debug("Filtering Valid Symbolic Rules");
        List<MononialRule> validMonomialRules = optimizer.filterValidMonomialRules(symbMonomialRules);
        validMonomialRules.clear();
        List<MatrixConstrainedRule> validMatrixRules = optimizer.filterValidMatrixRules(symbRules);
        logger.debug("Valid Symb rules: {}", validMatrixRules.size());
        int sizeIncreasingRuleslimit = 700;
        int sizePreservingRuleslimit = 700;
        int sizeDecreasingRuleslimit = 700;

        logger.info("Starting SA optimization, timeout: {}s", timeout);
        logger.debug("Use ILP compaction: {}", ilp + (ilp ? " (init + every " + Params.ILP_PERIOD + " iters)" : ""));
        logger.info("Original Size: {}", circuit.circuit.gates.size());
        logger.info("Original 2q: {}", circuit.circuit.getTwoQubitsCount());
        logger.info("Original T gate count: {}", circuit.circuit.getTgateCount());
        logger.debug("Egraph rule size limit: {}", rule_limit);
        logger.debug("Symb rule size limit: {}", symb_rule_limit);
        logger.debug("Min symb size: {}", min_symb_size);
        logger.debug("Max symb size: {}", max_symb_size);
        EggGen.Circuit instantiatedCircuit = circuit.circuit.instantiate(new HashMap<>());
        CircuitDAG bestOptimized = QASMToDAGVisitor.parse(instantiatedCircuit.toQASM());
        optimizer.bestCircuitOverall = bestOptimized;

        Random random = new Random(30);
        Random symbRandom = new Random(31);
        Random chunkRandom = new Random(32);
        long startTime = System.nanoTime();
        CircuitDAG optimized = bestOptimized;
        Map<MatrixConstrainedRule, Integer> symbRulesUsed = new HashMap<>();
        Map<MononialRule, Integer> symbMonomialRulesUsed = new HashMap<>();
        Map<String, Integer> rewriteRulesUsed = new HashMap<>();
        int symbRuleReductionsTotal = 0;
        int symbRuleReduction2q = 0;
        int egraphRuleReductionsTotal = 0;
        int egraphRuleReduction2q = 0;
        CircuitComparator circuitComparator = new CircuitComparator(Params.OPTIMIZATION_OBJECTIVE);
        PriorityQueue<CircuitDAG> q = new PriorityQueue<>(circuitComparator);
        if(ilp) {
            logger.debug("Performing initial ILP compaction...");
            optimized = IlpCompactor.compact(optimized);
            logger.debug("Initial ILP compaction done.");
        }
        q.add(optimized);
        SymbolicThread symbolicThread = null;
        final int EGRAPH_DEPTH_CEILING = Integer.getInteger("egraph.depth.ceiling", 13);
        int egraphDepth = 1;
        boolean egraphDepthFrozen = false;
        egraph.markSetupEnd();
        while(!q.isEmpty()) {
            logger.debug("Current Depth: {}", k);
            egraph.push();
            egraph.clearRules();
            if(optimizer.bestSol(q.peek(), bestOptimized, Params.OPTIMIZATION_OBJECTIVE)) {
                // int prev2q = 0;
                // if (Params.clifford_t) {
                //     prev2q = bestOptimized.tGateCount();
                // }
                // else {
                //     prev2q = bestOptimized.twoQGateCount();
                // }
                bestOptimized = q.peek();
                optimizer.bestCircuitOverall = bestOptimized;
                logger.debug("Q size: {}", q.size());
                logger.info("Time: {} minutes", String.format("%.3f", (System.nanoTime() - startTime) / 1000000000.0 / 60));
                logger.info("Best Optimized Size: {}", bestOptimized.totalGateCount());
                logger.info("Best Optimized 2q: {}", bestOptimized.twoQGateCount());
                logger.info("Best Optimized T gate count: {}", bestOptimized.tGateCount());
                logger.debug("Fidelity: {}", bestOptimized.fidelity());
                // int cur2q = 0;
                // if (Params.clifford_t) {
                //     cur2q = bestOptimized.tGateCount();
                // }
                // else {
                //     cur2q = bestOptimized.twoQGateCount();
                // }
                // if (cur2q < prev2q) {
                //     double elapsedSec = (System.nanoTime() - startTime) / 1e9;
                //     System.out.println(String.format(
                //             "Progress 2q: %d (total %d) at %.1fs",
                //             cur2q, bestOptimized.totalGateCount(), elapsedSec));
                // }
            }

            CircuitDAG c = dequeue(q, Params.TEMPERATURE, Params.OPTIMIZATION_OBJECTIVE, random);
            if(ilp && k % Params.ILP_PERIOD == 0) {
                c = IlpCompactor.compact(c);
            }
            List<String> rulesToUse = new ArrayList<>();

            boolean randomRuleApplied = false;
            CircuitDAG glob_candidate = c;
            if (!validLongRules.isEmpty()) {
                java.util.Set<String> bannedReverses = new java.util.HashSet<>();
                for(int i = 0;i < k; i++) {
                    while(true) {
                        int index = random.nextInt(validLongRules.size());
                        String rule = validLongRules.get(index);
                        if (Optimizer.LONGRULE_REVERSE && bannedReverses.contains(rule)) {
                            continue;
                        }
                        String[] splitRule = rule.split(" \\| ");
                        CircuitDAG candidate = optimizer.applyRule(glob_candidate, QASMToDAGVisitor.parse(splitRule[1]), splitRule[0], Optimizer.LONGRULE_REVERSE, random);
                        if(candidate != glob_candidate) {
                            if (Optimizer.LONGRULE_REVERSE && StringUtils.countMatches(splitRule[0], ";")
                                    == StringUtils.countMatches(splitRule[1], ";")) {
                                bannedReverses.add(Optimizer.reverseRuleString(rule));
                            }
                            String shortRule = rule.length() > 100 ? rule.substring(0, 100) + "..." : rule;
                            logger.info("[LONGRULE idx={}] {}", index, shortRule);
                            List<String> rulesApplied = new ArrayList<>(c.getRulesApplied());
                            rulesApplied.add(rule);
                            candidate.setRulesApplied(rulesApplied);
                            rewriteRulesUsed.put(rule, rewriteRulesUsed.getOrDefault(rule, 0) + 1);
                            randomRuleApplied = true;
                            glob_candidate = candidate;
                            q.add(candidate);
                            break;
                        }
                    }
                }
            }
            if(q.size() > Params.QUEUE_SIZE+1) {
                PriorityQueue<CircuitDAG> newQ = new PriorityQueue<>(new CircuitComparator(Params.OPTIMIZATION_OBJECTIVE));
                while(newQ.size() != Params.QUEUE_SIZE+1) {
                    newQ.add(q.poll());
                }
                q = newQ;
            }

            List<Integer> addedRules = new ArrayList<>();
            for(int i = 0; i < Math.min(sizePreservingRules.size(), sizePreservingRuleslimit); i++) {
                Rule r = sizePreservingRules.get(i);
                if(!addedRules.contains(i)) {
                    addedRules.add(i);
                    List<Rule.Equality> equalities = r.getEqualities();
                    String egg_rule = String.format("(%s %s %s %s :ruleset %s)", "birewrite", EggGen.circuitToGeneralizedOnlyRemoveQ(r.lhs, "c"), EggGen.circuitToGeneralizedOnlyRemoveQ(r.rhs, "c"), ":when (" + equalities.stream().map(e -> String.format("(%s %s %s)",  e.isEqual ? "=" : "!=", e.qubit1, e.qubit2)).collect(Collectors.joining(" ")) + ")", "opt1");
                    egraph.addRewrite(egg_rule);
                }
            }

            addedRules = new ArrayList<>();
            for(int i = 0; i < Math.min(sizeIncreasingRules.size(), sizeIncreasingRuleslimit); i++) {
                Rule r = sizeIncreasingRules.get(i);
                if(!addedRules.contains(i)) {
                    addedRules.add(i);
                    List<Rule.Equality> equalities = r.getEqualities();
                    String egg_rule = String.format("(%s %s %s %s :ruleset %s)", "rewrite", EggGen.circuitToGeneralizedOnlyRemoveQ(r.lhs, "c"), EggGen.circuitToGeneralizedOnlyRemoveQ(r.rhs, "c"), ":when (" + equalities.stream().map(e -> String.format("(%s %s %s)",  e.isEqual ? "=" : "!=", e.qubit1, e.qubit2)).collect(Collectors.joining(" ")) + ")", "opt1");
                    egraph.addRewrite(egg_rule);
                }
            }

            addedRules = new ArrayList<>();
            for(int i = 0; i < Math.min(sizeDecreasingRules.size(), sizeDecreasingRuleslimit); i++) {
                Rule r = sizeDecreasingRules.get(i);
                if(!addedRules.contains(i)) {
                    addedRules.add(i);
                    List<Rule.Equality> equalities = r.getEqualities();
                    String egg_rule = String.format("(%s %s %s %s :ruleset %s)", "rewrite", EggGen.circuitToGeneralizedOnlyRemoveQ(r.lhs, "c"), EggGen.circuitToGeneralizedOnlyRemoveQ(r.rhs, "c"), ":when (" + equalities.stream().map(e -> String.format("(%s %s %s)",  e.isEqual ? "=" : "!=", e.qubit1, e.qubit2)).collect(Collectors.joining(" ")) + ")", "opt1");
                    egraph.addRewrite(egg_rule);
                }
            }

            logger.info("[STAGE longrule k={}] 2q {} -> {}  total {} -> {}", k,
                    c.cost(CircuitDAG.OptObj.TWO_Q), glob_candidate.cost(CircuitDAG.OptObj.TWO_Q),
                    c.cost(CircuitDAG.OptObj.TOTAL), glob_candidate.cost(CircuitDAG.OptObj.TOTAL));
            CircuitDAG egraphInput = glob_candidate;
            if (useSymb && symbolicThread != null && !symbolicThread.isAlive()) {
                CircuitDAG symbResult = symbolicThread.getResult();
                symbolicThread = null;
                if (symbResult != null) {
                    logger.info("SYMB applied (pre-eqsat): 2q {} total {}",
                            symbResult.cost(CircuitDAG.OptObj.TWO_Q),
                            symbResult.cost(CircuitDAG.OptObj.TOTAL));
                    egraphInput = symbResult;
                }
            } else if (useSymb && symbolicThread != null) {
                logger.debug("Symbolic thread still running; e-saturating popped circuit");
            }
            EggGen.Circuit parsedFull = QASMAstBuilder.parse(egraphInput.toQASM());
            int totalGatesForEgraph = parsedFull.gates.size();
            CircuitDAG candidateDAG;
            boolean stageEgraphOk = true;
            egraph.resetTimeoutFlag();
            if (totalGatesForEgraph > Params.EGRAPH_CHUNK_THRESHOLD) {
                int window = Math.min(Params.EGRAPH_CHUNK_SIZE, totalGatesForEgraph);
                int maxStart = totalGatesForEgraph - window;
                int start = (maxStart > 0) ? chunkRandom.nextInt(maxStart + 1) : 0;
                int end = start + window;
                logger.debug("Chunked egraph: {} gates -> window [{}, {}) of size {}",
                        totalGatesForEgraph, start, end, window);
                EggGen.Circuit chunk = new EggGen.Circuit(new ArrayList<>(parsedFull.gates.subList(start, end)));
                List<EggGen.Gate> optimizedGates = new ArrayList<>(parsedFull.gates.subList(0, start));
                egraph.push();
                try {
                    egraph.push();
                    String chunkName = egraph.addCircuit(chunk);
                    egraph.runN("const", 1);
                    egraph.runN("merge", 1);
                    EggGen.Circuit temp = egraph.extractCircuit(chunkName);
                    egraph.pop();
                    logger.debug("Rotation Merged");
                    chunkName = egraph.addCircuit(temp);
                    egraph.runN("opt1", egraphDepth);
                    egraph.runN("merge", 1);
                    EggGen.Circuit optChunk = egraph.extractCircuit(chunkName);
                    if (optChunk != null && optChunk.gates != null) {
                        optimizedGates.addAll(optChunk.gates);
                    } else {
                        optimizedGates.addAll(chunk.gates);
                    }
                } catch (Exception ex) {
                    logger.warn("Chunk window [{}, {}) egraph failed: {} - keeping original window", start, end, ex.getClass().getSimpleName());
                    optimizedGates.addAll(chunk.gates);
                } finally {
                    egraph.pop();
                }
                optimizedGates.addAll(parsedFull.gates.subList(end, totalGatesForEgraph));
                EggGen.Circuit combined = new EggGen.Circuit(optimizedGates);
                candidateDAG = QASMToDAGVisitor.parse(combined.toQASM());
                logger.debug("Chunked ESAT Candidate Cost: " + candidateDAG.cost(Params.OPTIMIZATION_OBJECTIVE));
            } else {
                candidateDAG = egraphInput;
                try {
                    egraph.push();
                    String name = egraph.addCircuit(parsedFull);
                    egraph.runN("const", 1);
                    egraph.runN("merge", 1);
                    EggGen.Circuit temp = egraph.extractCircuit(name);
                    egraph.pop();

                    name = egraph.addCircuit(temp);
                    logger.debug("Rotation Merged");
                    egraph.runN("opt1", egraphDepth);
                    egraph.runN("merge", 1);
                    EggGen.Circuit candidate = egraph.extractCircuit(name);
                    candidateDAG = QASMToDAGVisitor.parse(candidate.toQASM());
                    logger.debug("ESAT Candidate Cost: " + candidateDAG.cost(Params.OPTIMIZATION_OBJECTIVE));
                } catch (Exception ex) {
                    logger.warn("Non-chunked egraph failed: {} - keeping input circuit",
                            ex.getClass().getSimpleName());
                    candidateDAG = egraphInput;
                }
            }
            if (egraph.timedOut()) {
                stageEgraphOk = false;
                candidateDAG = egraphInput;
            }
            if (!stageEgraphOk) {
                if (egraphDepth > 1) {
                    int prev = egraphDepth;
                    egraphDepth = egraphDepth - 1;
                    logger.info("[EGRAPH-DEPTH] timeout at depth {}, decreasing to {}", prev, egraphDepth);
                } else {
                    logger.info("[EGRAPH-DEPTH] timeout at depth 1 (floor), holding");
                }
                egraphDepthFrozen = true;
            } else if (!egraphDepthFrozen) {
                if (egraphDepth >= EGRAPH_DEPTH_CEILING) {
                    egraphDepthFrozen = true;
                    logger.info("[EGRAPH-DEPTH] hit ceiling, freezing dynamic max at {}", egraphDepth);
                } else {
                    egraphDepth++;
                    logger.debug("[EGRAPH-DEPTH] stage ok, growing dynamic max to {}", egraphDepth);
                }
            }
            logger.info("[STAGE egglog k={}] 2q {} -> {}  total {} -> {}", k,
                    egraphInput.cost(CircuitDAG.OptObj.TWO_Q), candidateDAG.cost(CircuitDAG.OptObj.TWO_Q),
                    egraphInput.cost(CircuitDAG.OptObj.TOTAL), candidateDAG.cost(CircuitDAG.OptObj.TOTAL));
            q.add(candidateDAG);
            glob_candidate = candidateDAG;

            if(useSymb && symbolicThread == null) {
                logger.debug("Spawning symbolic thread on eqsat result");
                symbolicThread = new SymbolicThread(glob_candidate, validMatrixRules, validMonomialRules, min_symb_size, max_symb_size, symbRandom, optimizer);
                symbolicThread.setDaemon(true);
                symbolicThread.start();
            }

            if (!egraph.timedOut()) {
                egraph.pop();
            }
            k++;

            long endTime = System.nanoTime();
            long duration = endTime - startTime;
            if(duration / 1000000000 > timeout) {
                logger.info("Timeout reached, stopping optimization");
                break;
            }
        }
        logger.info("Final Gate Size: {}", bestOptimized.cost(CircuitDAG.OptObj.TOTAL));
        logger.info("Final 2q: {}", bestOptimized.cost(CircuitDAG.OptObj.TWO_Q));
        logger.info("Final T gate count: {}", bestOptimized.tGateCount());
        logger.debug("Final Circuit: {}", bestOptimized.toQASM());
        logger.debug("Symb Rule Obj Reductions Total: {}", symbRuleReductionsTotal);
        logger.debug("Egraph Rule Obj Reductions Total: {}", egraphRuleReductionsTotal);
    }

    private CircuitDAG dequeue(PriorityQueue<CircuitDAG> q, double temperature, CircuitDAG.OptObj optobj, Random random) {
        if(temperature == 0)
            return q.poll();
        else {
            List<CircuitDAG> qList = new ArrayList<>(q);
            List<Integer> weights = qList.stream().map(c -> -c.cost(optobj)).collect(Collectors.toList());
            int index = sampleSoftMax(weights, temperature, random);
            q.remove(qList.get(index));
            return qList.get(index);
        }
    }

    private int sampleSoftMax(List<Integer> weights, double temperature, Random random) {
        double[] probs = softmax(weights, temperature);
        return sampleIndex(probs, random);
    }

    private double[] softmax(List<Integer> weights, double temperature) {
        double[] probs = new double[weights.size()];
        double sum = 0;
        int max = weights.stream().max(Integer::compare).get();
        for (int i = 0; i < weights.size(); i++) {
            probs[i] = Math.exp((weights.get(i) - max) / temperature);
            sum += probs[i];
        }

        for (int i = 0; i < probs.length; i++) {
            probs[i] /= sum;
        }

        return probs;
    }

    private int sampleIndex(double[] probs, Random random) {
        double r = random.nextDouble();
        double sum = 0;
        for (int i = 0; i < probs.length; i++) {
            sum += probs[i];
            if (r <= sum) {
                return i;
            }
        }
        return probs.length - 1;
    }
}
