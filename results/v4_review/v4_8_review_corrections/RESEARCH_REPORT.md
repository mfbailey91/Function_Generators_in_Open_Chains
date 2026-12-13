# V4.8 transmission trade-space research report

The execution disposition is `incomplete_execution`. The claim ledger records the scientific conclusions individually. Disposition counts are `{"qualified": 27}`. This handoff is incomplete. The evidence inventory identifies the remaining execution and review gates.

The report identity is `ff0c76ede90d6a35e75586c02d235eac32c46eeb44ebfed1f4b9687f84761f72`. Unfinished prerequisite roles are paired_population_and_confirmation. Owner review and acceptance remain pending.

## 1. Research question and explicit transmission role

The question is what one certified monotone kinematic transmission changes across planning, velocity generation and tracking, static force, and continuous flow when the robot, physical task, mount, normalized actuator domain, and declared numerical policy are fixed for each comparison. Each claim carries its own metric, bank, policy, denominator, uncertainty, confirmation status, and limitations.

## 2. Physical model, coordinates, mounts, and normalized inputs

The accepted scope is a mounted planar 2R robot. For mechanism arm $m$, actuator coordinates $u\in U$ map through the certified branch $q=g_m(u)$ into the shared physical joint coordinates $Q$, and the same forward kinematics gives $x=f(q)$ in task space $X$. The three retained arms are the four-bar, span-matched gearbox, and identity-on-shared-Q control. The unit rate and effort boxes normalize the kinematic comparisons.

## 3. Design and fairness controls

Shared physical tasks define the primary estimands. Capability-normalized tracking defines a separate mode. Each comparison retains its task bank, cohort, policy, and units. Conditional finite-valued comparisons appear beside unconditional attempts, failures, and missingness. The example catalog uses the declared deterministic selection rules. In the retained summary-row v1 compatibility schema, `eligible` equals the defined contrast count; the tables therefore show defined over attempted and do not reinterpret `eligible` as the attempted denominator.

| Stage | Role | Evidence class | Completion | Claim eligibility | Root | Files digest |
| --- | --- | --- | --- | --- | --- | --- |
| historical | historical_context | historical_retained | historical | historical_context | `results/v3_review` | `none` |
| historical | historical_context | historical_retained | historical | historical_context | `results/v4_review/v4_0_kinematic_geometry_core` | `none` |
| historical | historical_context | historical_retained | historical | historical_context | `results/v4_review/v4_1_planar2r_geometry_atlas` | `none` |
| historical | historical_context | historical_retained | historical | historical_context | `results/v4_review/v4_2_span_controlled_geometry_atlas` | `none` |
| historical | historical_context | historical_retained | historical | historical_context | `results/v4_review/v4_2a_span_controlled_visual_audit` | `none` |
| historical | historical_context | historical_retained | historical | historical_context | `results/v4_review/v4_2b_span_controlled_corrective_closeout` | `none` |
| historical | historical_context | historical_retained | historical | historical_context | `results/v4_review/v4_2c_ompl_planner_portfolio` | `none` |
| historical | historical_context | historical_retained | historical | historical_context | `results/v4_review/v4_2c_r_frozen_data_report` | `none` |
| historical | historical_context | historical_retained | historical | historical_context | `results/v4_review/v4_2d_optimality_reference_report` | `none` |
| historical | historical_context | historical_retained | historical | historical_context | `results/v4_review/v4_3_intrinsic_static_wrench` | `none` |
| historical | historical_context | historical_retained | historical | historical_context | `results/v4_review/v4_3_intrinsic_static_wrench_corrective` | `none` |
| historical | historical_context | historical_retained | historical | historical_context | `results/v4_review/v4_3_intrinsic_static_wrench_followup` | `none` |
| historical | historical_context | historical_retained | historical | historical_context | `results/v4_review/v4_4_intrinsic_velocity_atlas` | `none` |
| historical | historical_context | historical_retained | historical | historical_context | `results/v4_review/v4_4_velocity_ik_smoke` | `none` |
| V4.4 | corrected_atlas | corrected_deterministic | verified_complete | deterministic_context | `results/v4_review/v4_4_velocity_atlas_corrective` | `308a8537810c606783ae1a82916ef80f8237f2e00b5ae2ed1aeb99ab51b9757f` |
| V4.4 | tracking_smoke | corrected_deterministic | verified_complete | validation_only | `results/v4_review/v4_4_velocity_tracking_smoke` | `452b7fc0f6c609d720683ee30dd13f1051d4cbd94980eb32353cc254e54905f2` |
| V4.4 | tracking_study | corrected_deterministic | verified_complete | deterministic_context | `results/v4_review/v4_4_velocity_tracking_study` | `b9ca85174109e5d9777e1356f8b138c3d4d255dc30fa0d7886dd7449a8487ec9` |
| V4.5 | flow_smoke | corrected_deterministic | verified_complete | validation_only | `results/v4_review/v4_5_potential_flow_smoke` | `df5644dc692717116db82bd5b7ed22b21ba71588d818dc8d7879305e53bcc027` |
| V4.5 | flow_study | corrected_deterministic | verified_complete | deterministic_context | `results/v4_review/v4_5_potential_flow` | `a7c322d4fdfc679260b9b788192851bea34a41be010c0a0b1c3891c0f6b436e9` |
| V4.6 | integrated_smoke | corrected_deterministic | verified_complete | validation_only | `results/v4_review/v4_6_integrated_application_smoke` | `fdfdcf400a6773415272ff991219af63013841ecec5dd71e393ee5a7e1edae88` |
| V4.6 | integrated_study | corrected_deterministic | verified_complete | deterministic_context | `results/v4_review/v4_6_integrated_application_study` | `7c61afc4a604fd3653e6cc414b524a059ce439caff1539eba72abc796458c179` |
| V4.7 | paired_population_and_confirmation | proposed_unavailable | incomplete_execution | none | `results/v4_review/v4_7_paired_population_corrective` | `none` |

