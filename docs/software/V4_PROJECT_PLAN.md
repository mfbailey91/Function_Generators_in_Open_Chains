# Version 4 Project Plan — Kinematic Transmission Geometry in Planar 2R

- **Status:** V4.0–V4.2D closed; V4.3/V4.3A/V4.3B evidence frozen; owner-authorized V4.4–V4.8 completion attempt, starting with V4.4 corrections/tracking
- **Execution authorization (2026-12-08):** [Codex completion package](planning/codex/V4_8_COMPLETION/README.md); internal gates advance automatically through V4.8, followed by owner review. Specifications are not completed experiments.
- **Predecessor:** Version 3 planner-independent physical-state and motion-planning contracts
- **Immediate dependency:** [V4.3B acceptance completion](architecture/notes/V4_3B_ACCEPTANCE_ADDENDUM.md), followed by the owner-authorized [V4.4 sprint](planning/sprints/v4/SPRINT_V4_4_VELOCITY_DIFFERENTIAL_IK.md) and [ADR-033](architecture/adr/ADR-033-normalized-velocity-and-explicit-inverse-policies.md)
- **Initial robot:** planar 2R open chain
- **Initial mechanisms:** certified monotonic four-bar pair and span-matched affine gearbox pair
- **Fresh artifact root:** `results/v4_review/`

## 1. Why Version 4 exists

Version 3 corrected the project’s software center. It moved from one graph experiment to a planner-independent physical planning problem and established common state, task, local-motion, objective, planner, and result contracts.

The emerging theory is broader than motion planning. The same physical transmission map

\[
\mathcal U\xrightarrow{g_m}\mathcal Q\xrightarrow{f}\mathcal X
\]

also governs:

- instantaneous velocity;
- inverse differential kinematics;
- force and wrench pullback;
- actuator-travel metrics;
- potential gradients and continuous flows;
- local resolution and directional capability.

Version 4 therefore changes the immediate research question from

> How does the transmission reshape a planner?

into

> How does the same kinematic transmission reshape the fundamental geometric objects consumed by planning, velocity generation, force transmission, and continuous motion policies, and when do those changes matter for an application?

Version 4 does not discard the Version 3 roadmap. It builds on the V3 core and temporarily keeps the research platform at planar 2R so that the effect columns can be isolated before dimensionality, collision, dynamics, or hardware add new confounds.

## 2. Formal object and method

The formal physical object is the **kinematic transmission**. Its map is

\[
\mathbf q=g_m(\mathbf u).
\]

The mechanism acts as a **function generator** by producing that input-output relationship.

The method is **kinematic transmission geometry**: use the same map consistently on

- configurations;
- tangent vectors;
- covectors;
- metrics;
- measures;
- rank and singularity structure.

This preserves the existing open-chain formulation rather than replacing it.

## 3. Scientific scope

### 3.1 Included initially

- planar 2R kinematics with analytic \(f(q)\) and \(J_f(q)\);
- one canonical certified monotonic four-bar pair;
- one span-matched affine gearbox pair;
- common bounded \(Q\) domain;
- exact physical states carrying both \(u\) and \(q\);
- dense shared-\(Q\) intrinsic atlases;
- paired application task banks;
- deterministic controls before stochastic populations;
- fresh, versioned HTML/JSON result packages.

### 3.2 Explicitly excluded from the first program

- full-cycle or noninjective mechanisms;
- collision geometry and obstacles;
- rigid-body dynamics and inertia;
- friction, backlash, compliance, and transmission losses;
- electrical actuator models;
- 3R redundancy claims;
- spatial wrench claims;
- MoveIt integration;
- biological equivalence claims;
- mechanism optimization before the estimands are stable.

## 4. Shared differential geometry

At each certified physical state,

\[
J_g=\frac{\partial q}{\partial u},
\qquad
J_f=\frac{\partial x}{\partial q},
\qquad
J_{xu}=J_fJ_g.
\]

### 4.1 Tangent pushforward

\[
\dot q=J_g\dot u,
\qquad
\dot x=J_{xu}\dot u.
\]

### 4.2 Covector pullback

\[
\tau_u=J_g^\mathsf T\tau_q,
\qquad
\tau_u=J_{xu}^\mathsf TF.
\]

### 4.3 Actuator metric expressed on Q

For \(W_u\succ0\),

\[
M_Q^{(U)}
=
J_g^{-\mathsf T}W_uJ_g^{-1}.
\]

### 4.4 Mobility expressed on Q

\[
B_Q^{(U)}
=
J_gW_u^{-1}J_g^\mathsf T.
\]

