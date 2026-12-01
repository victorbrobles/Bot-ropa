import base64

from fastapi.testclient import TestClient

from bot_ropa.config import Settings
from bot_ropa.main import create_app
from conftest import FakeProductReader, FakeWeather


def basic(user, pwd):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{pwd}".encode()).decode()}


def client(**auth):
    return TestClient(create_app(Settings(**auth), provider=FakeWeather(), product_reader=FakeProductReader()))


def test_app_is_open_without_credentials_configured():
    assert client().get("/").status_code == 200


def test_basic_auth_protects_everything_but_health():
    c = client(basic_auth_user="victor", basic_auth_password="s3cr3t")
    assert c.get("/api/health").status_code == 200
    res = c.get("/")
    assert res.status_code == 401 and "Basic" in res.headers["www-authenticate"]
    assert c.get("/api/options").status_code == 401
    assert c.get("/", headers=basic("victor", "mal")).status_code == 401
    assert c.get("/", headers=basic("victor", "s3cr3t")).status_code == 200
    assert c.get("/api/options", headers=basic("victor", "s3cr3t")).status_code == 200
    assert c.get("/", headers={"Authorization": "Basic %%%"}).status_code == 401


def test_too_many_failures_block_the_ip():
    c = client(basic_auth_user="victor", basic_auth_password="s3cr3t")
    for _ in range(10):
        c.get("/", headers=basic("victor", "nope"))
    assert c.get("/", headers=basic("victor", "s3cr3t")).status_code == 429