## 4. Shared geometry and deterministic validation

Differentiation gives $J_g=\partial g_m/\partial u$, $J_f=\partial f/\partial q$, and the common composition $J_{xu}=J_fJ_g$. Tangents obey $\dot q=J_g\dot u$ and $\dot x=J_f\dot q=J_{xu}\dot u$. A task covector pulls back as $\tau_u=J_{xu}^{T}F_x=J_g^{T}J_f^{T}F_x$, preserving virtual power. The bounded reproduction command checks those identities on a real retained U→Q→X witness.

## 5. Planning and representation/solver limitations

Planning minimizes actuator travel $\int\|du/ds\|_2\,ds$ on the represented graph with exact physical goal attachment. Node expansions depend on the heuristic, graph discretization, and goal representation. The success denominator includes every attempted plan. Conditional cost comparisons use the common-success rows.

| Stage | Bank | Cohort | Policy | Metric | Estimate | Unit | Uncertainty | Coverage / paired outcomes | Disposition | Canonical record |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| V4.6 | application | deterministic | astar | Actuator travel relative to the shared Q diagonal | -0.23155402 | normalized_actuator_travel | none (none) | 1088/1088 defined; 0 missing; compatibility eligible 1088. Paired outcomes: both 1088; four-bar only 0; span-matched gearbox only 0; neither 0 | qualified | [record::6fc61492bddbd5e0a0ae7c88ab025ae0467d060275789ab8d404435f10b60ef2](<../v4_6_integrated_application_study/summaries/application.json>) |
| V4.6 | application | deterministic | dijkstra | Actuator travel relative to the shared Q diagonal | -0.23155402 | normalized_actuator_travel | none (none) | 1088/1088 defined; 0 missing; compatibility eligible 1088. Paired outcomes: both 1088; four-bar only 0; span-matched gearbox only 0; neither 0 | qualified | [record::084862a7c8ea7cc2d417850cf81f1184069408e651e1112f2bc7eaed2f65393d](<../v4_6_integrated_application_study/summaries/application.json>) |
| V4.6 | neutral | deterministic | astar | Actuator travel relative to the shared Q diagonal | -0.23063104 | normalized_actuator_travel | none (none) | 1088/1088 defined; 0 missing; compatibility eligible 1088. Paired outcomes: both 1088; four-bar only 0; span-matched gearbox only 0; neither 0 | qualified | [record::abdc330c4961781f3123d983356763de13cfc3da6e254e408861de4085067be4](<../v4_6_integrated_application_study/summaries/neutral.json>) |
| V4.6 | neutral | deterministic | dijkstra | Actuator travel relative to the shared Q diagonal | -0.23063104 | normalized_actuator_travel | none (none) | 1088/1088 defined; 0 missing; compatibility eligible 1088. Paired outcomes: both 1088; four-bar only 0; span-matched gearbox only 0; neither 0 | qualified | [record::2bc7c3faafdc7585ea6fb5fe9cd31eedb6cbf9b5096033bdc92082871129c341](<../v4_6_integrated_application_study/summaries/neutral.json>) |

## 6. Velocity/IK and tracking

Velocity capability is the pushforward of the normalized actuator-rate box through $J_{xu}$. Inverse demand also depends on the named IK policy, damping, and reference scaling. Tracking tables keep raw requested demand visible beside realized error and retain common-physical and capability-normalized modes as different estimands.

