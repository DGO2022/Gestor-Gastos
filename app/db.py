"""Base de datos: SQLite en local y PostgreSQL en producción, con el mismo SQL."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from app import config
from app.esquemas import GastoEntrada

_pool = None  # conexiones abiertas a PostgreSQL; None mientras se usa SQLite


class Conexion:
    """Una conexión abierta, con la misma interfaz para los dos motores.

    Solo oculta tres diferencias: el marcador de parámetros (? en SQLite y %s
    en PostgreSQL), cómo se ejecutan varias sentencias seguidas y cómo se
    obtiene el id de una fila recién insertada.
    """

    def __init__(self, cruda, es_postgres: bool):
        self._cruda = cruda
        self.es_postgres = es_postgres

    def ejecutar(self, sql: str, parametros: tuple = ()):
        """Ejecuta una sentencia. Los valores van siempre aparte, nunca pegados al SQL."""
        if self.es_postgres:
            sql = sql.replace("?", "%s")
        return self._cruda.execute(sql, parametros)

    def ejecutar_guion(self, sql: str) -> None:
        """Ejecuta varias sentencias separadas por punto y coma (para crear las tablas)."""
        if self.es_postgres:
            self._cruda.execute(sql)
        else:
            self._cruda.executescript(sql)

    def insertar(self, sql: str, parametros: tuple) -> int:
        """Ejecuta un INSERT y devuelve el id de la fila creada."""
        if self.es_postgres:
            return self.ejecutar(f"{sql} RETURNING id", parametros).fetchone()["id"]
        return self.ejecutar(sql, parametros).lastrowid

    def confirmar(self) -> None:
        """Guarda de forma definitiva los cambios hechos con esta conexión."""
        self._cruda.commit()


# --- Esquema -------------------------------------------------------------


def _esquema(es_postgres: bool) -> tuple[str, str]:
    """SQL que crea las tablas y sus índices. Entre motores solo cambian tres detalles."""
    if es_postgres:
        clave = "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY"
        entero = "BIGINT"
        fecha_iso = "fecha ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'"
    else:
        clave = "INTEGER PRIMARY KEY AUTOINCREMENT"  # así un id borrado no se reutiliza
        entero = "INTEGER"
        fecha_iso = "fecha GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'"
    # Los montos se guardan en céntimos enteros: sumar decimales con coma flotante
    # da errores de redondeo (0.1 + 0.2 != 0.3) y con dinero eso no es aceptable.
    # Las fechas van como texto ISO: se ordenan y se filtran igual en los dos motores.
    tablas = f"""
    CREATE TABLE IF NOT EXISTS usuarios (
        id         {clave},
        nombre     TEXT NOT NULL UNIQUE,
        clave_hash TEXT NOT NULL,
        creado_en  TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS sesiones (
        token_hash TEXT PRIMARY KEY,
        usuario_id {entero} NOT NULL REFERENCES usuarios (id) ON DELETE CASCADE,
        caduca_en  TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS gastos (
        id             {clave},
        usuario_id     {entero} NOT NULL REFERENCES usuarios (id) ON DELETE CASCADE,
        monto_centimos {entero} NOT NULL CHECK (monto_centimos > 0),
        categoria      TEXT NOT NULL,
        fecha          TEXT NOT NULL CHECK ({fecha_iso}),
        nota           TEXT NOT NULL DEFAULT ''
    );
    """
    indices = """
    CREATE INDEX IF NOT EXISTS idx_gastos_usuario_fecha ON gastos (usuario_id, fecha);
    CREATE INDEX IF NOT EXISTS idx_sesiones_usuario ON sesiones (usuario_id);
    """
    if es_postgres:
        # En Supabase, las tablas del esquema público se publican también por su API web.
        # Con la seguridad por filas activada y sin reglas, esa API no puede leer nada;
        # la app no se ve afectada porque se conecta como dueña de las tablas.
        indices += """
    ALTER TABLE usuarios ENABLE ROW LEVEL SECURITY;
    ALTER TABLE sesiones ENABLE ROW LEVEL SECURITY;
    ALTER TABLE gastos ENABLE ROW LEVEL SECURITY;
    """
    return tablas, indices


def _migrar_sqlite(conexion: "Conexion") -> None:
    """Actualiza un gastos.db creado con la primera versión, que no tenía cuentas."""
    columnas = {fila["name"] for fila in conexion.ejecutar("PRAGMA table_info(gastos)")}
    if "usuario_id" not in columnas:
        # Esos gastos aún no tienen dueño: se asignarán a la primera cuenta que se cree.
        conexion.ejecutar(
            "ALTER TABLE gastos ADD COLUMN usuario_id INTEGER"
            " REFERENCES usuarios (id) ON DELETE CASCADE"
        )


# --- Conexiones ----------------------------------------------------------


def _abrir_pool(url: str):
    """Abre un grupo de conexiones reutilizables a PostgreSQL."""
    try:  # se importa aquí para que en local, con SQLite, no haga falta instalar psycopg
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool
    except ImportError as error:
        raise RuntimeError(
            "DATABASE_URL está definida pero falta el conector de PostgreSQL. "
            "Instálalo con: pip install -r requirements-deploy.txt"
        ) from error

    pool = ConnectionPool(
        url,
        min_size=1,
        max_size=5,
        kwargs={
            "row_factory": dict_row,  # filas accesibles por nombre de columna, como en SQLite
            # Sin sentencias preparadas: los intermediarios de conexiones (como el
            # "pooler" de Supabase) no las admiten en todos sus modos.
            "prepare_threshold": None,
        },
        check=ConnectionPool.check_connection,  # descarta conexiones que el servidor ya cerró
        open=False,
    )
    try:
        pool.open(wait=True, timeout=30)
    except Exception as error:
        pool.close()
        raise RuntimeError(
            "No se pudo conectar a PostgreSQL. Revisa DATABASE_URL (usuario, contraseña y "
            "servidor) y que la base de datos esté activa."
        ) from error
    return pool


@contextmanager
def abrir() -> Iterator[Conexion]:
    """Presta una conexión y la devuelve (PostgreSQL) o la cierra (SQLite) al terminar."""
    if _pool is not None:
        with _pool.connection() as cruda:
            yield Conexion(cruda, es_postgres=True)
        return
    # check_same_thread=False: FastAPI puede abrir la conexión en un hilo y usarla en
    # otro dentro de la misma petición. Es seguro porque cada petición tiene la suya.
    cruda = sqlite3.connect(config.ruta_db(), check_same_thread=False)
    cruda.row_factory = sqlite3.Row
    cruda.execute("PRAGMA foreign_keys = ON")  # SQLite no vigila las claves foráneas si no se pide
    try:
        yield Conexion(cruda, es_postgres=False)
    finally:
        cruda.close()


def obtener_conexion() -> Iterator[Conexion]:
    """Dependencia de FastAPI: una conexión por petición."""
    with abrir() as conexion:
        yield conexion


def inicializar() -> None:
    """Prepara la base de datos y crea las tablas si faltan. Se puede llamar varias veces."""
    global _pool
    url = config.url_postgres()
    if url and _pool is None:
        _pool = _abrir_pool(url)
    elif not url:
        config.ruta_db().parent.mkdir(parents=True, exist_ok=True)
    with abrir() as conexion:
        tablas, indices = _esquema(conexion.es_postgres)
        conexion.ejecutar_guion(tablas)
        if not conexion.es_postgres:
            _migrar_sqlite(conexion)
        conexion.ejecutar_guion(indices)
        conexion.confirmar()


def cerrar() -> None:
    """Cierra las conexiones a PostgreSQL al apagar la app (con SQLite no hay nada que cerrar)."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


# --- Cuentas y sesiones --------------------------------------------------


def crear_usuario(conexion: Conexion, nombre: str, clave_hash: str, momento: str) -> dict | None:
    """Crea la cuenta y la devuelve; None si ese nombre ya estaba en uso."""
    cursor = conexion.ejecutar(
        "INSERT INTO usuarios (nombre, clave_hash, creado_en) VALUES (?, ?, ?)"
        " ON CONFLICT (nombre) DO NOTHING",
        (nombre, clave_hash, momento),
    )
    if cursor.rowcount == 0:
        return None
    usuario = buscar_usuario(conexion, nombre)
    # Gastos sin dueño (los de un gastos.db anterior a las cuentas): pasan a esta cuenta.
    conexion.ejecutar("UPDATE gastos SET usuario_id = ? WHERE usuario_id IS NULL", (usuario["id"],))
    conexion.confirmar()
    return usuario


def buscar_usuario(conexion: Conexion, nombre: str) -> dict | None:
    fila = conexion.ejecutar(
        "SELECT id, nombre, clave_hash FROM usuarios WHERE nombre = ?", (nombre,)
    ).fetchone()
    return dict(fila) if fila else None


def crear_sesion(
    conexion: Conexion, usuario_id: int, token_hash: str, momento: str, caduca_en: str
) -> None:
    conexion.ejecutar(
        "DELETE FROM sesiones WHERE caduca_en <= ?", (momento,)
    )  # limpia las vencidas
    conexion.ejecutar(
        "INSERT INTO sesiones (token_hash, usuario_id, caduca_en) VALUES (?, ?, ?)",
        (token_hash, usuario_id, caduca_en),
    )
    conexion.confirmar()


def usuario_de_sesion(conexion: Conexion, token_hash: str, momento: str) -> dict | None:
    """La cuenta dueña de una sesión que siga vigente; None si no existe o ya caducó."""
    fila = conexion.ejecutar(
        "SELECT usuarios.id, usuarios.nombre FROM sesiones"
        " JOIN usuarios ON usuarios.id = sesiones.usuario_id"
        " WHERE sesiones.token_hash = ? AND sesiones.caduca_en > ?",
        (token_hash, momento),
    ).fetchone()
    return dict(fila) if fila else None


def borrar_sesion(conexion: Conexion, token_hash: str) -> None:
    conexion.ejecutar("DELETE FROM sesiones WHERE token_hash = ?", (token_hash,))
    conexion.confirmar()


# --- Gastos --------------------------------------------------------------
# Todas las consultas llevan el usuario: nadie puede ver ni tocar gastos ajenos.

_COLUMNAS = "id, monto_centimos, categoria, fecha, nota"


def _a_gasto(fila) -> dict:
    """Fila de la tabla -> gasto como lo devuelve la API (monto en unidades, no céntimos)."""
    return {
        "id": fila["id"],
        "monto": fila["monto_centimos"] / 100,
        "categoria": fila["categoria"],
        "fecha": fila["fecha"],
        "nota": fila["nota"],
    }


def _a_fila(gasto: GastoEntrada) -> tuple[int, str, str, str]:
    """Gasto ya validado -> valores listos para guardar (monto en céntimos)."""
    return int(gasto.monto * 100), gasto.categoria, gasto.fecha.isoformat(), gasto.nota


def _filtro(usuario_id: int, mes: str | None) -> tuple[str, tuple]:
    """Condición SQL: los gastos de un usuario y, si se indica, de un mes "AAAA-MM"."""
    if mes is None:
        return " WHERE usuario_id = ?", (usuario_id,)
    # Las fechas ISO se ordenan igual como texto que como fecha, y así se usa el índice.
    return " WHERE usuario_id = ? AND fecha BETWEEN ? AND ?", (usuario_id, f"{mes}-01", f"{mes}-31")


def listar_gastos(conexion: Conexion, usuario_id: int, mes: str | None = None) -> list[dict]:
    """Gastos del más reciente al más antiguo, opcionalmente de un solo mes."""
    donde, parametros = _filtro(usuario_id, mes)
    filas = conexion.ejecutar(
        f"SELECT {_COLUMNAS} FROM gastos{donde} ORDER BY fecha DESC, id DESC", parametros
    )
    return [_a_gasto(fila) for fila in filas]


def obtener_gasto(conexion: Conexion, usuario_id: int, gasto_id: int) -> dict | None:
    fila = conexion.ejecutar(
        f"SELECT {_COLUMNAS} FROM gastos WHERE id = ? AND usuario_id = ?", (gasto_id, usuario_id)
    ).fetchone()
    return _a_gasto(fila) if fila else None


def crear_gasto(conexion: Conexion, usuario_id: int, gasto: GastoEntrada) -> dict:
    gasto_id = conexion.insertar(
        "INSERT INTO gastos (usuario_id, monto_centimos, categoria, fecha, nota)"
        " VALUES (?, ?, ?, ?, ?)",
        (usuario_id, *_a_fila(gasto)),
    )
    conexion.confirmar()
    return obtener_gasto(conexion, usuario_id, gasto_id)


def actualizar_gasto(
    conexion: Conexion, usuario_id: int, gasto_id: int, gasto: GastoEntrada
) -> dict | None:
    """Reemplaza los datos del gasto. Devuelve None si no existe o es de otra persona."""
    cursor = conexion.ejecutar(
        "UPDATE gastos SET monto_centimos = ?, categoria = ?, fecha = ?, nota = ?"
        " WHERE id = ? AND usuario_id = ?",
        (*_a_fila(gasto), gasto_id, usuario_id),
    )
    conexion.confirmar()
    return obtener_gasto(conexion, usuario_id, gasto_id) if cursor.rowcount else None


def borrar_gasto(conexion: Conexion, usuario_id: int, gasto_id: int) -> bool:
    """Borra el gasto. Devuelve False si no existe o es de otra persona."""
    cursor = conexion.ejecutar(
        "DELETE FROM gastos WHERE id = ? AND usuario_id = ?", (gasto_id, usuario_id)
    )
    conexion.confirmar()
    return cursor.rowcount > 0


def resumen_mensual(conexion: Conexion, usuario_id: int, anio: int) -> list[dict]:
    """Total y número de gastos de cada mes del año: siempre 12 meses, con ceros si no hubo."""
    resumen = {f"{anio:04d}-{mes:02d}": {"total": 0.0, "cantidad": 0} for mes in range(1, 13)}
    filas = conexion.ejecutar(
        """
        SELECT substr(fecha, 1, 7) AS mes,
               CAST(SUM(monto_centimos) AS BIGINT) AS centimos,
               COUNT(*) AS cantidad
        FROM gastos
        WHERE usuario_id = ? AND fecha BETWEEN ? AND ?
        GROUP BY substr(fecha, 1, 7)
        """,
        (usuario_id, f"{anio:04d}-01-01", f"{anio:04d}-12-31"),
    )
    for fila in filas:
        resumen[fila["mes"]] = {"total": fila["centimos"] / 100, "cantidad": fila["cantidad"]}
    return [{"mes": mes, **datos} for mes, datos in resumen.items()]


def resumen_por_categoria(
    conexion: Conexion, usuario_id: int, mes: str | None = None
) -> list[dict]:
    """Total y número de gastos por categoría, de mayor a menor gasto."""
    donde, parametros = _filtro(usuario_id, mes)
    filas = conexion.ejecutar(
        "SELECT categoria, CAST(SUM(monto_centimos) AS BIGINT) AS centimos, COUNT(*) AS cantidad"
        f" FROM gastos{donde} GROUP BY categoria ORDER BY centimos DESC, categoria",
        parametros,
    )
    return [
        {
            "categoria": fila["categoria"],
            "total": fila["centimos"] / 100,
            "cantidad": fila["cantidad"],
        }
        for fila in filas
    ]