### 4.5 Task-space velocity Gramian

\[
B_X^{(U)}
=
J_{xu}W_u^{-1}J_{xu}^\mathsf T.
\]

The Version 4 geometry core owns these quantities and their rank semantics. Column-specific code may not rederive alternate versions silently.

## 5. Four fundamental effect columns

## 5.1 Column A — global planning and cost-to-go

### Intrinsic object

- physical state topology;
- actuator metric and geodesic distance;
- discrete or continuous cost-to-go;
- goal preimages and selected terminal state.

### Existing foundation

Version 3 already supplies direct, lattice, roadmap, tree, and OMPL planning contracts. Version 4 consumes those results rather than rebuilding the planning stack.

Completed Sprint V4.2C extended only the external OMPL algorithm portfolio needed to interpret Column A: RRT*, BIT*, FMT, and geometric KPIECE with normalized U/Q/X projection diagnostics, while direct, Dijkstra/A*, PRM, and RRTConnect remain references or controls. [ADR-031](architecture/adr/ADR-031-ompl-planner-geometry-contract.md) requires every row to declare state coordinates, sampling measure, nearest-neighbor distance, objective, heuristic, projection, goal representation, and local motion. Planner-family work metrics remain namespaced and are not collapsed into a global leaderboard.

### Application questions

- Does a common work region become mechanically near or far?
- Does the mechanism favor one acceptable terminal state?
- Does planner effort change after graph and task confounds are controlled?
- Does lower actuator cost trade against Cartesian path quality or terminal capability?

### Common metrics

- feasibility and task class;
- actuator, output, and Cartesian path length;
- selected goal state;
- objective suboptimality;
- planner-family effort metrics;
- task residual;
- terminal velocity/wrench/flow descriptors from the other columns.

## 5.2 Column B — inverse instantaneous kinematics and velocity capability

### Intrinsic object

\[
\dot x=J_{xu}\dot u.
\]

With actuator-rate limits \(\dot u\in\mathcal V_u\),

\[
\mathcal V_x(q)=J_{xu}(q)\mathcal V_u.
\]

### Initial 2R application questions

- How much actuator rate is required for a unit Cartesian direction?
- Which Cartesian directions saturate first?
- How do damping and singular-value thresholds change tracking error?
- Does the transmission move or intensify composite singularity regions?

### Important 2R limitation

The 2R Cartesian-position task is square and generally nonredundant. It can validate conditioning, rate demand, saturation, and damped inversion. It cannot establish transmission-dependent null-space posture selection. That question remains a later 3R extension.

### Metrics

- singular values and condition numbers of \(J_g\), \(J_f\), and \(J_{xu}\);
- feasible Cartesian velocity polygon or ellipse;
- directional maximum speed;
- actuator-rate norm;
- rate-limit utilization and saturation count;
- damped least-squares residual;
- tracking RMS and peak error;
- command continuity.

## 5.3 Column C — static wrench capability

### Intrinsic object

\[
\tau_u=J_{xu}^\mathsf TF.
\]

Given actuator effort box \(\mathcal T_u\),

\[
\mathcal W_x(q)
=
\{F:J_{xu}^\mathsf TF\in\mathcal T_u\}.
\]

### Initial 2R application questions

- Where can the robot push or hold most strongly in selected directions?
- Does a low transmission-gain region create useful terminal force margin?
- Which capability losses originate in the transmission versus open-chain geometry?
- Does a planning-favorable terminal state have adequate wrench margin?

### Metrics

- exact planar wrench polygon;
- directional force margin;
- polygon area;
- anisotropy;
- actuator utilization;
- worst-case and application-weighted wrench margin;
- rank attribution for \(J_g\), \(J_f\), and \(J_{xu}\).

## 5.4 Column D — potential fields and continuous flow

### Intrinsic object

For \(\Phi_Q(q)\), Euclidean actuator-space descent produces

\[
\dot q
=-B_Q^{(U)}\nabla_q\Phi_Q.
\]

For \(\Phi_X(x)\),

\[
\dot x
=-B_X^{(U)}\nabla_x\Phi_X.
\]

### Required controls

1. Euclidean descent defined directly in \(Q\);
2. Euclidean descent in \(U\) through the physical transmission;
3. covariant descent that cancels regular coordinate reparameterization;
4. later singular/limit cases reported separately.

### Application questions

- Does the mechanism create fast transit followed by slow terminal capture?
- How does actuator travel trade against convergence time?
- Does an obstacle-avoidance field acquire different basins or stalls?
- Which differences survive the covariant coordinate control?

### Metrics

