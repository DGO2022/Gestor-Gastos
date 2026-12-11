"""Roles y panel de administración: quién puede gestionar cuentas y qué reglas se respetan."""

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from tests.conftest import CLAVE, registrar

GASTO = {"monto": "10", "categoria": "Otros", "fecha": "2026-06-10", "nota": "de prueba"}


def hacer_admin(nombre: str) -> None:
    with db.abrir() as conexion:
        assert db.hacer_admin(conexion, nombre)


def reiniciar_app() -> None:
    """Lo que hace la app al arrancar de nuevo (por ejemplo, tras cambiar una variable)."""
    db.inicializar()


def cuentas(cliente: TestClient) -> dict[str, dict]:
    respuesta = cliente.get("/api/admin/cuentas")
    assert respuesta.status_code == 200, respuesta.text
    return {cuenta["usuario"]: cuenta for cuenta in respuesta.json()}


def id_de(cliente: TestClient, nombre: str) -> int:
    return cuentas(cliente)[nombre]["id"]


def entrar(nombre: str, clave: str = CLAVE) -> TestClient:
    navegador = TestClient(app)
    respuesta = navegador.post("/api/sesion", json={"usuario": nombre, "clave": clave})
    assert respuesta.status_code == 200, respuesta.text
    return navegador


@pytest.fixture
def admin(cliente):
    """«ana», con sesión iniciada y rol de administradora."""
    hacer_admin("ana")
    return cliente


# --- quién es administrador ----------------------------------------------


def test_una_cuenta_nueva_no_es_administradora(cliente):
    assert cliente.get("/api/sesion").json() == {"usuario": "ana", "es_admin": False}


def test_la_sesion_dice_si_la_cuenta_es_administradora(admin):
    assert admin.get("/api/sesion").json() == {"usuario": "ana", "es_admin": True}


def test_el_administrador_tambien_usa_la_app_con_sus_propios_gastos(admin, otro_cliente):
    otro_cliente.post("/api/gastos", json=GASTO | {"nota": "de beto"})
    assert admin.post("/api/gastos", json=GASTO | {"nota": "de ana"}).status_code == 201

    assert [gasto["nota"] for gasto in admin.get("/api/gastos").json()] == ["de ana"]


def test_gastos_admin_hace_administradora_a_esa_cuenta_al_arrancar(cliente, monkeypatch):
    monkeypatch.setenv("GASTOS_ADMIN", "  Ana ")
    reiniciar_app()

    assert cliente.get("/api/sesion").json()["es_admin"] is True


def test_gastos_admin_no_da_el_rol_a_quien_se_registra_despues_con_ese_nombre(
    anonimo, monkeypatch
):
    """Si la cuenta aún no existe, nadie puede adueñarse del rol registrándose con ese nombre."""
    monkeypatch.setenv("GASTOS_ADMIN", "ana")
    reiniciar_app()
    registrar(anonimo, "ana")

    assert anonimo.get("/api/sesion").json()["es_admin"] is False


def test_si_la_cuenta_de_gastos_admin_no_existe_lo_avisa_en_el_registro(
    anonimo, monkeypatch, caplog
):
    monkeypatch.setenv("GASTOS_ADMIN", "david")

    reiniciar_app()

    assert "GASTOS_ADMIN=david" in caplog.text


def test_sin_gastos_admin_nadie_es_administrador(cliente, otro_cliente):
    reiniciar_app()

    assert cliente.get("/api/sesion").json()["es_admin"] is False
    assert otro_cliente.get("/api/sesion").json()["es_admin"] is False


# --- acceso al panel -------------------------------------------------------

RUTAS_DE_ADMIN = [
    ("GET", "/api/admin/cuentas", None),
    ("POST", "/api/admin/cuentas", {"usuario": "nueva", "clave": CLAVE}),
    ("PATCH", "/api/admin/cuentas/1", {"usuario": "otro-nombre"}),
    ("DELETE", "/api/admin/cuentas/1", None),
]


@pytest.mark.parametrize(("metodo", "ruta", "cuerpo"), RUTAS_DE_ADMIN)
def test_sin_sesion_el_panel_responde_401(anonimo, metodo, ruta, cuerpo):
    respuesta = anonimo.request(metodo, ruta, json=cuerpo)

    assert respuesta.status_code == 401