| Stage | Bank | Cohort | Policy | Metric | Estimate | Unit | Uncertainty | Coverage / paired outcomes | Disposition | Canonical record |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| V4.4 | capability_normalized | deterministic | registered_primary_policy_matrix | Full-duration tracking outcomes | 0.74248366 | fraction | none (none) | 18360/18360 defined; 0 missing; compatibility eligible 18360. Declared base attempts | qualified | [record::d84e5793252c4ad5ddf9b16a31e9eeb8ef2a1eddf9a99d04834b4fcb4412089a](<../v4_4_velocity_tracking_study/aggregate.json>) |
| V4.4 | common_physical | deterministic | registered_primary_policy_matrix | Full-duration tracking outcomes | 0.61089325 | fraction | none (none) | 18360/18360 defined; 0 missing; compatibility eligible 18360. Declared base attempts | qualified | [record::9e6a591e44c78e69d4c41d52795ea14dbaf82160123a5c7cad4d492bfea5fa7a](<../v4_4_velocity_tracking_study/aggregate.json>) |
| V4.6 | application | deterministic | dls_0_05_uniform_scale | Cartesian tracking RMS relative to robot reach | -0.00033448762 | normalized_cartesian_rms_error | none (none) | 1088/1088 defined; 0 missing; compatibility eligible 1088. Paired outcomes: both 1088; four-bar only 0; span-matched gearbox only 0; neither 0 | qualified | [record::c626fb99e0d72f63744547f433c9235947b147fbadd6c0e6aa4977533b658576](<../v4_6_integrated_application_study/summaries/application.json>) |
| V4.6 | neutral | deterministic | dls_0_05_uniform_scale | Cartesian tracking RMS relative to robot reach | -0.0002742269 | normalized_cartesian_rms_error | none (none) | 961/1088 defined; 0 missing; compatibility eligible 961. Paired outcomes: both 961; four-bar only 0; span-matched gearbox only 8; neither 119 | qualified | [record::6a50b341a35bbccef28fe34bbbd2edb7b896439039303f5535767da3289bccd7](<../v4_6_integrated_application_study/summaries/neutral.json>) |

## 7. Static force, rank attribution, and numerical diagnostics

Static force uses the covector pullback under the declared unit actuator-effort box $|J_{xu}^{T}F_x|\leq\tau_{\max}$. Finite capacity, bounded zero, unbounded capacity, and unavailable directions have separate statuses. Conditional force estimates use pairs with finite directional capacities in both arms. The paired outcome categories separately report whether the unit physical task demand is feasible; demand infeasibility does not erase a finite capacity contrast. The rank readout attributes numerical loss to the transmission, the task kinematics, and their composition.

| Stage | Bank | Cohort | Policy | Metric | Estimate | Unit | Uncertainty | Coverage / paired outcomes | Disposition | Canonical record |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| V4.6 | application | deterministic | unit_task_direction | Log directional force-capacity ratio | -0.29833254 | log_capacity_ratio | none (none) | 1088/1088 defined; 0 missing; compatibility eligible 1088. Paired outcomes: both 321; four-bar only 0; span-matched gearbox only 676; neither 91 | qualified | [record::34100849a3d2de25007b3088c68299de74f9e4e0032364241b0b8c0de7ef548b](<../v4_6_integrated_application_study/summaries/application.json>) |
| V4.6 | neutral | deterministic | unit_task_direction | Log directional force-capacity ratio | -0.28533456 | log_capacity_ratio | none (none) | 1088/1088 defined; 0 missing; compatibility eligible 1088. Paired outcomes: both 707; four-bar only 0; span-matched gearbox only 282; neither 99 | qualified | [record::f5553f81d17e55fb1da1aebcf1755c1e706426ca89d5c79bacaeed96b8d077ba](<../v4_6_integrated_application_study/summaries/neutral.json>) |

## 8. Continuous flow and coordinate controls

For joint gradient $h=\nabla_Q\Phi$, actuator descent induces $\dot q=-kJ_gW_u^{-1}J_g^Th$. Q-coordinate descent uses $\dot q=-kh$, which the covariant actuator control reproduces at the differential level on regular branches. The selected U-Euclidean mean is conditional on both arms converging under the unscaled policy; it is reported in normalized policy time over the fixed horizon 20 and is not a percentage speedup. The fixed primary denominator holds the named policies and timesteps. Fixed and adaptive refinements diagnose numerical behavior. Timeout, stall, boundary exit, inverse failure, and nonfinite integration have their own terminal codes.