- success and stall classification;
- convergence time or integration steps;
- actuator/output/Cartesian path length;
- peak actuator speed and acceleration;
- terminal error;
- minimum clearance when obstacles are later introduced;
- basin volume;
- critical-point and rank attribution.

## 6. Common evidence ladder

Every column must follow the same sequence:

\[
\boxed{
\text{intrinsic atlas}
\rightarrow
\text{application task distribution}
\rightarrow
\text{solver/controller}
\rightarrow
\text{paired outcome metrics}
}
\]

### 6.1 Intrinsic atlas

Describe what the transmission does without judging it:

- maps \(u\leftrightarrow q\);
- \(J_g\), \(J_f\), and \(J_{xu}\);
- metrics and mobility;
- velocity and wrench sets;
- flow vectors;
- rank and singularity fields.

### 6.2 Application distribution

A task sample may contain

\[
\xi=(q_s,x_g,\dot x_d,F_d,\Phi,\mathcal O),
\]

with only the relevant fields populated for a given column.

Two corpora are required:

1. a neutral, approximately uniform control corpus;
2. an application-weighted corpus that encodes a declared work region and preferred motion/force directions.

### 6.3 Solver or controller

Use one declared family at a time:

- planning solver;
- inverse differential solver;
- exact polytope or directional optimization;
- ODE-integrated flow controller.

### 6.4 Paired outcomes

The gearbox and four-bar receive the same external task and shared \(Q/X\) representation. Each retains its own physical \(u\) state and actuator-side effort.

No pooled result may hide mechanism-specific infeasibility, direct-feasibility asymmetry, rank loss, or saturation.

## 7. Comparison and fairness contract

### 7.1 Shared physical output domain

The canonical mechanism pair must share:

- the same bounded output ranges;
- the same planar link geometry;
- the same sampled \(Q\) states;
- the same Cartesian poses;
- the same task bank and ordering.

### 7.2 Equivalent gearbox control

The affine gearbox comparison must declare the matching policy. The initial control uses the accepted span/equivalent-gain convention and records the resulting ratio per axis.

### 7.3 Same actuator units and weights

Actuator velocity and effort limits must be stated in actuator-side units. Any weight matrix \(W_u\) must be serialized and held common across the mechanism pair unless the experiment explicitly studies actuator sizing.

### 7.4 Rank and regularization provenance

Every inverse, metric, or solver result records:

- rank tolerance;
- singular values;
- full-rank status;
- damping or regularization policy;
- saturation policy;
- failure reason.

### 7.5 No universal “better mechanism” score

A mechanism may improve one column while degrading another. Scalar aggregation is allowed only when application weights and normalization references are declared before comparative outcomes are inspected.

## 8. Target software architecture

Version 4 adds focused packages without reorganizing the existing repository wholesale.

```text
src/inequality_mechanisms/
├── transmission_geometry/
│   ├── __init__.py
│   ├── errors.py
│   ├── protocols.py
│   ├── differential.py
│   ├── metrics.py
│   └── snapshot.py
├── differential_ik/
│   ├── solvers.py
│   ├── limits.py
│   └── results.py
├── capabilities/
│   ├── velocity.py
│   └── wrench.py
├── flows/
│   ├── potentials.py
│   ├── policies.py
│   ├── integrators.py
│   └── results.py
├── experiments/
│   └── v4/
└── visualization/
    └── v4/
```

Only the first package is authorized by Sprint V4.0 when that sprint is activated. Later directories are target boundaries, not permission to implement ahead.

## 9. Common record families

### 9.1 Geometry snapshot

```python
@dataclass(frozen=True, slots=True)
class KinematicGeometrySnapshot:
    state: PhysicalState
    x: NDArray[np.float64]
    j_u_to_q: NDArray[np.float64]
    j_q_to_x: NDArray[np.float64]
    j_u_to_x: NDArray[np.float64]
    rank_u_to_q: RankReport
    rank_q_to_x: RankReport
    rank_u_to_x: RankReport
    actuator_weight: NDArray[np.float64]
    actuator_metric_on_q: NDArray[np.float64] | None
    mobility_on_q: NDArray[np.float64]
    mobility_on_x: NDArray[np.float64]
    provenance: Mapping[str, Any]
```

### 9.2 Column result

Each column returns a typed result containing:

- status and failure taxonomy;
- input task;
- selected physical state or trajectory;
- common geometry snapshot references;
- column-specific metrics;
- numerical policy;
- provenance.

### 9.3 Trial envelope

Cross-column reports join records by stable identifiers:

