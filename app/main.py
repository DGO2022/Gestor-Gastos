"""Punto de entrada: la API bajo /api y la página web en /."""

import calendar
import csv
import io
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import config, db, esquemas, seguridad
from app.config import ANIO_MINIMO
from app.esquemas import (
    Acceso,
    CambiosDeCuenta,
    Comparacion,
    Configuracion,
    Cuenta,
    CuentaNueva,
    CuentaNuevaAdmin,
    DatosInvalidos,
    Gasto,
    GastoEntrada,
    Ingreso,
    IngresoEntrada,
    Presupuesto,
    Saldo,
    SesionAbierta,
    TotalCategoria,
    TotalMes,
)

COOKIE_DE_SESION = "sesion"
freno = seguridad.FrenoDeIntentos(config.INTENTOS_FALLIDOS_MAXIMOS, config.MINUTOS_DE_ESPERA * 60)


@asynccontextmanager
async def ciclo_de_vida(_: FastAPI):
    """Prepara la base de datos antes de atender la primera petición y la cierra al apagar."""
    db.inicializar()
    yield
    db.cerrar()


app = FastAPI(
    title="Gestor de gastos",
    version="2.0.0",
    lifespan=ciclo_de_vida,
    responses={422: {"model": DatosInvalidos, "description": "Datos inválidos"}},
)


def ahora() -> datetime:
    """Momento actual en UTC. Va en una función para poder fijarlo en los tests."""
    return datetime.now(UTC)


# Tipos reutilizables para los parámetros de las rutas.
Conexion = Annotated[db.Conexion, Depends(db.obtener_conexion)]


def usuario_actual(peticion: Request, conexion: Conexion) -> dict:
    """La cuenta que tiene la sesión iniciada. Sin sesión válida, responde 401."""
    token = peticion.cookies.get(COOKIE_DE_SESION)
    usuario = None
    if token:
        usuario = db.usuario_de_sesion(conexion, seguridad.huella(token), ahora().isoformat())
    if usuario is None:
        raise HTTPException(status_code=401, detail="Inicia sesión para continuar")
    return usuario


Usuario = Annotated[dict, Depends(usuario_actual)]  # exige sesión iniciada


def administrador_actual(usuario: Usuario) -> dict:
    """La cuenta con sesión iniciada, si es administradora. Si no, responde 403."""
    if not usuario["es_admin"]:
        raise HTTPException(status_code=403, detail="Solo un administrador puede gestionar cuentas")
    return usuario


Admin = Annotated[dict, Depends(administrador_actual)]  # exige sesión de administrador
IdGasto = Annotated[int, Path(ge=1, le=2**63 - 1)]  # el mayor entero que admite la base de datos
IdCuenta = Annotated[int, Path(ge=1, le=2**63 - 1)]
IdIngreso = Annotated[int, Path(ge=1, le=2**63 - 1)]
Mes = Annotated[
    str | None,
    Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$", description="Mes en formato AAAA-MM"),
]
Anio = Annotated[int | None, Query(ge=ANIO_MINIMO, le=9999, description="Año; si falta, el actual")]


@app.middleware("http")
async def cabeceras_de_seguridad(peticion: Request, siguiente):
    """Añade a cada respuesta las cabeceras que protegen al navegador."""
    respuesta = await siguiente(peticion)
    # El navegador pregunta siempre si hay versión nueva: tras actualizar no usa JavaScript viejo.
    respuesta.headers.setdefault("Cache-Control", "no-cache")
    respuesta.headers["X-Content-Type-Options"] = "nosniff"  # no adivinar tipos de archivo
    respuesta.headers["X-Frame-Options"] = "DENY"  # la página no se puede incrustar en otra web
    respuesta.headers["Referrer-Policy"] = "same-origin"
    # La app no usa cámara, micrófono ni ubicación: ninguna página puede pedirlos.
    respuesta.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if peticion.url.scheme == "https":  # obliga a usar siempre la conexión cifrada
        respuesta.headers["Strict-Transport-Security"] = "max-age=31536000"
    return respuesta


# --- Errores -------------------------------------------------------------

