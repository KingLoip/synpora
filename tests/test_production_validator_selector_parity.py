"""Regression tests proving production and independent validator selectors stay aligned."""
import ast
import math
import statistics
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRODUCTION_SOURCE = (ROOT / "saas_api.py").read_text(encoding="utf-8")
VALIDATOR_SOURCE = (ROOT / "scripts" / "economic_validation.py").read_text(encoding="utf-8")


def function_node(source, name):
    tree = ast.parse(source)
    matches = [node for node in ast.walk(tree)
               if isinstance(node, ast.FunctionDef) and node.name == name]
    if len(matches) != 1:
        raise AssertionError(
            f"Expected exactly one definition for {name}, found {len(matches)}"
        )
    return matches[0]


def load_functions(source, names):
    nodes = [function_node(source, name) for name in names]
    namespace = {"math": math, "statistics": statistics}
    module = ast.Module(body=nodes, type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), "<selector-parity>", "exec"), namespace)
    return namespace


class ProductionValidatorSelectorParityTests(unittest.TestCase):
    def setUp(self):
        helpers = ("_horizon_candidate_values", "_btc_price_network_candidate",
                   "_select_btc_network_proxy")
        self.production = load_functions(
            PRODUCTION_SOURCE, helpers + ("_adaptive_horizon_weights",))
        self.validator = load_functions(
            VALIDATOR_SOURCE, helpers + ("select_btc_network_proxy", "corrected_forecast_weights"))

    @staticmethod
    def fixture(length, exogenous=False):
        values = []
        prices = []
        network = []
        for i in range(length):
            # Deterministic, nonstationary but bounded market-like series.
            values.append(40.0 + 0.0015 * i + 0.7 * math.sin(i / 37.0)
                          + 0.12 * math.sin(i / 5.0))
            prices.append(60000.0 + 2.0 * i + 120.0 * math.sin(i / 53.0))
            network.append(650.0 + 0.004 * i + 3.0 * math.sin(i / 71.0))
        return values, (prices if exogenous else None), (network if exogenous else None)

    def assert_selector_parity(self, sample_steps, exogenous=False):
        values, prices, network = self.fixture(7000, exogenous=exogenous)
        production_weights = self.production["_adaptive_horizon_weights"](
            values, sample_steps, 300.0, log_scale=exogenous,
            btc_price_values=prices, network_values=network)
        validator_diagnostics = {}
        validator_weights = self.validator["corrected_forecast_weights"](
            values, sample_steps, 300.0, log_scale=exogenous,
            btc_price_values=prices, network_values=network,
            diagnostics=validator_diagnostics,
            network_source="test_fixture" if exogenous else "unavailable")
        self.assertEqual(production_weights, validator_weights)
        self.assertEqual(sum(production_weights.values()), 1.0)
        self.assertEqual(validator_diagnostics["training_origins"] >= 32, True)
        self.assertLessEqual(validator_diagnostics["training_origins"], 120)

    def test_network_proxy_accepts_only_complete_live_hashrate(self):
        live = [500.0, 501.0, 502.0]
        difficulty = [90.0, 90.0, 91.0]
        sources = ["network_hashrate"] * 3
        expected = (live, "network_hashrate")
        self.assertEqual(self.production["_select_btc_network_proxy"](live, difficulty, sources), expected)
        self.assertEqual(self.validator["_select_btc_network_proxy"](live, difficulty, sources), expected)

    def test_network_proxy_excludes_daily_or_mixed_hashrate_even_with_difficulty(self):
        daily = [500.0, 500.0, 501.0]
        difficulty = [90.0, 90.0, 91.0]
        cases = (
            (["mempool_daily_hashrate_history"] * 3, (None, "non_live_hashrate_excluded")),
            (["network_hashrate", "mempool_daily_hashrate_history", "network_hashrate"],
             ([500.0, None, 501.0], "network_hashrate_live_windows")),
        )
        for sources, expected in cases:
            with self.subTest(sources=sources):
                self.assertEqual(self.production["_select_btc_network_proxy"](daily, difficulty, sources), expected)
                self.assertEqual(self.validator["_select_btc_network_proxy"](daily, difficulty, sources), expected)

    def test_network_proxy_disables_structural_inputs_when_no_safe_proxy_exists(self):
        daily = [500.0, 500.0, 501.0]
        sources = ["mempool_daily_hashrate_history"] * 3
        expected = (None, "non_live_hashrate_excluded")
        self.assertEqual(self.production["_select_btc_network_proxy"](daily, [None, None, None], sources), expected)
        self.assertEqual(self.validator["_select_btc_network_proxy"](daily, [None, None, None], sources), expected)

    def test_missing_hashrate_provenance_never_defaults_to_live(self):
        rows = [
            {"network_hashrate": 500.0, "btc_difficulty": None},
            {"network_hashrate": 501.0, "btc_difficulty": None},
        ]
        expected = (None, "non_live_hashrate_excluded")
        self.assertEqual(self.validator["select_btc_network_proxy"](rows), expected)

        # A complete but unverified hashrate series must not be replaced by
        # difficulty, because that would disguise the provenance failure.
        rows_with_difficulty = [
            {"network_hashrate": 500.0, "btc_difficulty": 90.0},
            {"network_hashrate": 501.0, "btc_difficulty": 91.0},
        ]
        self.assertEqual(
            self.validator["select_btc_network_proxy"](rows_with_difficulty),
            (None, "non_live_hashrate_excluded"),
        )

    def test_network_proxy_handles_malformed_external_values_without_raising(self):
        cases = (
            (["bad", 501.0], [90.0, 91.0], ["network_hashrate"] * 2,
             ([None, 501.0], "network_hashrate_live_windows")),
            ([500.0, 501.0], [90.0, 91.0], ["network_hashrate", []],
             ([500.0, None], "network_hashrate_live_windows")),
            ([500.0, 501.0], ["nan", float("inf")],
             ["mempool_daily_hashrate_history"] * 2,
             (None, "non_live_hashrate_excluded")),
            (["bad", None], ["nan", float("inf")],
             ["mempool_daily_hashrate_history"] * 2,
             (None, "unavailable")),
        )
        for hashrate, difficulty, sources, expected in cases:
            with self.subTest(hashrate=hashrate, difficulty=difficulty, sources=sources):
                self.assertEqual(
                    self.production["_select_btc_network_proxy"](hashrate, difficulty, sources),
                    expected,
                )
                self.assertEqual(
                    self.validator["_select_btc_network_proxy"](hashrate, difficulty, sources),
                    expected,
                )

    def test_production_and_validator_select_same_gpu_candidates_at_each_horizon(self):
        for sample_steps in (1, 6, 12, 72, 288, 864):
            with self.subTest(sample_steps=sample_steps):
                self.assert_selector_parity(sample_steps)

    def test_production_and_validator_select_same_btc_candidates_with_exogenous_inputs(self):
        for sample_steps in (1, 72, 288, 864):
            with self.subTest(sample_steps=sample_steps):
                self.assert_selector_parity(sample_steps, exogenous=True)

    def test_missing_structural_predictions_do_not_shift_candidate_error_origins(self):
        sample_steps = 72
        values, prices, network = self.fixture(7000, exogenous=True)
        missing_origins = set()
        for namespace in (self.production, self.validator):
            original = namespace["_btc_price_network_candidate"]
            def intermittently_missing(hashprice_values, price_values, network_values,
                                       origin, sample_steps, interval_seconds,
                                       network_damping=0.25, _original=original):
                if origin % 17 == 0:
                    missing_origins.add(origin)
                    return None
                return _original(hashprice_values, price_values, network_values,
                                 origin, sample_steps, interval_seconds,
                                 network_damping=network_damping)
            namespace["_btc_price_network_candidate"] = intermittently_missing

        production_weights = self.production["_adaptive_horizon_weights"](
            values, sample_steps, 300.0, log_scale=True,
            btc_price_values=prices, network_values=network)
        validator_weights = self.validator["corrected_forecast_weights"](
            values, sample_steps, 300.0, log_scale=True,
            btc_price_values=prices, network_values=network)
        self.assertEqual(production_weights, validator_weights)
        self.assertTrue(missing_origins, "fixture must exercise missing structural predictions")
        self.assertEqual(production_weights.get("btc_price_network_structural", 0.0), 0.0)
        self.assertEqual(production_weights.get("btc_price_trend_network_hold", 0.0), 0.0)

    def test_both_selectors_fail_closed_before_32_separated_origins_exist(self):
        sample_steps = 288
        stride = math.ceil(sample_steps / 8)
        minimum_feature_history_steps = 48 * 12
        values, prices, network = self.fixture(minimum_feature_history_steps + sample_steps + 32 * stride - 1)
        production_weights = self.production["_adaptive_horizon_weights"](
            values, sample_steps, 300.0)
        validator_weights = self.validator["corrected_forecast_weights"](
            values, sample_steps, 300.0)
        self.assertEqual(production_weights["last_value"], 1.0)
        self.assertEqual(validator_weights["last_value"], 1.0)
        self.assertEqual(sum(production_weights.values()), 1.0)
        self.assertEqual(sum(validator_weights.values()), 1.0)


    def test_production_source_has_one_horizon_candidate_helper_definition(self):
        tree = ast.parse(PRODUCTION_SOURCE)
        matches = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == "_horizon_candidate_values"
        ]
        self.assertEqual(len(matches), 1, "production helper must have exactly one definition")

if __name__ == "__main__":
    unittest.main()
