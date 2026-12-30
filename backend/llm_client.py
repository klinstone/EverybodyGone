from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any, Generic, Protocol, TypeVar

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.config import Settings, get_settings
from backend.models import to_strict_json_schema

TModel = TypeVar("TModel", bound=BaseModel)

_CODE_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*\n?(.*?)\n?```\s*$", re.DOTALL)

DEFAULT_HTTP_TIMEOUT = httpx.Timeout(connect=20.0, read=120.0, write=30.0, pool=10.0)


class LLMCallAttemptLog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: str
    model: str
    response_mode: str
    status_code: int | None = None
    finish_reason: str | None = None
    latency_ms: int = 0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int = 0
    error: str | None = None


class LLMCallResult(BaseModel, Generic[TModel]):
    model_config = ConfigDict(extra="forbid")

    parsed: TModel
    raw_text: str
    model_used: str
    used_json_object_fallback: bool = False
    attempts: list[LLMCallAttemptLog] = Field(default_factory=list)


class LLMCallError(RuntimeError):
    def __init__(self, message: str, attempts: list[LLMCallAttemptLog]) -> None:
        super().__init__(message)
        self.attempts = attempts


class StructuredLLMClient(Protocol):
    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_payload: dict[str, Any],
        output_model: type[TModel],
        schema_name: str,
        model_override: str | None = None,
    ) -> LLMCallResult[TModel]: ...


def extract_json_text(raw: str) -> str:
    """Strip optional markdown code fences around JSON output."""
    text = raw.strip()
    match = _CODE_FENCE_RE.match(text)
    if match:
        return match.group(1).strip()
    return text


def _safe_reasoning_effort(effort: str) -> str:
    normalized = effort.strip().lower()
    if not normalized or normalized == "medium":
        return "low"
    return normalized


def _is_strict_schema_400(response: httpx.Response) -> bool:
    if response.status_code != 400:
        return False
    body = response.text.lower()
    keywords = (
        "json_schema",
        "strict",
        "response_format",
        "schema",
        "require_parameters",
        "parameter",
        "unsupported",
    )
    return any(k in body for k in keywords) or True


def _extract_reasoning_tokens(usage: dict[str, Any]) -> int:
    details = usage.get("completion_tokens_details")
    if isinstance(details, dict):
        raw = details.get("reasoning_tokens", 0)
        try:
            return int(raw or 0)
        except (TypeError, ValueError):
            return 0
    return 0


class OpenRouterClient:
    """Async OpenRouter client with strict JSON Schema, json_object fallback, retry, and fallback model."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: httpx.Timeout | float | None = None,
        retry_delay_seconds: float = 2.0,
    ) -> None:
        self.settings = settings or get_settings()
        self._transport = transport
        self._timeout = DEFAULT_HTTP_TIMEOUT if timeout is None else timeout
        self._retry_delay_seconds = retry_delay_seconds

    def _build_headers(self) -> dict[str, str]:
        if not self.settings.openrouter_api_key:
            raise ValueError("OPENROUTER_API_KEY is not configured")
        return {
            "Authorization": f"Bearer {self.settings.openrouter_api_key}",
            "Content-Type": "application/json",
            "X-Title": "Empty World",
        }

    def _build_body(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        schema_name: str,
        strict_schema: dict[str, Any],
        use_json_object: bool,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "reasoning": {
                "effort": _safe_reasoning_effort(self.settings.openrouter_reasoning_effort)
            },
            "max_tokens": self.settings.max_tokens,
            "top_p": self.settings.top_p,
        }

        if use_json_object:
            body["response_format"] = {"type": "json_object"}
            if self.settings.openrouter_providers:
                body["provider"] = {"order": list(self.settings.openrouter_providers)}
        else:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "strict": True,
                    "schema": strict_schema,
                },
            }
            provider_cfg: dict[str, Any] = {"require_parameters": True}
            if self.settings.openrouter_providers:
                provider_cfg["order"] = list(self.settings.openrouter_providers)
            body["provider"] = provider_cfg

        return body

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_payload: dict[str, Any],
        output_model: type[TModel],
        schema_name: str,
        model_override: str | None = None,
    ) -> LLMCallResult[TModel]:
        strict_schema = to_strict_json_schema(output_model)
        headers = self._build_headers()
        primary_model = model_override or self.settings.openrouter_model
        fallback_model = self.settings.openrouter_fallback_model

        base_user_text = json.dumps(user_payload, ensure_ascii=False)
        schema_hint = (
            "\n\nОтветь СТРОГО одним JSON-объектом, соответствующим этой JSON Schema "
            "(без markdown и лишнего текста):\n"
            + json.dumps(strict_schema, ensure_ascii=False)
        )

        # Plan: primary -> 1 retry same model with error feedback -> 1 attempt fallback model
        plan: list[tuple[str, str]] = [
            (primary_model, "primary"),
            (primary_model, "retry"),
            (fallback_model, "fallback"),
        ]

        attempts: list[LLMCallAttemptLog] = []
        last_error: str = "Unknown LLM failure"
        model_json_object_mode: dict[str, bool] = {}

        async with httpx.AsyncClient(
            transport=self._transport,
            timeout=self._timeout,
        ) as client:
            for model, stage in plan:
                if stage in ("retry", "fallback") and self._retry_delay_seconds > 0:
                    await asyncio.sleep(self._retry_delay_seconds)

                use_json_object = model_json_object_mode.get(model, False)

                for downgrade_try in range(2):
                    sys_text = system_prompt + (schema_hint if use_json_object else "")
                    messages: list[dict[str, str]] = [
                        {"role": "system", "content": sys_text},
                        {"role": "user", "content": base_user_text},
                    ]
                    if stage == "retry":
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    "Предыдущий ответ не прошёл проверку. "
                                    f"Ошибка: {last_error}. "
                                    "Исправь ответ и верни строго корректный JSON по схеме."
                                ),
                            }
                        )

                    mode_label = "json_object" if use_json_object else "json_schema_strict"
                    body = self._build_body(
                        model=model,
                        messages=messages,
                        schema_name=schema_name,
                        strict_schema=strict_schema,
                        use_json_object=use_json_object,
                    )

                    started = time.perf_counter()
                    try:
                        response = await client.post(
                            self.settings.openrouter_url,
                            headers=headers,
                            json=body,
                        )
                    except httpx.HTTPError as exc:
                        elapsed_ms = int((time.perf_counter() - started) * 1000)
                        last_error = f"HTTP error: {type(exc).__name__}: {exc}"
                        attempts.append(
                            LLMCallAttemptLog(
                                stage=stage,
                                model=model,
                                response_mode=mode_label,
                                latency_ms=elapsed_ms,
                                error=last_error,
                            )
                        )
                        break

                    elapsed_ms = int((time.perf_counter() - started) * 1000)

                    if (
                        not use_json_object
                        and downgrade_try == 0
                        and _is_strict_schema_400(response)
                    ):
                        attempts.append(
                            LLMCallAttemptLog(
                                stage=stage,
                                model=model,
                                response_mode=mode_label,
                                status_code=response.status_code,
                                latency_ms=elapsed_ms,
                                error="HTTP 400 on strict json_schema; falling back to json_object",
                            )
                        )
                        use_json_object = True
                        model_json_object_mode[model] = True
                        continue

                    if response.status_code >= 400:
                        last_error = f"HTTP {response.status_code}: {response.text[:400]}"
                        attempts.append(
                            LLMCallAttemptLog(
                                stage=stage,
                                model=model,
                                response_mode=mode_label,
                                status_code=response.status_code,
                                latency_ms=elapsed_ms,
                                error=last_error,
                            )
                        )
                        break

                    try:
                        payload = response.json()
                    except json.JSONDecodeError as exc:
                        last_error = f"Response body is not JSON: {exc}"
                        attempts.append(
                            LLMCallAttemptLog(
                                stage=stage,
                                model=model,
                                response_mode=mode_label,
                                status_code=response.status_code,
                                latency_ms=elapsed_ms,
                                error=last_error,
                            )
                        )
                        break

                    usage = payload.get("usage") or {}
                    prompt_tokens = usage.get("prompt_tokens")
                    completion_tokens = usage.get("completion_tokens")
                    reasoning_tokens = _extract_reasoning_tokens(usage)
                    choices = payload.get("choices") or []
                    if not choices:
                        last_error = "OpenRouter returned empty choices"
                        attempts.append(
                            LLMCallAttemptLog(
                                stage=stage,
                                model=model,
                                response_mode=mode_label,
                                status_code=response.status_code,
                                latency_ms=elapsed_ms,
                                prompt_tokens=prompt_tokens,
                                completion_tokens=completion_tokens,
                                reasoning_tokens=reasoning_tokens,
                                error=last_error,
                            )
                        )
                        break

                    choice = choices[0]
                    finish_reason = choice.get("finish_reason")
                    raw_content = (choice.get("message") or {}).get("content")
                    if not isinstance(raw_content, str):
                        raw_content = "" if raw_content is None else str(raw_content)

                    if finish_reason != "stop":
                        last_error = f"Unexpected finish_reason={finish_reason!r}"
                        attempts.append(
                            LLMCallAttemptLog(
                                stage=stage,
                                model=model,
                                response_mode=mode_label,
                                status_code=response.status_code,
                                finish_reason=finish_reason,
                                latency_ms=elapsed_ms,
                                prompt_tokens=prompt_tokens,
                                completion_tokens=completion_tokens,
                                reasoning_tokens=reasoning_tokens,
                                error=last_error,
                            )
                        )
                        break

                    cleaned_json = extract_json_text(raw_content)
                    if not cleaned_json:
                        last_error = "Empty message content"
                        attempts.append(
                            LLMCallAttemptLog(
                                stage=stage,
                                model=model,
                                response_mode=mode_label,
                                status_code=response.status_code,
                                finish_reason=finish_reason,
                                latency_ms=elapsed_ms,
                                prompt_tokens=prompt_tokens,
                                completion_tokens=completion_tokens,
                                reasoning_tokens=reasoning_tokens,
                                error=last_error,
                            )
                        )
                        break

                    try:
                        parsed = output_model.model_validate_json(cleaned_json)
                    except ValidationError as exc:
                        last_error = f"Validation error: {exc}"
                        attempts.append(
                            LLMCallAttemptLog(
                                stage=stage,
                                model=model,
                                response_mode=mode_label,
                                status_code=response.status_code,
                                finish_reason=finish_reason,
                                latency_ms=elapsed_ms,
                                prompt_tokens=prompt_tokens,
                                completion_tokens=completion_tokens,
                                reasoning_tokens=reasoning_tokens,
                                error=last_error[:600],
                            )
                        )
                        break

                    attempts.append(
                        LLMCallAttemptLog(
                            stage=stage,
                            model=model,
                            response_mode=mode_label,
                            status_code=response.status_code,
                            finish_reason=finish_reason,
                            latency_ms=elapsed_ms,
                            prompt_tokens=prompt_tokens,
                            completion_tokens=completion_tokens,
                            reasoning_tokens=reasoning_tokens,
                        )
                    )
                    return LLMCallResult(
                        parsed=parsed,
                        raw_text=raw_content,
                        model_used=model,
                        used_json_object_fallback=use_json_object,
                        attempts=attempts,
                    )

        raise LLMCallError(
            f"All LLM attempts failed for {schema_name}: {last_error}",
            attempts=attempts,
        )
