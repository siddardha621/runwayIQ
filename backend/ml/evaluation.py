"""
Model & Decision Evaluation Engine.
Calculates forecasting metrics (MAE, RMSE, MAPE, PICP),
anomaly detection metrics (Precision, Recall, F1 against injected ground truth),
and decision engine quality with asymmetric financial loss weighting.
"""

from datetime import date, timedelta
from typing import Dict, List, Any
import numpy as np
import pandas as pd

from backend.core.config import settings
from backend.ml.forecasting import CashflowForecaster
from backend.ml.risk_model import DynamicBufferEngine


class EvaluationEngine:
    @staticmethod
    def evaluate_forecasting(y_true: np.ndarray, y_pred: np.ndarray, lower_bounds: np.ndarray, upper_bounds: np.ndarray) -> Dict[str, float]:
        """Calculates regression and prediction interval coverage metrics."""
        y_t = np.array(y_true, dtype=float)
        y_p = np.array(y_pred, dtype=float)
        lower = np.array(lower_bounds, dtype=float)
        upper = np.array(upper_bounds, dtype=float)

        errors = y_t - y_p
        mae = float(np.mean(np.abs(errors)))
        rmse = float(np.sqrt(np.mean(errors ** 2)))

        # Mask zero true values for MAPE
        non_zero = y_t > 0
        mape = float(np.mean(np.abs((y_t[non_zero] - y_p[non_zero]) / y_t[non_zero])) * 100) if np.sum(non_zero) > 0 else 0.0

        # Prediction Interval Coverage Probability (PICP)
        covered = (y_t >= lower) & (y_t <= upper)
        picp = float(np.mean(covered) * 100)

        # Mean Interval Width
        mean_width = float(np.mean(upper - lower))

        return {
            "mae": round(mae, 2),
            "rmse": round(rmse, 2),
            "mape_pct": round(mape, 2),
            "picp_coverage_pct": round(picp, 1),
            "mean_interval_width": round(mean_width, 2),
        }

    @staticmethod
    def evaluate_anomaly_detection(injected_events: List[Dict[str, Any]], detected_anomalies: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Evaluates Precision, Recall, and F1 against injected ground truth anomalies."""
        true_positives = 0
        false_positives = 0
        false_negatives = 0

        # Match detected anomalies with injected ground truths
        detected_types = {a["type"] for a in detected_anomalies}
        injected_types = {e["type"] for e in injected_events if e.get("ground_truth_label") == "TRUE_ANOMALY"}

        for dt in detected_types:
            if dt in injected_types:
                true_positives += 1
            else:
                false_positives += 1

        for it in injected_types:
            if it not in detected_types:
                false_negatives += 1

        precision = true_positives / max(1, (true_positives + false_positives))
        recall = true_positives / max(1, (true_positives + false_negatives))
        f1 = (2 * precision * recall) / max(0.001, (precision + recall))

        return {
            "true_positives": true_positives,
            "false_positives": false_positives,
            "false_negatives": false_negatives,
            "precision": round(precision, 3),
            "recall": round(recall, 3),
            "f1_score": round(f1, 3),
        }

    @staticmethod
    def _generate_stress_cases(n_cases: int = 50, seed: int = 42) -> List[Dict[str, Any]]:
        """Generates reproducible synthetic merchant commitment stress cases with simulated 30-day ground truth."""
        rng = np.random.default_rng(seed)
        ref_date = date(2026, 9, 2)
        cases: List[Dict[str, Any]] = []

        for idx in range(n_cases):
            is_low_history = idx < 4
            history_days = int(rng.integers(6, 13)) if is_low_history else int(rng.integers(30, 75))
            current_balance = float(round(rng.uniform(40000.0, 900000.0), -2))
            configured_floor = float(round(current_balance * 0.25, -2))

            base_inflow = current_balance * float(rng.uniform(0.03, 0.08))
            base_outflow = base_inflow * float(rng.uniform(0.75, 1.05))
            volatility = base_inflow * float(rng.uniform(0.12, 0.28))

            hist_dates = [ref_date - timedelta(days=history_days - i) for i in range(history_days)]
            hist_rows = []
            for d in hist_dates:
                seasonality = 1.15 if d.weekday() >= 5 else 0.95
                inflow = max(0.0, float(base_inflow * seasonality + rng.normal(0.0, volatility)))
                outflow = max(0.0, float(base_outflow + rng.normal(0.0, volatility * 0.6)))
                refund = max(0.0, inflow * float(rng.uniform(0.01, 0.05)))
                hist_rows.append({
                    "date": pd.Timestamp(d),
                    "inflows": round(inflow, 2),
                    "outflows": round(outflow, 2),
                    "net_flow": round(inflow - outflow, 2),
                    "refund_amount": round(refund, 2),
                })
            history_df = pd.DataFrame(hist_rows)

            n_obs = int(rng.integers(0, 3))
            upcoming_obligations = []
            ob_by_day: Dict[int, float] = {}
            for ob_idx in range(n_obs):
                due_offset = int(rng.integers(2, 13))
                ob_amt = float(round(current_balance * float(rng.uniform(0.08, 0.35)), -2))
                upcoming_obligations.append({
                    "obligation_id": f"bench_ob_{idx}_{ob_idx}",
                    "category": "SUPPLIER" if ob_idx == 0 else "TAX",
                    "amount": ob_amt,
                    "due_date": ref_date + timedelta(days=due_offset),
                    "priority": "MANDATORY",
                })
                ob_by_day[due_offset] = ob_by_day.get(due_offset, 0.0) + ob_amt

            commitment_amount = float(round(current_balance * float(rng.uniform(0.15, 0.75)), -2))

            # Simulate realized 30-day cash trajectory under independent future noise
            running_cash = current_balance
            min_realized_cash = current_balance
            for step in range(1, 31):
                f_date = ref_date + timedelta(days=step)
                seasonality = 1.15 if f_date.weekday() >= 5 else 0.95
                real_in = max(0.0, float(base_inflow * seasonality + rng.normal(0.0, volatility)))
                real_out = max(0.0, float(base_outflow + rng.normal(0.0, volatility * 0.6)))
                running_cash += real_in - real_out
                if step == 1:
                    running_cash -= commitment_amount
                if step in ob_by_day:
                    running_cash -= ob_by_day[step]
                min_realized_cash = min(min_realized_cash, running_cash)

            cases.append({
                "ref_date": ref_date,
                "history_df": history_df,
                "current_balance": current_balance,
                "configured_floor": configured_floor,
                "upcoming_obligations": upcoming_obligations,
                "commitment_amount": commitment_amount,
                "actual_safe": min_realized_cash >= configured_floor,
            })

        return cases

    @staticmethod
    def _score_strategy(
        name: str,
        description: str,
        predictions: List[str],
        ground_truths: List[bool],
    ) -> Dict[str, Any]:
        """Computes accuracy, false-safe/false-risk rates, and asymmetric financial loss."""
        abstentions = sum(1 for p in predictions if p == "ABSTAIN")
        evaluated = [(p, t) for p, t in zip(predictions, ground_truths) if p != "ABSTAIN"]
        n_eval = max(1, len(evaluated))

        correct = sum(1 for p, t in evaluated if (p == "SAFE") == t)
        false_safe = sum(1 for p, t in evaluated if p == "SAFE" and not t)
        false_risk = sum(1 for p, t in evaluated if p == "UNSAFE" and t)

        asymmetric_loss = round((false_safe * 10.0) + (false_risk * 1.0), 1)
        return {
            "name": name,
            "description": description,
            "accuracy_pct": round((correct / n_eval) * 100.0, 1),
            "false_safe_rate_pct": round((false_safe / n_eval) * 100.0, 1),
            "false_risk_rate_pct": round((false_risk / n_eval) * 100.0, 1),
            "asymmetric_loss_penalty": asymmetric_loss,
            "abstentions": abstentions,
        }

    @classmethod
    def evaluate_decision_engine_benchmarks(cls) -> Dict[str, Any]:
        """
        Compares Baseline 1, 2, 3 against Proposed System on a standardized suite
        of 50 simulated commitment stress cases.
        Asymmetric financial loss: False-Safe (approving a commitment that breaches floor) = 10x penalty;
        False-Risk (warning when safe) = 1x penalty.
        """
        cases = cls._generate_stress_cases(n_cases=50, seed=42)
        ground_truths = [c["actual_safe"] for c in cases]

        b1_preds, b2_preds, b3_preds, prop_preds = [], [], [], []
        for c in cases:
            bal = c["current_balance"]
            amt = c["commitment_amount"]
            floor = c["configured_floor"]
            df = c["history_df"]
            ref_date = c["ref_date"]
            commit_date = ref_date + timedelta(days=1)

            # Baseline 1: Static Balance Only
            b1_preds.append("SAFE" if bal >= amt else "UNSAFE")

            # Baseline 2: Historical Average Inflow Forecast (ignores obligations & uncertainty)
            mean_net = float(df["inflows"].mean() - df["outflows"].mean())
            b2_min = min(bal - amt + mean_net * step for step in range(1, 31))
            b2_preds.append("SAFE" if b2_min >= floor else "UNSAFE")

            # Baseline 3: Fixed Safety Buffer Rule (Static ₹1.5L)
            b3_preds.append("SAFE" if (bal - amt) >= 150000.0 else "UNSAFE")

            # Proposed System: Abstention Gate + Dynamic Buffer + ML Forecast + Uncertainty Interval
            if len(df) < settings.MIN_HISTORY_DAYS_FOR_DECISION:
                prop_preds.append("ABSTAIN")
            else:
                buf = DynamicBufferEngine.calculate_operating_buffer(
                    history_df=df,
                    upcoming_obligations=c["upcoming_obligations"],
                    configured_floor=floor,
                    ref_date=ref_date,
                    current_balance=bal,
                )["effective_buffer"]
                fc = CashflowForecaster().fit_and_forecast(
                    history_df=df,
                    horizon_days=30,
                    current_balance=bal,
                    start_date=ref_date,
                    confidence_level=0.85,
                )
                min_post_bal = min(
                    pt["predicted_balance"] - (amt if pt["date"] >= commit_date else 0.0)
                    for pt in fc["points"]
                )
                min_post_lower = min(
                    max(0.0, pt["lower_bound"] - (amt if pt["date"] >= commit_date else 0.0))
                    for pt in fc["points"]
                )
                is_safe = min_post_bal >= buf and min_post_lower >= buf
                prop_preds.append("SAFE" if is_safe else "UNSAFE")

        return {
            "benchmarks": [
                cls._score_strategy(
                    "Baseline 1: Static Balance Only (Current Balance >= Amount)",
                    "Checks if current cash balance exceeds proposed commitment. Completely blind to upcoming obligations and settlement lags.",
                    b1_preds,
                    ground_truths,
                ),
                cls._score_strategy(
                    "Baseline 2: Historical Average Inflow Forecast",
                    "Uses naive historical mean without calendar seasonality, obligation matching, or uncertainty intervals.",
                    b2_preds,
                    ground_truths,
                ),
                cls._score_strategy(
                    "Baseline 3: Fixed Safety Buffer Rule (Static ₹1.5L)",
                    "Fixed ₹1,50,000 threshold regardless of merchant scale, upcoming obligations, or volatility.",
                    b3_preds,
                    ground_truths,
                ),
                cls._score_strategy(
                    "Proposed System: Dynamic Buffer + ML Forecast + Uncertainty Engine",
                    "Behavior-driven dynamic buffer, 85% prediction intervals, mandatory obligation matching, and principled abstention.",
                    prop_preds,
                    ground_truths,
                ),
            ],
            "asymmetric_penalty_rationale": (
                "In merchant finance, a False-Safe verdict (approving a commitment that causes a bank dishonour, "
                "bounced payroll, or supplier freeze) is ~10x more costly to the merchant than a False-Caution verdict "
                "(which merely encourages temporary payment deferral)."
            ),
        }
