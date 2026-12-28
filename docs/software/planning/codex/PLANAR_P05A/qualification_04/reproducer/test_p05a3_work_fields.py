"""Small unsealed native observations with intentionally invalid work metadata.

Intended future contract. Existing negative cases fail on P05A.3. These
checks do not exercise supervisor receipts or attempt to bill any work.
"""

from copy import deepcopy

import pytest
from test_p05a2_graph import graphs as graphs


@pytest.mark.parametrize(
    ("field", "value"),
    [("control", None), ("attempted_relaxations", -1), ("declared_one_pass_work", {})],
)
def test_native_work_fields_are_consistent(graphs, field, value):
    observation = deepcopy(graphs.reference)
    row = observation["timed_results"][0]
    assert row["attempted_relaxations"] == 6530
    assert row["declared_one_pass_work"] == {
        "layer_states": 867,
        "move_arcs": 13056,
        "wait_arcs": 816,
    }
    if field == "control":
        assert len(graphs.bind(observation)) == 30
        return
    row[field] = value
    with pytest.raises(ValueError):
        graphs.bind(observation)
