from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import luna_app


def test_master_openai_compatible_providers_are_available_with_their_endpoints():
    expected = {
        "DeepSeek": ("deepseek", "deepseek-flash", "https://api.deepseek.com/chat/completions"),
        "Mistral": ("mistral", "mistral-small-latest", "https://api.mistral.ai/openai/v1/chat/completions"),
        "Qwen": ("qwen", "qwen4-max", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions"),
        "NVIDIA NIM": ("nvidia", "nvidia/nemotron-3-ultra-550b-a55b", "https://integrate.api.nvidia.com/v1/chat/completions"),
    }
    for label, (provider_id, model, endpoint) in expected.items():
        assert luna_app.PROVIDERS[label] == (provider_id, model)
        assert luna_app.OPENAI_ENDPOINTS[provider_id] == endpoint


def test_new_provider_uses_shared_openai_compatible_chat_adapter():
    class Response:
        ok = True
        status_code = 200
        text = ""

        @staticmethod
        def json():
            return {"choices": [{"message": {"content": "ok"}}]}

    messages = [{"role": "system", "content": "system"}, {"role": "user", "content": "hello"}]
    for label, (provider_id, model, endpoint) in {
        "DeepSeek": ("deepseek", "deepseek-flash", "https://api.deepseek.com/chat/completions"),
        "Mistral": ("mistral", "mistral-small-latest", "https://api.mistral.ai/openai/v1/chat/completions"),
        "Qwen": ("qwen", "qwen4-max", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions"),
        "NVIDIA NIM": ("nvidia", "nvidia/nemotron-3-ultra-550b-a55b", "https://integrate.api.nvidia.com/v1/chat/completions"),
    }.items():
        client = object.__new__(luna_app.AIClient)
        client.provider, client.model, client.api_key = label, model, "secret-test-key"
        with patch.object(luna_app, "post_json_with_retry", return_value=Response()) as request:
            answer, calls = client._openai(messages, None, False)
        assert answer == "ok"
        assert calls == []
        assert request.call_args.args[0] == endpoint
        assert request.call_args.kwargs["headers"]["Authorization"] == "Bearer secret-test-key"
        assert request.call_args.kwargs["json"]["model"] == model
