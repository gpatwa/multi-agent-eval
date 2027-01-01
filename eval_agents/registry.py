"""Provider registry — the factory that turns config into adapter instances.

Adding a new provider platform = write one adapter file + register it here.
Providers are imported lazily so you only need the SDKs for the providers
you actually configure.
"""
from __future__ import annotations

import os

from .providers.base import MissingCredentials, Provider

__all__ = ["MissingCredentials", "create_provider"]

# provider key -> (module path, class name, required env var or None)
_PROVIDERS: dict[str, tuple[str, str, str | None]] = {
    # API-key providers (pay per token)
    "anthropic": ("eval_agents.providers.anthropic_provider", "AnthropicProvider", "ANTHROPIC_API_KEY"),
    "openai": ("eval_agents.providers.openai_provider", "OpenAIProvider", "OPENAI_API_KEY"),
    "gemini": ("eval_agents.providers.gemini_provider", "GeminiProvider", "GEMINI_API_KEY"),
    "zai": ("eval_agents.providers.zai_provider", "ZaiProvider", "ZAI_API_KEY"),
    "xai": ("eval_agents.providers.xai_provider", "XAIProvider", "XAI_API_KEY"),
    "meta": ("eval_agents.providers.meta_provider", "MetaProvider", "MODEL_API_KEY"),
    "nvidia": ("eval_agents.providers.nvidia_provider", "NvidiaProvider", "NVIDIA_API_KEY"),
    # Aggregators — one account reaches many vendors' models (incl. Meta Llama,
    # which no longer has a first-party API). See aggregator_providers.py.
    "openrouter": ("eval_agents.providers.aggregator_providers", "OpenRouterProvider", "OPENROUTER_API_KEY"),
    "together": ("eval_agents.providers.aggregator_providers", "TogetherProvider", "TOGETHER_API_KEY"),
    "groq": ("eval_agents.providers.aggregator_providers", "GroqProvider", "GROQ_API_KEY"),
    "fireworks": ("eval_agents.providers.aggregator_providers", "FireworksProvider", "FIREWORKS_API_KEY"),
    "deepinfra": ("eval_agents.providers.aggregator_providers", "DeepInfraProvider", "DEEPINFRA_API_KEY"),
    "cheaper-inference": ("eval_agents.providers.aggregator_providers", "CheaperInferenceProvider", "CHEAPER_INFERENCE_API_KEY"),
    "freeai": ("eval_agents.providers.aggregator_providers", "FreeAIProvider", "FREEAI_API_KEY"),
    # Open-weight models (all OpenAI-compatible; see open_weight_providers.py)
    "moonshot": ("eval_agents.providers.open_weight_providers", "MoonshotProvider", "MOONSHOT_API_KEY"),
    "qwen": ("eval_agents.providers.open_weight_providers", "QwenProvider", "DASHSCOPE_API_KEY"),
    "deepseek": ("eval_agents.providers.open_weight_providers", "DeepSeekProvider", "DEEPSEEK_API_KEY"),
    # Local / self-hosted (Ollama, LM Studio, vLLM) — no key, no cost
    "local": ("eval_agents.providers.local_provider", "LocalProvider", None),
    # Subscription providers (vendor CLIs, no API key — see cli_providers.py)
    "claude-code": ("eval_agents.providers.cli_providers", "ClaudeCodeProvider", None),
    "codex-cli": ("eval_agents.providers.cli_providers", "CodexProvider", None),
    "gemini-cli": ("eval_agents.providers.cli_providers", "GeminiCliProvider", None),
    # Offline testing
    "mock": ("eval_agents.providers.mock_provider", "MockProvider", None),
}


def create_provider(provider: str, model: str, effort: str | None = None) -> Provider:
    try:
        module_path, class_name, env_var = _PROVIDERS[provider]
    except KeyError:
        raise ValueError(
            f"Unknown provider {provider!r}. Available: {sorted(_PROVIDERS)}"
        ) from None

    # Anthropic can also authenticate via an `ant auth login` profile, so a
    # missing env var is only fatal for the other providers.
    if env_var and not os.environ.get(env_var) and provider != "anthropic":
        raise MissingCredentials(f"{provider}: set {env_var} to use this provider")

    import importlib

    cls = getattr(importlib.import_module(module_path), class_name)
    instance = cls(model=model)
    instance.set_effort(effort)  # raises ValueError if this adapter can't apply it
    return instance
