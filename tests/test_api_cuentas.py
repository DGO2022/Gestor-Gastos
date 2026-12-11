"""Cuentas y sesiones: registrarse, entrar, salir y que cada persona vea solo lo suyo."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import main
from app.main import app
from tests.conftest import CLAVE, registrar

ANA = {"usuario": "ana", "clave": CLAVE}
GASTO = {"monto": "10", "categoria": "Otros", "fecha": "2026-06-10", "nota": "de prueba"}


def cookie_de_sesion(respuesta) -> str:
    return respuesta.headers["set-cookie"]


# --- crear cuenta --------------------------------------------------------


def test_crear_cuenta_devuelve_201_y_deja_la_sesion_iniciada(anonimo):
    respuesta = anonimo.post("/api/cuentas", json=ANA)

    assert respuesta.status_code == 201
    assert respuesta.json() == {"usuario": "ana", "es_admin": False}
    assert anonimo.get("/api/sesion").json() == {"usuario": "ana", "es_admin": False}


def test_el_nombre_de_usuario_se_guarda_en_minusculas_y_sin_espacios(anonimo):
    respuesta = anonimo.post("/api/cuentas", json={"usuario": "  Ana.Perez  ", "clave": CLAVE})

    assert respuesta.json() == {"usuario": "ana.perez", "es_admin": False}


@pytest.mark.parametrize(
    "usuario", ["ab", "a" * 31, "ana perez", "añá", "ana@correo.com", "", None, 5]
)
def test_un_nombre_de_usuario_no_valido_se_rechaza(anonimo, usuario):
    respuesta = anonimo.post("/api/cuentas", json={"usuario": usuario, "clave": CLAVE})

    assert respuesta.status_code == 422
    assert respuesta.json() == {
        "detail": [
            {
                "campo": "usuario",
                "mensaje": "Usa de 3 a 30 caracteres: letras sin tilde, números, punto o guion",
            }
        ]
    }


@pytest.mark.parametrize("clave", ["corta", "1234567", "", None, 12345678])
def test_una_clave_de_menos_de_8_caracteres_se_rechaza(anonimo, clave):
    respuesta = anonimo.post("/api/cuentas", json={"usuario": "ana", "clave": clave})

    assert respuesta.status_code == 422
    assert respuesta.json() == {
        "detail": [{"campo": "clave", "mensaje": "La contraseña debe tener al menos 8 caracteres"}]
    }


def test_una_clave_enorme_se_rechaza(anonimo):
    respuesta = anonimo.post("/api/cuentas", json={"usuario": "ana", "clave": "x" * 129})

    assert respuesta.status_code == 422
    assert respuesta.json()["detail"][0]["mensaje"] == (
        "La contraseña no puede superar los 128 caracteres"
    )


@pytest.mark.parametrize("repetido", ["ana", "ANA", " Ana "])
def test_no_puede_haber_dos_cuentas_con_el_mismo_nombre(cliente, repetido):
    respuesta = TestClient(app).post("/api/cuentas", json={"usuario": repetido, "clave": CLAVE})

    assert respuesta.status_code == 422
    assert respuesta.json() == {
        "detail": [{"campo": "usuario", "mensaje": "Ese nombre de usuario ya está en uso"}]
    }
    assert "set-cookie" not in respuesta.headers


def test_con_el_registro_cerrado_no_se_crean_cuentas(anonimo, monkeypatch):
    monkeypatch.setenv("GASTOS_REGISTRO", "cerrado")

    respuesta = anonimo.post("/api/cuentas", json=ANA)

    assert respuesta.status_code == 403
    assert respuesta.json() == {"detail": "El registro de cuentas nuevas está cerrado"}
    assert anonimo.get("/api/config").json()["registro_abierto"] is False
    assert anonimo.post("/api/sesion", json=ANA).status_code == 401  # no se creó


def test_con_el_registro_cerrado_las_cuentas_que_ya_existen_siguen_entrando(cliente, monkeypatch):
    monkeypatch.setenv("GASTOS_REGISTRO", "cerrado")

    assert TestClient(app).post("/api/sesion", json=ANA).status_code == 200


# --- cómo se guardan los secretos ----------------------------------------


def test_la_clave_nunca_se_guarda_en_claro(cliente, conexion):
    guardado = conexion.ejecutar("SELECT clave_hash FROM usuarios").fetchone()["clave_hash"]

    assert CLAVE not in guardado
    assert guardado.startswith("scrypt$")


def test_el_token_de_sesion_se_guarda_solo_como_huella(anonimo, conexion):
    token = anonimo.post("/api/cuentas", json=ANA).cookies["sesion"]

    guardado = conexion.ejecutar("SELECT token_hash FROM sesiones").fetchone()["token_hash"]

    assert guardado != token
    assert len(guardado) == 64


def test_la_cookie_de_sesion_no_es_accesible_desde_javascript_ni_desde_otras_webs(anonimo):
    cookie = cookie_de_sesion(anonimo.post("/api/cuentas", json=ANA))

    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert "Max-Age=2592000" in cookie  # 30 días
    assert "Secure" not in cookie  # en local (http) no puede exigir conexión cifrada


def test_en_https_la_cookie_solo_viaja_cifrada(base_de_datos):
    with TestClient(app, base_url="https://gastos.example") as en_produccion:
        respuesta = en_produccion.post("/api/cuentas", json=ANA)

    assert "Secure" in cookie_de_sesion(respuesta)
    assert respuesta.headers["strict-transport-security"] == "max-age=31536000"


# --- iniciar y cerrar sesión ---------------------------------------------


def test_iniciar_sesion_con_la_clave_correcta(cliente):
    otro_navegador = TestClient(app)

    respuesta = otro_navegador.post("/api/sesion", json={"usuario": " ANA ", "clave": CLAVE})

    assert respuesta.status_code == 200
    assert respuesta.json() == {"usuario": "ana", "es_admin": False}
    assert otro_navegador.get("/api/sesion").json() == {"usuario": "ana", "es_admin": False}


@pytest.mark.parametrize(
    "acceso",
    [
        {"usuario": "ana", "clave": "clave-equivocada"},
        {"usuario": "ana", "clave": ""},
        {"usuario": "nadie", "clave": CLAVE},
        {"usuario": "", "clave": ""},
    ],
    ids=["clave-mala", "clave-vacia", "usuario-inexistente", "todo-vacio"],
)
def test_un_acceso_incorrecto_da_401_sin_decir_que_fallo(cliente, acceso):
    respuesta = TestClient(app).post("/api/sesion", json=acceso)

    assert respuesta.status_code == 401
    assert respuesta.json() == {"detail": "Usuario o contraseña incorrectos"}
    assert "set-cookie" not in respuesta.headers


def test_cerrar_sesion_invalida_la_cookie_en_el_servidor(cliente):
    token = cliente.cookies["sesion"]

    respuesta = cliente.delete("/api/sesion")

    assert respuesta.status_code == 204
    assert cliente.get("/api/sesion").status_code == 401
    robada = TestClient(app, cookies={"sesion": token})  # aunque alguien guardara la cookie vieja
    assert robada.get("/api/sesion").status_code == 401


def test_cerrar_sesion_sin_tenerla_iniciada_no_falla(anonimo):
    assert anonimo.delete("/api/sesion").status_code == 204


def test_cerrar_sesion_en_un_navegador_no_la_cierra_en_otro(cliente):
    en_el_movil = TestClient(app)
    en_el_movil.post("/api/sesion", json=ANA)

    cliente.delete("/api/sesion")

    assert en_el_movil.get("/api/sesion").status_code == 200


def test_la_sesion_caduca_a_los_30_dias(cliente, monkeypatch):
    ahora_real = main.ahora

    monkeypatch.setattr(main, "ahora", lambda: ahora_real() + timedelta(days=29, hours=23))
    assert cliente.get("/api/sesion").status_code == 200

    monkeypatch.setattr(main, "ahora", lambda: ahora_real() + timedelta(days=30, minutes=1))
    assert cliente.get("/api/sesion").status_code == 401


def test_al_entrar_se_limpian_las_sesiones_caducadas(cliente, conexion, monkeypatch):
    ahora_real = main.ahora
    monkeypatch.setattr(main, "ahora", lambda: ahora_real() + timedelta(days=31))

    TestClient(app).post("/api/sesion", json=ANA)

    assert conexion.ejecutar("SELECT COUNT(*) AS n FROM sesiones").fetchone()["n"] == 1


@pytest.mark.parametrize("token", ["", "inventado", "x" * 500, "'; DROP TABLE sesiones; --"])
def test_una_cookie_inventada_no_da_acceso(cliente, token):
    intruso = TestClient(app, cookies={"sesion": token})

    assert intruso.get("/api/sesion").status_code == 401
    assert intruso.get("/api/gastos").status_code == 401


# --- freno contra quien prueba contraseñas -------------------------------


def test_tras_10_fallos_seguidos_hay_que_esperar(cliente):
    intruso = TestClient(app)
    for _ in range(10):
        assert (
            intruso.post("/api/sesion", json={"usuario": "ana", "clave": "probando"}).status_code
            == 401
        )

    respuesta = intruso.post("/api/sesion", json=ANA)  # ni con la clave buena

    assert respuesta.status_code == 429
    assert respuesta.json() == {"detail": "Demasiados intentos fallidos. Espera 15 minutos."}


def test_el_freno_de_un_usuario_no_afecta_a_los_demas(cliente, otro_cliente):
    intruso = TestClient(app)
    for _ in range(10):
        intruso.post("/api/sesion", json={"usuario": "ana", "clave": "probando"})

    assert intruso.post("/api/sesion", json={"usuario": "beto", "clave": CLAVE}).status_code == 200
    assert cliente.get("/api/gastos").status_code == 200  # la sesión ya abierta de ana sigue viva


def test_un_acceso_correcto_pone_el_contador_a_cero(cliente):
    navegador = TestClient(app)
    for _ in range(9):
        navegador.post("/api/sesion", json={"usuario": "ana", "clave": "probando"})
    assert navegador.post("/api/sesion", json=ANA).status_code == 200

    for _ in range(9):
        navegador.post("/api/sesion", json={"usuario": "ana", "clave": "probando"})

    assert navegador.post("/api/sesion", json=ANA).status_code == 200


# --- sin sesión no se entra a nada ---------------------------------------


@pytest.mark.parametrize(
    ("metodo", "ruta"),
    [
        ("GET", "/api/sesion"),
        ("GET", "/api/gastos"),
        ("POST", "/api/gastos"),
        ("GET", "/api/gastos/1"),
        ("PUT", "/api/gastos/1"),
        ("DELETE", "/api/gastos/1"),
        ("GET", "/api/resumen/mensual"),
        ("GET", "/api/resumen/categorias"),
    ],
)
def test_sin_sesion_la_api_responde_401(anonimo, metodo, ruta):
    respuesta = anonimo.request(metodo, ruta, json=GASTO)

    assert respuesta.status_code == 401
    assert respuesta.json() == {"detail": "Inicia sesión para continuar"}


@pytest.mark.parametrize("ruta", ["/", "/static/app.js", "/api/config", "/api/salud"])
def test_la_pagina_y_lo_publico_se_ven_sin_sesion(anonimo, ruta):
    assert anonimo.get(ruta).status_code == 200


# --- cada persona ve solo lo suyo ----------------------------------------


@pytest.fixture
def gasto_de_ana(cliente) -> dict:
    return cliente.post("/api/gastos", json=GASTO).json()


def test_los_gastos_de_una_persona_no_aparecen_en_la_lista_de_otra(
    cliente, otro_cliente, gasto_de_ana
):
    de_beto = otro_cliente.post("/api/gastos", json=GASTO | {"nota": "de beto"}).json()

    assert cliente.get("/api/gastos").json() == [gasto_de_ana]
    assert otro_cliente.get("/api/gastos").json() == [de_beto]


def test_no_se_puede_leer_el_gasto_de_otra_persona(otro_cliente, gasto_de_ana):
    respuesta = otro_cliente.get(f"/api/gastos/{gasto_de_ana['id']}")

    assert respuesta.status_code == 404  # como si no existiera: ni siquiera confirma que existe
    assert respuesta.json() == {"detail": "Gasto no encontrado"}


def test_no_se_puede_editar_el_gasto_de_otra_persona(cliente, otro_cliente, gasto_de_ana):
    respuesta = otro_cliente.put(f"/api/gastos/{gasto_de_ana['id']}", json=GASTO | {"monto": "999"})

    assert respuesta.status_code == 404
    assert cliente.get(f"/api/gastos/{gasto_de_ana['id']}").json() == gasto_de_ana


def test_no_se_puede_borrar_el_gasto_de_otra_persona(cliente, otro_cliente, gasto_de_ana):
    respuesta = otro_cliente.delete(f"/api/gastos/{gasto_de_ana['id']}")

    assert respuesta.status_code == 404
    assert cliente.get("/api/gastos").json() == [gasto_de_ana]


def test_los_resumenes_solo_cuentan_los_gastos_propios(cliente, otro_cliente, gasto_de_ana):
    otro_cliente.post("/api/gastos", json=GASTO | {"monto": "500", "categoria": "Ocio"})

    junio_de_ana = cliente.get("/api/resumen/mensual", params={"anio": 2026}).json()[5]
    junio_de_beto = otro_cliente.get("/api/resumen/mensual", params={"anio": 2026}).json()[5]

    assert junio_de_ana == {"mes": "2026-06", "total": 10.0, "cantidad": 1}
    assert junio_de_beto == {"mes": "2026-06", "total": 500.0, "cantidad": 1}
    assert cliente.get("/api/resumen/categorias").json() == [
        {"categoria": "Otros", "total": 10.0, "cantidad": 1}
    ]
    assert otro_cliente.get("/api/resumen/categorias").json() == [
        {"categoria": "Ocio", "total": 500.0, "cantidad": 1}
    ]


def test_una_cuenta_nueva_empieza_sin_gastos(cliente, gasto_de_ana):
    nueva = TestClient(app)
    registrar(nueva, "carla")

    assert nueva.get("/api/gastos").json() == []
    assert nueva.get("/api/resumen/categorias").json() == []
