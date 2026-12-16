from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path

tmpdir = tempfile.TemporaryDirectory()
unittest.addModuleCleanup(tmpdir.cleanup)
root = Path(tmpdir.name)
pricing_dir = root / "pricing"
pricing_dir.mkdir()
os.environ["DB_PATH"] = str(root / "metrics.db")
os.environ["PRICING_DIR"] = str(pricing_dir)
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "true"

import exporter  # noqa: E402


class PricingTests(unittest.TestCase):
    def test_collector_prices_exist_in_this_exporter(self) -> None:
        config = (Path(__file__).resolve().parents[2] / "collector/config.yaml").read_text()
        required = set(re.findall(r"\$\{file:/pricing/(\w+)\}", config))
        self.assertTrue(required)
        self.assertFalse(required - exporter.OTEL_ENV_MAP.keys())

    def test_current_codex_prices_are_exported(self) -> None:
        exporter.sync_litellm_to_db()
        exporter.write_pricing_files()

        expected = {
            "GPT54_MINI_IN": "0.75",
            "GPT54_MINI_CACHED": "0.075",
            "GPT54_MINI_OUT": "4.5",
            "GPT63_ASTRA_IN": "8",
            "GPT63_ASTRA_CACHED": "0.4",
            "GPT63_ASTRA_OUT": "40",
            "GPT62_ASTRA_IN": "8",
            "GPT62_ASTRA_CACHED": "0.4",
            "GPT62_ASTRA_OUT": "40",
            "GPT62_SOL_IN": "2",
            "GPT62_SOL_CACHED": "0.1",
            "GPT62_SOL_OUT": "10",
            "GPT56_SOL_IN": "4",
            "GPT56_SOL_CACHED": "0.4",
            "GPT56_SOL_OUT": "20",
            "GPT56_TERRA_IN": "2",
            "GPT56_TERRA_CACHED": "0.2",
            "GPT56_TERRA_OUT": "12",
            "GPT56_LUNA_IN": "0.2",
            "GPT56_LUNA_CACHED": "0.02",
            "GPT56_LUNA_OUT": "1.2",
            "GPT6_ASTRA_IN": "10",
            "GPT6_ASTRA_CACHED": "1",
            "GPT6_ASTRA_OUT": "50",
            "GPT6_SOL_IN": "2",
            "GPT6_SOL_CACHED": "0.2",
            "GPT6_SOL_OUT": "10",
            "GPT61_SOL_IN": "2",
            "GPT61_SOL_CACHED": "0.1",
            "GPT61_SOL_OUT": "10",
            "GPT61_TERRA_IN": "1",
            "GPT61_TERRA_CACHED": "0.05",
            "GPT61_TERRA_OUT": "5",
            "GPT6_LUNA_IN": "0.1",
            "GPT6_LUNA_CACHED": "0.01",
            "GPT6_LUNA_OUT": "0.5",
        }
        for name, value in expected.items():
            with self.subTest(name=name):
                price_file = pricing_dir / name
                self.assertTrue(price_file.is_file(), f"Missing price file: {name}")
                self.assertEqual(price_file.read_text(), value)

        terra_prices = dict(
            exporter.db.execute(
                "SELECT direction, price_per_million FROM model_pricing"
                " WHERE model='gpt-5.6-terra'"
            )
        )
        self.assertEqual(set(terra_prices), {"input", "cached", "output"})
        for direction, price in {"input": 2.0, "cached": 0.2, "output": 12.0}.items():
            self.assertAlmostEqual(terra_prices[direction], price)
        sources = exporter.db.execute(
            "SELECT model, source FROM model_pricing"
            " WHERE model IN ('gpt-5.6-sol', 'gpt-5.6-terra', 'gpt-6.3-astra')"
            " GROUP BY model, source ORDER BY model"
        ).fetchall()
        self.assertEqual(
            sources,
            [
                ("gpt-5.6-sol", "openai-official"),
                ("gpt-5.6-terra", "openai-official"),
                ("gpt-6.3-astra", "openai-official"),
            ],
        )

    def test_current_claude_prices_are_exported(self) -> None:
        exporter.sync_litellm_to_db()
        for model, prices in {
            "claude-fable-5-1": {"input": 10.0, "cached": 0.25, "output": 50.0},
            "claude-fable-5-2": {"input": 8.0, "cached": 0.2, "output": 40.0},
            "claude-opus-5": {"input": 5.0, "cached": 0.5, "output": 25.0},
            "claude-opus-5-5": {"input": 4.0, "cached": 0.2, "output": 20.0},
            "claude-sonnet-5-5": {"input": 2.0, "cached": 0.1, "output": 10.0},
            "claude-haiku-5-5": {"input": 0.1, "cached": 0.01, "output": 0.5},
            "claude-sonnet-5": {"input": 2.0, "cached": 0.2, "output": 10.0},
        }.items():
            with self.subTest(model=model):
                rows = dict(
                    exporter.db.execute(
                        "SELECT direction, price_per_million FROM model_pricing"
                        " WHERE model=? AND provider='anthropic'",
                        (model,),
                    )
                )
                self.assertEqual(rows.keys(), prices.keys())
                for direction, price in prices.items():
                    self.assertAlmostEqual(rows[direction], price)

    def test_every_otel_price_has_a_model_cost(self) -> None:
        for name, (model, provider, direction) in exporter.OTEL_ENV_MAP.items():
            with self.subTest(name=name):
                info = exporter.model_cost[model]
                self.assertEqual(
                    exporter.PROVIDER_MAP[info["litellm_provider"]], provider
                )
                self.assertIsNotNone(info.get(exporter.COST_FIELDS[direction]))


if __name__ == "__main__":
    unittest.main()
