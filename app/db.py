"""Base de datos: SQLite en local y PostgreSQL en producción, con el mismo SQL."""

import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from app import config
from app.esquemas import GastoEntrada, IngresoEntrada

_pool = None  # conexiones abiertas a PostgreSQL; None mientras se usa SQLite
aviso = logging.getLogger("gestor_gastos")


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

    def deshacer(self) -> None:
        """Descarta los cambios aún no confirmados."""
        self._cruda.rollback()


class UltimoAdministrador(Exception):
    """El cambio dejaría la app sin ninguna cuenta de administrador."""


class NombreEnUso(Exception):
    """Otra cuenta ya usa ese nombre de usuario."""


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
        creado_en  TEXT NOT NULL,
        es_admin   BOOLEAN NOT NULL DEFAULT FALSE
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
    CREATE TABLE IF NOT EXISTS ingresos (
        id             {clave},
        usuario_id     {entero} NOT NULL REFERENCES usuarios (id) ON DELETE CASCADE,
        monto_centimos {entero} NOT NULL CHECK (monto_centimos > 0),
        fecha          TEXT NOT NULL CHECK ({fecha_iso}),
        nota           TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS presupuestos (
        usuario_id     {entero} NOT NULL REFERENCES usuarios (id) ON DELETE CASCADE,
        categoria      TEXT NOT NULL,
        monto_centimos {entero} NOT NULL CHECK (monto_centimos > 0),
        PRIMARY KEY (usuario_id, categoria)
    );
    """
    indices = """
    CREATE INDEX IF NOT EXISTS idx_gastos_usuario_fecha ON gastos (usuario_id, fecha);
    CREATE INDEX IF NOT EXISTS idx_sesiones_usuario ON sesiones (usuario_id);
    CREATE INDEX IF NOT EXISTS idx_ingresos_usuario_fecha ON ingresos (usuario_id, fecha);
    """
    if es_postgres:
        # En Supabase, las tablas del esquema público se publican también por su API web.
        # Con la seguridad por filas activada y sin reglas, esa API no puede leer nada;
        # la app no se ve afectada porque se conecta como dueña de las tablas.
        indices += """
    ALTER TABLE usuarios ENABLE ROW LEVEL SECURITY;
    ALTER TABLE sesiones ENABLE ROW LEVEL SECURITY;
    ALTER TABLE gastos ENABLE ROW LEVEL SECURITY;
    ALTER TABLE presupuestos ENABLE ROW LEVEL SECURITY;
    ALTER TABLE ingresos ENABLE ROW LEVEL SECURITY;
    """
    return tablas, indices


def _migrar(conexion: "Conexion") -> None:
    """Actualiza las tablas creadas por versiones anteriores sin perder datos."""
    if conexion.es_postgres:
        # Versión 2: las cuentas pasan a tener rol (administrador o no).
        conexion.ejecutar(
            "ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS es_admin BOOLEAN NOT NULL DEFAULT FALSE"
        )
        return
    columnas = {fila["name"] for fila in conexion.ejecutar("PRAGMA table_info(gastos)")}
    if "usuario_id" not in columnas:
        # Versión 1, sin cuentas: esos gastos aún no tienen dueño y se asignarán a la
        # primera cuenta que se cree.
        conexion.ejecutar(
            "ALTER TABLE gastos ADD COLUMN usuario_id INTEGER"
            " REFERENCES usuarios (id) ON DELETE CASCADE"
        )
    columnas = {fila["name"] for fila in conexion.ejecutar("PRAGMA table_info(usuarios)")}
    if "es_admin" not in columnas:
        conexion.ejecutar(
            "ALTER TABLE usuarios ADD COLUMN es_admin BOOLEAN NOT NULL DEFAULT FALSE"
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
        _migrar(conexion)
        conexion.ejecutar_guion(indices)
        conexion.confirmar()
        _nombrar_admin_inicial(conexion)


def _nombrar_admin_inicial(conexion: Conexion) -> None:
    """Da el primer rol de administrador a la cuenta que indica la variable GASTOS_ADMIN.

    Solo actúa mientras no haya ningún administrador. Después la variable ya no hace
    nada: así el administrador puede renombrar su cuenta, y nadie gana el rol
    registrándose más tarde con el nombre antiguo.
    """
    nombre = config.admin_inicial()
    if not nombre:
        return
    if conexion.ejecutar("SELECT 1 FROM usuarios WHERE es_admin").fetchone():
        return
    if not hacer_admin(conexion, nombre):
        aviso.warning(
            "GASTOS_ADMIN=%s, pero no existe ninguna cuenta con ese nombre. "
            "Crea la cuenta y vuelve a arrancar la app para que sea administradora.",
            nombre,
        )


def cerrar() -> None:
    """Cierra las conexiones a PostgreSQL al apagar la app (con SQLite no hay nada que cerrar)."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


# --- Cuentas y sesiones --------------------------------------------------


def _a_usuario(fila) -> dict:
    usuario = dict(fila)
    usuario["es_admin"] = bool(usuario["es_admin"])  # SQLite lo guarda como 0 o 1
    return usuario


def crear_usuario(
    conexion: Conexion, nombre: str, clave_hash: str, momento: str, es_admin: bool = False
) -> dict | None:
    """Crea la cuenta y la devuelve; None si ese nombre ya estaba en uso."""
    cursor = conexion.ejecutar(
        "INSERT INTO usuarios (nombre, clave_hash, creado_en, es_admin) VALUES (?, ?, ?, ?)"
        " ON CONFLICT (nombre) DO NOTHING",
        (nombre, clave_hash, momento, es_admin),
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
        "SELECT id, nombre, clave_hash, es_admin FROM usuarios WHERE nombre = ?", (nombre,)
    ).fetchone()
    return _a_usuario(fila) if fila else None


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
        "SELECT usuarios.id, usuarios.nombre, usuarios.es_admin FROM sesiones"
        " JOIN usuarios ON usuarios.id = sesiones.usuario_id"
        " WHERE sesiones.token_hash = ? AND sesiones.caduca_en > ?",
        (token_hash, momento),
    ).fetchone()
    return _a_usuario(fila) if fila else None


