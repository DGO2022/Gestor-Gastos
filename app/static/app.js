"use strict";

/* Gestor de gastos: el navegador solo pinta. Las reglas y las sumas las hace el backend. */

const $ = (id) => document.getElementById(id);

const estado = {
  usuario: "", // quien tiene la sesión iniciada
  esAdmin: false,
  vista: "gastos", // "gastos" o "cuentas" (esta solo para administradores)
  cuentas: [], // cuentas del panel de administración
  moneda: "",
  mesMinimo: "2000-01",
  mes: mesDeHoy(), // mes que se muestra, "AAAA-MM"
  editando: null, // id del gasto que se está editando, o null
  gastos: [], // gastos del mes que se muestra
  meses: [], // total de cada mes del año que se muestra
  categorias: [], // total por categoría del mes que se muestra
  listaDeCategorias: [], // todas las categorías que admite la app
  presupuestos: [], // tope mensual por categoría: [{categoria, monto}]
  filtro: { texto: "", categoria: "" }, // búsqueda en la lista de gastos del mes
  ingresos: [], // ingresos del mes que se muestra
};

// --- Fechas y formato ------------------------------------------------------

function dosDigitos(numero) {
  return String(numero).padStart(2, "0");
}

/** Hoy como "AAAA-MM-DD" en hora local. (toISOString() da la fecha UTC, que de noche ya es mañana.) */
function hoy() {
  const fecha = new Date();
  return `${fecha.getFullYear()}-${dosDigitos(fecha.getMonth() + 1)}-${dosDigitos(fecha.getDate())}`;
}

function mesDeHoy() {
  return hoy().slice(0, 7);
}

/** "2026-12" + 1 -> "2027-01". */
function moverMes(mes, pasos) {
  const [anio, numero] = mes.split("-").map(Number);
  const indice = anio * 12 + (numero - 1) + pasos;
  return `${Math.floor(indice / 12)}-${dosDigitos((indice % 12) + 1)}`;
}

const formatoMes = new Intl.DateTimeFormat("es", { month: "long", year: "numeric" });

/** "2026-11" -> "noviembre de 2026". */
function nombreDeMes(mes) {
  const [anio, numero] = mes.split("-").map(Number);
  return formatoMes.format(new Date(anio, numero - 1, 1));
}

const formatoMesCorto = new Intl.DateTimeFormat("es", { month: "short" });

/** "2026-11" -> "nov". */
function nombreCortoDeMes(mes) {
  const [anio, numero] = mes.split("-").map(Number);
  return formatoMesCorto.format(new Date(anio, numero - 1, 1)).replace(".", "");
}

function conMayuscula(texto) {
  return texto.charAt(0).toUpperCase() + texto.slice(1);
}

/** "2026-11-05" -> "05/11/2026". Sin pasar por Date, que la movería de día según la zona horaria. */
function fechaLegible(fecha) {
  const [anio, mes, dia] = fecha.split("-");
  return `${dia}/${mes}/${anio}`;
}

