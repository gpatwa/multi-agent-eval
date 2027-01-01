"""Aggregators — one account, most models.

The problem this solves: benchmarking across vendors normally means an
account, a key, and a billing relationship per vendor. An aggregator hosts
many vendors' models behind a single OpenAI-compatible endpoint, so **one
key reaches most of the field**. Meta is the clearest case — Meta no longer
runs a first-party Llama API, so an aggregator (or self-hosting) is the
only way to call Llama at all.

Every aggregator below speaks the same protocol, so they are all the same
adapter with a different base URL and key env var:

    provider        key env var           notes
    --------        -----------           -----
    openrouter      OPENROUTER_API_KEY    widest catalog (incl. closed models)
    together        TOGETHER_API_KEY      open-weight focus, good throughput
    groq            GROQ_API_KEY          fastest inference, generous free tier
    fireworks       FIREWORKS_API_KEY     open-weight focus, tuning support
    deepinfra       DEEPINFRA_API_KEY     low prices on open weights
    cheaper-inference  CHEAPER_INFERENCE_API_KEY  model lock for benchmarks
    freeai          FREEAI_API_KEY        variable routing

Model ids are namespaced per aggregator — check its model list. Examples:
    openrouter   meta-llama/llama-4-maverick, moonshotai/kimi-k3, qwen/qwen3.8-max-0902
    groq         llama-4-maverick-17b-128e-instruct
    together     meta-llama/Llama-4-Maverick-17B-128E-Instruct

Trade-offs vs. going direct: you inherit the aggregator's routing, uptime,
and margin, and its per-token price is usually a little above the vendor's
own. In exchange you get one bill, one key, and instant access to new models
without opening another account. For a benchmark harness that's the right
trade; for high-volume production, go direct to the winner you pick.
"""
from __future__ import annotations

import os

from .base import MissingCredentials
from .openai_provider import OpenAIProvider


class _Aggregator(OpenAIProvider):
    """Base: an OpenAI-compatible multi-vendor endpoint.

    `{PREFIX}_BASE_URL` overrides the endpoint (useful for self-hosted
    gateways or regional endpoints).
    """

    token_param = "max_tokens"
    default_base_url = ""

    def __init__(self, model: str):
        env_prefix = self.api_key_env.rsplit("_API_KEY", 1)[0]
        self.base_url = os.environ.get(f"{env_prefix}_BASE_URL", self.default_base_url)
        super().__init__(model)


class OpenRouterProvider(_Aggregator):
    api_key_env = "OPENROUTER_API_KEY"
    default_base_url = "https://openrouter.ai/api/v1"

    def __init__(self, model: str = "meta-llama/llama-4-maverick"):
        super().__init__(model)


class TogetherProvider(_Aggregator):
    api_key_env = "TOGETHER_API_KEY"
    default_base_url = "https://api.together.xyz/v1"

    def __init__(self, model: str = "meta-llama/Llama-4-Maverick-17B-128E-Instruct"):
        super().__init__(model)


class GroqProvider(_Aggregator):
    api_key_env = "GROQ_API_KEY"
    default_base_url = "https://api.groq.com/openai/v1"

    def __init__(self, model: str = "llama-4-maverick-17b-128e-instruct"):
        super().__init__(model)


class FireworksProvider(_Aggregator):
    api_key_env = "FIREWORKS_API_KEY"
    default_base_url = "https://api.fireworks.ai/inference/v1"

    def __init__(self, model: str = "accounts/fireworks/models/llama4-maverick-instruct-basic"):
        super().__init__(model)


class DeepInfraProvider(_Aggregator):
    api_key_env = "DEEPINFRA_API_KEY"
    default_base_url = "https://api.deepinfra.com/v1/openai"

    def __init__(self, model: str = "meta-llama/Llama-4-Maverick-17B-128E-Instruct"):
        super().__init__(model)


class _FixedAggregator(OpenAIProvider):
    """Share chat and tool handling, but keep each key on its own endpoint."""

    token_param = "max_tokens"
    headers: dict[str, str] | None = None

    def __init__(self, model: str):
        key = os.environ.get(self.api_key_env, "").strip()
        if not key:
            raise MissingCredentials(f"Set {self.api_key_env} to use this provider")
        if not isinstance(model, str) or not model.strip():
            raise ValueError("Specify a model for this benchmark")
        # The SDK merges these headers even with an explicit key and base URL.
        if os.environ.get("OPENAI_CUSTOM_HEADERS"):
            raise ValueError("Unset OPENAI_CUSTOM_HEADERS before using this provider")

        import openai

        self.model = model.strip()
        self.client = openai.OpenAI(
            api_key=key, base_url=self.base_url, default_headers=self.headers,
            http_client=openai.DefaultHttpxClient(follow_redirects=False, trust_env=False),
        )
        self.client.organization = self.client.project = None

    @staticmethod
    def _call(method, *args, **kwargs):
        # The runner saves exceptions in results. Error bodies can echo prompts.
        import openai

        try:
            return method(*args, **kwargs)
        except openai.APIStatusError as exc:
            raise RuntimeError(f"Chat completion failed (HTTP {exc.status_code})") from None

    def complete(self, *args, **kwargs):
        return self._call(super().complete, *args, **kwargs)

    def complete_with_tools(self, *args, **kwargs):
        return self._call(super().complete_with_tools, *args, **kwargs)


class CheaperInferenceProvider(_FixedAggregator):
    api_key_env = "CHEAPER_INFERENCE_API_KEY"
    base_url = "https://api.cheaperinference.com/v1"
    headers = {"x-ci-model-lock": "1", "x-ci-techniques": "off"}


class FreeAIProvider(_FixedAggregator):
    api_key_env = "FREEAI_API_KEY"
    base_url = "https://www.freeai.com/api/v1"