def borrar_sesion(conexion: Conexion, token_hash: str) -> None:
    conexion.ejecutar("DELETE FROM sesiones WHERE token_hash = ?", (token_hash,))
    conexion.confirmar()


# --- Administración de cuentas -------------------------------------------
# Solo se ve cuántos gastos tiene cada cuenta, nunca los gastos en sí.

_CUENTA = """
    SELECT usuarios.id, usuarios.nombre, usuarios.es_admin, usuarios.creado_en,
           COUNT(gastos.id) AS gastos
    FROM usuarios LEFT JOIN gastos ON gastos.usuario_id = usuarios.id
"""
_AGRUPAR = " GROUP BY usuarios.id, usuarios.nombre, usuarios.es_admin, usuarios.creado_en"
# Condición que solo se cumple si, además de la cuenta afectada, queda otro administrador.
_QUEDA_OTRO_ADMIN = "(SELECT COUNT(*) FROM usuarios WHERE es_admin) > 1"


def listar_cuentas(conexion: Conexion) -> list[dict]:
    """Todas las cuentas, por nombre, con su rol y cuántos gastos tienen."""
    filas = conexion.ejecutar(f"{_CUENTA}{_AGRUPAR} ORDER BY usuarios.nombre")
    return [_a_usuario(fila) for fila in filas]


def obtener_cuenta(conexion: Conexion, usuario_id: int) -> dict | None:
    fila = conexion.ejecutar(
        f"{_CUENTA} WHERE usuarios.id = ?{_AGRUPAR}", (usuario_id,)
    ).fetchone()
    return _a_usuario(fila) if fila else None


def hacer_admin(conexion: Conexion, nombre: str) -> bool:
    """Da el rol de administrador a una cuenta. False si no existe."""
    cursor = conexion.ejecutar("UPDATE usuarios SET es_admin = TRUE WHERE nombre = ?", (nombre,))
    conexion.confirmar()
    return cursor.rowcount > 0


def actualizar_cuenta(
    conexion: Conexion,
    usuario_id: int,
    nombre: str | None = None,
    clave_hash: str | None = None,
    es_admin: bool | None = None,
) -> dict | None:
    """Cambia los datos indicados (los que van en None se quedan igual).

    Devuelve la cuenta actualizada, o None si no existe. Lanza UltimoAdministrador
    si se quitaría el rol al único administrador y NombreEnUso si el nombre está tomado.
    """
    if obtener_cuenta(conexion, usuario_id) is None:
        return None
    if nombre is not None:
        duena = buscar_usuario(conexion, nombre)
        if duena is not None and duena["id"] != usuario_id:
            raise NombreEnUso
        conexion.ejecutar("UPDATE usuarios SET nombre = ? WHERE id = ?", (nombre, usuario_id))
    if clave_hash is not None:
        conexion.ejecutar(
            "UPDATE usuarios SET clave_hash = ? WHERE id = ?", (clave_hash, usuario_id)
        )
    if es_admin is True:
        conexion.ejecutar("UPDATE usuarios SET es_admin = TRUE WHERE id = ?", (usuario_id,))
    elif es_admin is False:
        # Se comprueba en la misma sentencia, para que dos cambios a la vez no dejen la
        # app sin administradores.
        cursor = conexion.ejecutar(
            "UPDATE usuarios SET es_admin = FALSE"
            f" WHERE id = ? AND (NOT es_admin OR {_QUEDA_OTRO_ADMIN})",
            (usuario_id,),
        )
        if cursor.rowcount == 0:
            conexion.deshacer()
            raise UltimoAdministrador
    conexion.confirmar()
    return obtener_cuenta(conexion, usuario_id)