const formatoNumero = new Intl.NumberFormat(undefined, {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/** 1234.5 -> "S/ 1,234.50" (los separadores siguen el idioma del navegador). */
function dinero(monto) {
  return `${estado.moneda}\u00a0${formatoNumero.format(monto)}`;
}

const formatoPorcentaje = new Intl.NumberFormat(undefined, { style: "percent" });

/** Qué parte del total del mes es este monto: "28%". */
function parteDelMes(monto) {
  const total = estado.meses.find((resumen) => resumen.mes === estado.mes).total;
  return formatoPorcentaje.format(total ? monto / total : 0);
}

function cuantosGastos(cantidad) {
  if (cantidad === 0) return "sin gastos";
  return cantidad === 1 ? "1 gasto" : `${cantidad} gastos`;
}

// --- Comunicación con la API -----------------------------------------------

class ErrorDeApi extends Error {
  /** `detalle` es un texto (404, red...) o la lista [{campo, mensaje}] de un 422. */
  constructor(detalle, estadoHttp = 0) {
    super(typeof detalle === "string" ? detalle : "Revisa los datos marcados.");
    this.campos = Array.isArray(detalle) ? detalle : [];
    this.estadoHttp = estadoHttp;
  }
}

async function api(metodo, ruta, cuerpo) {
  let respuesta;
  try {
    respuesta = await fetch(ruta, {
      method: metodo,
      headers: cuerpo ? { "Content-Type": "application/json" } : undefined,
      body: cuerpo ? JSON.stringify(cuerpo) : undefined,
    });
  } catch {
    throw new ErrorDeApi("No se pudo conectar con el servidor. ¿Sigue en marcha?");
  }
  if (respuesta.status === 204) return null;
  const datos = await respuesta.json().catch(() => null);
  if (respuesta.status === 401 && !ruta.startsWith("/api/sesion")) {
    mostrarAcceso(); // la sesión caducó o se cerró en otro sitio
  }
  if (!respuesta.ok) {
    const detalle = datos?.detail ?? `El servidor respondió con un error (${respuesta.status}).`;
    throw new ErrorDeApi(detalle, respuesta.status);
  }
  return datos;
}

// --- Avisos y errores ------------------------------------------------------

function avisar(texto, tipo = "ok") {
  $("aviso").textContent = texto;
  $("aviso").className = texto ? `aviso ${tipo}` : "aviso";
}

function limpiarErrores() {
  for (const campo of ["monto", "categoria", "fecha", "nota"]) {
    $(`error-${campo}`).textContent = "";
    $(campo).removeAttribute("aria-invalid");
  }
}

/** Pone cada error del backend bajo su campo; lo que no sea de un campo va al aviso general. */
function mostrarError(error) {
  if (!(error instanceof ErrorDeApi)) throw error; // fallo de programación: que se vea en la consola
  if (error.estadoHttp === 401) return; // ya se está mostrando la pantalla de acceso
  const generales = [];
  for (const { campo, mensaje } of error.campos) {
    const destino = $(`error-${campo}`);
    if (destino) {
      destino.textContent = mensaje;
      $(campo).setAttribute("aria-invalid", "true");
    } else {
      generales.push(mensaje);
    }
  }
  avisar(generales.length ? generales.join(" ") : error.message, "error");
  document.querySelector("#formulario [aria-invalid='true']")?.focus();
}

/**
 * Lo mismo para cualquier otro formulario: cada id de campo lleva un prefijo ("nc-", "ed-")
 * y su error va en "error-<prefijo><campo>". Lo que no es de un campo va a `aviso`.
 */
function mostrarErrorEn(formulario, prefijo, aviso, error) {
  if (!(error instanceof ErrorDeApi)) throw error;
  if (error.estadoHttp === 401) return;
  const generales = [];
  for (const { campo, mensaje } of error.campos) {
    const destino = $(`error-${prefijo}${campo}`);
    if (destino) {
      destino.textContent = mensaje;
      $(`${prefijo}${campo}`).setAttribute("aria-invalid", "true");
    } else {
      generales.push(mensaje);
    }
  }
  aviso.textContent = generales.length ? generales.join(" ") : error.message;
  aviso.className = "aviso error";
  formulario.querySelector("[aria-invalid='true']")?.focus();
}

function limpiarFormulario(formulario, aviso) {
  for (const nodo of formulario.querySelectorAll(".error")) nodo.textContent = "";
  for (const nodo of formulario.querySelectorAll("[aria-invalid]"))
    nodo.removeAttribute("aria-invalid");
  aviso.textContent = "";
  aviso.className = "aviso";
}

// --- Pintar ----------------------------------------------------------------

/** Crea un elemento. El texto siempre entra por textContent: nunca se interpreta como HTML. */
function el(etiqueta, propiedades = {}, ...hijos) {
  const nodo = Object.assign(document.createElement(etiqueta), propiedades);
  nodo.append(...hijos);
  return nodo;
}

function pintarMes(resumenDelMes) {
  const esMesActual = estado.mes === mesDeHoy();
  $("mes-titulo").textContent = conMayuscula(nombreDeMes(estado.mes));
  $("mes-anterior").setAttribute("aria-disabled", String(estado.mes <= estado.mesMinimo));
  $("mes-siguiente").setAttribute("aria-disabled", String(esMesActual));
  $("mes-actual").hidden = esMesActual;
  const total = dinero(resumenDelMes.total);
  if ($("total-mes").textContent !== total) {
    $("total-mes").textContent = total;
    // Vuelve a lanzar la animación suave del total (solo es visual).
    $("total-mes").classList.remove("cambio");
    void $("total-mes").offsetWidth;
    $("total-mes").classList.add("cambio");
  }
  $("total-detalle").textContent =
    `${cuantosGastos(resumenDelMes.cantidad)} en ${nombreDeMes(estado.mes)}`;
}

const formatoCambio = new Intl.NumberFormat(undefined, {
  maximumFractionDigits: 1,
  signDisplay: "exceptZero",
});

/** "S/ 45.00 más que en mayo (+12%)": cómo va el mes frente al anterior. */
function pintarComparacion(comparacion) {
  const elemento = $("total-comparacion");
  const huboGastos = comparacion.total > 0 || comparacion.total_anterior > 0;
  elemento.hidden = !huboGastos;
  if (!huboGastos) return;
  const anterior = nombreDeMes(comparacion.mes_anterior);
  const diferencia = comparacion.diferencia;
  let texto;
  if (diferencia === 0) {
    texto = `Lo mismo que en ${anterior}`;
  } else {
    const cuanto = dinero(Math.abs(diferencia));
    texto = `${cuanto} ${diferencia > 0 ? "más" : "menos"} que en ${anterior}`;
    if (comparacion.porcentaje !== null) {
      texto += ` (${formatoCambio.format(comparacion.porcentaje)}\u00a0%)`;
    }
  }
  elemento.textContent = texto;
  // Gastar menos se marca en verde y gastar más en rojo; igual, en gris.
  elemento.classList.toggle("sube", diferencia > 0);
  elemento.classList.toggle("baja", diferencia < 0);
}

/** "Vas S/ 12.40 al día. A este ritmo cerrarás el mes en S/ 372.00." */
function pintarRitmo(comparacion) {
  const elemento = $("total-ritmo");
  elemento.hidden = comparacion.total === 0;
  if (elemento.hidden) return;
  let texto = `${dinero(comparacion.promedio_diario)} al día en promedio.`;
  if (comparacion.proyeccion !== null) {
    texto += ` A este ritmo cerrarás el mes en ${dinero(comparacion.proyeccion)}.`;
  }
  elemento.textContent = texto;
}

// --- Ingresos y saldo -------------------------------------------------------

/** Ingresos, gastos y lo que queda del mes. El saldo va en rojo si es negativo. */
function pintarSaldo(saldo) {
  $("saldo-ingresos").textContent = dinero(saldo.ingresos);
  $("saldo-gastos").textContent = dinero(saldo.gastos);
  $("saldo-total").textContent = dinero(saldo.saldo);
  $("saldo-total").classList.toggle("negativo", saldo.saldo < 0);
  $("saldo-total").classList.toggle("positivo", saldo.saldo > 0);
  const ahorro = $("saldo-ahorro");
  ahorro.hidden = saldo.ahorro_porcentaje === null;
  if (ahorro.hidden) return;
  ahorro.textContent =
    saldo.saldo >= 0
      ? `Ahorras el ${formatoCambio.format(saldo.ahorro_porcentaje).replace("+", "")}\u00a0% de lo que te entró.`
      : `Gastaste ${dinero(-saldo.saldo)} más de lo que te entró.`;
}

function pintarIngresos() {
  const filas = estado.ingresos.map((ingreso) => {
    const descripcion = `${dinero(ingreso.monto)}, ${fechaLegible(ingreso.fecha)}`;
    const borrar = el("button", {
      type: "button",
      className: "enlace peligro",
      textContent: "Borrar",
    });
    borrar.setAttribute("aria-label", `Borrar ingreso: ${descripcion}`);
    borrar.addEventListener("click", () => borrarIngreso(ingreso));
    return el(
      "li",
      {},
      el("span", { className: "nota", textContent: ingreso.nota || "Ingreso" }),
      el("span", { className: "fecha", textContent: fechaLegible(ingreso.fecha) }),
      el("span", { className: "monto", textContent: dinero(ingreso.monto) }),
      borrar,
    );
  });
  $("lista-ingresos").replaceChildren(...filas);
  $("lista-ingresos").hidden = filas.length === 0;
  $("vacio-ingresos").hidden = filas.length > 0;
}

function reiniciarIngreso() {
  $("form-ingreso").reset();
  $("ing-fecha").value = hoy();
  $("ing-fecha").max = hoy();
}

async function guardarIngreso(evento) {
  evento.preventDefault();
  const formulario = $("form-ingreso");
  const aviso = $("aviso-ingreso");
  limpiarFormulario(formulario, aviso);
  $("guardar-ingreso").disabled = true;
  try {
    const ingreso = await api("POST", "/api/ingresos", {
      monto: $("ing-monto").value,
      fecha: $("ing-fecha").value,
      nota: $("ing-nota").value,
    });
    reiniciarIngreso();
    aviso.textContent = "Ingreso agregado.";
    aviso.className = "aviso ok";
    estado.mes = ingreso.fecha.slice(0, 7); // muestra el mes del ingreso
    await cargar();
  } catch (error) {
    mostrarErrorEn(formulario, "ing-", aviso, error);
  } finally {
    $("guardar-ingreso").disabled = false;
  }
}

async function borrarIngreso(ingreso) {
  const descripcion = `${dinero(ingreso.monto)} · ${ingreso.nota || "Ingreso"} · ${fechaLegible(ingreso.fecha)}`;
  if (!confirm(`¿Borrar este ingreso? No se puede deshacer.\n\n${descripcion}`)) return;
  const aviso = $("aviso-ingreso");
  try {
    await api("DELETE", `/api/ingresos/${ingreso.id}`);
    aviso.textContent = "Ingreso borrado.";
    aviso.className = "aviso ok";
  } catch (error) {
    if (!(error instanceof ErrorDeApi)) throw error;
    aviso.textContent = error.message;
    aviso.className = "aviso error";
  }
  await cargar().catch(mostrarError);
}

// --- Presupuestos -----------------------------------------------------------

/** Una barra por categoría con tope: lo gastado este mes frente a su presupuesto. */
function pintarPresupuestos() {
  const gastado = Object.fromEntries(estado.categorias.map((fila) => [fila.categoria, fila.total]));
  const filas = estado.presupuestos.map(({ categoria, monto }) => {
    const usado = gastado[categoria] ?? 0;
    const proporcion = usado / monto;
    const pasado = usado > monto;
    const resto = pasado
      ? `te pasaste por ${dinero(usado - monto)}`
      : `te quedan ${dinero(monto - usado)}`;
    const barra = el("progress", {
      className: "barra-presupuesto",
      max: 1,
      value: Math.min(proporcion, 1),
      ariaLabel: `${categoria}: ${dinero(usado)} de ${dinero(monto)}`,
    });
    return el(
      "li",
      { className: pasado ? "excedido" : proporcion >= 0.8 ? "cerca" : "" },
      el(
        "div",
        { className: "fila-presupuesto" },
        el("span", { className: "nombre", textContent: categoria }),
        el("span", { className: "cifras", textContent: `${dinero(usado)} de ${dinero(monto)}` }),
      ),
      barra,
      el("span", { className: "resto", textContent: conMayuscula(resto) }),
    );
  });
  $("lista-presupuestos").replaceChildren(...filas);
  $("lista-presupuestos").hidden = filas.length === 0;
  $("vacio-presupuestos").hidden = filas.length > 0;
}

function abrirPresupuestos() {
  const actuales = Object.fromEntries(estado.presupuestos.map((p) => [p.categoria, p.monto]));
  const campos = estado.listaDeCategorias.map((categoria, i) => {
    const entrada = el("input", {
      id: `pres-${i}`,
      type: "number",
      inputMode: "decimal",
      step: "0.01",
      min: "0.01",
      placeholder: "Sin límite",
      autocomplete: "off",
      value: actuales[categoria] !== undefined ? actuales[categoria].toFixed(2) : "",
    });
    entrada.dataset.categoria = categoria;
    return el(
      "div",
      { className: "campo" },
      el("label", { htmlFor: entrada.id, textContent: categoria }),
      entrada,
    );
  });
  $("campos-presupuestos").replaceChildren(...campos);
  $("aviso-presupuestos").textContent = "";
  $("aviso-presupuestos").className = "aviso";
  abrirDialogo($("dialogo-presupuestos"));
}

/** Guarda solo lo que cambió: un monto nuevo se guarda y un campo vaciado quita el tope. */
async function guardarPresupuestos(evento) {
  evento.preventDefault();
  const actuales = Object.fromEntries(estado.presupuestos.map((p) => [p.categoria, p.monto]));
  const aviso = $("aviso-presupuestos");
  const cambios = [];
  for (const entrada of $("campos-presupuestos").querySelectorAll("input")) {
    const categoria = entrada.dataset.categoria;
    const texto = entrada.value.trim();
    entrada.removeAttribute("aria-invalid");
    if (entrada.validity.badInput) {
      // El navegador no entendió el número (p. ej. "12,50"): mejor avisar que borrar el tope.
      entrada.setAttribute("aria-invalid", "true");
      aviso.textContent = `Revisa el monto de ${categoria}: usa punto para los decimales.`;
      aviso.className = "aviso error";
      entrada.focus();
      return;
    }
    if (texto === "" && categoria in actuales) {
      const ruta = `/api/presupuestos/${encodeURIComponent(categoria)}`;
      cambios.push({ entrada, hacer: () => api("DELETE", ruta) });
    } else if (texto !== "" && Number(texto) !== actuales[categoria]) {
      const datos = { categoria, monto: texto };
      cambios.push({ entrada, hacer: () => api("PUT", "/api/presupuestos", datos) });
    }
  }
  $("guardar-presupuestos").disabled = true;
  let actual = null;
  try {
    for (const cambio of cambios) {
      actual = cambio.entrada;
      await cambio.hacer();
    }
    await cerrarDialogo($("dialogo-presupuestos"));
    await cargar();
    if (cambios.length) avisar("Presupuestos guardados");
  } catch (error) {
    if (!(error instanceof ErrorDeApi)) throw error;
    const motivo = error.campos.length
      ? error.campos.map((fallo) => fallo.mensaje).join(" ")
      : error.message;
    aviso.textContent = `${actual.dataset.categoria}: ${motivo}`;
    aviso.className = "aviso error";
    actual.setAttribute("aria-invalid", "true");
    actual.focus();
    await cargar().catch(() => null); // lo que sí se guardó ya se ve detrás del diálogo
  } finally {
    $("guardar-presupuestos").disabled = false;
  }
}

/** Sin tildes ni mayúsculas, para que "cafe" encuentre "Café". */
function normalizar(texto) {
  return texto.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
}

function coincideConFiltro(gasto) {
  const { texto, categoria } = estado.filtro;
  if (categoria && gasto.categoria !== categoria) return false;
  if (!texto) return true;
  return normalizar(`${gasto.nota} ${gasto.categoria}`).includes(normalizar(texto));
}

function pintarGastos() {
  const hayGastos = estado.gastos.length > 0;
  const filtrando = Boolean(estado.filtro.texto || estado.filtro.categoria);
  const visibles = estado.gastos.filter(coincideConFiltro);
  $("lista-gastos").replaceChildren(...visibles.map(filaDeGasto));
  $("tabla-gastos").hidden = visibles.length === 0;
  $("vacio-gastos").hidden = hayGastos;
  $("filtros").hidden = !hayGastos;
  $("sin-coincidencias").hidden = !hayGastos || visibles.length > 0;
  $("resumen-filtro").hidden = !hayGastos || !filtrando || visibles.length === 0;
  if (filtrando && visibles.length > 0) {
    // Se suma en céntimos para no arrastrar errores de redondeo de los decimales.
    const centimos = visibles.reduce((suma, gasto) => suma + Math.round(gasto.monto * 100), 0);
    $("resumen-filtro").textContent =
      `${cuantosGastos(visibles.length)} · ${dinero(centimos / 100)} en total`;
  }
}

function filtrarGastos() {
  estado.filtro = {
    texto: $("buscar").value.trim(),
    categoria: $("filtro-categoria").value,
  };
  pintarGastos();
}

/** Copia un gasto en el formulario con la fecha de hoy, para registrar uno igual. */
function repetirGasto(gasto) {
  reiniciarFormulario();
  $("monto").value = gasto.monto.toFixed(2);
  $("categoria").value = gasto.categoria;
  $("nota").value = gasto.nota;
  avisar("Revisa los datos y pulsa Agregar gasto.");
  pintarGastos();
  $("monto").focus();
}

function filaDeGasto(gasto) {
  const descripcion = `${gasto.categoria}, ${dinero(gasto.monto)}, ${fechaLegible(gasto.fecha)}`;
  const editar = el("button", { type: "button", className: "enlace", textContent: "Editar" });
  editar.setAttribute("aria-label", `Editar gasto: ${descripcion}`);
  editar.addEventListener("click", () => empezarEdicion(gasto));
  const borrar = el("button", {
    type: "button",
    className: "enlace peligro",
    textContent: "Borrar",
  });
  borrar.setAttribute("aria-label", `Borrar gasto: ${descripcion}`);
  borrar.addEventListener("click", () => borrarGasto(gasto));
  const repetir = el("button", { type: "button", className: "enlace", textContent: "Repetir" });
  repetir.setAttribute("aria-label", `Repetir gasto hoy: ${descripcion}`);
  repetir.addEventListener("click", () => repetirGasto(gasto));

  return el(
    "tr",
    { className: gasto.id === estado.editando ? "editando" : "" },
    el("td", { className: "fecha", textContent: fechaLegible(gasto.fecha) }),
    el("td", { className: "categoria", textContent: gasto.categoria }),
    el("td", { className: "nota", textContent: gasto.nota }),
    el("td", { className: "numero", textContent: dinero(gasto.monto) }),
    el("td", { className: "acciones-fila" }, repetir, editar, borrar),
  );
}

// --- Gráficos --------------------------------------------------------------

const graficos = {}; // gráficos de Chart.js ya creados, por nombre
const ALTO_DE_FILA = 34; // píxeles que ocupa cada categoría
let tema = {}; // colores vigentes

/** Lee los colores de las variables CSS, que cambian solas entre el tema claro y el oscuro. */
function leerTema() {
  const estilos = getComputedStyle(document.documentElement);
  const color = (variable) => estilos.getPropertyValue(variable).trim();
  return {
    serie: color("--serie"),
    serieActiva: color("--serie-activa"),
    serieTenue: color("--serie-tenue"),
    tinta: color("--tinta"),
    tinta2: color("--tinta-2"),
    tinta3: color("--tinta-3"),
    rejilla: color("--rejilla"),
    eje: color("--eje"),
    superficie: color("--superficie"),
  };
}

/** Etiqueta emergente: arriba el valor, que es lo que se busca, y debajo a qué corresponde. */
function emergente(valor, detalle) {
  return {
    displayColors: false, // hay una sola serie: sobra la muestra de color
    backgroundColor: tema.tinta,
    titleColor: tema.superficie,
    bodyColor: tema.superficie,
    titleFont: { size: 14, weight: 600 },
    padding: 12,
    cornerRadius: 10,
    callbacks: {
      title: (puntos) => valor(puntos[0].dataIndex),
      label: (punto) => detalle(punto.dataIndex),
    },
  };
}

const formatoEje = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
const formatoEjeCompacto = new Intl.NumberFormat(undefined, {
  notation: "compact",
  maximumFractionDigits: 1,
});

/** Marcas del eje: números completos hasta 10 000 y abreviados (10K, 20K...) desde ahí. */
function marcaDelEje(valor) {
  return (this.max < 10000 ? formatoEje : formatoEjeCompacto).format(valor);
}

/** Columnas con el total de cada mes del año. Hacer clic en un mes lo muestra. */
function configDeMeses() {
  const meses = estado.meses;
  const esElMesVisto = (resumen) => resumen.mes === estado.mes;
  return {
    data: {
      labels: meses.map((resumen) => nombreCortoDeMes(resumen.mes)),
      datasets: [
        {
          data: meses.map((resumen) => resumen.total),
          // Énfasis: el mes que se está viendo va en color y el resto en gris, como contexto.
          backgroundColor: meses.map((r) => (esElMesVisto(r) ? tema.serie : tema.serieTenue)),
          hoverBackgroundColor: meses.map((r) =>
            esElMesVisto(r) ? tema.serieActiva : tema.tinta3,
          ),
          borderRadius: 6, // punta redondeada; la base queda recta
          maxBarThickness: 24,
        },
      ],
    },
    options: {
      interaction: { mode: "index", intersect: false }, // responde toda la franja del mes
      onClick: (_evento, barras) => {
        if (barras.length) irAMes(meses[barras[0].index].mes);
      },
      onHover: (evento, barras) => {
        evento.native.target.style.cursor = barras.length ? "pointer" : "default";
      },
      scales: {
        x: { grid: { display: false }, border: { color: tema.eje }, ticks: { color: tema.tinta3 } },
        y: {
          beginAtZero: true,
          suggestedMax: meses.some((resumen) => resumen.total > 0) ? undefined : 100,
          border: { display: false },
          grid: { color: tema.rejilla },
          ticks: { color: tema.tinta3, maxTicksLimit: 5, callback: marcaDelEje },
        },
      },
      plugins: {
        tooltip: emergente(
          (i) => dinero(meses[i].total),
          (i) => `${nombreDeMes(meses[i].mes)} · ${cuantosGastos(meses[i].cantidad)}`,
        ),
      },
    },
  };
}

function fuenteDeMontos() {
  return `600 12px ${Chart.defaults.font.family}`;
}

const medidor = document.createElement("canvas").getContext("2d");

function anchoDelMasLargo(textos) {
  medidor.font = fuenteDeMontos();
  return Math.max(0, ...textos.map((texto) => medidor.measureText(texto).width));
}

/** Complemento de Chart.js: escribe el monto en la punta de cada barra horizontal. */
const montoEnLaPunta = {
  id: "montoEnLaPunta",
  afterDatasetsDraw(grafico) {
    const lapiz = grafico.ctx;
    lapiz.save();
    lapiz.font = fuenteDeMontos();
    lapiz.fillStyle = tema.tinta; // el texto va en color de texto, no en el de la barra
    lapiz.textBaseline = "middle";
    grafico.getDatasetMeta(0).data.forEach((barra, i) => {
      lapiz.fillText(dinero(grafico.data.datasets[0].data[i]), barra.x + 6, barra.y);
    });
    lapiz.restore();
  },
};

/** Barras horizontales, de mayor a menor gasto, con el total de cada categoría del mes. */
function configDeCategorias() {
  const filas = estado.categorias;
  const montos = filas.map((fila) => dinero(fila.total));
  return {
    data: {
      labels: filas.map((fila) => fila.categoria),
      datasets: [
        {
          data: filas.map((fila) => fila.total),
          // Un solo color: la categoría la dice su nombre y el monto, el largo de la barra.
          backgroundColor: tema.serie,
          hoverBackgroundColor: tema.serieActiva,
          borderRadius: 6,
          barThickness: 14,
        },
      ],
    },
    options: {
      indexAxis: "y",
      interaction: { mode: "index", axis: "y", intersect: false }, // responde toda la fila
      layout: { padding: { right: anchoDelMasLargo(montos) + 14 } }, // sitio para el monto
      scales: {
        x: { display: false, beginAtZero: true }, // sin eje: cada barra lleva su monto escrito
        y: {
          grid: { display: false },
          border: { display: false },
          ticks: { color: tema.tinta2, font: { size: 13 } },
        },
      },
      plugins: {
        tooltip: emergente(
          (i) => montos[i],
          (i) =>
            `${filas[i].categoria} · ${parteDelMes(filas[i].total)} del mes · ${cuantosGastos(filas[i].cantidad)}`,
        ),
      },
    },
  };
}

/** Crea el gráfico la primera vez; después lo actualiza en su sitio, sin parpadeos. */
function pintarGrafico(nombre, config, complementos = []) {
  const grafico = graficos[nombre];
  if (grafico) {
    Object.assign(grafico, config);
    grafico.resize();
    grafico.update();
  } else {
    const lienzo = $(`grafico-${nombre}`);
    graficos[nombre] = new Chart(lienzo, { type: "bar", plugins: complementos, ...config });
  }
}

/** Los mismos datos del gráfico en una tabla: se leen sin cursor y con lector de pantalla. */
function pintarTabla(id, columnas, filas) {
  const cabecera = columnas.map((texto, i) =>
    el("th", { scope: "col", className: i ? "numero" : "", textContent: texto }),
  );
  const cuerpo = filas.map(([nombre, ...valores]) =>
    el(
      "tr",
      {},
      el("th", { scope: "row", textContent: nombre }),
      ...valores.map((valor) => el("td", { className: "numero", textContent: valor })),
    ),
  );
  $(id).replaceChildren(el("thead", {}, el("tr", {}, ...cabecera)), el("tbody", {}, ...cuerpo));
}

function pintarGraficos() {
  tema = leerTema();
  const hayGastos = estado.categorias.length > 0;

  $("subtitulo-categorias").textContent = conMayuscula(nombreDeMes(estado.mes));
  $("vacio-categorias").hidden = hayGastos;
  $("datos-categorias").hidden = !hayGastos;
  $("lienzo-categorias").hidden = !hayGastos;
  $("lienzo-categorias").style.height = `${estado.categorias.length * ALTO_DE_FILA + 8}px`;
  pintarGrafico("categorias", configDeCategorias(), [montoEnLaPunta]);
  pintarTabla(
    "tabla-categorias",
    ["Categoría", "Total", "Parte del mes", "Gastos"],
    estado.categorias.map((fila) => [
      fila.categoria,
      dinero(fila.total),
      parteDelMes(fila.total),
      fila.cantidad,
    ]),
  );

  $("subtitulo-meses").textContent = `${estado.mes.slice(0, 4)} · haz clic en un mes para verlo`;
  pintarGrafico("meses", configDeMeses());
  pintarTabla(
    "tabla-meses",
    ["Mes", "Total", "Gastos"],
    estado.meses.map((resumen) => [
      conMayuscula(nombreDeMes(resumen.mes)),
      dinero(resumen.total),
      resumen.cantidad,
    ]),
  );
}

// --- Cargar datos ----------------------------------------------------------

let ultimaCarga = 0;

/** Pide al backend los datos del mes que se muestra y repinta la página. */
async function cargar() {
  const carga = ++ultimaCarga;
  const mes = estado.mes;
  const [gastos, meses, categorias, comparacion, presupuestos, ingresos, saldo] = await Promise.all([
    api("GET", `/api/gastos?mes=${mes}`),
    api("GET", `/api/resumen/mensual?anio=${mes.slice(0, 4)}`),
    api("GET", `/api/resumen/categorias?mes=${mes}`),
    api("GET", `/api/resumen/comparacion?mes=${mes}`),
    api("GET", "/api/presupuestos"),
    api("GET", `/api/ingresos?mes=${mes}`),
    api("GET", `/api/resumen/saldo?mes=${mes}`),
  ]);
  if (carga !== ultimaCarga) return; // respuesta vieja: mientras tanto se pidió otro mes
  Object.assign(estado, { gastos, meses, categorias, presupuestos, ingresos });
  $("exportar").href = `/api/gastos/exportar?mes=${mes}`;
  $("exportar").hidden = gastos.length === 0;
  pintarMes(meses.find((resumen) => resumen.mes === mes));
  pintarComparacion(comparacion);
  pintarRitmo(comparacion);
  pintarSaldo(saldo);
  pintarIngresos();
  pintarPresupuestos();
  pintarGastos();
  pintarGraficos();
}

function irAMes(mes) {
  if (mes < estado.mesMinimo || mes > mesDeHoy()) return; // no hay gastos futuros ni tan antiguos
  estado.mes = mes;
  cargar().catch(mostrarError);
}

// --- Formulario: crear, editar y borrar ------------------------------------

function reiniciarFormulario() {
  estado.editando = null;
  $("formulario").reset();
  $("fecha").value = hoy();
  $("fecha").max = hoy();
  $("titulo-formulario").textContent = "Nuevo gasto";
  $("guardar").textContent = "Agregar gasto";
  $("cancelar").hidden = true;
  limpiarErrores();
}

function empezarEdicion(gasto) {
  estado.editando = gasto.id;
  $("monto").value = gasto.monto.toFixed(2);
  $("categoria").value = gasto.categoria;
  $("fecha").value = gasto.fecha;
  $("nota").value = gasto.nota;
  $("titulo-formulario").textContent = "Editar gasto";
  $("guardar").textContent = "Guardar cambios";
  $("cancelar").hidden = false;
  limpiarErrores();
  avisar("");
  pintarGastos(); // resalta la fila que se está editando
  $("monto").focus(); // también lleva la vista hasta el formulario
}

async function guardar(evento) {
  evento.preventDefault();
  limpiarErrores();
  avisar("");
  const datos = {
    monto: $("monto").value,
    categoria: $("categoria").value,
    fecha: $("fecha").value,
    nota: $("nota").value,
  };
  $("guardar").disabled = true;
  try {
    const editando = estado.editando;
    const gasto = editando
      ? await api("PUT", `/api/gastos/${editando}`, datos)
      : await api("POST", "/api/gastos", datos);
    reiniciarFormulario();
    avisar(editando ? "Gasto actualizado." : "Gasto agregado.");
    estado.mes = gasto.fecha.slice(0, 7); // muestra el mes del gasto, para verlo en la lista
    await cargar();
    $("monto").focus(); // listo para anotar el siguiente
  } catch (error) {
    mostrarError(error);
  } finally {
    $("guardar").disabled = false;
  }
}

async function borrarGasto(gasto) {
  const descripcion = `${dinero(gasto.monto)} · ${gasto.categoria} · ${fechaLegible(gasto.fecha)}`;
  if (!confirm(`¿Borrar este gasto? No se puede deshacer.\n\n${descripcion}`)) return;
  try {
    await api("DELETE", `/api/gastos/${gasto.id}`);
    if (estado.editando === gasto.id) reiniciarFormulario();
    avisar("Gasto borrado.");
  } catch (error) {
    mostrarError(error);
  }
  await cargar().catch(mostrarError); // también si falló: la lista puede estar desactualizada
}

// --- Movimiento ------------------------------------------------------------

const menosMovimiento = matchMedia("(prefers-reduced-motion: reduce)");

/** Espera a que termine la animación de salida de un elemento (o nada, si no hay animaciones). */
function animarSalida(nodo, clase) {
  if (menosMovimiento.matches) return Promise.resolve();
  return new Promise((listo) => {
    nodo.classList.add(clase);
    nodo.addEventListener("animationend", listo, { once: true });
    setTimeout(listo, 500); // por si el navegador no llega a lanzar animationend
  });
}

function abrirDialogo(dialogo) {
  dialogo.classList.remove("cerrando");
  dialogo.showModal();
}

/** Cierra el diálogo después de su animación, para que no desaparezca de golpe. */
async function cerrarDialogo(dialogo) {
  if (!dialogo.open || dialogo.classList.contains("cerrando")) return;
  await animarSalida(dialogo, "cerrando");
  dialogo.classList.remove("cerrando");
  dialogo.close();
}

function prepararDialogo(dialogo) {
  // Escape y los botones de cancelar cierran con la misma animación.
  dialogo.addEventListener("cancel", (evento) => {
    evento.preventDefault();
    cerrarDialogo(dialogo);
  });
  for (const boton of dialogo.querySelectorAll("[data-cerrar]")) {
    boton.addEventListener("click", () => cerrarDialogo(dialogo));
  }
  // Un clic fuera de la ventana (en el fondo oscurecido) también la cierra.
  dialogo.addEventListener("click", (evento) => {
    if (evento.target === dialogo) cerrarDialogo(dialogo);
  });
}

// --- Vistas: mis gastos y cuentas (administradores) -----------------------

function cambiarVista(vista) {
  if (vista === "cuentas" && !estado.esAdmin) vista = "gastos";
  const cambia = vista !== estado.vista;
  estado.vista = vista;
  $("vistas").dataset.activa = vista;
  for (const [nombre, boton] of [
    ["gastos", $("vista-gastos")],
    ["cuentas", $("vista-cuentas")],
  ]) {
    if (nombre === vista) boton.setAttribute("aria-current", "page");
    else boton.removeAttribute("aria-current");
  }
  $("app").hidden = vista !== "gastos";
  $("admin").hidden = vista !== "cuentas";
  if (!cambia) return;
  window.scrollTo({ top: 0, behavior: menosMovimiento.matches ? "auto" : "smooth" });
  if (vista === "cuentas") cargarCuentas().catch(errorEnCuentas);
  else cargar().catch(mostrarError); // al borrar una cuenta, sus gastos pueden haber pasado aquí
}

// --- Panel de cuentas ------------------------------------------------------

const formatoFecha = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });

