import json
import time

import pytest
from fastapi.testclient import TestClient

from bot_ropa.application.accounts import AccountService
from bot_ropa.adapters.persistence.sqlite_users import SqliteUserRepository
from bot_ropa.config import Settings
from bot_ropa.domain.accounts import AccountError, hash_password, verify_password
from bot_ropa.main import create_app
from conftest import FakeProductReader, FakeWeather

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64
ME = {"email": "Victor@Example.com", "password": "una-clave-larga", "name": "Víctor"}


def make_app(tmp_path, **kw):
    settings = Settings(database_path=str(tmp_path / "v.db"), photos_dir=str(tmp_path / "fotos"), **kw)
    return create_app(settings, provider=FakeWeather(now=time.time()), product_reader=FakeProductReader(), llm=False)


def add_item(client, name):
    res = client.post("/api/wardrobe/items", data={"details": json.dumps({"name": name, "base_type": "sudadera"})},
                      files=[("photos", ("a.jpg", JPEG, "image/jpeg"))])
    assert res.status_code == 201, res.text
    return res.json()


def names(client):
    return [i["details"]["name"] for i in client.get("/api/wardrobe/items").json()["items"]]


def test_password_hash_is_salted_and_verifiable():
    a, b = hash_password("secreto123"), hash_password("secreto123")
    assert a != b and "secreto123" not in a
    assert verify_password("secreto123", a) and not verify_password("otra-cosa", a)
    assert not verify_password("x", "basura")


def test_without_session_data_is_private(tmp_path):
    c = TestClient(make_app(tmp_path, require_login=True))
    assert c.get("/api/auth/config").json() == {"login_required": True, "code_required": False}
    assert c.get("/api/auth/me").status_code == 401
    assert c.get("/api/wardrobe/items").status_code == 401
    assert c.get("/api/outfits").status_code == 401
    assert c.get("/api/explore/profile").status_code == 401


def test_register_login_logout_and_isolation(tmp_path):
    app = make_app(tmp_path, require_login=True)
    phone, laptop, other = TestClient(app), TestClient(app), TestClient(app)

    res = phone.post("/api/auth/register", json=ME)
    assert res.status_code == 201 and res.json()["email"] == "victor@example.com"
    assert "httponly" in res.headers["set-cookie"].lower()
    add_item(phone, "Sudadera gris")

    # Mismo usuario en otro dispositivo: mismos datos.
    assert laptop.post("/api/auth/login", json={"email": "victor@example.com", "password": "mala-clave"}).status_code == 401
    assert laptop.post("/api/auth/login", json={"email": ME["email"], "password": ME["password"]}).status_code == 200
    assert laptop.get("/api/auth/me").json()["name"] == "Víctor"
    assert names(laptop) == ["Sudadera gris"]
    item = laptop.get("/api/wardrobe/items").json()["items"][0]
    assert laptop.get(item["photos"][0]).content == JPEG

    # Otro usuario no ve nada ni puede tocar lo del primero.
    assert other.post("/api/auth/register", json={**ME, "email": "ana@example.com", "name": "Ana"}).status_code == 201
    assert names(other) == []
    assert other.get(item["photos"][0]).status_code == 404
    assert other.delete(f"/api/wardrobe/items/{item['id']}").status_code == 404
    other.put("/api/explore/profile", json={"styles": ["deportivo"]})
    assert phone.get("/api/explore/profile").json()["styles"] != ["deportivo"]

    # Email repetido
    assert other.post("/api/auth/register", json=ME).status_code == 422

    assert laptop.post("/api/auth/logout").status_code == 204
    assert laptop.get("/api/wardrobe/items").status_code == 401
    assert names(phone) == ["Sudadera gris"]  # cerrar sesión en un dispositivo no afecta al otro


def test_first_account_claims_data_created_before_accounts(tmp_path):
    before = TestClient(make_app(tmp_path, require_login=False))
    add_item(before, "Chaqueta vaquera")
    before.put("/api/explore/profile", json={"styles": ["casual"]})

    app = make_app(tmp_path, require_login=True)
    me, second = TestClient(app), TestClient(app)
    assert me.post("/api/auth/register", json=ME).status_code == 201
    assert names(me) == ["Chaqueta vaquera"]
    assert me.get("/api/explore/profile").json()["styles"] == ["casual"]
    item = me.get("/api/wardrobe/items").json()["items"][0]
    assert me.get(item["photos"][0]).content == JPEG

    assert second.post("/api/auth/register", json={**ME, "email": "b@example.com"}).status_code == 201
    assert names(second) == []


def test_registration_code(tmp_path):
    c = TestClient(make_app(tmp_path, require_login=True, registration_code="vestia-amigos"))
    assert c.get("/api/auth/config").json()["code_required"] is True
    assert c.post("/api/auth/register", json=ME).status_code == 422
    assert c.post("/api/auth/register", json={**ME, "code": "otro"}).status_code == 422
    assert c.post("/api/auth/register", json={**ME, "code": "vestia-amigos"}).status_code == 201


@pytest.mark.parametrize("email,password,name", [("no-es-email", "clave-larga", "A"), ("a@b.com", "corta", "A"),
                                                 ("a@b.com", "clave-larga", "  ")])
def test_registration_validation(tmp_path, email, password, name):
    service = AccountService(SqliteUserRepository(":memory:"))
    with pytest.raises(AccountError):
        service.register(email, password, name)


def test_login_is_locked_after_many_failures():
    clock = [1000.0]
    service = AccountService(SqliteUserRepository(":memory:"), clock=lambda: clock[0])
    service.register("a@b.com", "clave-larga", "A")
    for _ in range(8):
        with pytest.raises(AccountError, match="incorrectos"):
            service.login("a@b.com", "mal", "1.2.3.4")
    with pytest.raises(AccountError, match="Demasiados"):
        service.login("a@b.com", "clave-larga", "1.2.3.4")
    clock[0] += 901
    assert service.login("a@b.com", "clave-larga", "1.2.3.4")[0].email == "a@b.com"


def test_sessions_expire():
    clock = [1000.0]
    service = AccountService(SqliteUserRepository(":memory:"), clock=lambda: clock[0])
    _, token = service.register("a@b.com", "clave-larga", "A")
    assert service.user_for(token).email == "a@b.com"
    clock[0] += 31 * 86400
    assert service.user_for(token) is None
