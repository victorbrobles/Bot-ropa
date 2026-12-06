"""Datos sacados del propio enlace cuando la tienda no deja leer su web."""

from fastapi.testclient import TestClient

from bot_ropa.domain.product_link import product_from_link
from conftest import FakeProductReader
from test_wardrobe_api import make_client  # noqa: F401  (fixture)

ASOS = ("https://www.asos.com/es/asos-design/camiseta-blanca-extragrande-con-estampado-grafico-y-de-texto-"
        "de-asos-design/prd/209062042")


def test_asos_link():
    p = product_from_link(ASOS)
    assert p.name == "Camiseta blanca extragrande con estampado gráfico y de texto"
    assert p.brand == "ASOS DESIGN" and p.reference == "209062042"


def test_other_shops():
    zara = product_from_link("https://www.zara.com/es/es/jersey-punto-basico-p04331410.html?v1=1")
    assert (zara.name, zara.brand, zara.reference) == ("Jersey punto básico", "Zara", "04331410")
    pb = product_from_link("https://www.pullandbear.com/es/pantalon-wide-leg-denim-l07685510")
    assert (pb.name, pb.brand, pb.reference) == ("Pantalón wide leg denim", "Pull&Bear", "07685510")
    nike = product_from_link("https://www.asos.com/es/nike/sudadera-negra-con-capucha-y-logo-pequeno-de-nike/prd/201234567")
    assert nike.brand == "Nike" and nike.name == "Sudadera negra con capucha y logo pequeño"
    zalando = product_from_link("https://www.zalando.es/levis-501-original-vaqueros-rectos-le222n01h-k11.html")
    assert "le222n01h" not in zalando.name and zalando.brand is None


def test_links_without_a_name_give_nothing():
    assert product_from_link("https://www2.hm.com/es_es/productpage.1234567001.html") is None
    assert product_from_link("https://tienda.example/p/12345678") is None
    assert product_from_link("ftp://x/y-z-w") is None


def test_blocked_shop_still_identifies_from_the_link(make_client):  # noqa: F811
    c = TestClient(make_client(reader=FakeProductReader(error="Esa tienda no deja leer su web automáticamente.")))
    res = c.post("/api/wardrobe/analyze", json={"product_url": ASOS}).json()
    cand = res["candidate"]
    assert cand["base_type"] == "camiseta_estampada" and cand["brand"] == "ASOS DESIGN"
    assert cand["reference"] == "209062042" and cand["colors"][0]["palette_id"] == "blanco"
    assert res["provenance"]["brand"] == "enlace"
    assert "propio enlace" in res["message"]