| Stage | Bank | Cohort | Policy | Metric | Estimate | Unit | Uncertainty | Coverage / paired outcomes | Disposition | Canonical record |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| V4.5 | retained_nine_start | deterministic | q_euclidean_and_u_covariant_q_control | Q and covariant U terminal status agreement | 1 | fraction | none (none) | 1122/1122 defined; 0 missing; compatibility eligible 1122. Fixed coordinate-control pairs | qualified | [record::7b6032768e6c767db8593c728087224b152e9eb2ff9f236f7e1d380e9054e546](<../v4_5_potential_flow/aggregate.json>) |
| V4.6 | application | deterministic | q_euclidean | Flow convergence time relative to the horizon | 0 | normalized_policy_time | none (none) | 34/1088 defined; 0 missing; compatibility eligible 34. Paired outcomes: both 34; four-bar only 0; span-matched gearbox only 0; neither 1054 | qualified | [record::96f6aacc504df08adb49b4171f3e2393f5c59dbef2ecfcc12bbf12225c9ad6f1](<../v4_6_integrated_application_study/summaries/application.json>) |
| V4.6 | application | deterministic | u_covariant_q_control | Flow convergence time relative to the horizon | 7.3529412e-05 | normalized_policy_time | none (none) | 34/1088 defined; 0 missing; compatibility eligible 34. Paired outcomes: both 34; four-bar only 0; span-matched gearbox only 0; neither 1054 | qualified | [record::eb71b830a1674d697435ee99acaa9a80cad91fcd2b6155f55a1cdaf4552e72ce](<../v4_6_integrated_application_study/summaries/application.json>) |
| V4.6 | application | deterministic | u_euclidean | Flow convergence time relative to the horizon | -0.34315385 | normalized_policy_time | none (none) | 13/1088 defined; 0 missing; compatibility eligible 13. Paired outcomes: both 13; four-bar only 29; span-matched gearbox only 4; neither 1042 | qualified | [record::a927514e9417774bbada5be2a3c799208afa7512d5e670e8d084a663d480787c](<../v4_6_integrated_application_study/summaries/application.json>) |
| V4.6 | neutral | deterministic | q_euclidean | Flow convergence time relative to the horizon | 0 | normalized_policy_time | none (none) | 51/1088 defined; 0 missing; compatibility eligible 51. Paired outcomes: both 51; four-bar only 0; span-matched gearbox only 0; neither 1037 | qualified | [record::8fcea3dc398173370549fdd9659cc26ec27dc18451a84c36aba0a75c0de8793b](<../v4_6_integrated_application_study/summaries/neutral.json>) |
| V4.6 | neutral | deterministic | u_covariant_q_control | Flow convergence time relative to the horizon | 0.00044117647 | normalized_policy_time | none (none) | 51/1088 defined; 0 missing; compatibility eligible 51. Paired outcomes: both 51; four-bar only 0; span-matched gearbox only 0; neither 1037 | qualified | [record::e492aeb970677cea0ddf5891fbaadec2ac6edb8fd718ac10a41c968ae264e598](<../v4_6_integrated_application_study/summaries/neutral.json>) |
| V4.6 | neutral | deterministic | u_euclidean | Flow convergence time relative to the horizon | -0.4585 | normalized_policy_time | none (none) | 1/1088 defined; 0 missing; compatibility eligible 1. Paired outcomes: both 1; four-bar only 19; span-matched gearbox only 4; neither 1064 | qualified | [record::0f0a7e788ce3188fa5d719d2f9905dfc6d2455f4e4508ff3ae4fb624b0ad1119](<../v4_6_integrated_application_study/summaries/neutral.json>) |

## 9. Neutral/application-conditioned comparisons

The neutral and application-conditioned banks define separate estimands. The claim ledger records the available task-dependence claims with their exact wording and numerical fields.

