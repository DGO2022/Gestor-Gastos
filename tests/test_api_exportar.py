"""Exportar los gastos a CSV: lo que se descarga para abrir en Excel."""

import csv
import io


def _filas(respuesta) -> list[list[str]]:
    texto = respuesta.content.decode("utf-8")
    assert texto.startswith("\ufeff")  # BOM: Excel lee bien las tildes
    return list(csv.reader(io.StringIO(texto[1:])))


def test_exporta_los_gastos_del_mes_como_csv(cliente, crear):
    crear(monto="25.5", fecha="2026-06-10", nota="Almuerzo")
    crear(monto="8", categoria="Transporte", fecha="2026-06-12", nota="")
    crear(fecha="2026-05-30")  # de otro mes: no sale

    respuesta = cliente.get("/api/gastos/exportar?mes=2026-06")

    assert respuesta.status_code == 200
    assert respuesta.headers["content-type"].startswith("text/csv")
    assert 'filename="gastos-2026-06.csv"' in respuesta.headers["content-disposition"]
    assert _filas(respuesta) == [
        ["Fecha", "Categoría", "Monto", "Nota"],
        ["2026-06-12", "Transporte", "8.00", ""],
        ["2026-06-10", "Alimentación", "25.50", "Almuerzo"],
    ]


def test_sin_mes_exporta_todos(cliente, crear):
    crear(fecha="2026-06-10")
    crear(fecha="2025-01-03")

    respuesta = cliente.get("/api/gastos/exportar")

    assert 'filename="gastos.csv"' in respuesta.headers["content-disposition"]
    assert len(_filas(respuesta)) == 3


def test_sin_gastos_solo_trae_la_cabecera(cliente):
    assert _filas(cliente.get("/api/gastos/exportar?mes=2026-06")) == [
        ["Fecha", "Categoría", "Monto", "Nota"]
    ]


def test_las_notas_con_comas_comillas_y_saltos_no_rompen_el_archivo(cliente, crear):
    crear(nota='Pizza, gaseosa y "postre"')

    assert _filas(cliente.get("/api/gastos/exportar"))[1][3] == 'Pizza, gaseosa y "postre"'


def test_una_nota_que_parece_formula_no_se_ejecuta_en_excel(cliente, crear):
    for nota in ("=1+1", "+51 999", "-5", "@SUMA(A1)"):
        crear(nota=nota)

    notas = [fila[3] for fila in _filas(cliente.get("/api/gastos/exportar"))[1:]]

    assert sorted(notas) == sorted(["'=1+1", "'+51 999", "'-5", "'@SUMA(A1)"])


def test_solo_exporta_los_gastos_propios(cliente, otro_cliente, crear):
    crear(nota="De Ana")
    otro_cliente.post(
        "/api/gastos",
        json={"monto": "3", "categoria": "Otros", "fecha": "2026-06-10", "nota": "De Beto"},
    )

    notas = [fila[3] for fila in _filas(otro_cliente.get("/api/gastos/exportar"))[1:]]

    assert notas == ["De Beto"]


def test_sin_sesion_responde_401(anonimo):
    assert anonimo.get("/api/gastos/exportar").status_code == 401


def test_un_mes_mal_escrito_responde_422(cliente):
    respuesta = cliente.get("/api/gastos/exportar?mes=2026-13")

    assert respuesta.status_code == 422
    assert respuesta.json()["detail"] == [
        {"campo": "mes", "mensaje": "El mes debe tener el formato AAAA-MM"}
    ]
