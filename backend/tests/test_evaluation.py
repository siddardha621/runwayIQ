import numpy as np

from backend.ml.evaluation import EvaluationEngine


def test_evaluate_forecasting_metrics():
    y_true = np.array([100.0, 200.0, 0.0, 400.0])
    y_pred = np.array([110.0, 190.0, 10.0, 400.0])
    lower = np.array([90.0, 180.0, 0.0, 380.0])
    upper = np.array([120.0, 210.0, 20.0, 420.0])

    metrics = EvaluationEngine.evaluate_forecasting(y_true, y_pred, lower, upper)

    assert metrics["mae"] == 7.5
    assert metrics["rmse"] == 8.66
    # Non-zero true values: |100-110|/100=10%, |200-190|/200=5%, |400-400|/400=0% -> mean 5.0%
    assert metrics["mape_pct"] == 5.0
    assert metrics["picp_coverage_pct"] == 100.0
    assert metrics["mean_interval_width"] == 30.0


def test_evaluate_anomaly_detection_metrics():
    injected = [
        {"type": "REVENUE_DROP", "ground_truth_label": "TRUE_ANOMALY"},
        {"type": "REFUND_SPIKE", "ground_truth_label": "TRUE_ANOMALY"},
        {"type": "NORMAL_NOISE", "ground_truth_label": "BENIGN"},
    ]
    detected = [
        {"type": "REVENUE_DROP"},
        {"type": "SETTLEMENT_DELAY"},
    ]

    metrics = EvaluationEngine.evaluate_anomaly_detection(injected, detected)

    assert metrics["true_positives"] == 1
    assert metrics["false_positives"] == 1
    assert metrics["false_negatives"] == 1
    assert metrics["precision"] == 0.5
    assert metrics["recall"] == 0.5
    assert metrics["f1_score"] == 0.5


def test_decision_benchmarks_structure_and_consistency():
    result = EvaluationEngine.evaluate_decision_engine_benchmarks()

    assert "benchmarks" in result
    assert "asymmetric_penalty_rationale" in result
    benchmarks = result["benchmarks"]
    assert len(benchmarks) == 4

    required_keys = {
        "name",
        "description",
        "accuracy_pct",
        "false_safe_rate_pct",
        "false_risk_rate_pct",
        "asymmetric_loss_penalty",
        "abstentions",
    }
    for b in benchmarks:
        assert required_keys.issubset(b.keys())
        total_pct = b["accuracy_pct"] + b["false_safe_rate_pct"] + b["false_risk_rate_pct"]
        assert abs(total_pct - 100.0) <= 0.2
        assert b["asymmetric_loss_penalty"] >= 0.0

    assert benchmarks[0]["abstentions"] == 0
    assert benchmarks[1]["abstentions"] == 0
    assert benchmarks[2]["abstentions"] == 0
    assert benchmarks[3]["abstentions"] == 4


def test_decision_benchmarks_reproducibility():
    first = EvaluationEngine.evaluate_decision_engine_benchmarks()
    second = EvaluationEngine.evaluate_decision_engine_benchmarks()

    assert first == second
