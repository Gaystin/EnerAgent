from eneragent.web.snapshot import _build_empty_snapshot


def test_empty_snapshot_keeps_dashboard_contract() -> None:
    snapshot = _build_empty_snapshot({"num_workflows": 2}, status="starting")
    assert snapshot["status"] == "starting"
    assert snapshot["config"]["num_workflows"] == 2
    assert set(snapshot["workflows"]) == {"workflow_1", "workflow_2"}
