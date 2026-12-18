"""Provider adapter: Gemini primary, Groq fallback, Ollama for local-only development.

Keeps the existing ollama.chat(...) call signature and response shape so the
Planner, Verifier and Critic business logic remains unchanged.
"""
from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger("researchforge.llm")


class _LLMClient:
    def chat(self, *, model: str, messages: list[dict[str, str]], format: Any = None,
             options: dict | None = None, keep_alive: str | None = None,
             provider: str | None = None, **kwargs: Any) -> dict:
        options = options or {}
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        groq_key = os.getenv("GROQ_API_KEY", "").strip()

        # Optional provider override is intended for diagnostics and explicit tests.
        # Normal agent calls omit it and use Gemini-primary / Groq-fallback routing.
        if provider == "groq":
            if not groq_key:
                raise RuntimeError("GROQ_API_KEY is not configured.")
            return self._groq(messages, format, options, groq_key)
        if provider == "gemini":
            if not gemini_key:
                raise RuntimeError("GEMINI_API_KEY is not configured.")
            return self._gemini(messages, format, options, gemini_key)
        if provider not in (None, ""):
            raise ValueError("provider must be 'gemini', 'groq', or omitted for automatic fallback.")

        # Local development remains available when neither hosted key is configured.
        if not gemini_key and not groq_key:
            try:
                import ollama as local_ollama
            except ImportError as exc:
                raise RuntimeError(
                    "No LLM API keys configured. Set GEMINI_API_KEY and GROQ_API_KEY, "
                    "or install Ollama for local development."
                ) from exc
            host = os.getenv("OLLAMA_HOST")
            if host:
                local_ollama = local_ollama.Client(host=host)
            local_model = os.getenv("OLLAMA_MODEL", model if model.startswith("qwen") else "qwen2.5:3b")
            logger.info("Using local Ollama model: %s", local_model)
            return local_ollama.chat(
                model=local_model, messages=messages, format=format or "", options=options,
                keep_alive=keep_alive or "5m",
            )

        failures: list[str] = []
        if gemini_key:
            try:
                return self._gemini(messages, format, options, gemini_key)
            except Exception as exc:  # fallback for quota, rate-limit, and transient errors
                failures.append(f"Gemini: {type(exc).__name__}: {exc}")
                logger.warning("Gemini request failed; trying Groq fallback. %s", failures[-1])

        if groq_key:
            try:
                return self._groq(messages, format, options, groq_key)
            except Exception as exc:
                failures.append(f"Groq: {type(exc).__name__}: {exc}")
                logger.exception("Groq fallback failed")

        raise RuntimeError("All configured LLM providers failed. " + " | ".join(failures))

    @staticmethod
    def _gemini(messages: list[dict[str, str]], response_format: Any,
                options: dict, api_key: str) -> dict:
        from google import genai
        from google.genai import types

        model_id = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
        prompt = "\n\n".join(
            f"{m.get('role', 'user').upper()}:\n{m.get('content', '')}" for m in messages
        )
        config_args: dict[str, Any] = {
            "temperature": float(options.get("temperature", 0.2)),
            "max_output_tokens": int(options.get("num_predict", 1200)),
        }
        if response_format == "json":
            config_args["response_mime_type"] = "application/json"
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=model_id,
            contents=prompt,
            config=types.GenerateContentConfig(**config_args),
        )
        content = (response.text or "").strip()
        if not content:
            raise RuntimeError("Gemini returned an empty response.")
        logger.info("LLM provider=Gemini model=%s", model_id)
        return {"message": {"content": content}, "model": model_id, "provider": "gemini"}

    @staticmethod
    def _groq(messages: list[dict[str, str]], response_format: Any,
              options: dict, api_key: str) -> dict:
        from groq import Groq

        model_id = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
        request: dict[str, Any] = {
            "model": model_id,
            "messages": messages,
            "temperature": max(float(options.get("temperature", 0.2)), 1e-8),
            "max_completion_tokens": int(options.get("num_predict", 1200)),
        }
        if response_format == "json":
            request["response_format"] = {"type": "json_object"}
        response = Groq(api_key=api_key).chat.completions.create(**request)
        content = (response.choices[0].message.content or "").strip()
        if not content:
            raise RuntimeError("Groq returned an empty response.")
        logger.info("LLM provider=Groq model=%s", model_id)
        return {"message": {"content": content}, "model": model_id, "provider": "groq"}


# Existing agent code continues calling ollama.chat(...), without changing its logic.
ollama = _LLMClient()
