from __future__ import annotations

from typing import AsyncIterator, Optional

from google import genai
from google.genai import types

from . import config


class GeminiClient:
    """Thin async wrapper around the google-genai SDK.

    One client instance is reused for the lifetime of the process."""

    def __init__(self, api_key: Optional[str] = None) -> None:
        key = api_key or config.GEMINI_API_KEY
        if not key:
            raise RuntimeError(
                "GEMINI_API_KEY is not set. Copy .env.example to .env and fill it in."
            )
        self._client = genai.Client(api_key=key)

    async def generate_json(
        self,
        model: str,
        user_prompt: str,
        system: Optional[str] = None,
        temperature: float = 0.1,
    ) -> str:
        cfg = types.GenerateContentConfig(
            response_mime_type="application/json",
            system_instruction=system,
            temperature=temperature,
        )
        resp = await self._client.aio.models.generate_content(
            model=model,
            contents=user_prompt,
            config=cfg,
        )
        return resp.text or ""

    async def stream_text(
        self,
        model: str,
        user_prompt: str,
        system: Optional[str] = None,
        history: Optional[list[dict]] = None,
        temperature: float = 0.7,
    ) -> AsyncIterator[str]:
        cfg = types.GenerateContentConfig(
            system_instruction=system,
            temperature=temperature,
        )
        contents: list = []
        if history:
            for msg in history:
                contents.append(
                    types.Content(
                        role=msg["role"],
                        parts=[types.Part.from_text(text=msg["content"])],
                    )
                )
        contents.append(
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=user_prompt)],
            )
        )
        stream = await self._client.aio.models.generate_content_stream(
            model=model,
            contents=contents,
            config=cfg,
        )
        async for chunk in stream:
            if chunk.text:
                yield chunk.text


_client: Optional[GeminiClient] = None


def get_client() -> GeminiClient:
    global _client
    if _client is None:
        _client = GeminiClient()
    return _client
