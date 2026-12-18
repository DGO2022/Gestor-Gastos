"""Qué datos acepta la API y qué reglas deben cumplir."""

import math
import re
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError

from app.config import (
    ANIO_MINIMO,
    CATEGORIAS,
    CLAVE_MAX_CARACTERES,
    CLAVE_MIN_CARACTERES,
    MONTO_MAXIMO,
    NOTA_MAX_CARACTERES,
    USUARIO_MAX_CARACTERES,
    USUARIO_MIN_CARACTERES,
)

DOS_DECIMALES = Decimal("0.01")
_NUMERO = re.compile(r"[+-]?[0-9]+(\.[0-9]+)?")
_FECHA_ISO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_USUARIO = re.compile(r"[a-z0-9._-]+")


def hoy() -> date:
    """Fecha actual del equipo. Va en una función para poder fijarla en los tests."""
    return date.today()


def _invalido(mensaje: str) -> PydanticCustomError:
    """Error de validación con un mensaje pensado para mostrarse tal cual al usuario."""
    return PydanticCustomError("dato_invalido", "{mensaje}", {"mensaje": mensaje})


def _a_decimal(valor: object) -> Decimal | None:
    """Convierte a Decimal exacto; devuelve None si no es un número válido."""
    if isinstance(valor, bool):  # en Python, True y False también son int
        return None
    if isinstance(valor, int):
        return Decimal(valor)
    if isinstance(valor, float):
        # repr() da el número tal como se escribió (19.99), no su binario (19.98999...).
        return Decimal(repr(valor)) if math.isfinite(valor) else None
    if isinstance(valor, str) and _NUMERO.fullmatch(valor.strip()):
        return Decimal(valor.strip())
    return None


def _monto_valido(valor: object) -> Decimal:
    monto = _a_decimal(valor)
    if monto is None:
        raise _invalido("El monto debe ser un número, por ejemplo 12.50")
    if monto <= 0:
        raise _invalido("El monto debe ser mayor que 0")
    if monto > MONTO_MAXIMO:
        raise _invalido(f"El monto no puede superar {MONTO_MAXIMO:,}")
    if monto != monto.quantize(DOS_DECIMALES):
        raise _invalido("El monto admite como máximo 2 decimales")
    return monto.quantize(DOS_DECIMALES)


def _categoria_valida(valor: object) -> str:
    if valor not in CATEGORIAS:
        raise _invalido("Elige una categoría de la lista")
    return valor


class GastoEntrada(BaseModel):
    """Datos para crear o editar un gasto."""

    monto: Decimal
    categoria: str = Field(json_schema_extra={"enum": list(CATEGORIAS)})
    fecha: date
    nota: str = ""

    @field_validator("monto", mode="before")
    @classmethod
    def _validar_monto(cls, valor: object) -> Decimal:
        return _monto_valido(valor)

    @field_validator("categoria", mode="before")
    @classmethod
    def _validar_categoria(cls, valor: object) -> str:
        return _categoria_valida(valor)

    @field_validator("fecha", mode="before")
    @classmethod
    def _validar_fecha(cls, valor: object) -> date:
        return _fecha_valida(valor)

    @field_validator("nota", mode="before")
    @classmethod
    def _validar_nota(cls, valor: object) -> str:
        return _nota_valida(valor)


def _fecha_valida(valor: object) -> date:
    if not isinstance(valor, str) or not _FECHA_ISO.fullmatch(valor):
        raise _invalido("La fecha debe tener el formato AAAA-MM-DD")
    try:
        fecha = date.fromisoformat(valor)
    except ValueError:
        raise _invalido("Esa fecha no existe en el calendario") from None
    if fecha.year < ANIO_MINIMO:
        raise _invalido(f"La fecha no puede ser anterior al año {ANIO_MINIMO}")
    if fecha > hoy():
        raise _invalido("La fecha no puede ser futura")
    return fecha


def _nota_valida(valor: object) -> str:
    if valor is None:
        return ""
    if not isinstance(valor, str):
        raise _invalido("La nota debe ser un texto")
    nota = valor.strip()
    if len(nota) > NOTA_MAX_CARACTERES:
        raise _invalido(f"La nota no puede superar los {NOTA_MAX_CARACTERES} caracteres")
    return nota


class IngresoEntrada(BaseModel):
    """Datos para anotar un ingreso: sueldo, un pago recibido, una venta..."""

    monto: Decimal
    fecha: date
    nota: str = ""

    @field_validator("monto", mode="before")
    @classmethod
    def _validar_monto(cls, valor: object) -> Decimal:
        return _monto_valido(valor)

    @field_validator("fecha", mode="before")
    @classmethod
    def _validar_fecha(cls, valor: object) -> date:
        return _fecha_valida(valor)

    @field_validator("nota", mode="before")
    @classmethod
    def _validar_nota(cls, valor: object) -> str:
        return _nota_valida(valor)


def _usuario_valido(valor: object) -> str:
    usuario = valor.strip().lower() if isinstance(valor, str) else ""
    largo_valido = USUARIO_MIN_CARACTERES <= len(usuario) <= USUARIO_MAX_CARACTERES
    if not largo_valido or not _USUARIO.fullmatch(usuario):
        raise _invalido(
            f"Usa de {USUARIO_MIN_CARACTERES} a {USUARIO_MAX_CARACTERES} caracteres: "
            "letras sin tilde, números, punto o guion"
        )
    return usuario