CUERPO = "cuerpo"
MENSAJES = {
    CUERPO: "Se esperaba un objeto JSON con los datos",
    "gasto_id": "El id del gasto debe ser un número entero positivo",
    "cuenta_id": "El id de la cuenta debe ser un número entero positivo",
    "pasar_gastos": "Indica true o false",
    "mes": "El mes debe tener el formato AAAA-MM",
    "anio": f"El año debe ser un número entre {ANIO_MINIMO} y 9999",
}


def _respuesta_422(*errores: dict) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": list(errores)})


@app.exception_handler(RequestValidationError)
async def datos_invalidos(_: Request, error: RequestValidationError) -> JSONResponse:
    """Responde 422 con una lista de {campo, mensaje} en español, lista para mostrar."""
    detalle = []
    for fallo in error.errors():
        lugar = fallo["loc"]  # p. ej. ("body", "monto") o ("query", "mes")
        campo = lugar[1] if len(lugar) > 1 and isinstance(lugar[1], str) else CUERPO
        if fallo["type"] == "dato_invalido":  # una regla de app/esquemas.py
            mensaje = fallo["msg"]
        elif fallo["type"] == "missing" and campo != CUERPO:
            mensaje = "Este campo es obligatorio"
        else:
            mensaje = MENSAJES.get(campo, "Valor no válido")
        detalle.append({"campo": campo, "mensaje": mensaje})
    return _respuesta_422(*detalle)


def _o_404(gasto: dict | None) -> dict:
    if gasto is None:
        raise HTTPException(status_code=404, detail="Gasto no encontrado")
    return gasto


# --- Estado y ajustes ----------------------------------------------------


@app.get("/api/salud")
def salud(conexion: Conexion) -> dict[str, str]:
    """Comprueba que el servidor responde y que llega a la base de datos."""
    conexion.ejecutar("SELECT 1")
    return {"estado": "ok"}


@app.get("/api/config", response_model=Configuracion)
def configuracion():
    """Reglas y ajustes que la web lee al cargar, para no repetirlos en el navegador."""
    return {
        "moneda": config.moneda(),
        "categorias": config.CATEGORIAS,
        "nota_max_caracteres": config.NOTA_MAX_CARACTERES,
        "anio_minimo": config.ANIO_MINIMO,
        "registro_abierto": config.registro_abierto(),
    }


# --- Cuentas y sesiones --------------------------------------------------


def _abrir_sesion(
    conexion: db.Conexion, peticion: Request, respuesta: Response, usuario: dict
) -> dict:
    """Crea la sesión y entrega su token al navegador en una cookie."""
    token = seguridad.nuevo_token()
    momento = ahora()
    caduca = momento + timedelta(days=config.DIAS_DE_SESION)
    db.crear_sesion(
        conexion, usuario["id"], seguridad.huella(token), momento.isoformat(), caduca.isoformat()
    )
    respuesta.set_cookie(
        COOKIE_DE_SESION,
        token,
        max_age=config.DIAS_DE_SESION * 24 * 3600,
        httponly=True,  # JavaScript no puede leerla: un script malicioso no la roba
        samesite="lax",  # no viaja en peticiones lanzadas desde otras webs (CSRF)
        secure=peticion.url.scheme == "https",  # en producción, solo por conexión cifrada
    )
    return _sesion(usuario)


def _sesion(usuario: dict) -> dict:
    return {"usuario": usuario["nombre"], "es_admin": usuario["es_admin"]}


@app.post("/api/cuentas", response_model=SesionAbierta, status_code=201)
def crear_cuenta(cuenta: CuentaNueva, peticion: Request, respuesta: Response, conexion: Conexion):
    """Crea una cuenta y deja la sesión iniciada."""
    if not config.registro_abierto():
        raise HTTPException(status_code=403, detail="El registro de cuentas nuevas está cerrado")
    usuario = db.crear_usuario(
        conexion, cuenta.usuario, seguridad.hash_de_clave(cuenta.clave), ahora().isoformat()
    )
    if usuario is None:
        return _respuesta_422(
            {"campo": "usuario", "mensaje": "Ese nombre de usuario ya está en uso"}
        )
    return _abrir_sesion(conexion, peticion, respuesta, usuario)


