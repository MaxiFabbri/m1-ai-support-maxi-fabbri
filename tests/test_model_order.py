import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from config import AppConfig
from llm.model_order import ModelOrder
from llm.providers.base import Provider
from llm.router import Router


class ModelOrderTests(unittest.TestCase):
    def test_config_preserves_the_requested_order(self):
        settings = {"LLM_PROVIDERS": [" OPENAI ", "Nvidia", "gemini"], "PROMPT_FILE": "prompt.yaml"}
        with patch.object(AppConfig, "_leer_configuracion", return_value=settings):
            config = AppConfig(Path("config.toml"))
        self.assertEqual(config.model_order.ordered(), ["openai", "nvidia", "gemini"])

    def test_returned_order_is_a_copy_and_does_not_change_configuration(self):
        providers = ["gemini", "openai", "nvidia"]
        order = ModelOrder(providers)
        providers.reverse()
        current = order.ordered()
        current.pop()
        self.assertEqual(order.ordered(), ["gemini", "openai", "nvidia"])

    def test_explicit_provider_moves_to_front_without_duplicates(self):
        order = ModelOrder(["gemini", "openai", "nvidia"])
        self.assertEqual(order.ordered(" NVIDIA "), ["nvidia", "gemini", "openai"])
        self.assertEqual(order.ordered(), ["gemini", "openai", "nvidia"])

    def test_explicit_supported_provider_can_override_a_shorter_list(self):
        order = ModelOrder(["gemini"])
        self.assertEqual(order.ordered("openai"), ["openai", "gemini"])

    def test_invalid_lists_and_entries_are_rejected(self):
        for providers in (None, "gemini", [], {}, ("gemini",), [None], [True], [""], ["  "],
                          ["desconocido"], ["gemini", "gemini"], ["OPENAI", " openai "]):
            with self.subTest(providers=providers), self.assertRaises(ValueError):
                ModelOrder(providers)
        for preferred in ("", "desconocido", True):
            with self.subTest(preferred=preferred), self.assertRaises(ValueError):
                ModelOrder(["gemini"]).ordered(preferred)


class RouterOrderTests(unittest.TestCase):
    def setUp(self):
        self.gemini = Mock(spec=Provider)
        self.openai = Mock(spec=Provider)
        self.nvidia = Mock(spec=Provider)
        self.config = SimpleNamespace(model_order=ModelOrder(["openai", "gemini", "nvidia"]))
        for target, adapter in (("GeminiProvider", self.gemini), ("OpenAIProvider", self.openai),
                                ("NvidiaProvider", self.nvidia)):
            patcher = patch(f"llm.router.{target}", return_value=adapter)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_router_calls_only_the_first_configured_provider(self):
        self.openai.ask.return_value = "Respuesta"
        router = Router(self.config)
        self.assertEqual(router.provider_order, ["openai", "gemini", "nvidia"])
        self.assertEqual(router.primary, "openai")
        self.assertEqual(router.ask([], {}), "Respuesta")
        self.openai.ask.assert_called_once_with([], {})
        self.gemini.ask.assert_not_called()
        self.nvidia.ask.assert_not_called()

    def test_router_override_reorders_only_that_instance(self):
        router = Router(self.config, "GEMINI")
        self.assertEqual(router.primary, "gemini")
        self.assertEqual(router.provider_order, ["gemini", "openai", "nvidia"])
        self.assertEqual(self.config.model_order.ordered(), ["openai", "gemini", "nvidia"])

    def test_failure_does_not_yet_retry_or_change_to_the_next_provider(self):
        error = RuntimeError("Fallo del proveedor")
        self.openai.ask.side_effect = error
        router = Router(self.config)
        with self.assertRaises(RuntimeError) as raised:
            router.ask([], {})
        self.assertIs(raised.exception, error)
        self.assertEqual(router.primary, "openai")
        self.openai.ask.assert_called_once()
        self.gemini.ask.assert_not_called()
        self.nvidia.ask.assert_not_called()

    def test_selecting_another_configured_provider_preserves_the_original_order(self):
        router = Router(self.config)
        router.seleccionar_proveedor("gemini")
        self.gemini.ask.return_value = "Respuesta alternativa"
        self.assertEqual(router.ask([], {}), "Respuesta alternativa")
        self.assertEqual(router.primary, "gemini")
        self.assertEqual(router.provider_order, ["openai", "gemini", "nvidia"])
        self.assertEqual(self.config.model_order.ordered(), ["openai", "gemini", "nvidia"])
        with self.assertRaises(ValueError):
            router.seleccionar_proveedor("desconocido")
        self.assertEqual(router.primary, "gemini")


if __name__ == "__main__":
    unittest.main()