@pytest.mark.parametrize(("metodo", "ruta", "cuerpo"), RUTAS_DE_ADMIN)
def test_una_cuenta_normal_no_puede_usar_el_panel(cliente, metodo, ruta, cuerpo):
    respuesta = cliente.request(metodo, ruta, json=cuerpo)

    assert respuesta.status_code == 403
    assert respuesta.json() == {"detail": "Solo un administrador puede gestionar cuentas"}
    assert cliente.get("/api/sesion").json() == {"usuario": "ana", "es_admin": False}


def test_al_quitarle_el_rol_pierde_el_acceso_al_instante(admin, otro_cliente):
    beto = id_de(admin, "beto")
    admin.patch(f"/api/admin/cuentas/{beto}", json={"es_admin": True})
    assert otro_cliente.get("/api/admin/cuentas").status_code == 200

    admin.patch(f"/api/admin/cuentas/{beto}", json={"es_admin": False})

    assert otro_cliente.get("/api/admin/cuentas").status_code == 403


# --- listar ----------------------------------------------------------------


def test_lista_las_cuentas_con_su_rol_y_cuantos_gastos_tienen(admin, otro_cliente):
    otro_cliente.post("/api/gastos", json=GASTO)
    otro_cliente.post("/api/gastos", json=GASTO)

    lista = admin.get("/api/admin/cuentas").json()

    assert [cuenta["usuario"] for cuenta in lista] == ["ana", "beto"]
    ana, beto = lista
    assert (ana["es_admin"], ana["gastos"]) == (True, 0)
    assert (beto["es_admin"], beto["gastos"]) == (False, 2)
    assert ana["creado_en"]


def test_la_lista_no_revela_contrasenas_ni_gastos(admin):
    cuenta = admin.get("/api/admin/cuentas").json()[0]

    assert set(cuenta) == {"id", "usuario", "es_admin", "creado_en", "gastos"}


# --- crear -----------------------------------------------------------------


def test_el_administrador_crea_una_cuenta_sin_perder_su_sesion(admin):
    respuesta = admin.post("/api/admin/cuentas", json={"usuario": " David ", "clave": CLAVE})

    assert respuesta.status_code == 201
    creada = respuesta.json()
    assert (creada["usuario"], creada["es_admin"], creada["gastos"]) == ("david", False, 0)
    assert admin.get("/api/sesion").json()["usuario"] == "ana"
    assert entrar("david").get("/api/sesion").json() == {"usuario": "david", "es_admin": False}


def test_puede_crear_otra_cuenta_administradora(admin):
    admin.post("/api/admin/cuentas", json={"usuario": "david", "clave": CLAVE, "es_admin": True})

    assert entrar("david").get("/api/admin/cuentas").status_code == 200


def test_crear_cuenta_funciona_aunque_el_registro_este_cerrado(admin, monkeypatch):
    monkeypatch.setenv("GASTOS_REGISTRO", "cerrado")

    respuesta = admin.post("/api/admin/cuentas", json={"usuario": "david", "clave": CLAVE})

    assert respuesta.status_code == 201


def test_no_se_crea_una_cuenta_con_un_nombre_en_uso(admin, otro_cliente):
    respuesta = admin.post("/api/admin/cuentas", json={"usuario": "beto", "clave": CLAVE})

    assert respuesta.status_code == 422
    assert respuesta.json() == {
        "detail": [{"campo": "usuario", "mensaje": "Ese nombre de usuario ya está en uso"}]
    }


@pytest.mark.parametrize(
    ("datos", "campo"),
    [
        ({"usuario": "a b", "clave": CLAVE}, "usuario"),
        ({"usuario": "david", "clave": "corta"}, "clave"),
        ({"usuario": "david", "clave": CLAVE, "es_admin": "sí"}, "es_admin"),
        ({"usuario": "david", "clave": CLAVE, "es_admin": 1}, "es_admin"),
    ],
)
def test_crear_cuenta_valida_los_datos(admin, datos, campo):
    respuesta = admin.post("/api/admin/cuentas", json=datos)

    assert respuesta.status_code == 422
    assert [error["campo"] for error in respuesta.json()["detail"]] == [campo]


# --- editar ----------------------------------------------------------------


def test_renombrar_una_cuenta_cambia_su_nombre_para_entrar(admin, otro_cliente):
    respuesta = admin.patch(f"/api/admin/cuentas/{id_de(admin, 'beto')}", json={"usuario": "roberto"})

    assert respuesta.status_code == 200
    assert respuesta.json()["usuario"] == "roberto"
    assert otro_cliente.get("/api/sesion").json()["usuario"] == "roberto"  # sigue dentro
    entrar("roberto")
    viejo = TestClient(app).post("/api/sesion", json={"usuario": "beto", "clave": CLAVE})
    assert viejo.status_code == 401


