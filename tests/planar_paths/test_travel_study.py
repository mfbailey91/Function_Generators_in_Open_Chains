from inequality_mechanisms.experiments.planar_paths.travel_study import verify_terminal


def test_terminal_replay_checks_signed_effort_and_direction() -> None:
    goal = {
        "q": [0.2, 0.5],
        "u": [0.6, 1.0],
        "x": [1.5, 0.8],
        "direction": [0.0, 1.0],
        "signed_effort": [-0.5, 0.25],
        "peak_effort": 0.5,
        "capacity": {"status": "finite", "value": 2.0},
        "whole_set_status": "regular",
    }
    archived = {
        **goal,
        "directional_capacity": goal["capacity"],
        "unit_force_actuator_effort": goal["signed_effort"],
        "unit_force_peak_effort_utilization": goal["peak_effort"],
    }
    result = {"status": "success", "goal": goal}
    assert verify_terminal(result, archived)["status"] == "matched"
    opposite = {**goal, "signed_effort": [0.5, -0.25]}
    assert verify_terminal({**result, "goal": opposite}, archived)["status"] == (
        "terminal_mismatch"
    )
    assert verify_terminal(result, None)["status"] == "missing_provenance"


def test_terminal_replay_uses_inherited_combined_tolerance() -> None:
    goal = {
        "q": [0.0, 0.5],
        "u": [0.0, 1.0],
        "x": [1.0, 0.5],
        "direction": [0.0, 1.0],
        "signed_effort": [0.125, 0.04],
        "peak_effort": 0.125,
        "capacity": {"status": "finite", "value": 8.0 + 9e-9},
        "whole_set_status": "regular",
    }
    archived = {
        **goal,
        "directional_capacity": {"status": "finite", "value": 8.0},
        "unit_force_actuator_effort": goal["signed_effort"],
        "unit_force_peak_effort_utilization": goal["peak_effort"],
    }
    assert verify_terminal({"status": "success", "goal": goal}, archived)["status"] == (
        "matched"
    )
    goal["capacity"] = {"status": "finite", "value": 8.0 + 11e-9}
    assert verify_terminal({"status": "success", "goal": goal}, archived)["status"] == (
        "terminal_mismatch"
    )
