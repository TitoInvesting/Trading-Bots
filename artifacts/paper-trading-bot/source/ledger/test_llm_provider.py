import os
import unittest
from unittest import mock

import llm_agent as la


class Fake:
    provider = "fake"
    prices = dict(price_in_cents_per_mtok=7, price_out_cents_per_mtok=9)

    def complete(self, prompt, max_tokens):
        return '{"action":"take","size_factor":1,"reason":"ok"}', 10, 5


class Provider(unittest.TestCase):
    def tearDown(self):
        la.PROVIDERS.pop("fake", None)

    def test_default_is_anthropic(self):
        import sys
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k"}), mock.patch.dict(sys.modules, {"anthropic": mock.MagicMock()}):
            os.environ.pop("LLM_PROVIDER", None)
            self.assertEqual(la.make_client().provider, "anthropic")

    def test_register_and_choose_by_env(self):
        la.register_provider("Fake", Fake)
        with mock.patch.dict(os.environ, {"LLM_PROVIDER": "fake"}):
            self.assertIsInstance(la.make_client(), Fake)
        self.assertIsInstance(la.make_client("FAKE "), Fake)

    def test_unknown_provider_raises_and_names_choices(self):
        with self.assertRaises(ValueError) as cm:
            la.make_client("nope")
        self.assertIn("anthropic", str(cm.exception))

    def test_client_prices_used_but_explicit_caps_win(self):
        inner = mock.Mock(); inner.name = "trend-mnq"; inner.instrument = "MNQ"
        self.assertEqual(la.LLMReviewBot(inner, Fake()).cfg["price_in_cents_per_mtok"], 7)
        self.assertEqual(la.LLMReviewBot(inner, Fake(), price_in_cents_per_mtok=3).cfg["price_in_cents_per_mtok"], 3)
        self.assertEqual(la.LLMReviewBot(inner, None).cfg["price_in_cents_per_mtok"], la.DEFAULTS["price_in_cents_per_mtok"])

    def test_wrap_fails_closed_on_unknown_provider(self):
        import service
        import bots
        with mock.patch.dict(os.environ, {"LLM_REVIEW": "1", "LLM_PROVIDER": "nope"}):
            bot = service._wrap(bots.TrendBot("trend-mnq", "MNQ"))
        self.assertIsNone(bot.client)


if __name__ == "__main__":
    unittest.main()