def test_el_administrador_puede_renombrar_su_propia_cuenta(admin):
    respuesta = admin.patch(f"/api/admin/cuentas/{id_de(admin, 'ana')}", json={"usuario": "ana.p"})

    assert respuesta.status_code == 200
    assert admin.get("/api/sesion").json() == {"usuario": "ana.p", "es_admin": True}


def test_no_se_renombra_a_un_nombre_en_uso(admin, otro_cliente):
    respuesta = admin.patch(f"/api/admin/cuentas/{id_de(admin, 'beto')}", json={"usuario": "ana"})

    assert respuesta.status_code == 422
    assert respuesta.json()["detail"][0]["mensaje"] == "Ese nombre de usuario ya está en uso"


def test_cambiar_la_contrasena_cierra_las_sesiones_abiertas_de_esa_cuenta(admin, otro_cliente):
    respuesta = admin.patch(
        f"/api/admin/cuentas/{id_de(admin, 'beto')}", json={"clave": "nueva-clave-segura"}
    )

    assert respuesta.status_code == 200
    assert otro_cliente.get("/api/sesion").status_code == 401
    entrar("beto", "nueva-clave-segura")
    vieja = TestClient(app).post("/api/sesion", json={"usuario": "beto", "clave": CLAVE})
    assert vieja.status_code == 401


def test_al_cambiar_su_propia_contrasena_conserva_la_sesion_desde_la_que_lo_hace(admin):
    otro_navegador = entrar("ana")

    admin.patch(f"/api/admin/cuentas/{id_de(admin, 'ana')}", json={"clave": "nueva-clave-segura"})

    assert admin.get("/api/sesion").status_code == 200
    assert otro_navegador.get("/api/sesion").status_code == 401


def test_un_cambio_vacio_deja_la_cuenta_igual(admin):
    antes = cuentas(admin)["ana"]

    respuesta = admin.patch(f"/api/admin/cuentas/{antes['id']}", json={})

    assert respuesta.status_code == 200
    assert respuesta.json() == antes


def test_editar_una_cuenta_que_no_existe_devuelve_404(admin):
    respuesta = admin.patch("/api/admin/cuentas/999999", json={"usuario": "nadie"})

    assert respuesta.status_code == 404
    assert respuesta.json() == {"detail": "Cuenta no encontrada"}


@pytest.mark.parametrize("cuerpo", [{"usuario": None}, {"clave": "corta"}, {"es_admin": "no"}])
def test_editar_valida_los_datos(admin, cuerpo):
    respuesta = admin.patch(f"/api/admin/cuentas/{id_de(admin, 'ana')}", json=cuerpo)

    assert respuesta.status_code == 422


def test_editar_con_un_id_no_valido_responde_422(admin):
    respuesta = admin.patch("/api/admin/cuentas/abc", json={})

    assert respuesta.status_code == 422
    assert respuesta.json()["detail"][0]["campo"] == "cuenta_id"


# --- protecciones del rol --------------------------------------------------


def test_nadie_puede_quitarse_a_si_mismo_el_rol(admin):
    respuesta = admin.patch(f"/api/admin/cuentas/{id_de(admin, 'ana')}", json={"es_admin": False})

    assert respuesta.status_code == 409
    assert "a ti mismo" in respuesta.json()["detail"]
    assert admin.get("/api/sesion").json()["es_admin"] is True


def test_nadie_puede_borrar_la_cuenta_con_la_que_ha_entrado(admin):
    respuesta = admin.delete(f"/api/admin/cuentas/{id_de(admin, 'ana')}")

    assert respuesta.status_code == 409
    assert respuesta.json() == {"detail": "No puedes borrar la cuenta con la que has entrado"}
    assert admin.get("/api/sesion").status_code == 200


def test_la_base_de_datos_no_deja_la_app_sin_administradores(admin):
    """Aunque se saltara la API, el último administrador no pierde el rol ni se borra."""
    ana = id_de(admin, "ana")
    with db.abrir() as conexion:
        with pytest.raises(db.UltimoAdministrador):
            db.actualizar_cuenta(conexion, ana, es_admin=False)
        with pytest.raises(db.UltimoAdministrador):
            db.borrar_cuenta(conexion, ana)

    assert cuentas(admin)["ana"]["es_admin"] is True