function avisoDeCuentas(texto, tipo = "ok") {
  $("aviso-cuentas").textContent = texto;
  $("aviso-cuentas").className = texto ? `aviso ${tipo}` : "aviso";
}

function errorEnCuentas(error) {
  if (!(error instanceof ErrorDeApi)) throw error;
  if (error.estadoHttp === 401) return;
  avisoDeCuentas(error.message, "error");
}

function insignia(texto, tipo = "") {
  return el("span", { className: `insignia ${tipo}`.trim(), textContent: texto });
}

function cuantas(n, uno, varios) {
  return n === 1 ? `1 ${uno}` : `${n} ${varios}`;
}

function filaDeCuenta(cuenta, resaltada) {
  const soyYo = cuenta.usuario === estado.usuario;
  const usuario = el("td", { className: "usuario" }, el("span", { textContent: cuenta.usuario }));
  if (soyYo) usuario.append(insignia("Tú", "tenue"));

  const rol = el("td", { className: "rol" });
  rol.append(cuenta.es_admin ? insignia("Administrador", "acento") : insignia("Usuario", "tenue"));

  const editar = el("button", { type: "button", className: "enlace", textContent: "Editar" });
  editar.setAttribute("aria-label", `Editar la cuenta ${cuenta.usuario}`);
  editar.addEventListener("click", () => empezarEdicionDeCuenta(cuenta));
  const acciones = el("td", { className: "acciones-fila" }, editar);
  // La propia cuenta no se puede borrar: el backend lo impide igualmente.
  if (!soyYo) {
    const borrar = el("button", {
      type: "button",
      className: "enlace peligro",
      textContent: "Borrar",
    });
    borrar.setAttribute("aria-label", `Borrar la cuenta ${cuenta.usuario}`);
    borrar.addEventListener("click", () => pedirBorrado(cuenta));
    acciones.append(borrar);
  }

  const fila = el(
    "tr",
    { className: resaltada ? "nueva" : "" },
    usuario,
    rol,
    el("td", { className: "numero", textContent: String(cuenta.gastos) }),
    el("td", { className: "fecha", textContent: formatoFecha.format(new Date(cuenta.creado_en)) }),
    acciones,
  );
  fila.dataset.id = cuenta.id;
  return fila;
}

