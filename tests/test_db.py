"""La base de datos: se crea sola y protege la integridad de los datos."""

import sqlite3
from contextlib import closing

import pytest

from app import config, db
from tests.conftest import solo_postgres, solo_sqlite

INSERTAR = "INSERT INTO gastos (usuario_id, monto_centimos, categoria, fecha) VALUES (?, ?, ?, ?)"
MOMENTO = "2026-06-15T10:00:00+00:00"


@pytest.fixture
def ana(conexion) -> int:
    """Id de una cuenta ya creada, dueña de los gastos de estos tests."""
    return db.crear_usuario(conexion, "ana", "hash-de-prueba", MOMENTO)["id"]


def test_al_arrancar_la_app_se_crean_las_tablas(conexion, ana):
    conexion.ejecutar(INSERTAR, (ana, 1250, "Otros", "2026-01-15"))

    gasto = conexion.ejecutar("SELECT * FROM gastos").fetchone()

    assert set(gasto.keys()) == {"id", "usuario_id", "monto_centimos", "categoria", "fecha", "nota"}
    assert conexion.ejecutar("SELECT COUNT(*) AS n FROM sesiones").fetchone()["n"] == 0


def test_inicializar_dos_veces_no_borra_datos(conexion, ana):
    conexion.ejecutar(INSERTAR, (ana, 1250, "Otros", "2026-01-15"))
    conexion.confirmar()

    db.inicializar()

    assert conexion.ejecutar("SELECT COUNT(*) AS n FROM gastos").fetchone()["n"] == 1


def test_una_base_anterior_a_los_roles_se_actualiza_sin_perder_cuentas(conexion, ana):
    """Las cuentas creadas antes de existir los roles siguen ahí, sin ser administradoras."""
    conexion.ejecutar("ALTER TABLE usuarios DROP COLUMN es_admin")
    conexion.confirmar()

    db.inicializar()
    db.inicializar()  # arrancar otra vez no debe romper nada

    usuario = db.buscar_usuario(conexion, "ana")
    assert (usuario["id"], usuario["es_admin"]) == (ana, False)


@solo_sqlite
def test_crea_la_carpeta_del_archivo_sqlite_si_no_existe(tmp_path, monkeypatch):
    ruta = tmp_path / "datos" / "nuevos" / "gastos.db"
    monkeypatch.setenv("GASTOS_DB", str(ruta))

    db.inicializar()

    assert ruta.exists()


@pytest.mark.parametrize("centimos", [0, -500])
def test_la_base_rechaza_montos_que_no_son_positivos(conexion, ana, error_de_integridad, centimos):
    with pytest.raises(error_de_integridad):
        conexion.ejecutar(INSERTAR, (ana, centimos, "Otros", "2026-01-15"))


@pytest.mark.parametrize("fecha", ["15/01/2026", "2026-1-5", "ayer", ""])
def test_la_base_rechaza_fechas_mal_formadas(conexion, ana, error_de_integridad, fecha):
    with pytest.raises(error_de_integridad):
        conexion.ejecutar(INSERTAR, (ana, 1250, "Otros", fecha))


def test_la_base_rechaza_gastos_de_un_usuario_que_no_existe(conexion, error_de_integridad):
    with pytest.raises(error_de_integridad):
        conexion.ejecutar(INSERTAR, (999, 1250, "Otros", "2026-01-15"))
        conexion.confirmar()


def test_la_base_no_admite_dos_usuarios_con_el_mismo_nombre(conexion, ana):
    assert db.crear_usuario(conexion, "ana", "otro-hash", MOMENTO) is None
    assert conexion.ejecutar("SELECT COUNT(*) AS n FROM usuarios").fetchone()["n"] == 1


def test_al_borrar_un_usuario_se_van_sus_gastos_y_sesiones(conexion, ana):
    conexion.ejecutar(INSERTAR, (ana, 1250, "Otros", "2026-01-15"))
    db.crear_sesion(conexion, ana, "huella", MOMENTO, "2026-07-15T10:00:00+00:00")

    conexion.ejecutar("DELETE FROM usuarios WHERE id = ?", (ana,))

    assert conexion.ejecutar("SELECT COUNT(*) AS n FROM gastos").fetchone()["n"] == 0
    assert conexion.ejecutar("SELECT COUNT(*) AS n FROM sesiones").fetchone()["n"] == 0