def _clave_valida(valor: object) -> str:
    if not isinstance(valor, str) or len(valor) < CLAVE_MIN_CARACTERES:
        raise _invalido(f"La contraseña debe tener al menos {CLAVE_MIN_CARACTERES} caracteres")
    if len(valor) > CLAVE_MAX_CARACTERES:
        raise _invalido(f"La contraseña no puede superar los {CLAVE_MAX_CARACTERES} caracteres")
    return valor


def _rol_valido(valor: object) -> bool:
    if not isinstance(valor, bool):  # sin conversiones: "no" o 0 no deben dar un rol por error
        raise _invalido("Indica true o false")
    return valor


class CuentaNueva(BaseModel):
    """Datos para crear una cuenta."""

    usuario: str
    clave: str

    @field_validator("usuario", mode="before")
    @classmethod
    def _validar_usuario(cls, valor: object) -> str:
        return _usuario_valido(valor)

    @field_validator("clave", mode="before")
    @classmethod
    def _validar_clave(cls, valor: object) -> str:
        return _clave_valida(valor)


class CuentaNuevaAdmin(CuentaNueva):
    """Cuenta que crea un administrador desde su panel."""

    es_admin: bool = False

    @field_validator("es_admin", mode="before")
    @classmethod
    def _validar_rol(cls, valor: object) -> bool:
        return _rol_valido(valor)


class CambiosDeCuenta(BaseModel):
    """Lo que un administrador cambia de una cuenta. Lo que no se envía queda igual."""

    usuario: str | None = None
    clave: str | None = None
    es_admin: bool | None = None

    @field_validator("usuario", mode="before")
    @classmethod
    def _validar_usuario(cls, valor: object) -> str:
        return _usuario_valido(valor)

    @field_validator("clave", mode="before")
    @classmethod
    def _validar_clave(cls, valor: object) -> str:
        return _clave_valida(valor)

    @field_validator("es_admin", mode="before")
    @classmethod
    def _validar_rol(cls, valor: object) -> bool:
        return _rol_valido(valor)


class Acceso(BaseModel):
    """Datos para iniciar sesión. Aquí no se explican reglas: o coinciden o no se entra."""

    usuario: str = Field(max_length=100)
    clave: str = Field(max_length=CLAVE_MAX_CARACTERES)


class SesionAbierta(BaseModel):
    """Quién tiene la sesión iniciada y si puede administrar las cuentas."""

    usuario: str
    es_admin: bool


class Cuenta(BaseModel):
    """Una cuenta vista desde el panel de administración (sin su contraseña ni sus gastos)."""

    id: int
    usuario: str
    es_admin: bool
    creado_en: str
    gastos: int  # cuántos tiene; el detalle sigue siendo privado


class Gasto(BaseModel):
    """Un gasto guardado, tal como lo devuelve la API."""

    id: int
    monto: float
    categoria: str
    fecha: date
    nota: str


class Ingreso(BaseModel):
    """Un ingreso guardado, tal como lo devuelve la API."""

    id: int
    monto: float
    fecha: date
    nota: str


class Saldo(BaseModel):
    """Lo que entró y salió en un mes, y lo que queda."""

    mes: str
    ingresos: float
    gastos: float
    saldo: float  # negativa si se gastó más de lo que entró
    ahorro_porcentaje: float | None  # parte de los ingresos que quedó; None sin ingresos


class TotalMes(BaseModel):
    """Lo gastado en un mes ("AAAA-MM")."""

    mes: str
    total: float
    cantidad: int


class TotalCategoria(BaseModel):
    """Lo gastado en una categoría."""

    categoria: str
    total: float
    cantidad: int


class Presupuesto(BaseModel):
    """Tope de gasto mensual para una categoría. Vale para todos los meses."""

    categoria: str = Field(json_schema_extra={"enum": list(CATEGORIAS)})
    monto: float

    @field_validator("monto", mode="before")
    @classmethod
    def _validar_monto(cls, valor: object) -> Decimal:
        return _monto_valido(valor)

    @field_validator("categoria", mode="before")
    @classmethod
    def _validar_categoria(cls, valor: object) -> str:
        return _categoria_valida(valor)


class CategoriaComparada(BaseModel):
    """Lo gastado en una categoría este mes y el anterior."""

    categoria: str
    total: float
    total_anterior: float
    diferencia: float  # positiva: se gastó más que el mes anterior


class Comparacion(BaseModel):
    """Un mes frente al anterior: cuánto subió o bajó el gasto, en total y por categoría."""

    mes: str
    mes_anterior: str
    total: float
    total_anterior: float
    diferencia: float
    porcentaje: float | None  # None si el mes anterior no tuvo gastos: no hay base para comparar
    promedio_diario: float  # lo gastado por día: hasta hoy en el mes en curso, o en todo el mes
    proyeccion: float | None  # solo el mes en curso: cuánto se gastará si se sigue a este ritmo
    categorias: list[CategoriaComparada]


class Configuracion(BaseModel):
    """Lo que la web necesita saber para pintar el formulario y los montos."""

    moneda: str
    categorias: list[str]
    nota_max_caracteres: int
    anio_minimo: int
    registro_abierto: bool


class ErrorDeCampo(BaseModel):
    campo: str
    mensaje: str


class DatosInvalidos(BaseModel):
    """Cuerpo de las respuestas 422: un error por cada dato que no cumple las reglas."""

    detail: list[ErrorDeCampo]
