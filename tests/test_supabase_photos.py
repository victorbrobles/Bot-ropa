import json

import httpx
import pytest

from bot_ropa.adapters.persistence.supabase_photos import SupabasePhotoStorage


class FakeSupabase:
    def __init__(self, bucket_exists=False):
        self.objects, self.requests, self.bucket = {}, [], bucket_exists

    def __call__(self, req):
        self.requests.append((req.method, req.url.path, dict(req.headers)))
        path = req.url.path
        if path.endswith("/bucket/vestia-fotos"):
            return httpx.Response(200 if self.bucket else 404, json={})
        if path.endswith("/storage/v1/bucket"):
            self.bucket = True
            return httpx.Response(200, json={"name": "vestia-fotos"})
        if req.method == "POST" and "/object/vestia-fotos/" in path:
            self.objects[path.split("/object/vestia-fotos/")[1]] = req.content
            return httpx.Response(200, json={})
        if req.method == "GET" and "/object/vestia-fotos/" in path:
            key = path.split("/object/vestia-fotos/")[1]
            return httpx.Response(200, content=self.objects[key]) if key in self.objects else httpx.Response(404)
        if req.method == "DELETE":
            for p in json.loads(req.content)["prefixes"]:
                self.objects.pop(p, None)
            return httpx.Response(200, json=[])
        return httpx.Response(400)


def storage(fake):
    client = httpx.Client(transport=httpx.MockTransport(fake), headers={"apikey": "k", "Authorization": "Bearer k"})
    return SupabasePhotoStorage("https://proyecto.supabase.co", "k", client=client)


def test_save_load_delete_and_bucket_creation():
    fake = FakeSupabase()
    s = storage(fake)
    rel = s.save("u_0123456789", "abcdef0123456789", 0, b"\xff\xd8data", "image/jpeg")
    assert rel == "u_0123456789/abcdef0123456789_0.jpg"
    assert any(path.endswith("/storage/v1/bucket") for _, path, _ in fake.requests)  # creó el bucket privado
    upload = next(r for r in fake.requests if r[0] == "POST" and "/object/" in r[1])
    assert upload[2]["x-upsert"] == "true" and upload[2]["content-type"] == "image/jpeg"
    assert s.load(rel) == (b"\xff\xd8data", "image/jpeg")
    s.delete([rel, "../../etc/passwd"])
    with pytest.raises(FileNotFoundError):
        s.load(rel)
    with pytest.raises(FileNotFoundError):
        s.load("../secreto.jpg")
    with pytest.raises(ValueError):
        s.save("../x", "abcdef0123456789", 0, b"", "image/jpeg")


def test_project_url_with_extra_path_is_normalized():
    from bot_ropa.adapters.persistence.supabase_photos import project_root
    assert project_root("https://abc.supabase.co/rest/v1/") == "https://abc.supabase.co"
    assert project_root(" https://abc.supabase.co ") == "https://abc.supabase.co"
    fake = FakeSupabase()
    client = httpx.Client(transport=httpx.MockTransport(fake))
    s = SupabasePhotoStorage("https://proyecto.supabase.co/rest/v1/", "k", client=client)
    s.save("u_0123456789", "abcdef0123456789", 0, b"x", "image/jpeg")
    assert all("/rest/v1" not in path for _, path, _ in fake.requests)
    with pytest.raises(ValueError):
        project_root("proyecto.supabase.co")