async function cargarCuentas(resaltar = null) {
  estado.cuentas = await api("GET", "/api/admin/cuentas");
  $("lista-cuentas").replaceChildren(
    ...estado.cuentas.map((cuenta) => filaDeCuenta(cuenta, cuenta.id === resaltar)),
  );
}

async function crearCuenta(evento) {
  evento.preventDefault();
  const formulario = $("form-nueva-cuenta");
  const aviso = $("aviso-nueva-cuenta");
  limpiarFormulario(formulario, aviso);
  $("crear-cuenta").disabled = true;
  try {
    const cuenta = await api("POST", "/api/admin/cuentas", {
      usuario: $("nc-usuario").value,
      clave: $("nc-clave").value,
      es_admin: $("nc-es_admin").checked,
    });
    formulario.reset();
    aviso.textContent = `Cuenta «${cuenta.usuario}» creada. Ya puede entrar con su contraseña.`;
    aviso.className = "aviso ok";
    await cargarCuentas(cuenta.id);
  } catch (error) {
    mostrarErrorEn(formulario, "nc-", aviso, error);
  } finally {
    $("crear-cuenta").disabled = false;
  }
}

let cuentaEnEdicion = null;

function empezarEdicionDeCuenta(cuenta) {
  cuentaEnEdicion = cuenta;
  const formulario = $("form-editar");
  limpiarFormulario(formulario, $("aviso-editar"));
  const soyYo = cuenta.usuario === estado.usuario;
  $("titulo-editar").textContent = `Editar «${cuenta.usuario}»`;
  $("ed-usuario").value = cuenta.usuario;
  $("ed-clave").value = "";
  $("ed-es_admin").checked = cuenta.es_admin;
  // Quitarse el rol a uno mismo no está permitido: siempre queda algún administrador.
  $("ed-es_admin").disabled = cuenta.es_admin && soyYo;
  if (soyYo) {
    $("aviso-editar").textContent =
      "Es tu cuenta: puedes cambiar tu nombre y tu contraseña. Seguirás con la sesión iniciada.";
    $("aviso-editar").className = "aviso nota";
  }
  abrirDialogo($("dialogo-editar"));
  $("ed-usuario").focus();
}