- `mechanism_pair_id`;
- `mechanism_id`;
- `task_id`;
- `q_sample_id` or `trajectory_id`;
- `column_id`;
- `solver_id`;
- `config_digest`;
- `code_revision`.

## 10. Version 4 sprint roadmap

| Sprint | Purpose | Primary question |
| --- | --- | --- |
| **V4.0** | Kinematic geometry core | Can every column consume one verified \(J_g/J_f/J_{xu}\), metric, mobility, and duality implementation? |
| **V4.1** | Planar-2R intrinsic geometry atlas | What fields does the canonical gearbox/four-bar pair induce over the same \(Q/X\) domain? |
| **V4.2** | Span-controlled geometry-atlas extension (historical) | What fields does the frozen V3.6D span family induce on shared native-\(Q\) grids with gearbox and identity controls? |
| **V4.2A** | Span-controlled visual planning audit (historical) | How do paired planners behave on that historical V4.2 atlas? |
| **V4.2B** | Mounted-coordinate corrective closeout | What fields and planner topology remain after applying frozen V3.6D output mounts, one shared paired graph, and finite-edge admission? |
| **V4.2C** | OMPL planner-geometry portfolio | How do optimizing, fixed-sample, and projection-guided planners respond to the same corrected \(U\rightarrow Q\rightarrow X\) contract? |
| **V4.2C-R** | Frozen-data report clarification (completed) | How should the retained OMPL portfolio plots be read without rerunning planners? |
| **V4.2D** | Optimality-reference and gearbox-control report (completed) | How do mechanism-specific achievable cost and planner discoverability differ on the frozen goal representation? |
| **V4.3 / V4.3A / V4.3B (closed)** | Intrinsic wrench evidence retained; [acceptance addendum](architecture/notes/V4_3B_ACCEPTANCE_ADDENDUM.md) | How does that family redistribute the same normalized actuator-effort box into planar endpoint force capacity on frozen V4.2B snapshots? |
| **V4.4 (active)** | [Velocity capability and explicit differential IK](planning/sprints/v4/SPRINT_V4_4_VELOCITY_DIFFERENTIAL_IK.md); normalized rate budgets, then separately specified tracking | How does the transmission change actuator-rate demand, conditioning, rate utilization, and trackable Cartesian velocity? |
| **[V4.5](planning/sprints/v4/SPRINT_V4_5_POTENTIAL_FLOW.md)** | Potential fields and continuous flow; authorized after V4.4 gate | How does the transmission precondition descent, convergence, basins, and actuator travel under coordinate controls? |
| **[V4.6](planning/sprints/v4/SPRINT_V4_6_INTEGRATED_APPLICATION_STUDY.md)** | Application task corpus and integrated 2R report; authorized after V4.5 gate | Do the four columns tell a coherent application-conditioned story on one frozen task bank? |
| **[V4.7](planning/sprints/v4/SPRINT_V4_7_PAIRED_POPULATION.md)** | Paired mechanism population and Monte Carlo; authorized after V4.6 gate | Which transmission descriptors predict column-specific effects across a controlled mechanism population? |
| **[V4.8](planning/sprints/v4/SPRINT_V4_8_TRADE_SPACE_CLOSEOUT.md)** | Cross-column trade space and paper-ready closeout; authorized after V4.7 gate | Which benefits are robust, which are tradeoffs, and which claims are justified before increasing DOF? |

Trajectory optimization is a later synthesis layer. It is not required to establish the first four columns.

## 11. Sprint gates

### Gate V4-A — shared mathematics

V4.0 must close before any velocity, wrench, or flow implementation begins.

### Gate V4-B — deterministic controls before population

V4.1 (legacy pair), V4.2B (corrected span family; V4.2/V4.2A remain historical), V4.3 (wrench on V4.2B snapshots), and V4.4 (velocity) must each pass analytic/control tests before any population study. V4.2C must close before V4.6 treats the planning column as tested across the selected OMPL families or V4.7 makes cross-planner population claims. V4.2C is a sibling planning diagnostic and does not mathematically block separately activated V4.3/V4.4 work after V4.2B closes.

### Gate V4-C — application contract

V4.6 freezes the neutral and application-weighted task banks before V4.7 Monte Carlo.

### Gate V4-D — inference

V4.7 must predeclare estimands, exclusions, paired statistics, and confirmation policy before production execution.

### Gate V4-E — dimensional decision

V4.8 decides which questions require 3R redundancy, spatial 6R, obstacles, dynamics, or hardware. It does not assume every column must immediately scale in the same way.

## 12. Artifact policy

Fresh Version 4 outputs use only:

```text
results/v4_review/
├── v4_0_kinematic_geometry_core/                 # closed
├── v4_1_planar2r_geometry_atlas/                 # closed
├── v4_2_span_controlled_geometry_atlas/          # historical; do not overwrite
├── v4_2a_span_controlled_visual_audit/           # historical; do not overwrite
├── v4_2b_span_controlled_corrective_closeout/    # canonical V4.2B closeout
├── v4_2c_ompl_planner_portfolio/                 # canonical V4.2C closeout
├── v4_2c_r_frozen_data_report/                   # frozen report clarification
├── v4_2d_optimality_reference_report/            # closed optimality-reference report
└── v4_3_intrinsic_static_wrench/                 # historical; immutable
```

The [completion mission](planning/codex/V4_8_COMPLETION/mission.json) names the later corrective, tracking, flow, application, population, and synthesis sibling roots. Its frozen-tree inventory includes the retained V4.3A/B and V4.4 smoke/atlas packages. No new package may reuse a predecessor root.

Version 1–3 result packages are immutable provenance. Version 4 readers may import historical data but may not rewrite historical records into a new schema in place.

Every generated package includes:

- `manifest.json`;
- resolved configuration;
- code revision;
- environment record;
- trial-level machine-readable data;
- exclusions and failures;
- a human-readable `index.html`;
- figure-generation provenance;
- schema version.

## 13. Testing strategy

### 13.1 Analytic controls

- identity gearbox;
- fixed diagonal gearbox;
- Planar2R analytic Jacobian;
- quadratic potentials;
- axis-aligned actuator velocity and effort boxes.

### 13.2 Numerical controls

- finite differences of \(g\), \(f\), and \(f\circ g\);
- virtual-power equality;
- metric–mobility inverse identity on regular states;
- gradient pullback finite differences;
- exact polygon vertex checks.

### 13.3 Regression controls

- V3.6C audit metric values on fresh regular samples;
- unchanged V3 schemas and frozen artifact digests;
- deterministic task and atlas generation.

### 13.4 Scientific controls

- affine gearbox/null control;
- shared \(Q\) and shared \(X\) representations;
- coordinate-covariant flow control;
- neutral versus application-weighted task distributions;
- rank/saturation strata reported separately.

## 14. Relationship to the current active program

Sprint V4.2D is closed. Canonical optimality-reference evidence is retained under
`results/v4_review/v4_2d_optimality_reference_report/`. The original V4.3 package is also frozen after implementation review.
The separate activation of 2026-11-18 authorized corrective V4.3A work
packages V4-310–V4-319 through `ACTIVE_SPRINT.md`; that sprint is now closed.
See the
[corrective closeout](architecture/notes/V4_3A_INTRINSIC_STATIC_WRENCH_CORRECTIVE_CLOSEOUT.md)
and retained package `results/v4_review/v4_3_intrinsic_static_wrench_corrective/`.
V4.3B subsequently retained follow-up evidence under
`results/v4_review/v4_3_intrinsic_static_wrench_followup/`.
The [acceptance addendum](architecture/notes/V4_3B_ACCEPTANCE_ADDENDUM.md)
records the bounded remaining verifier and diagnostic-view corrections.
The owner authorized V4.4 on 2026-11-20. V4-400–V4-409 now covers
velocity capability and explicit differential IK; the first slice provides
instantaneous APIs and a retained-source smoke. Full-atlas and tracking gates
remain part of that active sprint. On 2026-12-08 the owner additionally authorized
the continuous completion attempt through V4.8. The [mission package](planning/codex/V4_8_COMPLETION/README.md)
supersedes prior V4.5+ activation holds without removing internal scientific gates
or changing frozen predecessor evidence. Owner review follows the completed attempt.

V4.2B, V4.2C, V4.2C-R, and V4.2D evidence, and all V3 and V4.0–V4.2A packages,
remain immutable provenance.

The planned Version 3 dimensional roadmap remains documented. Version 4 reorders the immediate research focus; it does not erase the 3R/6R work.

## 15. Version 4 exit claim

If V4.0–V4.8 close successfully, the project may claim:

> On a controlled planar 2R open chain, a kinematic transmission has been treated as a common geometric layer whose effects were measured consistently in global planning, instantaneous velocity generation, static wrench capability, and continuous potential flow. Deterministic controls and paired mechanism populations identify both application-specific benefits and cross-column tradeoffs without treating one solver representation as the theory itself.

It may not yet claim:

- generality to redundant or spatial manipulators;
- dynamic or energetic superiority;
- collision-routing superiority;
- biological equivalence;
- universal reduction in planning or control complexity.