| Claim ID | Family | Retained claim text | Estimate | Uncertainty | Confirmation | Disposition | Limitations |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `v4_8_flow_effect_019c26e2414168a5` | flow_effect | The neutral corpus estimate for four-bar convergence time minus gearbox convergence time under q_euclidean is 0. | 0 | none: None | not_applicable | qualified | The estimate applies to the declared tasks and planar geometry. · Continuous quantities retain their paired eligibility denominator. |
| `v4_8_flow_effect_0c462405f836f8db` | flow_effect | The neutral corpus estimate for four-bar convergence time minus gearbox convergence time under u_covariant_q_control is 0.000441176. | 0.00044117647 | none: None | not_applicable | qualified | The estimate applies to the declared tasks and planar geometry. · Continuous quantities retain their paired eligibility denominator. |
| `v4_8_flow_effect_236f3cce5a9ae7c5` | flow_effect | The application corpus estimate for four-bar convergence time minus gearbox convergence time under q_euclidean is 0. | 0 | none: None | not_applicable | qualified | The estimate applies to the declared tasks and planar geometry. · Continuous quantities retain their paired eligibility denominator. |
| `v4_8_flow_effect_2498cc06085c67cf` | flow_effect | The application corpus estimate for four-bar convergence time minus gearbox convergence time under u_covariant_q_control is 7.35294e-05. | 7.3529412e-05 | none: None | not_applicable | qualified | The estimate applies to the declared tasks and planar geometry. · Continuous quantities retain their paired eligibility denominator. |
| `v4_8_flow_effect_3bdb544b45f0c56f` | flow_effect | The application corpus estimate for four-bar convergence time minus gearbox convergence time under u_euclidean is -0.343154. | -0.34315385 | none: None | not_applicable | qualified | The estimate applies to the declared tasks and planar geometry. · Continuous quantities retain their paired eligibility denominator. |
| `v4_8_flow_effect_7e1b12a38e18ca8c` | flow_effect | The neutral corpus estimate for four-bar convergence time minus gearbox convergence time under u_euclidean is -0.4585. | -0.4585 | none: None | not_applicable | qualified | The estimate applies to the declared tasks and planar geometry. · Continuous quantities retain their paired eligibility denominator. |
| `v4_8_force_effect_9df1c061f3b5b788` | force_effect | The neutral corpus estimate for log(four-bar capacity / gearbox capacity) under unit_task_direction is -0.285335. | -0.28533456 | none: None | not_applicable | qualified | The estimate applies to the declared tasks and planar geometry. · Continuous quantities retain their paired eligibility denominator. |
| `v4_8_force_effect_c51c092092d688c3` | force_effect | The application corpus estimate for log(four-bar capacity / gearbox capacity) under unit_task_direction is -0.298333. | -0.29833254 | none: None | not_applicable | qualified | The estimate applies to the declared tasks and planar geometry. · Continuous quantities retain their paired eligibility denominator. |
| `v4_8_planning_effect_2a16cc5607c9fdc5` | planning_effect | The neutral corpus estimate for four-bar actuator travel minus matched gearbox travel under astar is -0.230631. | -0.23063104 | none: None | not_applicable | qualified | The estimate applies to the declared tasks and planar geometry. · Continuous quantities retain their paired eligibility denominator. |
| `v4_8_planning_effect_91df10383ae6def4` | planning_effect | The application corpus estimate for four-bar actuator travel minus matched gearbox travel under dijkstra is -0.231554. | -0.23155402 | none: None | not_applicable | qualified | The estimate applies to the declared tasks and planar geometry. · Continuous quantities retain their paired eligibility denominator. |
| `v4_8_planning_effect_c92ec75acd440265` | planning_effect | The neutral corpus estimate for four-bar actuator travel minus matched gearbox travel under dijkstra is -0.230631. | -0.23063104 | none: None | not_applicable | qualified | The estimate applies to the declared tasks and planar geometry. · Continuous quantities retain their paired eligibility denominator. |
| `v4_8_planning_effect_d2ba33f3ce9ee13e` | planning_effect | The application corpus estimate for four-bar actuator travel minus matched gearbox travel under astar is -0.231554. | -0.23155402 | none: None | not_applicable | qualified | The estimate applies to the declared tasks and planar geometry. · Continuous quantities retain their paired eligibility denominator. |
| `v4_8_task_dependence_1677b7bb7c1ddff6` | task_dependence | For four-bar actuator travel minus matched gearbox travel under dijkstra, the neutral estimate is -0.230631 and the application estimate is -0.231554. | -0.23063104 | none: None | not_applicable | qualified | The two finite task banks retain their frozen weights. · The displayed difference has no separate interval. |
| `v4_8_task_dependence_32a06d59f488be50` | task_dependence | For four-bar actuator travel minus matched gearbox travel under astar, the neutral estimate is -0.230631 and the application estimate is -0.231554. | -0.23063104 | none: None | not_applicable | qualified | The two finite task banks retain their frozen weights. · The displayed difference has no separate interval. |
| `v4_8_task_dependence_3ca5b9cfb5bf12ac` | task_dependence | For four-bar convergence time minus gearbox convergence time under u_covariant_q_control, the neutral estimate is 0.000441176 and the application estimate is 7.35294e-05. | 0.00044117647 | none: None | not_applicable | qualified | The two finite task banks retain their frozen weights. · The displayed difference has no separate interval. |
| `v4_8_task_dependence_586b4811727b56b5` | task_dependence | For log(four-bar capacity / gearbox capacity) under unit_task_direction, the neutral estimate is -0.285335 and the application estimate is -0.298333. | -0.28533456 | none: None | not_applicable | qualified | The two finite task banks retain their frozen weights. · The displayed difference has no separate interval. |
| `v4_8_task_dependence_6b73f8c808f7c682` | task_dependence | For four-bar convergence time minus gearbox convergence time under u_euclidean, the neutral estimate is -0.4585 and the application estimate is -0.343154. | -0.4585 | none: None | not_applicable | qualified | The two finite task banks retain their frozen weights. · The displayed difference has no separate interval. |
| `v4_8_task_dependence_7e46023521b15b9c` | task_dependence | For four-bar Cartesian RMS minus matched gearbox Cartesian RMS under dls_0_05_uniform_scale, the neutral estimate is -0.000274227 and the application estimate is -0.000334488. | -0.0002742269 | none: None | not_applicable | qualified | The two finite task banks retain their frozen weights. · The displayed difference has no separate interval. |
| `v4_8_task_dependence_add981ca7b838ca7` | task_dependence | For four-bar convergence time minus gearbox convergence time under q_euclidean, the neutral estimate is 0 and the application estimate is 0. | 0 | none: None | not_applicable | qualified | The two finite task banks retain their frozen weights. · The displayed difference has no separate interval. |
| `v4_8_tracking_effect_23fec4e91b3461f5` | tracking_effect | The application corpus estimate for four-bar Cartesian RMS minus matched gearbox Cartesian RMS under dls_0_05_uniform_scale is -0.000334488. | -0.00033448762 | none: None | not_applicable | qualified | The estimate applies to the declared tasks and planar geometry. · Continuous quantities retain their paired eligibility denominator. |
| `v4_8_tracking_effect_b9faf3255a5bd9d8` | tracking_effect | The neutral corpus estimate for four-bar Cartesian RMS minus matched gearbox Cartesian RMS under dls_0_05_uniform_scale is -0.000274227. | -0.0002742269 | none: None | not_applicable | qualified | The estimate applies to the declared tasks and planar geometry. · Continuous quantities retain their paired eligibility denominator. |
| `v4_8_tradeoff_1fb755aa9087a5b8` | tradeoff | For the deterministic neutral tasks, the separate tracking_rms_error and flow_convergence_time estimates are -0.000274227 and -0.4585. | -0.0002742269 | none: None | not_applicable | qualified | Each estimate retains its own eligible denominator. · The paired plot reports joint availability. |
| `v4_8_tradeoff_21d37fa0a0407132` | tradeoff | For the deterministic neutral tasks, the separate planning_actuator_travel and directional_force_log_ratio estimates are -0.230631 and -0.285335. | -0.23063104 | none: None | not_applicable | qualified | Each estimate retains its own eligible denominator. · The paired plot reports joint availability. |
| `v4_8_tradeoff_36b1203d5cb88ed7` | tradeoff | For the deterministic application tasks, the separate planning_actuator_travel and directional_force_log_ratio estimates are -0.231554 and -0.298333. | -0.23155402 | none: None | not_applicable | qualified | Each estimate retains its own eligible denominator. · The paired plot reports joint availability. |
| `v4_8_tradeoff_61992f061fe907e0` | tradeoff | For the deterministic application tasks, the separate planning_actuator_travel and tracking_rms_error estimates are -0.231554 and -0.000334488. | -0.23155402 | none: None | not_applicable | qualified | Each estimate retains its own eligible denominator. · The paired plot reports joint availability. |
| `v4_8_tradeoff_81888023e47fa6e8` | tradeoff | For the deterministic application tasks, the separate tracking_rms_error and flow_convergence_time estimates are -0.000334488 and -0.343154. | -0.00033448762 | none: None | not_applicable | qualified | Each estimate retains its own eligible denominator. · The paired plot reports joint availability. |
| `v4_8_tradeoff_c623c75ea970395a` | tradeoff | For the deterministic neutral tasks, the separate planning_actuator_travel and tracking_rms_error estimates are -0.230631 and -0.000274227. | -0.23063104 | none: None | not_applicable | qualified | Each estimate retains its own eligible denominator. · The paired plot reports joint availability. |

