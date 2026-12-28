# Where can the arm use its mechanical advantage?

**Function Generators in Open Chains · Scientific roadmap · 16 December 2026**
Reference revision [b7e2f125](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/commit/b7e2f1259d74073430f704b3cba37dbe85c5448b). Proposed names V4.9, V5 and V6 identify new studies. The observations below come from existing data. The new routes, timed trials and games remain prospective.

**Research question.** Given the same end-effector task, when can an arm spend extra actuator travel to carry a larger load, reduce modeled losses or improve precision? How much of the benefit comes from the transmission, the route, the terminal posture or the planner?

## 1. Where we are

| Stage | Scientific result or next decision |
|---|---|
| V4.3B | Static force polygons and directional capacities already exist on 17 mounted joint grids. Reuse the original sample statuses. |
| V4.6 | The arms share an exact start and goal in joint space. Travel was optimized. Force was evaluated once at the goal. |
| V4.7–4.8 | The population and held-out comparison remain open. An insufficient resource profile and unfinished fine calibration preclude a population claim. Keep this work separate. |
| **Proposed V4.9** | Finish a finite, interpretable 2R comparison. Map capacity, replay the travel paths, then plan for load and for modeled loss. |
| **Proposed V5** | Give planar 3R one redundant coordinate for position. Determine whether the chosen posture buys something an alternate 2R route could never deliver. Compare planners. |
| **Proposed V6** | Apply the 3R models in four repeatable games with matched controllers and explicit scoring. |

### What the 0.75 measured

In [the integrated task contract](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/b7e2f1259d74073430f704b3cba37dbe85c5448b/docs/software/planning/sprints/v4/SPRINT_V4_6_INTEGRATED_APPLICATION_STUDY.md) and [the evaluator](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/b7e2f1259d74073430f704b3cba37dbe85c5448b/src/inequality_mechanisms/experiments/v4/integrated_application.py), the force query uses the shared $q_g$ and the task's world direction. The planner cannot change either. A detour can change the loads sustained en route. Every route to that exact goal has the same terminal capacity for a given arm.

| V4.6 bank | Force directions at goals | Geometric mean of four-bar / gearbox | Both meet unit demand | Gearbox only | Four-bar only | Neither |
|---|---|---:|---:|---:|---:|---:|
| Neutral | Eight headings cycled across tasks | 0.752 | 707 | 282 | 0 | 99 |
| Application | Upward, +Y | 0.742 | 321 | 676 | 0 | 91 |

Each row covers 17 cases × 64 tasks. Similar aggregate ratios accompanied very different feasibility counts. The application bank changes both goal region and direction. A follow-up should vary one at a time. [Corrected report](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/b7e2f1259d74073430f704b3cba37dbe85c5448b/results/v4_review/v4_8_review_corrections/RESEARCH_REPORT.md)

The reported roughly 25% lower mean actuator travel is a finite graph result. The V4.6 configuration records a 129 grid and a resolution limitation. The recorded mean differences −0.23063 and −0.23155 are in units of the shared joint-domain diagonal. A percentage reduction needs a gearbox denominator. Travel, duration and computation are distinct. A shorter actuator curve can reflect the inverse map alone, even for a fixed physical curve. In free space with a convex actuator box and a fixed reachable goal, straight-line motion in $U$ attains the Euclidean lower bound. Always show that control.

### What the earlier atlas tells us now

This readback uses the 17 [V4.3B archives](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/tree/b7e2f1259d74073430f704b3cba37dbe85c5448b/results/v4_review/v4_3_intrinsic_static_wrench_followup). It verifies their SHA-256 digests and pairs the stored force samples by case and grid cell. This is an exploratory comparison of existing samples. The original V4.6 common planning box $B$ is approximately $[-0.662,0.662]^2$ radians. The application goals occupy only a subrectangle of B.

| World +Y force | Regular pairs | Four-bar higher | Share of regular pairs | Geometric mean ratio |
|---|---:|---:|---:|---:|
| All stored grids | 17,952 | 4,053 | 22.6% | 0.842 |
| Inside B | 5,682 | 472 | 8.3% | 0.770 |
| Outside B | 12,270 | 3,581 | 29.2% | 0.877 |

