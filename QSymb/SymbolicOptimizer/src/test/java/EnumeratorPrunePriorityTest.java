import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Random;
import java.util.AbstractMap.SimpleEntry;

import org.junit.jupiter.api.Test;

public class EnumeratorPrunePriorityTest {
    private static ConstrainedCircuit constrained(EggGen.Gate... gates) {
        EggGen.Circuit circuit = new EggGen.Circuit(Arrays.asList(gates));
        EggGen.ConstrainedCircuit eggCircuit = new EggGen.ConstrainedCircuit(
                circuit, new EggGen.Permutation(new ArrayList<>()));
        return CircuitTranslator.translateBack(eggCircuit, 1);
    }

    @Test
    public void tSquaredSCandidateLeadsOnlyWhenPrioritizationIsEnabled() {
        EnumeratorPrune enumerator = new EnumeratorPrune(
                new String[] {"t", "s"}, 1, new Random(1), new ast.Expr[0], "clifford_t", false);

        SimpleEntry<ConstrainedCircuit, ConstrainedCircuit> tSquaredS = new SimpleEntry<>(
                constrained(new EggGen.T("q0"), new EggGen.T("q0")),
                constrained(new EggGen.S("q0")));
        SimpleEntry<ConstrainedCircuit, ConstrainedCircuit> hhIdentity = new SimpleEntry<>(
                constrained(new EggGen.H("q0"), new EggGen.H("q0")),
                constrained());

        EnumeratorPrune.RuleWithPriority prioritizedT2S =
                enumerator.new RuleWithPriority(tSquaredS, true);
        EnumeratorPrune.RuleWithPriority regularCandidate =
                enumerator.new RuleWithPriority(hhIdentity, true);
        assertTrue(prioritizedT2S.compareTo(regularCandidate) < 0);

        EnumeratorPrune.RuleWithPriority ordinaryT2S =
                enumerator.new RuleWithPriority(tSquaredS, false);
        EnumeratorPrune.RuleWithPriority ordinaryHh =
                enumerator.new RuleWithPriority(hhIdentity, false);
        assertTrue(ordinaryT2S.compareTo(ordinaryHh) > 0);
    }
}