## 10. Population, uncertainty, failures, and independent confirmation

Population estimates retain equal-weight geometry strata, pair/task denominators, typed failures, and their declared bootstrap or deterministic uncertainty. Heldout confirmation applies the fixed production descriptor model. The production confidence interval uses the production cohort. Undefined predictions and actuals retain their statuses.

Independent heldout descriptor confirmation evidence is pending.

### Heldout numerical refinement

Heldout numerical refinement evidence is pending.

## 11. Cross-column findings and tradeoffs

Cross-column panels join the same bank, task, case, and arm. The denominator matrix below reports joint definition, asymmetric definition, and neither-defined cases for every plotted metric pair. Each physical axis carries its units and favorable direction. A dominance claim requires matched tasks and policies with defined metrics.

| Bank | Arm | Comparison | Attempted | Jointly defined | Asymmetric | Neither | Typed status counts |
| --- | --- | --- | --- | --- | --- | --- | --- |
| application | fourbar | directional_velocity_and_force | 1088 | 1088 | 0 | 0 | `{"defined/finite": 1088}` |
| application | fourbar | tracking_error_and_flow_time | 1088 | 42 | 1046 | 0 | `{"ok/domain_boundary_exit": 127, "ok/stalled": 122, "ok/success": 42, "ok/timeout": 797}` |
| application | fourbar | tracking_error_and_flow_travel | 1088 | 42 | 1046 | 0 | `{"ok/domain_boundary_exit": 127, "ok/stalled": 122, "ok/success": 42, "ok/timeout": 797}` |
| application | fourbar | travel_and_force | 1088 | 1088 | 0 | 0 | `{"success/finite": 1088}` |
| application | fourbar | travel_and_tracking_demand | 1088 | 1088 | 0 | 0 | `{"success/ok": 1088}` |
| application | fourbar | travel_and_tracking_error | 1088 | 1088 | 0 | 0 | `{"success/ok": 1088}` |
| application | identity_on_shared_q | directional_velocity_and_force | 1088 | 1088 | 0 | 0 | `{"defined/finite": 1088}` |
| application | identity_on_shared_q | tracking_error_and_flow_time | 1088 | 34 | 1054 | 0 | `{"ok/domain_boundary_exit": 119, "ok/stalled": 153, "ok/success": 34, "ok/timeout": 782}` |
| application | identity_on_shared_q | tracking_error_and_flow_travel | 1088 | 34 | 1054 | 0 | `{"ok/domain_boundary_exit": 119, "ok/stalled": 153, "ok/success": 34, "ok/timeout": 782}` |
| application | identity_on_shared_q | travel_and_force | 1088 | 1088 | 0 | 0 | `{"success/finite": 1088}` |
| application | identity_on_shared_q | travel_and_tracking_demand | 1088 | 1088 | 0 | 0 | `{"success/ok": 1088}` |
| application | identity_on_shared_q | travel_and_tracking_error | 1088 | 1088 | 0 | 0 | `{"success/ok": 1088}` |
| application | span_matched_gearbox | directional_velocity_and_force | 1088 | 1088 | 0 | 0 | `{"defined/finite": 1088}` |
| application | span_matched_gearbox | tracking_error_and_flow_time | 1088 | 17 | 1071 | 0 | `{"ok/domain_boundary_exit": 121, "ok/stalled": 23, "ok/success": 17, "ok/timeout": 927}` |
| application | span_matched_gearbox | tracking_error_and_flow_travel | 1088 | 17 | 1071 | 0 | `{"ok/domain_boundary_exit": 121, "ok/stalled": 23, "ok/success": 17, "ok/timeout": 927}` |
| application | span_matched_gearbox | travel_and_force | 1088 | 1088 | 0 | 0 | `{"success/finite": 1088}` |
| application | span_matched_gearbox | travel_and_tracking_demand | 1088 | 1088 | 0 | 0 | `{"success/ok": 1088}` |
| application | span_matched_gearbox | travel_and_tracking_error | 1088 | 1088 | 0 | 0 | `{"success/ok": 1088}` |
| neutral | fourbar | directional_velocity_and_force | 1088 | 1088 | 0 | 0 | `{"defined/finite": 1088}` |
| neutral | fourbar | tracking_error_and_flow_time | 1088 | 17 | 947 | 124 | `{"domain_boundary_exit/domain_boundary_exit": 79, "domain_boundary_exit/stalled": 1, "domain_boundary_exit/success": 3, "domain_boundary_exit/timeout": 44, "ok/domain_boundary_exit": 183, "ok/stalled": 74, "ok/success": 17, "ok/timeout": 687}` |
| neutral | fourbar | tracking_error_and_flow_travel | 1088 | 17 | 947 | 124 | `{"domain_boundary_exit/domain_boundary_exit": 79, "domain_boundary_exit/stalled": 1, "domain_boundary_exit/success": 3, "domain_boundary_exit/timeout": 44, "ok/domain_boundary_exit": 183, "ok/stalled": 74, "ok/success": 17, "ok/timeout": 687}` |
| neutral | fourbar | travel_and_force | 1088 | 1088 | 0 | 0 | `{"success/finite": 1088}` |
| neutral | fourbar | travel_and_tracking_demand | 1088 | 961 | 127 | 0 | `{"success/domain_boundary_exit": 127, "success/ok": 961}` |
| neutral | fourbar | travel_and_tracking_error | 1088 | 961 | 127 | 0 | `{"success/domain_boundary_exit": 127, "success/ok": 961}` |
| neutral | identity_on_shared_q | directional_velocity_and_force | 1088 | 1088 | 0 | 0 | `{"defined/finite": 1088}` |
| neutral | identity_on_shared_q | tracking_error_and_flow_time | 1088 | 34 | 935 | 119 | `{"domain_boundary_exit/domain_boundary_exit": 85, "domain_boundary_exit/success": 17, "domain_boundary_exit/timeout": 34, "ok/domain_boundary_exit": 187, "ok/stalled": 68, "ok/success": 34, "ok/timeout": 663}` |
| neutral | identity_on_shared_q | tracking_error_and_flow_travel | 1088 | 34 | 935 | 119 | `{"domain_boundary_exit/domain_boundary_exit": 85, "domain_boundary_exit/success": 17, "domain_boundary_exit/timeout": 34, "ok/domain_boundary_exit": 187, "ok/stalled": 68, "ok/success": 34, "ok/timeout": 663}` |
| neutral | identity_on_shared_q | travel_and_force | 1088 | 1088 | 0 | 0 | `{"success/finite": 1088}` |
| neutral | identity_on_shared_q | travel_and_tracking_demand | 1088 | 952 | 136 | 0 | `{"success/domain_boundary_exit": 136, "success/ok": 952}` |
| neutral | identity_on_shared_q | travel_and_tracking_error | 1088 | 952 | 136 | 0 | `{"success/domain_boundary_exit": 136, "success/ok": 952}` |
| neutral | span_matched_gearbox | directional_velocity_and_force | 1088 | 1088 | 0 | 0 | `{"defined/finite": 1088}` |
| neutral | span_matched_gearbox | tracking_error_and_flow_time | 1088 | 4 | 966 | 118 | `{"domain_boundary_exit/domain_boundary_exit": 81, "domain_boundary_exit/success": 1, "domain_boundary_exit/timeout": 37, "ok/domain_boundary_exit": 188, "ok/stalled": 14, "ok/success": 4, "ok/timeout": 763}` |
| neutral | span_matched_gearbox | tracking_error_and_flow_travel | 1088 | 4 | 966 | 118 | `{"domain_boundary_exit/domain_boundary_exit": 81, "domain_boundary_exit/success": 1, "domain_boundary_exit/timeout": 37, "ok/domain_boundary_exit": 188, "ok/stalled": 14, "ok/success": 4, "ok/timeout": 763}` |
| neutral | span_matched_gearbox | travel_and_force | 1088 | 1088 | 0 | 0 | `{"success/finite": 1088}` |
| neutral | span_matched_gearbox | travel_and_tracking_demand | 1088 | 969 | 119 | 0 | `{"success/domain_boundary_exit": 119, "success/ok": 969}` |
| neutral | span_matched_gearbox | travel_and_tracking_error | 1088 | 969 | 119 | 0 | `{"success/domain_boundary_exit": 119, "success/ok": 969}` |