All 17 cases have some regular +Y samples favoring the four-bar. Eight cases have none inside B. In the 145°/145° case, **all 172 sampled advantages are outside B**. Counting each case equally instead of each cell gives 6.7% inside B. These differences matter because the case grids have different spacing. The 18,513 total pairs include 561 excluded nonregular pairs. The counts describe sampled joint configurations. Cartesian area, connected routes and opportunities to improve a particular task each require their own test.

**The key experiment is to keep the endpoints fixed and allow both arms the same extra room.** Run the original B and the full shared domain of each matched pair side by side. If the best load stays the same, check the endpoint ceiling and whether the stronger patch is connected to the start and goal at that load.

## 2. What actually balances

Write $q=g_m(u)$, $x=f(q)$, $G_m=\partial q/\partial u$, $J=\partial x/\partial q$ and $A_m=JG_m$. With a common independent unit actuator-effort box, the feasible planar force polygon and ray capacity are

$$
K_m(q)=\{F:\|A_m^T F\|_\infty\le1\},\qquad
C_m(q,d)=\frac{1}{\|A_m^T d\|_\infty},\quad \|d\|_2=1.
$$

This asks for a force exactly parallel to $d$. A support function can choose a force with a transverse component. Keep those questions separate. The dual local statement is exact for power, $\tau_u^T\dot u=F^T\dot x$. It does not equate the ratio of two path lengths to a ratio of terminal capacities. [Virtual work](https://modernrobotics.northwestern.edu/nu-gm-book-resource/5-2-statics-of-open-chains/) · [Project effort convention](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/b7e2f1259d74073430f704b3cba37dbe85c5448b/docs/software/architecture/adr/ADR-028-gravity-free-static-wrench.md)

### A conservation check worth adding to the paper

On one monotone axis the joint torque available per unit input effort is $|du/dq|$. Integrating over the full output range gives $|\Delta u|$. A span-matched affine gearbox has the same integral. The linkage can concentrate it at particular angles.

For regular 2R configurations let $a_m(q)$ be the area of the **force polygon**, in squared force units. The inverse transpose maps the effort box of area 4 into this polygon. Therefore

$$
a_m(q)=\frac{4}{|\det J(q)|\,|\det G_m(q)|},\qquad
\int_{Q_c}a_m(q)|\det J(q)|\,dq=4\,|U_{m,c}|.
$$

Here $Q_c$ is the full matched output domain for case $c$ and $|U_{m,c}|$ is the area of its corresponding input domain. The last equality is change of variables. The gearbox and four-bar have the same right-hand side when their total input areas match. This is a Cartesian-area integral **counting every admissible inverse-kinematic posture separately**. At a Cartesian point with two elbows, both polygons contribute. Taking the best elbow, the union of polygons or just one posture changes the calculation.

For an affine matched gearbox, a second equivalent check is especially simple.

$$
\frac{1}{|Q_c|}\int_{Q_c}\frac{a_{4}(q)}{a_{g}(q)}\,dq=1.
$$

This is an arithmetic mean of pointwise **area ratios** under uniform joint area. It does not require an average directional force ratio of one. For example, a single axis with torque ratios 0.5 and 1.5 on equal halves has arithmetic mean 1 and geometric mean 0.866. The plane adds direction and the identity of the limiting actuator.

These identities require a one-to-one regular transmission branch, full matched spans, common constant effort box, and a position Jacobian nonsingular almost everywhere. Use the change-of-variables integrand $4/|\det G_m|$ near singularities. Keep singular force-set statuses visible. The stored 33 × 33 grids are inset. The common task box is also cropped. For any subdomain $D$, predict the integral from $4|g_m^{-1}(D)|$ separately for each arm. Equality there is an empirical question. The square-Jacobian proof ends at redundant 3R.

## 3. The 2R closeout experiment

**Freeze two comparisons before new path outcomes.** The first reproduces the exact V4.6 tasks inside B. The second keeps every start, goal and world direction and opens each matched pair's full common certified domain. Keep the primary gearbox matched to the original branch. Refitting it inside B answers a different question. Keep identity-on-shared-Q as a control. Use all 17 cases and both banks for deterministic reporting if qualified. Never pool the geometry grids as independent mechanisms.

### First, map and replay

1. Map joint area, Cartesian area with elbow sheets, and application-weighted goals separately. For unique Cartesian area use a common $x$ grid and record every valid IK state. Show each sheet, the best feasible posture envelope and the count of allowed postures. The envelope is an upper bound on a sequence of reachable choices.
2. On identical poses evaluate every bank direction, including +Y, before averaging. Repeat +Y at all neutral goals and the balanced directions at application goals. This separates direction from region. Report force ratio, absolute capacity, isotropic radius, fraction meeting demand and singular coverage.
3. Recover the actual ordered travel paths including exact attachments. Replay each physical $q(s)$ through both transmissions. Show $C(q(s),d)$, effort, the limiting joint, actuator distance and Cartesian arc length. Resample by common joint arc length and retain the worst value. Endpoints appear explicitly. Separate the same-route transmission effect from the extra benefit of choosing a different route.

### Then plan three ways

| Policy | Primary objective | What would be informative? |
|---|---|---|
| Travel | Minimize $L_U=\int\|du\|_2$ | How far from the direct actuator chord is the graph path? Does the same physical route already explain the difference? |
| Force | Maximize $C_{\min}=\min_s C(q(s),d)$, then minimize travel among ties | What extra constant load survives the weakest point? How much travel does that buy, and is either endpoint already limiting? |
| Loss | Minimize normalized motor heat plus viscous dissipation at a prescribed joint feed and load | Does the arm accept extra travel to lower modeled loss? Does the ranking survive a common deadline? |

For force, also plot the shortest travel possible as a function of required load. Trace the connected feasible set from the start. A high-capacity island is useless for continuous carrying if every way in crosses a weak posture. A fixed start and goal cap the result at $\min(C_s,C_g)$. For a second, physically distinct task, carry a load only between predeclared pickup and drop-off regions. Keep the original continuous-load result even when it is flat.

On the same feasible graph, the force route has at least as much travel as the travel optimum and at least as high a bottleneck as that route. Equalities are allowed. Those inequalities check the optimizer. What matters scientifically is the size and frequency of the gains, whether the four-bar beats the gearbox under the same demand, and whether expanding the domain changes that conclusion.

### Why energy needs a model

With a constant world force and an ideal transmission,

$$
W=\int \tau_u^Tdu=\int F^Tdx=F^T(x_g-x_s).
$$

Every route with the same endpoints has the same signed external work. With separable ideal transmissions, even per-axis work is unchanged on the same physical route. Using this as a cost would disguise a null experiment.

The proposed first energy study models a slow loaded transfer. With viscous coefficient $b$, motor effort $\tau_M=A_m^TF+b\dot u$ and a common winding-loss coefficient $\alpha$, use

$$
E_{loss}=\int_0^T\sum_i(\alpha_i\tau_{M,i}^2+b_i\dot u_i^2)dt .
$$

The first term follows from $I=\tau_M/k_t$ and $P_{Cu}=RI^2$ with $\alpha=R/k_t^2$. The second models shaft drag. All first-pass parameters are dimensionless scenarios. Report both terms, duration, signed external work and limits separately. Claims about battery energy, acceleration or hardware require additional models. [Motor constants and Joule losses](https://support.maxongroup.com/hc/en-us/articles/360005873794-Motor-constants)

**The high-torque start and high-speed finish is a hypothesis.** Plot the gain of each joint, available joint torque per unit input effort, actual demanded effort, available tip speed and achieved speed against elapsed time. Distinguish capacity from use. In a separate timed launch trial, fix the release target and speed requirement, start at rest and include inertia. Optimize energy without rewarding a sequence. Compare early and late thirds, reversed tasks, and constant-ratio controls. A reversal, no pattern or an infeasible launch is informative. This trial connects to Fastball. It is outside the minimum quasi-static closeout.

### Exit from the 2R section

Deliver one page per paired example with the same three paths in $U,Q,X$, a force map, weakest point, time histories and the load–travel curve. Include an example selected by ID, one endpoint-limited case, a null result and the largest adverse result using fixed selection rules. Publish all denominators. Close the **finite 2R chapter** when the controls pass, the requested objectives have interpretable comparisons and every limitation is visible. Keep the V4.7 population question separately open until completed or explicitly retired.

## 4. Planar 3R and planner comparisons

OMPL was already exercised. [V4.2C](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/b7e2f1259d74073430f704b3cba37dbe85c5448b/docs/software/architecture/notes/V4_2C_OMPL_PLANNER_PORTFOLIO_CLOSEOUT.md) recorded 6,200 successful Stage C free-space rows. [V4.6](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/b7e2f1259d74073430f704b3cba37dbe85c5448b/results/v4_review/v4_6_integrated_application_study/aggregate.json) has 8,928 completed supplementary workers. The displayed deterministic planning result used A* and Dijkstra. [V3.7](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/b7e2f1259d74073430f704b3cba37dbe85c5448b/results/v3_review/v3_7_3r_free_space/README.md) has 504 provisional 3R rows, including native and OMPL PRM and RRTConnect.

**The new question is whether the arm can choose a stronger posture while keeping its hand at the same point.** Use three controls on the same reachable tasks.

- Fix all three joint angles to isolate transport.
- Fix $(x,y,\phi)$ to admit discrete IK choices with a wrapped orientation residual.
- Fix $(x,y)$ and free orientation. Enumerate a nested set of orientations, retain both elbow families and compare what each arm selects. Start with exact points. Analyze tolerance disks separately.

For each goal set measure the best available terminal capacity, the capacity selected by travel, the shortest approach meeting a terminal demand, and the best path-wide load. A direct finite-set reference separates the value of posture freedom from the planner's ability to find it. Reproduce the 2R limit, swap one joint at a time, then all three. In the position task the force set is the intersection of three pairs of half-planes. Preserve a zero tool-moment assumption. A free contact moment is a distinct experiment.

Start with direct references, native PRM and RRTConnect, real OMPL PRM and RRTConnect, then RRT* and BIT*. Add FMT and KPIECE projections once the goal and cost contracts are stable. Compare free space first, then static obstacles with link clearance. Report success at fixed budgets, time to first feasible path, quality versus time, replayed travel, load, loss and selected posture. A path rescored for force is evidence about that path. Only a solver implementing the force objective or a verified load constraint can support a planning claim.

## 5. Four games after planar 3R

Use the games to test mechanisms under repeated decisions. Each arm sees the same exogenous events and receives the same computation and sensing budgets. Keep raw scores per game and show paired replays. The proposed build order follows model dependencies.

| Game | First playable rule | Primary score | What it isolates |
|---|---|---|---|
| **Precision extraction** (Operation concept) | Trace an original narrow channel, collect an object and return within a deadline. Side contact ends an attempt. | Clean completions per minute, with progress, RMS and peak cross-track error and contacts | Resolution, feedback and placement |
| **Dodge** (“If you can dodge a wrench…”) | A marked point blooms into a circle, holds and fades. The rate increases. Keep visiting alternating targets while avoiding all live circles with every link. | Target visits before first contact, with survival time and minimum clearance | Replanning, speed limits and escape posture |
| **Fastball** | A catcher calls a target patch. Throw a simulated ball within a pitch clock or deliberately miss. Release position and velocity initialize flight. | Called hits per fixed pitch count, with accuracy–speed frontier and misses | Acceleration, release timing and torque–speed use |
| **Wallball** | Throw against a wall, intercept the rebound, secure it and throw again. | Completed legal cycles per minute, with catch failures and longest rally | Combining release, prediction, braking and recovery |

**Precision.** Cross fixed base and one pre-task translation with continuous sensing, input encoder only, output encoder only and both. Fix counts per shaft revolution, sampling, delay and estimator. Record local mapped tick size and measured tracking error. Keep motor command quantization independent of feedback resolution. Choose a base from a shared grid on training tracks and lock it for unseen tracks. Report reach failures.

**Dodge.** Freeze common spawns, growth, lifetime, warning and target schedules. A parked arm earns no progress. Reject impossible scenes by a geometry-only authoring rule before comparing arms. Retain unavoidable hits discovered later. Use continuous swept-link checks and count missed replanning deadlines.

**Fastball.** Start with 20 calls and a five-second clock as proposed simulator defaults. Hit probability and speed conditional on a hit appear together. A deliberate ball, late release or no throw consumes a pitch and earns no hit. Add a strategic-ball version only after a count or game state makes the choice meaningful. Use an identical virtual ball, common drive envelope and reset rule. Require a dynamic launch and model the attached ball through release.

**Wallball.** Start with a planar, gravity-free ball and a wall of known restitution. A legal return needs one bounce, minimum wall distance, an impact-speed window, a closing-speed limit and a short hold. Count missed catches and reset time against the clock. Separate scripted incoming balls from self-generated rallies so easy throws cannot hide poor interception.

For every game replay a scripted controller, then a shared feedback policy, then any tuned policy with an equal tuning budget and unseen event seeds. A 3R game comparison should preserve the path and posture records that explain the score. A highlight reel alone cannot identify which part of the robot won.
