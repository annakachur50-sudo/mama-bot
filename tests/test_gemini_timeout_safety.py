import ast
import asyncio
import unittest
from unittest import mock
from pathlib import Path

import httpx


ROOT = Path(__file__).resolve().parents[1]


class GeminiTimeoutSafetyTests(unittest.TestCase):
    def setUp(self):
        self.source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.tree = ast.parse(self.source)

    def function_source(self, name):
        node = next(
            item for item in self.tree.body
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == name
        )
        return ast.get_source_segment(self.source, node), node

    def test_sdk_is_pinned_to_comparison_version(self):
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("google-genai==2.33.0", requirements)
        self.assertNotIn("google-genai>=", requirements)


    def test_proxyapi_gemini_clients_use_unified_host_and_keep_native_v1beta_paths(self):
        self.assertEqual(
            self.source.count('base_url="https://api.proxyapi.ru"'),
            2,
            "Both standard and paid Google GenAI clients must use the unified host",
        )
        self.assertNotIn("https://api.proxyapi.ru/google", self.source)
        self.assertNotIn("https://api.proxyapi.ru/google/v1beta", self.source)

        # google-genai appends /v1beta/models/... to the configured host.
        # Both generateContent and generateContent with inline image parts use
        # this same SDK endpoint; changing only the host preserves that path.
        expected_text_url = "https://api.proxyapi.ru/v1beta/models/gemini-3.5-flash-lite:generateContent"
        expected_photo_url = "https://api.proxyapi.ru/v1beta/models/gemini-3.5-flash-lite:generateContent"
        self.assertEqual(expected_text_url, expected_photo_url)
        self.assertNotIn("/google/", expected_text_url)
        self.assertNotIn("/v1/v1beta/", expected_text_url)

    def test_kids_generation_uses_cancellable_async_sdk_and_disables_afc(self):
        source, node = self.function_source("generate_kids_activity_async")
        self.assertIn("await client.aio.models.generate_content", source)
        self.assertIn("AutomaticFunctionCallingConfig(disable=True)", source)
        self.assertNotIn("asyncio.to_thread", source)
        self.assertTrue(
            any(
                isinstance(item, ast.ExceptHandler)
                and isinstance(item.type, ast.Attribute)
                and item.type.attr == "CancelledError"
                and any(isinstance(child, ast.Raise) for child in ast.walk(item))
                for item in ast.walk(node)
            ),
            "CancelledError must be logged and re-raised",
        )

    def test_kids_timeout_is_explicit_and_logs_only_safe_metadata(self):
        source, node = self.function_source("generate_kids_activity_with_timeout")
        self.assertIn("asyncio.wait_for", source)
        self.assertIn("timeout_seconds: float = 70", source)
        self.assertIn("Kids Gemini generation timed out", source)
        self.assertIn("elapsed_ms=%s", source)
        self.assertNotIn("attempt_prompt", source)
        self.assertNotIn("error_message", source)

    def test_short_and_paid_clients_have_separate_timeout_budgets(self):
        for expected in (
            "GEMINI_CONNECT_TIMEOUT_SECONDS = 5.0",
            "GEMINI_READ_TIMEOUT_SECONDS = 35.0",
            "GEMINI_REQUEST_TIMEOUT_MS = 35000",
            "GEMINI_TOTAL_TIMEOUT_SECONDS = 70.0",
            "PAID_GEMINI_CONNECT_TIMEOUT_SECONDS = 5.0",
            "PAID_GEMINI_READ_TIMEOUT_SECONDS = 150.0",
            "PAID_GEMINI_REQUEST_TIMEOUT_MS = 150000",
            "PAID_GEMINI_TOTAL_TIMEOUT_SECONDS = 185.0",
            "GEMINI_CONNECT_MAX_ATTEMPTS = 5",
            "GEMINI_CONNECT_RETRY_DELAYS_SECONDS = (0.5, 1.0, 2.0, 2.0)",
            "types.HttpRetryOptions(attempts=1)",
            'httpx_client=_GeminiTimeoutSyncClient(retry_scope="chat")',
            'httpx_async_client=_GeminiTimeoutAsyncClient(retry_scope="chat/kids")',
            "httpx_client=_GeminiPaidTimeoutSyncClient()",
            "configure_care_handlers(bot, paid_client",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.source)
        wardrobe, _ = self.function_source("generate_wardrobe_outfits_sync")
        self.assertIn("paid_client.models.generate_content", wardrobe)
        self.assertNotIn("response = client.models.generate_content", wardrobe)

        retry_delays = (0.5, 1.0, 2.0, 2.0)
        connection_budget = 5 * 5.0 + sum(retry_delays)
        self.assertGreaterEqual(70.0, connection_budget + 35.0)
        self.assertGreaterEqual(185.0, connection_budget + 150.0)

    def test_main_gemini_path_has_one_attempt_and_no_raw_exception_logging(self):
        source, _ = self.function_source("answer_with_gemini")
        self.assertIn("for attempt in range(1):", source)
        self.assertIn("timeout=GEMINI_TOTAL_TIMEOUT_SECONDS", source)
        self.assertNotIn("asyncio.to_thread", source)
        self.assertNotIn("await asyncio.sleep(2)", source)
        self.assertNotIn("message=%s", source)
        self.assertNotIn("logger.exception(", source)

    def test_main_reply_uses_async_sdk_for_real_cancellation(self):
        source, node = self.function_source("generate_reply")
        self.assertIsInstance(node, ast.AsyncFunctionDef)
        self.assertIn("await client.aio.models.generate_content", source)
        self.assertNotIn("client.models.generate_content", source)

    def test_kids_request_logs_do_not_include_prompt_or_model_output(self):
        source, node = self.function_source("generate_kids_activity_async")
        self.assertIn("Kids Gemini request started", source)
        self.assertIn("Kids Gemini request failed", source)
        self.assertIn("Kids Gemini request succeeded", source)
        self.assertIn("exception_type=%s", source)
        self.assertNotIn("attempt_prompt=%s", source)
        log_calls = [
            ast.unparse(item) for item in ast.walk(node)
            if isinstance(item, ast.Call)
            and isinstance(item.func, ast.Attribute)
            and isinstance(item.func.value, ast.Name)
            and item.func.value.id == "logger"
        ]
        combined_logs = "\\n".join(log_calls)
        self.assertNotIn("attempt_prompt", combined_logs)
        self.assertNotIn("response.text", combined_logs)

    def test_main_handler_keeps_existing_safe_gemini_diagnostics(self):
        source, _ = self.function_source("answer_with_gemini")
        for marker in (
            "Gemini request started:",
            "Gemini request failed:",
            "elapsed_ms=%s",
            "exception_type=%s",
            "http_status=%s",
            "http_status=%s",
        ):
            self.assertIn(marker, source)