## 12. Limitations, negative results, evidence needed next, and extension decision

Scope is limited to planar 2R geometry, certified monotone branches, fixed physical task banks, normalized rate/effort budgets, and named numerical policies. Obstacle interactions, dynamics, actuator energetics, manufacturing tolerance, hardware, spatial motion, and redundancy are outside that scope. The tables retain null, mixed, contradicted, coverage-limited, and resolution-sensitive outcomes.

**Defer every dimensional extension.** The present package is `incomplete_execution`. The remaining execution and review gates take priority.

Spatial geometry supports 3D tasks and mounts. Obstacles introduce collision-aware planning. Energy and torque-time analysis require dynamics and actuator models. Hardware studies can test calibration drift, backlash, compliance, and noise.

## 13. Reproduction commands and source/evidence identities

The fast validation checks a bounded witness. Resume is append-only and acts only on the registered incomplete campaign after its retained identity and completed-shard hashes are checked. Derived rendering writes only to a fresh disjoint root.

```text
python scripts/reproduce_v4_8.py validate --output /ABSOLUTE/FRESH/DISJOINT/validation
python scripts/reproduce_v4_8.py verify-validation --root /ABSOLUTE/validation
python scripts/reproduce_v4_8.py verify-evidence --campaign v4.4-study
python scripts/reproduce_v4_8.py verify-evidence --campaign v4.5-study
python scripts/reproduce_v4_8.py verify-evidence --campaign v4.6-study
python scripts/reproduce_v4_8.py verify-evidence --campaign v4.7-population
python scripts/reproduce_v4_8.py inspect-resume --campaign <explicit-selector>
python scripts/reproduce_v4_8.py resume --campaign <same-explicit-selector>
python scripts/generate_v4_8_trade_space_closeout.py --verify
python scripts/generate_v4_8_trade_space_closeout.py --verify-partial --output /ABSOLUTE/PARTIAL
python scripts/reproduce_v4_8.py render --output /ABSOLUTE/FRESH/DISJOINT/report
```

The inventory SHA-256 is `9e4d1279d817e5f0ccc3e86987a00107053e41d90c6da69f94b82cf974d2ad8d`. The ledger SHA-256 is `81e04e1a1f72e8654cf7c704ef7b26bfae6a3441a69d670ccfd278bc87c67bd4`. The readout SHA-256 is `7d70eafb240fea2744423fdba7f8e15db8ab81ade8b79834c6fae1fce85a744b`. The frozen progress revision is `8bab6b2f5c0a543550dae9c1de5f8e999d466e0f`. Full raw rows, machine-readable tables, manifests, environments, verification logs, and canonical inspectors remain linked through the inventory and source records above.
