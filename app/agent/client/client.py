import json
import math
import os
import time
from urllib.parse import urlsplit

import requests


class ModelAPIError(RuntimeError):
    def __init__(self, message, *, retryable=False, status_code=None, error_type="provider_error"):
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code
        self.error_type = error_type


class AIClient:
    """Server-side client for an OpenAI-compatible Chat Completions endpoint."""

    provider = "openai_compatible"

    def __init__(self, *, model=None, api_url=None, api_key=None, timeout_seconds=None):
        self.model = (model or os.getenv("AB_AGENT_MODEL", "")).strip()
        self.api_url = (api_url or os.getenv("AB_AGENT_API_URL", "https://api.openai.com/v1")).strip().rstrip("/")
        self._api_key = (api_key or os.getenv("AB_AGENT_API_KEY", "")).strip()
        self._timeout = timeout_seconds if timeout_seconds is not None else os.getenv("AB_AGENT_TIMEOUT_SECONDS", "90")
        try:
            self._url = urlsplit(self.api_url)
            _ = self._url.port  # Validate the port as part of configuration parsing.
        except ValueError:
            self._url = urlsplit("")
        self._local = self._url.hostname in {"localhost", "127.0.0.1", "::1"}

    def configuration_errors(self):
        missing = []
        if not self.model:
            missing.append("AB_AGENT_MODEL")
        if not self._api_key and not self._local:
            missing.append("AB_AGENT_API_KEY")
        if (
            not self._url.hostname or self._url.username or self._url.password
            or self._url.query or self._url.fragment
            or not (self._url.scheme == "https" or (self._local and self._url.scheme == "http"))
        ):
            missing.append("AB_AGENT_API_URL")
        return missing

    def _request(self, payload, *, stream, timeout_seconds=None):
        missing = self.configuration_errors()
        if missing:
            raise ModelAPIError("请检查后端模型配置：" + "、".join(missing), error_type="configuration_error")
        try:
            timeout = float(self._timeout)
            if timeout_seconds is not None:
                timeout = min(timeout, timeout_seconds)
            if not math.isfinite(timeout) or timeout <= 0:
                raise ValueError
        except (ValueError, TypeError):
            raise ModelAPIError("AB_AGENT_TIMEOUT_SECONDS 必须是正数。", error_type="configuration_error") from None
        endpoint = self.api_url
        if not endpoint.endswith("/chat/completions"):
            endpoint += "/chat/completions"
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        try:
            response = requests.post(endpoint, headers=headers, json=payload, timeout=timeout,
                                     stream=stream, allow_redirects=False)
        except requests.exceptions.Timeout:
            raise ModelAPIError("模型响应超时。", retryable=True, error_type="timeout") from None
        except requests.exceptions.RequestException:
            raise ModelAPIError("无法连接模型服务，请检查接口地址和网络。", retryable=True,
                                error_type="connection_error") from None
        if not 200 <= response.status_code < 300:
            status = response.status_code
            response.close()
            hints = {
                400: "请检查模型是否支持 Chat Completions 和请求参数。",
                401: "请检查后端配置的 API Key。",
                403: "请检查 API Key 的访问权限。",
                404: "请检查 API 地址和模型标识。",
                429: "请检查调用额度或稍后重试。",
                503: "模型服务暂时不可用，请稍后重试。",
            }
            raise ModelAPIError(f"模型服务返回 HTTP {status}。{hints.get(status, '')}",
                                retryable=status == 429 or status >= 500, status_code=status, error_type="http_error")
        return response

    def call_chat(self, *, messages, max_tokens=None, temperature=None, max_retries=1,
                  retry_delay=1.0, stream=False, response_format="text", timeout_seconds=None):
        payload = {"model": self.model, "messages": messages, "stream": stream}
        if max_tokens is not None:
            token_field = "max_completion_tokens" if self._url.hostname == "api.openai.com" else "max_tokens"
            payload[token_field] = max_tokens
        if temperature is not None:
            payload["temperature"] = temperature
        if response_format == "json":
            payload["response_format"] = {"type": "json_object"}

        attempts = max(1, max_retries)
        for attempt in range(attempts):
            try:
                response = self._request(payload, stream=stream, timeout_seconds=timeout_seconds)
                break
            except ModelAPIError as exc:
                if not exc.retryable or attempt == attempts - 1:
                    return {"error": str(exc), "provider": self.provider,
                            "retryable": exc.retryable, "status_code": exc.status_code, "error_type": exc.error_type}
                time.sleep(retry_delay * 2 ** attempt)
        if stream:
            return self._iter_text(response)
        try:
            with response:
                data = response.json()
            if isinstance(data, dict) and data.get("success") is False:
                if str(data.get("status")) == "10001" and data.get("message") == "模型不存在":
                    return {"error": "模型服务返回「模型不存在」。请核对 AB_AGENT_MODEL 对应的当前模型标识。",
                            "provider": self.provider, "error_type": "model_unavailable"}
                return {"error": "模型服务返回业务错误。请检查模型标识、访问权限或调用额度。",
                        "provider": self.provider, "error_type": "business_error"}
            choice = data["choices"][0]
            message = choice["message"]
            text = message.get("content")
            if not isinstance(text, str) or not text.strip():
                finish_reason = choice.get("finish_reason")
                truncated = finish_reason == "length"
                return {
                    "error": "输出达到长度上限，模型未返回正文。" if truncated else "模型未返回正文。",
                    "provider": self.provider,
                    "error_type": "output_limit" if truncated else "empty_response",
                    "finish_reason": finish_reason,
                    "usage": data.get("usage") or {},
                    "reasoning_only": bool(message.get("reasoning_content")),
                }
            return {
                "text": text,
                "finish_reason": choice.get("finish_reason"),
                "usage": data.get("usage") or {},
                "provider": self.provider,
                "raw_model_meta": {"model_name": data.get("model", self.model)},
                "auth_method": "api_key" if self._api_key else "local",
            }
        except (AttributeError, KeyError, IndexError, TypeError, ValueError):
            return {"error": "模型服务返回的回复格式无效。", "provider": self.provider, "error_type": "invalid_response"}

    @staticmethod
    def _iter_text(response):
        try:
            with response:
                response.encoding = "utf-8"
                for line in response.iter_lines(decode_unicode=True):
                    if not line or not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        return
                    data = json.loads(payload)
                    if "error" in data:
                        raise ValueError
                    for choice in data.get("choices", []):
                        content = choice.get("delta", {}).get("content")
                        if content:
                            yield content
                        if choice.get("finish_reason") == "length":
                            raise ModelAPIError("模型回复超过输出长度限制。", error_type="output_limit")
            raise ModelAPIError("模型流式回复提前中断。", retryable=True)
        except (requests.exceptions.RequestException, AttributeError, TypeError, ValueError):
            raise ModelAPIError("模型流式回复中断或格式无效。", retryable=True) from None

    def call_ai(self, system_prompt, user_prompt, response_format="text", max_tokens=None,
                temperature=None, max_retries=1, retry_delay=1.0, *, timeout_seconds=None):
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_prompt})
        result = self.call_chat(
            messages=messages, max_tokens=max_tokens, temperature=temperature,
            max_retries=max_retries, retry_delay=retry_delay, response_format=response_format,
            timeout_seconds=timeout_seconds,
        )
        if result.get("error"):
            raise ModelAPIError(result["error"], retryable=result.get("retryable", False),
                                status_code=result.get("status_code"),
                                error_type=result.get("error_type", "provider_error"))
        if result.get("finish_reason") == "length":
            raise ModelAPIError("模型回复超过输出长度限制。")
        return result["text"]
