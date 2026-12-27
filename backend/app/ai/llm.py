import logging
from urllib.parse import urlparse

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


class LLMUnavailableError(LLMError):
    pass


def _is_local_base_url(base_url: str) -> bool:
    try:
        host = (urlparse(base_url).hostname or "").lower()
    except ValueError:
        return False
    return host in {"localhost", "127.0.0.1", "::1"}


class LLMService:
    async def generate(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> str:
        if settings.LLM_PROVIDER != "openai_compatible":
            logger.warning("llm_request_failed category=unsupported_provider")
            raise LLMUnavailableError(
                "No LLM provider is configured (LLM_PROVIDER is unsupported)."
            )
        if not settings.LLM_BASE_URL or not settings.LLM_MODEL:
            logger.warning("llm_request_failed category=missing_configuration")
            raise LLMUnavailableError(
                "No LLM provider is configured (LLM_BASE_URL and LLM_MODEL are required)."
            )
        if not settings.LLM_API_KEY and not _is_local_base_url(settings.LLM_BASE_URL):
            logger.warning("llm_request_failed category=missing_api_key")
            raise LLMUnavailableError(
                "No LLM API key is configured (LLM_API_KEY is required)."
            )

        headers = {"Content-Type": "application/json"}
        if settings.LLM_API_KEY:
            headers["Authorization"] = f"Bearer {settings.LLM_API_KEY}"

        payload: dict = {
            "model": settings.LLM_MODEL,
            "messages": messages,
            "temperature": settings.LLM_TEMPERATURE,
            "max_tokens": max_tokens if max_tokens is not None else settings.LLM_MAX_TOKENS,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        async def _post(req_payload: dict):
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(settings.LLM_TIMEOUT_SECONDS)
            ) as client:
                return await client.post(
                    settings.LLM_BASE_URL.rstrip("/") + "/chat/completions",
                    headers=headers,
                    json=req_payload,
                )

        try:
            response = await _post(payload)
            if json_mode and response.status_code == 400:
                payload.pop("response_format", None)
                response = await _post(payload)
        except httpx.TimeoutException as exc:
            logger.warning("llm_request_failed category=timeout")
            raise LLMError("AI assistant request timed out. Please try again.") from exc
        except httpx.HTTPError as exc:
            logger.warning(
                "llm_request_failed category=connection_error error_type=%s",
                type(exc).__name__,
            )
            raise LLMError("AI provider is temporarily unavailable.") from exc

        status_code = response.status_code
        if status_code in (401, 403):
            logger.warning("llm_request_failed category=auth_error status=%d", status_code)
            raise LLMUnavailableError(
                "AI assistant authentication failed. Please contact the administrator."
            )
        if status_code == 404:
            logger.warning("llm_request_failed category=model_or_endpoint_not_found status=404")
            raise LLMUnavailableError(
                "Configured AI model or endpoint is unavailable."
            )
        if status_code == 429:
            logger.warning("llm_request_failed category=rate_limited status=429")
            raise LLMError(
                "AI assistant rate limit reached. Please wait a moment and try again."
            )
        if status_code >= 500:
            logger.warning(
                "llm_request_failed category=provider_server_error status=%d",
                status_code,
            )
            raise LLMError(
                "AI provider is temporarily experiencing errors. Please try again later."
            )
        if status_code >= 400:
            logger.warning(
                "llm_request_failed category=provider_client_error status=%d",
                status_code,
            )
            raise LLMError("AI provider rejected the request. Please try again.")

        try:
            data = response.json()
            choice = data["choices"][0]
            content = choice["message"]["content"]
            finish_reason = choice.get("finish_reason")
        except Exception as exc:
            logger.warning("llm_request_failed category=malformed_response")
            raise LLMError("Malformed response received from AI provider.") from exc

        if not isinstance(content, str) or not content.strip():
            logger.warning(
                "llm_request_failed category=empty_response finish_reason=%s",
                str(finish_reason) if finish_reason is not None else "unknown",
            )
            raise LLMError("AI provider returned an empty response. Please try again.")
        return content


def get_llm_service() -> LLMService:
    return LLMService()