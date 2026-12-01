"""IA en la nube con Claude (Anthropic). De pago por uso: pensado para producción.

Por defecto usa Claude Haiku 5.5, el modelo más barato, que basta para elegir
outfits. Se puede cambiar con ANTHROPIC_MODEL. Necesita ANTHROPIC_API_KEY.
"""

from __future__ import annotations

import base64
import json
import logging

import anthropic

from ...ports.llm import LLMResult, LLMUnavailable

log = logging.getLogger(__name__)

# Precios orientativos por millón de tokens (entrada, salida). Revisar en la web de Anthropic.
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0)}


class AnthropicClient:
    name = "anthropic"

    def __init__(self, model: str = "claude-haiku-5-5", client: anthropic.AsyncAnthropic | None = None,
                 effort: str = "low"):
        self.model = model
        self._effort = effort
        self._client = client or anthropic.AsyncAnthropic(timeout=90.0, max_retries=2)

    async def complete_json(self, system, user, schema, images=None) -> LLMResult:
        content: list[dict] = []
        for data, media_type in images or []:
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": media_type, "data": base64.standard_b64encode(data).decode("ascii")}})
        content.append({"type": "text", "text": user})
        try:
            response = await self._client.messages.create(
                model=self.model,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": content}],
                output_config={"effort": self._effort, "format": {"type": "json_schema", "schema": schema}},
            )
        except anthropic.AuthenticationError as exc:
            raise LLMUnavailable("La clave de Anthropic no es válida o falta (ANTHROPIC_API_KEY)") from exc
        except anthropic.RateLimitError as exc:
            raise LLMUnavailable("Demasiadas peticiones a la IA; inténtalo en un momento") from exc
        except anthropic.APIStatusError as exc:
            log.error("Error de la API de Anthropic %s: %s", exc.status_code, exc.message)
            raise LLMUnavailable("La IA no está disponible ahora mismo") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMUnavailable("No se puede conectar con la IA") from exc
        except TypeError as exc:  # el SDK no encuentra ninguna clave configurada
            if "authentication" not in str(exc).lower():
                raise
            raise LLMUnavailable("Falta configurar la clave de Anthropic (ANTHROPIC_API_KEY)") from exc

        if response.stop_reason == "refusal":
            raise LLMUnavailable("La IA no ha podido responder a esta petición")
        if response.stop_reason == "max_tokens":
            raise LLMUnavailable("La respuesta de la IA se ha cortado")
        text = next((b.text for b in response.content if b.type == "text"), None)
        try:
            data = json.loads(text or "")
        except ValueError as exc:
            raise LLMUnavailable("La IA no ha devuelto un JSON válido") from exc
        usage = response.usage
        price_in, price_out = PRICES.get(self.model, (0, 0))
        cost = (usage.input_tokens * price_in + usage.output_tokens * price_out) / 1_000_000
        return LLMResult(data, self.model, usage.input_tokens, usage.output_tokens, round(cost, 6))

    async def aclose(self):
        await self._client.close()
