"""Presupuestos: un tope de gasto mensual por categoría, propio de cada cuenta."""

import pytest

URL = "/api/presupuestos"


def test_al_empezar_no_hay_presupuestos(cliente):
    respuesta = cliente.get(URL)

    assert respuesta.status_code == 200
    assert respuesta.json() == []


def test_guardar_un_presupuesto(cliente):
    respuesta = cliente.put(URL, json={"categoria": "Alimentación", "monto": "450.50"})

    assert respuesta.status_code == 200
    assert respuesta.json() == {"categoria": "Alimentación", "monto": 450.5}
    assert cliente.get(URL).json() == [{"categoria": "Alimentación", "monto": 450.5}]


def test_guardar_otra_vez_la_misma_categoria_cambia_el_monto(cliente):
    cliente.put(URL, json={"categoria": "Ocio", "monto": 100})
    cliente.put(URL, json={"categoria": "Ocio", "monto": 80})

    assert cliente.get(URL).json() == [{"categoria": "Ocio", "monto": 80.0}]


def test_se_listan_en_el_orden_de_las_categorias(cliente):
    for categoria in ("Otros", "Alimentación", "Ocio"):
        cliente.put(URL, json={"categoria": categoria, "monto": 10})

    assert [p["categoria"] for p in cliente.get(URL).json()] == ["Alimentación", "Ocio", "Otros"]


def test_los_centimos_se_guardan_exactos(cliente):
    cliente.put(URL, json={"categoria": "Salud", "monto": 19.99})

    assert cliente.get(URL).json()[0]["monto"] == 19.99


@pytest.mark.parametrize(
    ("datos", "campo", "mensaje"),
    [
        ({"categoria": "Viajes", "monto": 10}, "categoria", "Elige una categoría de la lista"),
        ({"categoria": "Ocio", "monto": 0}, "monto", "El monto debe ser mayor que 0"),
        ({"categoria": "Ocio", "monto": "diez"}, "monto", "El monto debe ser un número, por ejemplo 12.50"),  # noqa: E501
        ({"categoria": "Ocio", "monto": 1.234}, "monto", "El monto admite como máximo 2 decimales"),  # noqa: E501
        ({"categoria": "Ocio"}, "monto", "Este campo es obligatorio"),
    ],
)
def test_rechaza_datos_invalidos(cliente, datos, campo, mensaje):
    respuesta = cliente.put(URL, json=datos)

    assert respuesta.status_code == 422
    assert {"campo": campo, "mensaje": mensaje} in respuesta.json()["detail"]


def test_borrar_un_presupuesto(cliente):
    cliente.put(URL, json={"categoria": "Ropa", "monto": 200})

    assert cliente.delete(f"{URL}/Ropa").status_code == 204
    assert cliente.get(URL).json() == []


def test_borrar_con_tilde_en_la_categoria(cliente):
    cliente.put(URL, json={"categoria": "Educación", "monto": 300})

    assert cliente.delete(f"{URL}/Educación").status_code == 204


def test_borrar_uno_que_no_existe_responde_404(cliente):
    assert cliente.delete(f"{URL}/Ropa").status_code == 404


def test_cada_cuenta_tiene_sus_propios_presupuestos(cliente, otro_cliente):
    cliente.put(URL, json={"categoria": "Ocio", "monto": 100})

    assert otro_cliente.get(URL).json() == []
    assert otro_cliente.delete(f"{URL}/Ocio").status_code == 404
    assert cliente.get(URL).json() == [{"categoria": "Ocio", "monto": 100.0}]


def test_exige_sesion(anonimo):
    assert anonimo.get(URL).status_code == 401
    assert anonimo.put(URL, json={"categoria": "Ocio", "monto": 1}).status_code == 401
    assert anonimo.delete(f"{URL}/Ocio").status_code == 401


def test_al_borrar_la_cuenta_se_borran_sus_presupuestos(conexion, cliente):
    from app import db

    cliente.put(URL, json={"categoria": "Ocio", "monto": 100})
    usuario = db.buscar_usuario(conexion, "ana")
    conexion.ejecutar("DELETE FROM usuarios WHERE id = ?", (usuario["id"],))
    conexion.confirmar()

    assert db.listar_presupuestos(conexion, usuario["id"]) == []
