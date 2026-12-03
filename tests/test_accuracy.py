from traftrac.accuracy import evaluate


def test_group_and_return_errors_cannot_cancel():
    def event(t, d, door="main"):
        return {"seconds": t, "door": door, "direction": d}

    truth = [event(1, "in"), event(1, "in"), event(5, "out")]
    result = evaluate(truth, [event(1.2, "in")])
    assert result["missed"] == {"in": 1, "out": 1}
    assert result["final_drift"] == 0
    assert result["max_absolute_occupancy_error"] == 2
    wrong = evaluate(truth, [event(1, "in", "side")])
    assert wrong["extra"]["in"] == 1
    assert wrong["missed"]["in"] == 2