async function guardarCuenta(evento) {
  evento.preventDefault();
  const cuenta = cuentaEnEdicion;
  const formulario = $("form-editar");
  const aviso = $("aviso-editar");
  const cambios = {};
  const usuario = $("ed-usuario").value.trim().toLowerCase();
  if (usuario !== cuenta.usuario) cambios.usuario = $("ed-usuario").value;
  if ($("ed-clave").value) cambios.clave = $("ed-clave").value;
  if ($("ed-es_admin").checked !== cuenta.es_admin) cambios.es_admin = $("ed-es_admin").checked;
  if (!Object.keys(cambios).length) {
    cerrarDialogo($("dialogo-editar"));
    return;
  }
  limpiarFormulario(formulario, aviso);
  $("guardar-cuenta").disabled = true;
  try {
    const nueva = await api("PATCH", `/api/admin/cuentas/${cuenta.id}`, cambios);
    if (cuenta.usuario === estado.usuario) {
      estado.usuario = nueva.usuario;
      $("nombre-usuario").textContent = nueva.usuario;
    }
    await cerrarDialogo($("dialogo-editar"));
    let texto = "Cambios guardados.";
    if (cambios.clave && nueva.usuario === estado.usuario) {
      texto += " La próxima vez entra con tu contraseña nueva.";
    } else if (cambios.clave) {
      texto += ` «${nueva.usuario}» tendrá que entrar con la contraseña nueva.`;
    }
    avisoDeCuentas(texto);
    await cargarCuentas(nueva.id);
  } catch (error) {
    mostrarErrorEn(formulario, "ed-", aviso, error);
  } finally {
    $("guardar-cuenta").disabled = false;
  }
}