def borrar_cuenta(conexion: Conexion, usuario_id: int, heredero_id: int | None = None) -> bool:
    """Borra la cuenta y sus sesiones. Devuelve False si no existe.

    Sus gastos se borran con ella, salvo que se indique `heredero_id`: entonces
    pasan a esa otra cuenta. Lanza UltimoAdministrador si es el único administrador.
    """
    if obtener_cuenta(conexion, usuario_id) is None:
        return False
    if heredero_id is not None:
        for tabla in ("gastos", "ingresos"):
            conexion.ejecutar(
                f"UPDATE {tabla} SET usuario_id = ? WHERE usuario_id = ?", (heredero_id, usuario_id)
            )
    cursor = conexion.ejecutar(
        f"DELETE FROM usuarios WHERE id = ? AND (NOT es_admin OR {_QUEDA_OTRO_ADMIN})",
        (usuario_id,),
    )
    if cursor.rowcount == 0:
        conexion.deshacer()
        raise UltimoAdministrador
    conexion.confirmar()
    return True


def cerrar_sesiones_de(conexion: Conexion, usuario_id: int, salvo: str | None = None) -> None:
    """Cierra todas las sesiones de una cuenta, salvo la indicada (la de quien hace el cambio)."""
    conexion.ejecutar(
        "DELETE FROM sesiones WHERE usuario_id = ? AND token_hash <> ?",
        (usuario_id, salvo or ""),
    )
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


# --- Presupuestos (un tope mensual por categoría) -------------------------


def listar_presupuestos(conexion: Conexion, usuario_id: int) -> list[dict]:
    """Los topes que la persona fijó, en el orden de la lista de categorías."""
    filas = conexion.ejecutar(
        "SELECT categoria, monto_centimos FROM presupuestos WHERE usuario_id = ?", (usuario_id,)
    )
    orden = {categoria: i for i, categoria in enumerate(config.CATEGORIAS)}
    presupuestos = [
        {"categoria": fila["categoria"], "monto": fila["monto_centimos"] / 100} for fila in filas
    ]
    # Una categoría que ya no está en la lista (se quitó de config.py) va al final.
    presupuestos.sort(key=lambda p: (orden.get(p["categoria"], len(orden)), p["categoria"]))
    return presupuestos


def guardar_presupuesto(conexion: Conexion, usuario_id: int, categoria: str, monto) -> dict:
    """Crea o cambia el tope mensual de una categoría."""
    conexion.ejecutar(
        "INSERT INTO presupuestos (usuario_id, categoria, monto_centimos) VALUES (?, ?, ?)"
        " ON CONFLICT (usuario_id, categoria) DO UPDATE"
        " SET monto_centimos = excluded.monto_centimos",
        (usuario_id, categoria, int(monto * 100)),
    )
    conexion.confirmar()
    return {"categoria": categoria, "monto": float(monto)}


def borrar_presupuesto(conexion: Conexion, usuario_id: int, categoria: str) -> bool:
    cursor = conexion.ejecutar(
        "DELETE FROM presupuestos WHERE usuario_id = ? AND categoria = ?", (usuario_id, categoria)
    )
    conexion.confirmar()
    return cursor.rowcount > 0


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


# --- Ingresos ---------------------------------------------------------------


def _a_ingreso(fila) -> dict:
    return {
        "id": fila["id"],
        "monto": fila["monto_centimos"] / 100,
        "fecha": fila["fecha"],
        "nota": fila["nota"],
    }


def listar_ingresos(conexion: Conexion, usuario_id: int, mes: str | None = None) -> list[dict]:
    """Ingresos del más reciente al más antiguo, opcionalmente de un solo mes."""
    donde, parametros = _filtro(usuario_id, mes)
    filas = conexion.ejecutar(
        f"SELECT id, monto_centimos, fecha, nota FROM ingresos{donde}"
        " ORDER BY fecha DESC, id DESC",
        parametros,
    )
    return [_a_ingreso(fila) for fila in filas]


def crear_ingreso(conexion: Conexion, usuario_id: int, ingreso: IngresoEntrada) -> dict:
    ingreso_id = conexion.insertar(
        "INSERT INTO ingresos (usuario_id, monto_centimos, fecha, nota) VALUES (?, ?, ?, ?)",
        (usuario_id, int(ingreso.monto * 100), ingreso.fecha.isoformat(), ingreso.nota),
    )
    conexion.confirmar()
    fila = conexion.ejecutar(
        "SELECT id, monto_centimos, fecha, nota FROM ingresos WHERE id = ?", (ingreso_id,)
    ).fetchone()
    return _a_ingreso(fila)


def borrar_ingreso(conexion: Conexion, usuario_id: int, ingreso_id: int) -> bool:
    """Borra el ingreso. Devuelve False si no existe o es de otra persona."""
    cursor = conexion.ejecutar(
        "DELETE FROM ingresos WHERE id = ? AND usuario_id = ?", (ingreso_id, usuario_id)
    )
    conexion.confirmar()
    return cursor.rowcount > 0


def total_del_mes(conexion: Conexion, tabla: str, usuario_id: int, mes: str) -> int:
    """Suma en céntimos de los gastos o los ingresos de un mes."""
    if tabla not in ("gastos", "ingresos"):
        raise ValueError(tabla)
    donde, parametros = _filtro(usuario_id, mes)
    fila = conexion.ejecutar(
        f"SELECT CAST(COALESCE(SUM(monto_centimos), 0) AS BIGINT) AS centimos FROM {tabla}{donde}",
        parametros,
    ).fetchone()
    return fila["centimos"]