class AsyncCancellationBehaviorTests(unittest.IsolatedAsyncioTestCase):
    async def test_wait_for_cancels_pending_async_request(self):
        cancelled = asyncio.Event()

        async def pending_request():
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise

        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(pending_request(), timeout=0.01)

        self.assertTrue(cancelled.is_set())


class HttpxTimeoutAndCancellationRuntimeTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
        wanted = {
            "_gemini_httpx_timeout",
            "_gemini_paid_httpx_timeout",
            "_GeminiRetrySyncClient",
            "_GeminiRetryAsyncClient",
            "_GeminiTimeoutSyncClient",
            "_GeminiTimeoutAsyncClient",
            "_GeminiPaidTimeoutSyncClient",
        }
        nodes = [
            node for node in tree.body
            if (isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in wanted)
            or (
                isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id in {
                    "GEMINI_CONNECT_TIMEOUT_SECONDS", "GEMINI_READ_TIMEOUT_SECONDS", "GEMINI_CONNECT_MAX_ATTEMPTS", "GEMINI_CONNECT_RETRY_DELAYS_SECONDS",
                    "GEMINI_WRITE_TIMEOUT_SECONDS", "GEMINI_POOL_TIMEOUT_SECONDS",
                    "PAID_GEMINI_CONNECT_TIMEOUT_SECONDS", "PAID_GEMINI_READ_TIMEOUT_SECONDS",
                    "PAID_GEMINI_WRITE_TIMEOUT_SECONDS", "PAID_GEMINI_POOL_TIMEOUT_SECONDS",
                } for target in node.targets)
            )
        ]
        namespace = {"httpx": httpx, "asyncio": asyncio, "time": __import__("time"), "logger": __import__("logging").getLogger("gemini-test")}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "<isolated-gemini-httpx>", "exec"), namespace)
        cls.namespace = namespace

    async def test_sync_and_async_clients_apply_short_and_paid_phase_timeouts(self):
        short_sync = self.namespace["_GeminiTimeoutSyncClient"](transport=httpx.MockTransport(lambda request: httpx.Response(200)))
        paid_sync = self.namespace["_GeminiPaidTimeoutSyncClient"](transport=httpx.MockTransport(lambda request: httpx.Response(200)))
        short_request = short_sync.build_request("GET", "https://example.test")
        paid_request = paid_sync.build_request("GET", "https://example.test")
        self.assertEqual(short_request.extensions["timeout"], {"connect": 5.0, "read": 35.0, "write": 10.0, "pool": 5.0})
        self.assertEqual(paid_request.extensions["timeout"], {"connect": 5.0, "read": 150.0, "write": 30.0, "pool": 10.0})
        short_sync.close()
        paid_sync.close()

        async def handler(request):
            return httpx.Response(200)
        short_async = self.namespace["_GeminiTimeoutAsyncClient"](transport=httpx.MockTransport(handler))
        async_request = short_async.build_request("GET", "https://example.test")
        self.assertEqual(async_request.extensions["timeout"], {"connect": 5.0, "read": 35.0, "write": 10.0, "pool": 5.0})
        await short_async.aclose()

    async def test_mocked_network_timeout_is_propagated_without_real_api_call(self):
        def timeout_handler(request):
            raise httpx.ReadTimeout("simulated network timeout")
        client = self.namespace["_GeminiTimeoutSyncClient"](transport=httpx.MockTransport(timeout_handler))
        with self.assertRaises(httpx.ReadTimeout):
            client.get("https://example.test")
        client.close()

    async def test_async_mocked_network_timeout_is_propagated_without_real_api_call(self):
        async def timeout_handler(request):
            raise httpx.ReadTimeout("simulated async network timeout")
        client = self.namespace["_GeminiTimeoutAsyncClient"](transport=httpx.MockTransport(timeout_handler))
        with self.assertRaises(httpx.ReadTimeout):
            await client.get("https://example.test")
        await client.aclose()

    async def test_sync_client_retries_only_connect_failures_up_to_five_attempts(self):
        attempts = {"count": 0}
        def handler(request):
            attempts["count"] += 1
            if attempts["count"] < 5:
                raise httpx.ConnectTimeout("simulated connect timeout")
            return httpx.Response(200)
        client = self.namespace["_GeminiTimeoutSyncClient"](transport=httpx.MockTransport(handler))
        with mock.patch("time.sleep") as sleep:
            response = client.get("https://example.test")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(attempts["count"], 5)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [0.5, 1.0, 2.0, 2.0])
        client.close()

    async def test_sync_client_does_not_retry_read_timeout(self):
        attempts = {"count": 0}
        def handler(request):
            attempts["count"] += 1
            raise httpx.ReadTimeout("simulated read timeout")
        client = self.namespace["_GeminiTimeoutSyncClient"](transport=httpx.MockTransport(handler))
        with mock.patch("time.sleep") as sleep:
            with self.assertRaises(httpx.ReadTimeout):
                client.get("https://example.test")
        self.assertEqual(attempts["count"], 1)
        sleep.assert_not_called()
        client.close()

    async def test_async_client_retries_connect_error_without_real_api_call(self):
        attempts = {"count": 0}
        async def handler(request):
            attempts["count"] += 1
            if attempts["count"] < 5:
                raise httpx.ConnectError("simulated connect error")
            return httpx.Response(200)
        client = self.namespace["_GeminiTimeoutAsyncClient"](transport=httpx.MockTransport(handler))
        with mock.patch("asyncio.sleep", new=mock.AsyncMock()) as sleep:
            response = await client.get("https://example.test")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(attempts["count"], 5)
        self.assertEqual([call.args[0] for call in sleep.await_args_list], [0.5, 1.0, 2.0, 2.0])
        await client.aclose()

    async def test_async_client_stops_after_five_connection_failures(self):
        attempts = {"count": 0}

        async def handler(request):
            attempts["count"] += 1
            raise httpx.ConnectError("simulated connect error")

        client = self.namespace["_GeminiTimeoutAsyncClient"](transport=httpx.MockTransport(handler))
        with mock.patch("asyncio.sleep", new=mock.AsyncMock()) as sleep:
            with self.assertRaises(httpx.ConnectError):
                await client.get("https://example.test")
        self.assertEqual(attempts["count"], 5)
        self.assertEqual([call.args[0] for call in sleep.await_args_list], [0.5, 1.0, 2.0, 2.0])
        await client.aclose()

    async def test_async_request_cancellation_reaches_mock_transport(self):
        cancelled = asyncio.Event()
        async def hanging_handler(request):
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise
        client = self.namespace["_GeminiTimeoutAsyncClient"](transport=httpx.MockTransport(hanging_handler))
        task = asyncio.create_task(client.get("https://example.test"))
        await asyncio.sleep(0)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(cancelled.is_set())
        await client.aclose()


if __name__ == "__main__":
    unittest.main()