let cuentaPorBorrar = null;

function pedirBorrado(cuenta) {
  cuentaPorBorrar = cuenta;
  $("titulo-borrar").textContent = `¿Borrar la cuenta «${cuenta.usuario}»?`;
  const n = cuenta.gastos;
  const queHacer =
    n === 1
      ? "Tiene 1 gasto: se borrará con la cuenta, salvo que lo pases a la tuya."
      : `Tiene ${n} gastos: se borrarán con la cuenta, salvo que los pases a la tuya.`;
  $("detalle-borrar").textContent = n
    ? `Ya no podrá entrar. ${queHacer} No se puede deshacer.`
    : "Ya no podrá entrar. No tiene gastos. No se puede deshacer.";
  $("opcion-pasar").hidden = n === 0;
  $("texto-pasar").textContent =
    n === 1 ? "Pasar su gasto a mi cuenta" : `Pasar sus ${n} gastos a mi cuenta`;
  $("pasar-gastos").checked = false;
  limpiarFormulario($("form-borrar"), $("aviso-borrar"));
  abrirDialogo($("dialogo-borrar"));
  $("confirmar-borrar").focus();
}

async function borrarCuenta(evento) {
  evento.preventDefault();
  const cuenta = cuentaPorBorrar;
  const pasar = cuenta.gastos > 0 && $("pasar-gastos").checked;
  $("confirmar-borrar").disabled = true;
  try {
    await api("DELETE", `/api/admin/cuentas/${cuenta.id}?pasar_gastos=${pasar}`);
    await cerrarDialogo($("dialogo-borrar"));
    const fila = $("lista-cuentas").querySelector(`tr[data-id="${cuenta.id}"]`);
    if (fila) await animarSalida(fila, "saliendo");
    avisoDeCuentas(
      pasar
        ? `Cuenta «${cuenta.usuario}» borrada. ${cuantas(cuenta.gastos, "gasto pasó", "gastos pasaron")} a tu cuenta.`
        : `Cuenta «${cuenta.usuario}» borrada.`,
    );
    await cargarCuentas();
  } catch (error) {
    if (!(error instanceof ErrorDeApi)) throw error;
    $("aviso-borrar").textContent = error.message;
    $("aviso-borrar").className = "aviso error";
  } finally {
    $("confirmar-borrar").disabled = false;
  }
}

