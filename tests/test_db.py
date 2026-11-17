"""La base de datos: se crea sola y protege la integridad de los datos."""

import pytest

from app import db
from tests.conftest import solo_postgres, solo_sqlite

INSERTAR = "INSERT INTO gastos (monto_centimos, categoria, fecha) VALUES (?, ?, ?)"


def test_al_arrancar_la_app_se_crea_la_tabla(conexion):
    conexion.ejecutar(INSERTAR, (1250, "Otros", "2026-01-15"))

    fila = conexion.ejecutar("SELECT * FROM gastos").fetchone()

    assert set(fila.keys()) == {"id", "monto_centimos", "categoria", "fecha", "nota"}


def test_inicializar_dos_veces_no_borra_datos(conexion):
    conexion.ejecutar(INSERTAR, (1250, "Otros", "2026-01-15"))
    conexion.confirmar()

    db.inicializar()

    assert conexion.ejecutar("SELECT COUNT(*) AS n FROM gastos").fetchone()["n"] == 1


@solo_sqlite
def test_crea_la_carpeta_del_archivo_sqlite_si_no_existe(tmp_path, monkeypatch):
    ruta = tmp_path / "datos" / "nuevos" / "gastos.db"
    monkeypatch.setenv("GASTOS_DB", str(ruta))

    db.inicializar()

    assert ruta.exists()


@pytest.mark.parametrize("centimos", [0, -500])
def test_la_base_rechaza_montos_que_no_son_positivos(conexion, error_de_integridad, centimos):
    with pytest.raises(error_de_integridad):
        conexion.ejecutar(INSERTAR, (centimos, "Otros", "2026-01-15"))


@pytest.mark.parametrize("fecha", ["15/01/2026", "2026-1-5", "ayer", ""])
def test_la_base_rechaza_fechas_mal_formadas(conexion, error_de_integridad, fecha):
    with pytest.raises(error_de_integridad):
        conexion.ejecutar(INSERTAR, (1250, "Otros", fecha))


def test_la_nota_es_opcional_y_queda_vacia(conexion):
    conexion.ejecutar(INSERTAR, (1250, "Otros", "2026-01-15"))

    assert conexion.ejecutar("SELECT nota FROM gastos").fetchone()["nota"] == ""


def test_el_id_de_un_gasto_borrado_no_se_reutiliza(conexion):
    primero = conexion.insertar(INSERTAR, (1250, "Otros", "2026-01-15"))
    conexion.ejecutar("DELETE FROM gastos WHERE id = ?", (primero,))
    segundo = conexion.insertar(INSERTAR, (990, "Otros", "2026-01-16"))

    assert segundo > primero


def test_lo_que_no_se_confirma_no_se_guarda(conexion):
    conexion.ejecutar(INSERTAR, (1250, "Otros", "2026-01-15"))  # sin confirmar()

    with db.abrir() as otra:
        assert otra.ejecutar("SELECT COUNT(*) AS n FROM gastos").fetchone()["n"] == 0


@solo_postgres
def test_en_postgres_las_conexiones_se_reutilizan(conexion):
    with db.abrir() as una:
        proceso = una.ejecutar("SELECT pg_backend_pid() AS pid").fetchone()["pid"]
    with db.abrir() as otra:
        assert otra.ejecutar("SELECT pg_backend_pid() AS pid").fetchone()["pid"] == proceso


def test_sin_database_url_se_usa_sqlite(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    from app import config

    assert config.url_postgres() is None


def test_database_url_vacia_cuenta_como_no_definida(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "   ")

    from app import config

    assert config.url_postgres() is None
