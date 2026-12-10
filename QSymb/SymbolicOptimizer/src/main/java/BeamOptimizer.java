import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.PriorityQueue;
import java.util.Random;
import java.util.Set;
import java.util.stream.Collectors;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

public class BeamOptimizer {
    private static final Logger logger = LoggerFactory.getLogger(BeamOptimizer.class);
    private final Optimizer optimizer;
    private CircuitDAG bestCircuit;

    public BeamOptimizer() {
        this(new Optimizer());
    }

    public BeamOptimizer(Optimizer optimizer) {
        this.optimizer = optimizer;
    }

    public CircuitDAG getBestCircuit() {
        return bestCircuit;
    }

    public CircuitDAG optimize(CircuitDAG circuit, List<String> rules, List<MatrixConstrainedRule> symbRules,
                              List<MononialRule> symbMonomialRules, int beam_width, int rule_limit,
                              int symb_rule_limit, int min_symb_size, int max_symb_size, int timeout,
                              boolean useSymb, boolean ilp) {
        if(ilp) {
            circuit = IlpCompactor.compact(circuit);
        }
        bestCircuit = circuit;
        optimizer.bestCircuitOverall = bestCircuit;
        Set<Integer> seen = new HashSet<>();
        List<String> validRules = optimizer.filterValidRules(rules);
        List<MononialRule> validMonomialRules = optimizer.filterValidMonomialRules(symbMonomialRules);
        List<MatrixConstrainedRule> validMatrixRules = optimizer.filterValidMatrixRules(symbRules);
        seen.add(circuit.hashCode());

        logger.debug("Original Size: {}", circuit.totalGateCount());
        logger.debug("Original 2q: {}", circuit.twoQGateCount());
        logger.debug("Original T gate count: {}", circuit.tGateCount());
        logger.debug("Original Circuit: {}", circuit.toQASM());
        logger.debug("Rule size: {}", validRules.size());
        logger.debug("Symb rule limit: {}", symb_rule_limit);
        logger.debug("Min symb size: {}", min_symb_size);
        logger.debug("Max symb size: {}", max_symb_size);
        logger.debug("Timeout: {}", timeout);
        logger.debug("Use symb: {}", useSymb);
        logger.debug("Use ILP compaction: {}{}", ilp, (ilp ? " (init + every " + Params.ILP_PERIOD + " iters)" : ""));
        CircuitComparator comparator = new CircuitComparator(Params.OPTIMIZATION_OBJECTIVE);
        PriorityQueue<CircuitDAG> q = new PriorityQueue<>(comparator);
        q.add(circuit);

        int iters = 0;
        long timesStart = System.nanoTime();
        int rulesize = rules.size();
        int symbRulesSize = symbRules.size();
        int symbMonomialRulesSize = symbMonomialRules.size();
        Random rand = new Random(new Random(1697753314).nextInt());
        Map<String, Integer> rulesUsed = new HashMap<>();
        Map<String, Integer> symbRulesUsed = new HashMap<>();
        Map<String, Integer> symbMonomialRulesUsed = new HashMap<>();
        int symbRuleReductionsTotal = 0;
        int symbRuleReduction2q = 0;
        int egraphRuleReductionsTotal = 0;
        int egraphRuleReduction2q = 0;
        SymbolicThread symbolicThread = null;
        while(!q.isEmpty()) {
            iters++;

            if((System.nanoTime() - timesStart) / 1000000000.0 > timeout) {
                break;
            }

            CircuitDAG c = q.peek();
            if(optimizer.bestSol(c, bestCircuit, Params.OPTIMIZATION_OBJECTIVE)) {
                bestCircuit = c;
                optimizer.bestCircuitOverall = bestCircuit;
                logger.debug("Current Best: {}", c.toQASM());
                logger.debug("Current Best Cost: {}", c.cost(Params.OPTIMIZATION_OBJECTIVE));
                logger.debug("Current Best Size: {}", c.totalGateCount());
            }

            c = dequeue(q, Params.TEMPERATURE, Params.OPTIMIZATION_OBJECTIVE, rand);
            if(ilp && iters % Params.ILP_PERIOD == 0) {
                c = IlpCompactor.compact(c);
            }
            List<String> rulesToUse = new ArrayList<>();

            if(q.size() > Params.QUEUE_SIZE) {
                PriorityQueue<CircuitDAG> newQ = new PriorityQueue<>(new CircuitComparator(Params.OPTIMIZATION_OBJECTIVE));
                while(newQ.size() != Params.QUEUE_SIZE) {
                    newQ.add(q.poll());
                }
                q = newQ;
            }

            if(Params.PRUNE_TEMPERATURE == 0) {
                while(rulesToUse.size() < Integer.min(rule_limit, validRules.size())) {
                    int index = rand.nextInt(validRules.size());
                    String r = validRules.get(index);
                    if(!rulesToUse.contains(r)) {
                        rulesToUse.add(r);
                    }
                }
            } else {
                CircuitDAG bestCircuitCopy = new CircuitDAG(bestCircuit);
                Map<String, Integer> rulesUsedCopy = new HashMap<>(rulesUsed);
                List<Integer> weights = validRules.stream().map(r -> optimizer.scoreRule(r, bestCircuitCopy.countRulesApplied(r), rulesUsedCopy.getOrDefault(r, 0))).collect(Collectors.toList());
                int index = sampleSoftMax(weights, Params.TEMPERATURE, rand);
                if(!rulesToUse.contains(validRules.get(index))) {
                    rulesToUse.add(validRules.get(index));
                }
            }

            boolean concreteruleApplied = false;
            for(String rule: rulesToUse) {
                String[] splitRule = rule.split(" \\| ");
                CircuitDAG candidate = optimizer.applyRule(c, QASMToDAGVisitor.parse(splitRule[1]), splitRule[0], false, rand);
                if(candidate != c) {
                    List<String> rulesApplied = new ArrayList<>(c.getRulesApplied());
                    rulesApplied.add(rule);
                    candidate.setRulesApplied(rulesApplied);
                    rulesUsed.put(rule, rulesUsed.getOrDefault(rule, 0) + 1);
                    concreteruleApplied = true;
                }

                if(candidate.cost(Params.OPTIMIZATION_OBJECTIVE) <= c.cost(Params.OPTIMIZATION_OBJECTIVE)) {
                    q.add(candidate);
                } else {
                    double acceptP = Math.min(1, Math.exp(-Params.TEMPERATURE * ((double) candidate.cost(Params.OPTIMIZATION_OBJECTIVE) / c.cost(Params.OPTIMIZATION_OBJECTIVE))));
                    if (rand.nextDouble() <= acceptP) {
                        q.add(candidate);
                    } else {
                        q.add(c);
                    }
                }
            }

            if(useSymb && concreteruleApplied) {
                if(symbolicThread == null) {
                    symbolicThread = new SymbolicThread(c, validMatrixRules, validMonomialRules, min_symb_size, max_symb_size, rand, this.optimizer);
                    symbolicThread.setDaemon(true);
                    symbolicThread.start();
                } else {
                    if(!symbolicThread.isAlive()) {
                        CircuitDAG result = symbolicThread.getResult();
                        if(result != null) {
                            q.add(result);
                        }
                        symbolicThread = new SymbolicThread(c, validMatrixRules, validMonomialRules, min_symb_size, max_symb_size, rand, this.optimizer);
                        symbolicThread.setDaemon(true);
                        symbolicThread.start();
                    }
                }
            }
        }

        logger.info("Final Gate Size: {}", bestCircuit.totalGateCount());
        logger.info("Final 2q: {}", bestCircuit.twoQGateCount());
        logger.info("Final T gate count: {}", bestCircuit.tGateCount());
        logger.debug("Final Cost: {}", bestCircuit.cost(Params.OPTIMIZATION_OBJECTIVE));
        logger.debug("Final Circuit: {}", bestCircuit.toQASM());
        return bestCircuit;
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

    private int sampleIndex(double[] distribution, Random random) {
        double rand = random.nextDouble();
        double cumulativeProb = 0;
        for (int i = 0; i < distribution.length; i++) {
            cumulativeProb += distribution[i];
            if (rand <= cumulativeProb) {
                return i;
            }
        }

        return distribution.length - 1;
    }
}