// --- Acceso: iniciar sesión, crear cuenta y salir -------------------------

let creandoCuenta = false;
let registroAbierto = true;

function pintarModoAcceso() {
  $("titulo-acceso").textContent = creandoCuenta ? "Crear cuenta" : "Iniciar sesión";
  $("boton-acceso").textContent = creandoCuenta ? "Crear cuenta" : "Entrar";
  $("clave").autocomplete = creandoCuenta ? "new-password" : "current-password";
  $("pregunta-modo").textContent = creandoCuenta ? "¿Ya tienes cuenta?" : "¿No tienes cuenta?";
  $("boton-modo").textContent = creandoCuenta ? "Inicia sesión" : "Crea una";
  $("cambiar-modo").hidden = !registroAbierto;
  for (const campo of ["usuario", "clave"]) {
    $(`error-${campo}`).textContent = "";
    $(campo).removeAttribute("aria-invalid");
  }
  $("aviso-acceso").textContent = "";
  $("aviso-acceso").className = "aviso";
}

function mostrarAcceso() {
  $("app").hidden = true;
  $("admin").hidden = true;
  $("vistas").hidden = true;
  $("cuenta").hidden = true;
  for (const dialogo of document.querySelectorAll("dialog[open]")) dialogo.close();
  $("acceso").hidden = false;
  $("clave").value = "";
  pintarModoAcceso();
  $("usuario").focus();
}

