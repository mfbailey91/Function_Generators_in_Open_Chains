# ADR-036 — Planar 2R quasistatic loss scenario

Status: Experiment contract for the owner-authorized P04–P05 study.
Owner review remains pending.

ADR-027 and ADR-029 provide mounted `U → Q → X` geometry. ADR-028
continues to govern the inherited gravity-free static wrench kernel.
The quasistatic experiment has its own schema,
`planar.paths.p04.quasistatic.v1`.

Each directed output-linear edge uses constant joint feed or a
declared positive duration. The motor effort under constant
world-frame applied force is `AᵀF + b*u_dot`. The loss objective
integrates `sum(alpha*tau_motor² + b*u_dot²)` in dimensionless units.
Independent signed external work is `F·(X_goal − X_start)`.
Integrated shaft power equals signed external work plus viscous loss.

The rate and effort boxes apply throughout an edge. Outward
enclosures provide sufficient and necessary duration constraints.
Unsettled intervals retain their typed state. Report Dijkstra
optima on the represented directed graph, with uncertainty when
a path through unresolved edges could improve the available
certified route. Compare the matched feasible travel and load
solutions on the same admitted edges.

The timed sensitivity uses exact positive integer move durations,
charged one-tick waits and a shared deadline. Forward dynamic
programming minimizes loss on that represented graph. Charge
holding effort while waiting and retain a no-wait control.
The modeled terms and early/late timing traces address slow
loaded transfer. The scope is a dimensionless quasistatic scenario
with inertia, gravity, thermal state, hardware efficiency and
braking transients outside the model.
