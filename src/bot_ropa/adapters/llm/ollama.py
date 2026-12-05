"""IA local con Ollama (https://ollama.com): gratis y sin enviar datos fuera.

Requiere tener Ollama abierto y el modelo descargado, p. ej.:  ollama pull qwen2.5:14b
"""

from __future__ import annotations

import base64
import json
import logging

import httpx

from ...ports.llm import LLMResult, LLMUnavailable

log = logging.getLogger(__name__)


class OllamaClient:
    name = "ollama"

    def __init__(self, model: str = "qwen2.5:14b", base_url: str = "http://localhost:11434",
                 client: httpx.AsyncClient | None = None, timeout: float = 180.0, vision_model: str | None = None):
        self.model = model
        self.vision_model = vision_model
        self._url = base_url.rstrip("/") + "/api/chat"
        self._client = client or httpx.AsyncClient(timeout=timeout)

    async def complete_json(self, system, user, schema, images=None) -> LLMResult:
        message = {"role": "user", "content": user}
        model = self.model
        if images:
            if not self.vision_model:
                raise LLMUnavailable("El modelo local no ve imágenes: instala uno de visión (ollama pull qwen2.5vl:7b) "
                                     "y ponlo en OLLAMA_VISION_MODEL")
            model = self.vision_model
            message["images"] = [base64.b64encode(data).decode("ascii") for data, _ in images]
        payload = {
            "model": model,
            "messages": [
                # Los modelos pequeños siguen mejor el formato si también ven el esquema.
                {"role": "system", "content": f"{system}\n\nResponde SOLO con JSON que cumpla este esquema:\n"
                                              f"{json.dumps(schema, ensure_ascii=False)}"},
                message,
            ],
            "format": schema,  # salida estructurada de Ollama (JSON schema)
            "stream": False,
            "options": {"temperature": 0.4},
        }
        try:
            res = await self._client.post(self._url, json=payload)
        except httpx.HTTPError as exc:
            raise LLMUnavailable("No se puede conectar con Ollama. ¿Está abierto?") from exc
        if res.status_code == 404:
            raise LLMUnavailable(f"Ollama no tiene el modelo «{model}». Ejecuta: ollama pull {model}")
        if res.status_code >= 400:
            raise LLMUnavailable(f"Ollama ha devuelto un error ({res.status_code})")
        try:
            body = res.json()
            data = json.loads(body["message"]["content"])
        except (ValueError, KeyError, TypeError) as exc:
            log.warning("Respuesta de Ollama no válida: %s", res.text[:300])
            raise LLMUnavailable("La IA local no ha devuelto un JSON válido") from exc
        if not isinstance(data, dict):
            raise LLMUnavailable("La IA local no ha devuelto un objeto JSON")
        return LLMResult(data, f"ollama/{model}", body.get("prompt_eval_count", 0), body.get("eval_count", 0))

    async def aclose(self):
        await self._client.aclose()
