OriginRepair-MQTT Stage 3.1 Z3 empty-objective hotfix

Cause:
Safe pruning can legitimately remove every repair candidate in an UNSAT case.
z3.Sum([]) evaluates to the native Python integer 0, but Optimize.minimize()
requires a Z3 arithmetic expression and raises AttributeError on int.as_ast().

Fix:
Use IntVal(0) for empty weighted-cost and edit-count objective expressions.
The solver constraints and scientific semantics are unchanged.

Regression:
test_m1_downstream_only_is_unsat now also asserts the expected 1 generated /
1 pruned / 0 Z3-variable state.

After extracting over the project, rerun:
  .\RUN_ORIGINREPAIR_C2.ps1