def test_la_nota_es_opcional_y_queda_vacia(conexion, ana):
    conexion.ejecutar(INSERTAR, (ana, 1250, "Otros", "2026-01-15"))

    assert conexion.ejecutar("SELECT nota FROM gastos").fetchone()["nota"] == ""


def test_el_id_de_un_gasto_borrado_no_se_reutiliza(conexion, ana):
    primero = conexion.insertar(INSERTAR, (ana, 1250, "Otros", "2026-01-15"))
    conexion.ejecutar("DELETE FROM gastos WHERE id = ?", (primero,))
    segundo = conexion.insertar(INSERTAR, (ana, 990, "Otros", "2026-01-16"))

    assert segundo > primero


def test_lo_que_no_se_confirma_no_se_guarda(conexion, ana):
    conexion.ejecutar(INSERTAR, (ana, 1250, "Otros", "2026-01-15"))  # sin confirmar()

    with db.abrir() as otra:
        assert otra.ejecutar("SELECT COUNT(*) AS n FROM gastos").fetchone()["n"] == 0


def test_sin_database_url_se_usa_sqlite(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert config.url_postgres() is None


def test_database_url_vacia_cuenta_como_no_definida(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "   ")

    assert config.url_postgres() is None


# --- propio de cada motor ------------------------------------------------


@solo_postgres
def test_en_postgres_las_conexiones_se_reutilizan(conexion):
    with db.abrir() as una:
        proceso = una.ejecutar("SELECT pg_backend_pid() AS pid").fetchone()["pid"]
    with db.abrir() as otra:
        assert otra.ejecutar("SELECT pg_backend_pid() AS pid").fetchone()["pid"] == proceso


@solo_postgres
def test_en_postgres_las_tablas_quedan_cerradas_a_la_api_publica_de_supabase(conexion):
    filas = conexion.ejecutar(
        "SELECT relname, relrowsecurity FROM pg_class"
        " WHERE relname IN ('usuarios', 'sesiones', 'gastos') AND relkind = 'r'"
    ).fetchall()

    assert {fila["relname"]: fila["relrowsecurity"] for fila in filas} == {
        "usuarios": True,
        "sesiones": True,
        "gastos": True,
    }


@solo_sqlite
def test_un_archivo_de_la_primera_version_se_actualiza_y_conserva_sus_gastos(tmp_path, monkeypatch):
    """Quien ya usaba la app sin cuentas no pierde nada: sus gastos pasan a su primera cuenta."""
    ruta = tmp_path / "gastos-v1.db"
    with closing(sqlite3.connect(ruta)) as vieja:
        vieja.executescript(
            """
            CREATE TABLE gastos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                monto_centimos INTEGER NOT NULL CHECK (monto_centimos > 0),
                categoria TEXT NOT NULL,
                fecha TEXT NOT NULL,
                nota TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX idx_gastos_fecha ON gastos (fecha);
            INSERT INTO gastos (monto_centimos, categoria, fecha, nota)
            VALUES (2550, 'Alimentación', '2026-06-10', 'Almuerzo'),
                   (9900, 'Servicios', '2026-06-05', '');
            """
        )
    monkeypatch.setenv("GASTOS_DB", str(ruta))

    db.inicializar()
    db.inicializar()  # arrancar otra vez no debe romper nada
    with db.abrir() as conexion:
        ana = db.crear_usuario(conexion, "ana", "hash", MOMENTO)
        beto = db.crear_usuario(conexion, "beto", "hash", MOMENTO)
        de_ana = db.listar_gastos(conexion, ana["id"])
        de_beto = db.listar_gastos(conexion, beto["id"])

    assert [gasto["nota"] for gasto in de_ana] == ["Almuerzo", ""]
    assert [gasto["monto"] for gasto in de_ana] == [25.5, 99.0]
    assert de_beto == []