@app.post("/api/sesion", response_model=SesionAbierta)
def iniciar_sesion(acceso: Acceso, peticion: Request, respuesta: Response, conexion: Conexion):
    nombre = acceso.usuario.strip().lower()
    if freno.bloqueado(nombre):
        raise HTTPException(
            status_code=429,
            detail=f"Demasiados intentos fallidos. Espera {config.MINUTOS_DE_ESPERA} minutos.",
        )
    usuario = db.buscar_usuario(conexion, nombre)
    # Aunque el usuario no exista se comprueba una contraseña: así la respuesta tarda lo
    # mismo y no revela qué nombres de usuario están registrados.
    guardado = usuario["clave_hash"] if usuario else seguridad.hash_de_relleno()
    if not seguridad.clave_correcta(acceso.clave, guardado) or usuario is None:
        freno.anotar_fallo(nombre)
        raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos")
    freno.olvidar(nombre)
    return _abrir_sesion(conexion, peticion, respuesta, usuario)


@app.get("/api/sesion", response_model=SesionAbierta)
def sesion_actual(usuario: Usuario):
    """Dice quién tiene la sesión iniciada (o 401 si nadie) y si es administrador."""
    return _sesion(usuario)


@app.delete("/api/sesion", status_code=204)
def cerrar_sesion(peticion: Request, respuesta: Response, conexion: Conexion) -> None:
    token = peticion.cookies.get(COOKIE_DE_SESION)
    if token:
        db.borrar_sesion(conexion, seguridad.huella(token))
    respuesta.delete_cookie(COOKIE_DE_SESION)


# --- Administración de cuentas (solo administradores) --------------------

NOMBRE_EN_USO = {"campo": "usuario", "mensaje": "Ese nombre de usuario ya está en uso"}


def _conflicto(mensaje: str) -> HTTPException:
    return HTTPException(status_code=409, detail=mensaje)


def _a_cuenta(cuenta: dict) -> dict:
    return {
        "id": cuenta["id"],
        "usuario": cuenta["nombre"],
        "es_admin": cuenta["es_admin"],
        "creado_en": cuenta["creado_en"],
        "gastos": cuenta["gastos"],
    }


def _cuenta_o_404(conexion: db.Conexion, cuenta_id: int) -> dict:
    cuenta = db.obtener_cuenta(conexion, cuenta_id)
    if cuenta is None:
        raise HTTPException(status_code=404, detail="Cuenta no encontrada")
    return cuenta


@app.get("/api/admin/cuentas", response_model=list[Cuenta])
def listar_cuentas(_: Admin, conexion: Conexion):
    """Todas las cuentas, con su rol y cuántos gastos tienen (no cuáles)."""
    return [_a_cuenta(cuenta) for cuenta in db.listar_cuentas(conexion)]


@app.post("/api/admin/cuentas", response_model=Cuenta, status_code=201)
def crear_cuenta_como_admin(cuenta: CuentaNuevaAdmin, _: Admin, conexion: Conexion):
    """Crea una cuenta sin cambiar la sesión. Funciona aunque el registro esté cerrado."""
    usuario = db.crear_usuario(
        conexion,
        cuenta.usuario,
        seguridad.hash_de_clave(cuenta.clave),
        ahora().isoformat(),
        es_admin=cuenta.es_admin,
    )
    if usuario is None:
        return _respuesta_422(NOMBRE_EN_USO)
    return _a_cuenta(db.obtener_cuenta(conexion, usuario["id"]))


