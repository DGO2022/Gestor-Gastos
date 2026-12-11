"""Ajustes y reglas de negocio. Todo lo configurable vive aquí."""

import os
from decimal import Decimal
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CARPETA_WEB = Path(__file__).resolve().parent / "static"

# Lista cerrada: así los gráficos no se fragmentan por erratas
# ("comida", "Comida", "comidas"...). Para añadir una categoría, edita esta lista.
CATEGORIAS = (
    "Alimentación",
    "Transporte",
    "Vivienda",
    "Servicios",
    "Salud",
    "Educación",
    "Ocio",
    "Ropa",
    "Otros",
)

MONTO_MAXIMO = Decimal("99999999.99")
NOTA_MAX_CARACTERES = 200
ANIO_MINIMO = 2000  # frena erratas como 0202-11-17

MONEDA_POR_DEFECTO = "S/"

# Cuentas de usuario y sesiones.
USUARIO_MIN_CARACTERES = 3
USUARIO_MAX_CARACTERES = 30
CLAVE_MIN_CARACTERES = 8
CLAVE_MAX_CARACTERES = 128
DIAS_DE_SESION = 30
INTENTOS_FALLIDOS_MAXIMOS = 10  # por usuario; después hay que esperar
MINUTOS_DE_ESPERA = 15


def url_postgres() -> str | None:
    """Cadena de conexión a PostgreSQL (variable DATABASE_URL), para producción.

    Si no está definida, la app usa el archivo SQLite de `ruta_db()`.
    """
    return os.environ.get("DATABASE_URL", "").strip() or None


def ruta_db() -> Path:
    """Archivo SQLite donde se guardan los gastos cuando no hay DATABASE_URL.

    Se puede cambiar con la variable de entorno GASTOS_DB. Se lee en cada
    llamada (no al importar) para que los tests usen su propia base de datos.
    """
    return Path(os.environ.get("GASTOS_DB") or RAIZ / "gastos.db")


def moneda() -> str:
    """Símbolo que acompaña a los montos en la web. Se cambia con GASTOS_MONEDA."""
    return os.environ.get("GASTOS_MONEDA", "").strip() or MONEDA_POR_DEFECTO


def registro_abierto() -> bool:
    """Si se pueden crear cuentas nuevas. Se cierra con GASTOS_REGISTRO=cerrado."""
    return os.environ.get("GASTOS_REGISTRO", "").strip().lower() != "cerrado"


def admin_inicial() -> str | None:
    """Cuenta que se vuelve administradora al arrancar (variable GASTOS_ADMIN).

    Sirve para tener el primer administrador sin tocar la base de datos a mano. Solo
    actúa mientras no haya ningún administrador.
    """
    return os.environ.get("GASTOS_ADMIN", "").strip().lower() or None