async function mostrarApp(sesion) {
  creandoCuenta = false; // al volver a la pantalla de acceso, lo normal es iniciar sesión
  estado.usuario = sesion.usuario;
  estado.esAdmin = sesion.es_admin;
  estado.vista = "gastos";
  $("acceso").hidden = true;
  $("vistas").hidden = !sesion.es_admin;
  cambiarVista("gastos");
  $("cuenta").hidden = false;
  $("nombre-usuario").textContent = sesion.usuario;
  estado.mes = mesDeHoy();
  reiniciarFormulario();
  avisar("");
  await cargar();
}

async function entrar(evento) {
  evento.preventDefault();
  pintarModoAcceso();
  $("boton-acceso").disabled = true;
  try {
    const datos = { usuario: $("usuario").value, clave: $("clave").value };
    const sesion = await api("POST", creandoCuenta ? "/api/cuentas" : "/api/sesion", datos);
    $("clave").value = "";
    await mostrarApp(sesion);
  } catch (error) {
    if (!(error instanceof ErrorDeApi)) throw error;
    const generales = [];
    for (const { campo, mensaje } of error.campos) {
      if (campo === "usuario" || campo === "clave") {
        $(`error-${campo}`).textContent = mensaje;
        $(campo).setAttribute("aria-invalid", "true");
      } else {
        generales.push(mensaje);
      }
    }
    $("aviso-acceso").textContent = generales.length ? generales.join(" ") : error.message;
    $("aviso-acceso").className = "aviso error";
    (document.querySelector("#form-acceso [aria-invalid='true']") ?? $("clave")).focus();
  } finally {
    $("boton-acceso").disabled = false;
  }
}

async function salir() {
  await api("DELETE", "/api/sesion").catch(() => null);
  estado.gastos = [];
  estado.ingresos = [];
  limpiarFormulario($("form-ingreso"), $("aviso-ingreso"));
  reiniciarIngreso();
  estado.filtro = { texto: "", categoria: "" };
  $("buscar").value = "";
  $("filtro-categoria").value = "";
  mostrarAcceso();
}

// --- Arranque --------------------------------------------------------------

async function iniciar() {
  const config = await api("GET", "/api/config");
  registroAbierto = config.registro_abierto;
  estado.moneda = config.moneda;
  estado.listaDeCategorias = config.categorias;
  estado.mesMinimo = `${config.anio_minimo}-01`;

  $("etiqueta-monto").textContent = `Monto (${config.moneda})`;
  $("nota").maxLength = config.nota_max_caracteres;
  $("fecha").min = `${config.anio_minimo}-01-01`;
  const elige = new Option("Elige…", "", true, true);
  elige.disabled = true;
  elige.hidden = true;
  $("categoria").replaceChildren(elige, ...config.categorias.map((nombre) => new Option(nombre)));
  $("filtro-categoria").append(...config.categorias.map((nombre) => new Option(nombre)));
  $("buscar").addEventListener("input", filtrarGastos);
  $("etiqueta-ing-monto").textContent = `Monto (${config.moneda})`;
  $("ing-nota").maxLength = config.nota_max_caracteres;
  $("ing-fecha").min = `${config.anio_minimo}-01-01`;
  reiniciarIngreso();
  $("form-ingreso").addEventListener("submit", guardarIngreso);
  $("filtro-categoria").addEventListener("change", filtrarGastos);
  reiniciarFormulario();

  $("formulario").addEventListener("submit", guardar);
  $("cancelar").addEventListener("click", () => {
    reiniciarFormulario();
    avisar("");
    pintarGastos();
  });
  $("mes-anterior").addEventListener("click", () => irAMes(moverMes(estado.mes, -1)));
  $("mes-siguiente").addEventListener("click", () => irAMes(moverMes(estado.mes, 1)));
  $("mes-actual").addEventListener("click", () => irAMes(mesDeHoy()));

  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.maintainAspectRatio = false; // el tamaño lo manda la caja .lienzo del CSS
  Chart.defaults.plugins.legend.display = false; // una sola serie: el título ya dice qué se ve
  Chart.defaults.animation.duration = 500; // barras que crecen con suavidad, sin rebotes
  Chart.defaults.animation.easing = "easeOutQuart";
  if (menosMovimiento.matches) Chart.defaults.animation = false;
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", pintarGraficos);

  $("form-acceso").addEventListener("submit", (evento) => entrar(evento));
  $("boton-modo").addEventListener("click", () => {
    creandoCuenta = !creandoCuenta;
    pintarModoAcceso();
    $("usuario").focus();
  });
  $("salir").addEventListener("click", salir);

  $("vista-gastos").addEventListener("click", () => cambiarVista("gastos"));
  $("vista-cuentas").addEventListener("click", () => cambiarVista("cuentas"));
  $("form-nueva-cuenta").addEventListener("submit", crearCuenta);
  $("form-editar").addEventListener("submit", guardarCuenta);
  $("form-borrar").addEventListener("submit", borrarCuenta);
  prepararDialogo($("dialogo-editar"));
  prepararDialogo($("dialogo-borrar"));
  prepararDialogo($("dialogo-presupuestos"));
  $("editar-presupuestos").addEventListener("click", abrirPresupuestos);
  $("form-presupuestos").addEventListener("submit", guardarPresupuestos);

  try {
    const sesion = await api("GET", "/api/sesion");
    await mostrarApp(sesion);
  } catch (error) {
    if (!(error instanceof ErrorDeApi) || error.estadoHttp !== 401) throw error;
    mostrarAcceso();
  }
}

iniciar().catch(mostrarError);
