from typing import Optional

from .client import AIClient


class LLMAdapter:
    """Adapter exposing text generation to the analysis graph."""

    def __init__(self, client: Optional[AIClient] = None, **client_kwargs):
        self.client = client or AIClient(**client_kwargs)

    def generate(self, system_prompt: str, user_prompt: str, max_tokens: Optional[int] = None, temperature: Optional[float] = None) -> str:
        return self.client.call_ai(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=max_tokens,
            temperature=temperature,
        )
