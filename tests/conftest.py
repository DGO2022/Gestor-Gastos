"""Piezas compartidas por todos los tests.

Por defecto los tests usan SQLite. Para ejecutarlos contra PostgreSQL basta con
definir GASTOS_TEST_POSTGRES con la URL de una base de datos vacía de pruebas:

    GASTOS_TEST_POSTGRES=postgresql://postgres@localhost:5432/gastos_test pytest
"""

import os
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import config, db, esquemas, main, seguridad
from app.main import app

HOY = date(2026, 6, 15)
CLAVE = "clave-de-pruebas"  # contraseña de las cuentas que crean los tests
URL_POSTGRES = os.environ.get("GASTOS_TEST_POSTGRES")

solo_sqlite = pytest.mark.skipif(bool(URL_POSTGRES), reason="comprueba algo propio de SQLite")
solo_postgres = pytest.mark.skipif(not URL_POSTGRES, reason="comprueba algo propio de PostgreSQL")


def _vaciar_postgres() -> None:
    """Deja la base de pruebas sin tablas: la app las vuelve a crear al arrancar."""
    import psycopg

    with psycopg.connect(URL_POSTGRES) as conexion:
        conexion.execute("DROP TABLE IF EXISTS ingresos, presupuestos, gastos, sesiones, usuarios CASCADE")


@pytest.fixture(autouse=True)
def hoy_fijo(monkeypatch):
    """Congela "hoy" para que ningún test dependa del día en que se ejecuta."""
    monkeypatch.setattr(esquemas, "hoy", lambda: HOY)


@pytest.fixture(autouse=True)
def sin_ajustes_del_equipo(monkeypatch):
    """Los tests no deben depender de las variables de entorno de quien los ejecuta."""
    monkeypatch.delenv("GASTOS_MONEDA", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("GASTOS_ADMIN", raising=False)


@pytest.fixture(autouse=True)
def cuentas_rapidas(monkeypatch):
    """Abarata el cifrado de contraseñas y estrena el freno de intentos en cada test."""
    monkeypatch.setattr(seguridad, "COSTE", {"n": 2**4, "r": 8, "p": 1})
    seguridad.hash_de_relleno.cache_clear()
    freno = seguridad.FrenoDeIntentos(
        config.INTENTOS_FALLIDOS_MAXIMOS, config.MINUTOS_DE_ESPERA * 60
    )
    monkeypatch.setattr(main, "freno", freno)
    monkeypatch.delenv("GASTOS_REGISTRO", raising=False)


@pytest.fixture
def base_de_datos(tmp_path, monkeypatch):
    """Cada test empieza con una base de datos vacía: un archivo SQLite temporal o PostgreSQL."""
    if URL_POSTGRES:
        monkeypatch.setenv("DATABASE_URL", URL_POSTGRES)
        _vaciar_postgres()
        return None
    ruta = tmp_path / "gastos-test.db"
    monkeypatch.setenv("GASTOS_DB", str(ruta))
    return ruta


def registrar(cliente: TestClient, usuario: str, clave: str = CLAVE) -> None:
    """Crea una cuenta; el cliente queda con la sesión iniciada (guarda la cookie)."""
    respuesta = cliente.post("/api/cuentas", json={"usuario": usuario, "clave": clave})
    assert respuesta.status_code == 201, respuesta.text


@pytest.fixture
def anonimo(base_de_datos):
    """Cliente HTTP sin sesión iniciada, contra la app ya arrancada."""
    with TestClient(app) as cliente:
        yield cliente


@pytest.fixture
def cliente(anonimo):
    """Cliente HTTP con la sesión de «ana» iniciada."""
    registrar(anonimo, "ana")
    return anonimo


@pytest.fixture
def otro_cliente(cliente):
    """Una segunda persona, «beto», con su propia sesión en la misma app."""
    otro = TestClient(app)
    registrar(otro, "beto")
    return otro


@pytest.fixture
def conexion(anonimo):
    """Conexión directa a la base de datos de pruebas, con las tablas ya creadas."""
    with db.abrir() as conexion:
        yield conexion


@pytest.fixture
def error_de_integridad(conexion):
    """La excepción que lanza el motor cuando un dato incumple una restricción de la tabla."""
    if conexion.es_postgres:
        import psycopg

        return psycopg.IntegrityError
    import sqlite3

    return sqlite3.IntegrityError


@pytest.fixture
def crear(cliente):
    """Crea un gasto válido por la API; cada test cambia solo lo que le interesa."""

    def _crear(**cambios) -> dict:
        datos = {
            "monto": "25.50",
            "categoria": "Alimentación",
            "fecha": "2026-06-10",
            "nota": "Almuerzo",
        } | cambios
        respuesta = cliente.post("/api/gastos", json=datos)
        assert respuesta.status_code == 201, respuesta.text
        return respuesta.json()

    return _crear