@app.patch("/api/admin/cuentas/{cuenta_id}", response_model=Cuenta)
def editar_cuenta(
    cuenta_id: IdCuenta,
    cambios: CambiosDeCuenta,
    admin: Admin,
    peticion: Request,
    conexion: Conexion,
):
    """Cambia el nombre, la contraseña o el rol. Lo que no se envía queda igual."""
    cuenta = _cuenta_o_404(conexion, cuenta_id)
    if cambios.es_admin is False and cuenta["es_admin"] and cuenta["id"] == admin["id"]:
        raise _conflicto(
            "No puedes quitarte a ti mismo el rol de administrador; pídeselo a otro administrador"
        )
    clave_hash = seguridad.hash_de_clave(cambios.clave) if cambios.clave is not None else None
    try:
        cuenta = db.actualizar_cuenta(
            conexion, cuenta_id, cambios.usuario, clave_hash, cambios.es_admin
        )
    except db.NombreEnUso:
        return _respuesta_422(NOMBRE_EN_USO)
    except db.UltimoAdministrador:
        raise _conflicto("Debe quedar al menos un administrador") from None
    if cuenta is None:  # la borraron mientras tanto
        raise HTTPException(status_code=404, detail="Cuenta no encontrada")
    if clave_hash is not None:
        # Con la contraseña nueva, quien conociera la vieja deja de tener acceso. Si el
        # administrador cambia la suya, conserva la sesión desde la que lo hace.
        token = peticion.cookies.get(COOKIE_DE_SESION)
        actual = seguridad.huella(token) if token and cuenta_id == admin["id"] else None
        db.cerrar_sesiones_de(conexion, cuenta_id, salvo=actual)
        freno.olvidar(cuenta["nombre"])
    return _a_cuenta(cuenta)


@app.delete("/api/admin/cuentas/{cuenta_id}", status_code=204)
def borrar_cuenta(
    cuenta_id: IdCuenta,
    admin: Admin,
    conexion: Conexion,
    pasar_gastos: Annotated[
        bool, Query(description="true: sus gastos pasan a la cuenta de quien la borra")
    ] = False,
) -> None:
    """Borra la cuenta y sus sesiones. Sus gastos se borran o pasan a quien la borra."""
    cuenta = _cuenta_o_404(conexion, cuenta_id)
    if cuenta["id"] == admin["id"]:
        raise _conflicto("No puedes borrar la cuenta con la que has entrado")
    try:
        borrada = db.borrar_cuenta(conexion, cuenta_id, admin["id"] if pasar_gastos else None)
    except db.UltimoAdministrador:
        raise _conflicto("Debe quedar al menos un administrador") from None
    if not borrada:
        raise HTTPException(status_code=404, detail="Cuenta no encontrada")


# --- Gastos (siempre los de quien tiene la sesión) -----------------------


@app.get("/api/gastos", response_model=list[Gasto])
def listar_gastos(usuario: Usuario, conexion: Conexion, mes: Mes = None):
    """Gastos del más reciente al más antiguo. Con `mes`, solo los de ese mes."""
    return db.listar_gastos(conexion, usuario["id"], mes)


# Excel ejecuta como fórmula una celda que empieza con estos signos: una nota como
# "=HYPERLINK(...)" podría engañar a quien abra el archivo. Se anteponen con un apóstrofo.
_INICIO_DE_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def _celda_segura(texto: str) -> str:
    return f"'{texto}" if texto.startswith(_INICIO_DE_FORMULA) else texto


@app.get(
    "/api/gastos/exportar",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "Archivo CSV"}},
)
def exportar_gastos(usuario: Usuario, conexion: Conexion, mes: Mes = None) -> Response:
    """Descarga los gastos en CSV para abrirlos en Excel. Con `mes`, solo los de ese mes."""
    salida = io.StringIO()
    escritor = csv.writer(salida, lineterminator="\r\n")
    escritor.writerow(["Fecha", "Categoría", "Monto", "Nota"])
    for gasto in db.listar_gastos(conexion, usuario["id"], mes):
        monto = f"{gasto['monto']:.2f}"
        escritor.writerow([gasto["fecha"], gasto["categoria"], monto, _celda_segura(gasto["nota"])])
    nombre = f"gastos-{mes}.csv" if mes else "gastos.csv"
    return Response(
        # El BOM al inicio hace que Excel lea bien las tildes y la ñ.
        content="\ufeff" + salida.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )


@app.post("/api/gastos", response_model=Gasto, status_code=201)
def crear_gasto(gasto: GastoEntrada, usuario: Usuario, conexion: Conexion):
    return db.crear_gasto(conexion, usuario["id"], gasto)