def test_con_dos_administradores_se_puede_quitar_el_rol_a_uno(admin, otro_cliente):
    beto = id_de(admin, "beto")
    admin.patch(f"/api/admin/cuentas/{beto}", json={"es_admin": True})

    respuesta = admin.patch(f"/api/admin/cuentas/{beto}", json={"es_admin": False})

    assert respuesta.status_code == 200
    assert respuesta.json()["es_admin"] is False


def test_gastos_admin_ya_no_hace_nada_cuando_hay_un_administrador(admin, otro_cliente, monkeypatch):
    """Así el administrador puede renombrarse sin que otro gane el rol con su nombre antiguo."""
    monkeypatch.setenv("GASTOS_ADMIN", "beto")

    reiniciar_app()

    assert otro_cliente.get("/api/sesion").json()["es_admin"] is False


def test_el_administrador_inicial_puede_renombrarse_y_cambiar_su_contrasena(
    cliente, monkeypatch
):
    """El caso de quien estrena el panel: entra con GASTOS_ADMIN y mejora su propia cuenta."""
    monkeypatch.setenv("GASTOS_ADMIN", "ana")
    reiniciar_app()
    ana = id_de(cliente, "ana")

    respuesta = cliente.patch(
        f"/api/admin/cuentas/{ana}", json={"usuario": "ana.admin", "clave": "nueva-clave-segura"}
    )

    assert respuesta.status_code == 200
    assert cliente.get("/api/sesion").json() == {"usuario": "ana.admin", "es_admin": True}
    entrar("ana.admin", "nueva-clave-segura")
    reiniciar_app()  # la variable sigue diciendo "ana", que ya no existe: no pasa nada
    registrar(TestClient(app), "ana")
    assert entrar("ana").get("/api/sesion").json()["es_admin"] is False


# --- borrar ----------------------------------------------------------------


def test_borrar_una_cuenta_borra_tambien_sus_gastos_y_sus_sesiones(admin, otro_cliente):
    otro_cliente.post("/api/gastos", json=GASTO)

    respuesta = admin.delete(f"/api/admin/cuentas/{id_de(admin, 'beto')}")

    assert respuesta.status_code == 204
    assert set(cuentas(admin)) == {"ana"}
    assert otro_cliente.get("/api/gastos").status_code == 401
    with db.abrir() as conexion:
        assert conexion.ejecutar("SELECT COUNT(*) AS n FROM gastos").fetchone()["n"] == 0


def test_al_borrar_una_cuenta_sus_gastos_pueden_pasar_a_quien_la_borra(admin, otro_cliente):
    admin.post("/api/gastos", json=GASTO | {"nota": "de ana"})
    otro_cliente.post("/api/gastos", json=GASTO | {"nota": "de beto", "monto": "7"})

    respuesta = admin.delete(f"/api/admin/cuentas/{id_de(admin, 'beto')}?pasar_gastos=true")

    assert respuesta.status_code == 204
    notas = sorted(gasto["nota"] for gasto in admin.get("/api/gastos").json())
    assert notas == ["de ana", "de beto"]
    assert cuentas(admin)["ana"]["gastos"] == 2


def test_quien_tenia_la_cuenta_borrada_ya_no_puede_entrar(admin, otro_cliente):
    admin.delete(f"/api/admin/cuentas/{id_de(admin, 'beto')}")

    respuesta = TestClient(app).post("/api/sesion", json={"usuario": "beto", "clave": CLAVE})

    assert respuesta.status_code == 401


def test_borrar_una_cuenta_que_no_existe_devuelve_404(admin):
    respuesta = admin.delete("/api/admin/cuentas/999999")

    assert respuesta.status_code == 404


def test_pasar_gastos_debe_ser_verdadero_o_falso(admin, otro_cliente):
    respuesta = admin.delete(f"/api/admin/cuentas/{id_de(admin, 'beto')}?pasar_gastos=quizas")

    assert respuesta.status_code == 422
    assert respuesta.json() == {
        "detail": [{"campo": "pasar_gastos", "mensaje": "Indica true o false"}]
    }
    assert "beto" in cuentas(admin)


def test_la_web_puede_volver_a_crear_una_cuenta_borrada(admin, otro_cliente):
    admin.delete(f"/api/admin/cuentas/{id_de(admin, 'beto')}")

    respuesta = admin.post("/api/admin/cuentas", json={"usuario": "beto", "clave": CLAVE})

    assert respuesta.status_code == 201
    assert respuesta.json()["gastos"] == 0
