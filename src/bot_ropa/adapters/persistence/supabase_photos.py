"""Fotos en Supabase Storage (bucket privado: solo el servidor puede leerlas).

Usa la API REST de Supabase Storage con la clave secreta del proyecto
(service_role / secret key), que NUNCA debe llegar al navegador: las fotos se
sirven a través de la app, comprobando que son del usuario.
"""

from __future__ import annotations

import logging
import re
from urllib.parse import quote

import httpx

from .photos import EXTENSIONS, MEDIA_TYPES

log = logging.getLogger(__name__)
_SAFE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_PATH = re.compile(r"^[A-Za-z0-9_-]{8,64}/[A-Za-z0-9_-]{8,64}_\d+\.(jpg|png|webp)$")


def project_root(url: str) -> str:
    """Solo https://xxxx.supabase.co, aunque se copie con /rest/v1 u otra ruta (la pantalla «Data API» la muestra así)."""
    from urllib.parse import urlsplit
    parts = urlsplit(url.strip())
    if not parts.scheme or not parts.netloc:
        raise ValueError("SUPABASE_URL debe ser del tipo https://xxxx.supabase.co")
    return f"{parts.scheme}://{parts.netloc}"


class SupabasePhotoStorage:
    def __init__(self, url: str, key: str, bucket: str = "vestia-fotos", client: httpx.Client | None = None):
        self._base = project_root(url) + "/storage/v1"
        self._bucket = bucket
        # Claves nuevas (sb_secret_…) van solo en «apikey»; las antiguas (service_role, JWT) también como Bearer.
        headers = {"apikey": key} if key.startswith("sb_") else {"apikey": key, "Authorization": f"Bearer {key}"}
        self._client = client or httpx.Client(timeout=20.0, headers=headers)
        self._bucket_ready = False

    def _ensure_bucket(self) -> None:
        if self._bucket_ready:
            return
        res = self._client.get(f"{self._base}/bucket/{self._bucket}")
        if res.status_code != 200:
            created = self._client.post(f"{self._base}/bucket", json={"id": self._bucket, "name": self._bucket, "public": False})
            if created.status_code >= 400 and "exist" not in created.text.lower():
                raise RuntimeError(f"No se ha podido crear el bucket de fotos en Supabase: {created.text[:200]}")
        self._bucket_ready = True

    def save(self, owner_id: str, item_id: str, index: int, data: bytes, media_type: str) -> str:
        if not (_SAFE.match(owner_id) and _SAFE.match(item_id)):
            raise ValueError("Identificador no válido")
        self._ensure_bucket()
        rel = f"{owner_id}/{item_id}_{index}.{EXTENSIONS[media_type]}"
        res = self._client.post(f"{self._base}/object/{self._bucket}/{quote(rel)}", content=data,
                                headers={"Content-Type": media_type, "x-upsert": "true"})
        if res.status_code >= 400:
            raise RuntimeError(f"No se ha podido guardar la foto en Supabase: {res.status_code} {res.text[:200]}")
        return rel

    def load(self, rel: str) -> tuple[bytes, str]:
        if not _PATH.match(rel):
            raise FileNotFoundError(rel)
        res = self._client.get(f"{self._base}/object/{self._bucket}/{quote(rel)}")
        if res.status_code != 200:
            raise FileNotFoundError(rel)
        return res.content, MEDIA_TYPES[rel.rsplit(".", 1)[1]]

    def delete(self, paths: list[str]) -> None:
        valid = [p for p in paths if _PATH.match(p)]
        if not valid:
            return
        res = self._client.request("DELETE", f"{self._base}/object/{self._bucket}", json={"prefixes": valid})
        if res.status_code >= 400:
            log.warning("No se han podido borrar fotos en Supabase: %s", res.text[:200])