@app.get("/api/gastos/{gasto_id}", response_model=Gasto)
def obtener_gasto(gasto_id: IdGasto, usuario: Usuario, conexion: Conexion):
    return _o_404(db.obtener_gasto(conexion, usuario["id"], gasto_id))


@app.put("/api/gastos/{gasto_id}", response_model=Gasto)
def actualizar_gasto(gasto_id: IdGasto, gasto: GastoEntrada, usuario: Usuario, conexion: Conexion):
    """Reemplaza el gasto completo: se envían los mismos datos que al crearlo."""
    return _o_404(db.actualizar_gasto(conexion, usuario["id"], gasto_id, gasto))


@app.delete("/api/gastos/{gasto_id}", status_code=204)
def borrar_gasto(gasto_id: IdGasto, usuario: Usuario, conexion: Conexion) -> None:
    if not db.borrar_gasto(conexion, usuario["id"], gasto_id):
        raise HTTPException(status_code=404, detail="Gasto no encontrado")


# --- Ingresos (lo que entra: sueldo, pagos, ventas...) --------------------


@app.get("/api/ingresos", response_model=list[Ingreso])
def listar_ingresos(usuario: Usuario, conexion: Conexion, mes: Mes = None):
    """Ingresos del más reciente al más antiguo. Con `mes`, solo los de ese mes."""
    return db.listar_ingresos(conexion, usuario["id"], mes)


@app.post("/api/ingresos", response_model=Ingreso, status_code=201)
def crear_ingreso(ingreso: IngresoEntrada, usuario: Usuario, conexion: Conexion):
    return db.crear_ingreso(conexion, usuario["id"], ingreso)


@app.delete("/api/ingresos/{ingreso_id}", status_code=204)
def borrar_ingreso(ingreso_id: IdIngreso, usuario: Usuario, conexion: Conexion) -> None:
    if not db.borrar_ingreso(conexion, usuario["id"], ingreso_id):
        raise HTTPException(status_code=404, detail="Ingreso no encontrado")


@app.get("/api/resumen/saldo", response_model=Saldo)
def saldo_del_mes(usuario: Usuario, conexion: Conexion, mes: Mes = None):
    """Ingresos menos gastos de un mes (el actual si no se indica)."""
    mes = mes or esquemas.hoy().strftime("%Y-%m")
    ingresos = db.total_del_mes(conexion, "ingresos", usuario["id"], mes)
    gastos = db.total_del_mes(conexion, "gastos", usuario["id"], mes)
    saldo = ingresos - gastos
    return {
        "mes": mes,
        "ingresos": ingresos / 100,
        "gastos": gastos / 100,
        "saldo": saldo / 100,
        "ahorro_porcentaje": round(saldo * 100 / ingresos, 1) if ingresos else None,
    }


@app.get("/api/resumen/mensual", response_model=list[TotalMes])
def resumen_mensual(usuario: Usuario, conexion: Conexion, anio: Anio = None):
    """Total gastado en cada uno de los 12 meses del año (el actual si no se indica)."""
    return db.resumen_mensual(conexion, usuario["id"], anio or esquemas.hoy().year)


@app.get("/api/resumen/categorias", response_model=list[TotalCategoria])
def resumen_por_categoria(usuario: Usuario, conexion: Conexion, mes: Mes = None):
    """Total gastado por categoría, de mayor a menor. Con `mes`, solo el de ese mes."""
    return db.resumen_por_categoria(conexion, usuario["id"], mes)


# --- Presupuestos -------------------------------------------------------

Categoria = Annotated[str, Path(description="Una de las categorías de /api/config")]


@app.get("/api/presupuestos", response_model=list[Presupuesto])
def listar_presupuestos(usuario: Usuario, conexion: Conexion):
    """Los topes de gasto mensual por categoría que fijó quien tiene la sesión."""
    return db.listar_presupuestos(conexion, usuario["id"])


@app.put("/api/presupuestos", response_model=Presupuesto)
def guardar_presupuesto(presupuesto: Presupuesto, usuario: Usuario, conexion: Conexion):
    """Fija o cambia el tope mensual de una categoría."""
    return db.guardar_presupuesto(
        conexion, usuario["id"], presupuesto.categoria, Decimal(str(presupuesto.monto))
    )


@app.delete("/api/presupuestos/{categoria}", status_code=204)
def borrar_presupuesto(categoria: Categoria, usuario: Usuario, conexion: Conexion) -> None:
    """Quita el tope de una categoría: deja de tener límite."""
    if not db.borrar_presupuesto(conexion, usuario["id"], categoria):
        raise HTTPException(status_code=404, detail="Esa categoría no tiene presupuesto")


def _mes_anterior(mes: str) -> str:
    anio, numero = int(mes[:4]), int(mes[5:])
    return f"{anio - 1}-12" if numero == 1 else f"{anio}-{numero - 1:02d}"


def _en_centimos(monto: float) -> int:
    return round(monto * 100)


def _ritmo(mes: str, total_centimos: int) -> tuple[float, float | None]:
    """Promedio por día del mes y, si es el mes en curso, cuánto se gastará a ese ritmo."""
    hoy = esquemas.hoy()
    mes_de_hoy = hoy.strftime("%Y-%m")
    if mes > mes_de_hoy:
        return 0.0, None  # un mes que no empieza aún no tiene ritmo
    dias_del_mes = calendar.monthrange(int(mes[:4]), int(mes[5:]))[1]
    dias = hoy.day if mes == mes_de_hoy else dias_del_mes
    promedio = round(total_centimos / dias) / 100
    proyeccion = round(total_centimos * dias_del_mes / dias) / 100 if mes == mes_de_hoy else None
    return promedio, proyeccion


@app.get("/api/resumen/comparacion", response_model=Comparacion)
def comparar_con_mes_anterior(usuario: Usuario, conexion: Conexion, mes: Mes = None):
    """Compara lo gastado en un mes (el actual si no se indica) con el mes anterior."""
    mes = mes or esquemas.hoy().strftime("%Y-%m")
    anterior = _mes_anterior(mes)
    # Se cuenta en céntimos para que las restas no arrastren errores de redondeo.
    actuales = {
        fila["categoria"]: _en_centimos(fila["total"])
        for fila in db.resumen_por_categoria(conexion, usuario["id"], mes)
    }
    previos = {
        fila["categoria"]: _en_centimos(fila["total"])
        for fila in db.resumen_por_categoria(conexion, usuario["id"], anterior)
    }
    total, total_anterior = sum(actuales.values()), sum(previos.values())
    categorias = [
        {
            "categoria": categoria,
            "total": actuales.get(categoria, 0) / 100,
            "total_anterior": previos.get(categoria, 0) / 100,
            "diferencia": (actuales.get(categoria, 0) - previos.get(categoria, 0)) / 100,
        }
        for categoria in actuales.keys() | previos.keys()
    ]
    # Primero lo que más subió; así se ve de un vistazo dónde se fue el dinero.
    categorias.sort(key=lambda fila: (-fila["diferencia"], fila["categoria"]))
    promedio_diario, proyeccion = _ritmo(mes, total)
    return {
        "mes": mes,
        "mes_anterior": anterior,
        "total": total / 100,
        "total_anterior": total_anterior / 100,
        "diferencia": (total - total_anterior) / 100,
        "porcentaje": round((total - total_anterior) * 100 / total_anterior, 1)
        if total_anterior
        else None,
        "promedio_diario": promedio_diario,
        "proyeccion": proyeccion,
        "categorias": categorias,
    }


# --- Página web ----------------------------------------------------------


# Refuerza la política de la etiqueta <meta> de index.html con lo que solo puede ir en
# una cabecera, como impedir que otra web incruste la página (frame-ancestors).
POLITICA_DE_CONTENIDO = (
    "default-src 'self'; base-uri 'self'; form-action 'self';"
    " object-src 'none'; frame-ancestors 'none'"
)


@app.get("/", include_in_schema=False)
def pagina():
    return FileResponse(
        config.CARPETA_WEB / "index.html",
        headers={"Content-Security-Policy": POLITICA_DE_CONTENIDO},
    )


app.mount("/static", StaticFiles(directory=config.CARPETA_WEB), name="static")
