"""Ingresos y saldo del mes: lo que entra, propio de cada cuenta."""

import pytest

URL = "/api/ingresos"
SALDO = "/api/resumen/saldo"


@pytest.fixture
def ingresar(cliente):
    def _ingresar(**cambios) -> dict:
        datos = {"monto": "1500", "fecha": "2026-06-01", "nota": "Sueldo"} | cambios
        respuesta = cliente.post(URL, json=datos)
        assert respuesta.status_code == 201, respuesta.text
        return respuesta.json()

    return _ingresar


def test_al_empezar_no_hay_ingresos(cliente):
    assert cliente.get(URL).json() == []


def test_anotar_un_ingreso(cliente, ingresar):
    ingreso = ingresar(monto="1234.56", nota="  Sueldo de junio ")

    assert ingreso == {
        "id": ingreso["id"],
        "monto": 1234.56,
        "fecha": "2026-06-01",
        "nota": "Sueldo de junio",
    }
    assert cliente.get(URL).json() == [ingreso]


def test_se_listan_del_mas_reciente_al_mas_antiguo_y_por_mes(cliente, ingresar):
    viejo = ingresar(fecha="2026-05-30")
    nuevo = ingresar(fecha="2026-06-02")

    assert cliente.get(URL).json() == [nuevo, viejo]
    assert cliente.get(URL, params={"mes": "2026-05"}).json() == [viejo]


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("monto", "0"),
        ("monto", "-5"),
        ("monto", "1.234"),
        ("monto", "abc"),
        ("fecha", "2026-06-31"),
        ("fecha", "2026-07-01"),  # futura: "hoy" es el 15 de junio
        ("nota", "x" * 500),
    ],
)
def test_rechaza_datos_invalidos(cliente, campo, valor):
    datos = {"monto": "10", "fecha": "2026-06-01", "nota": ""} | {campo: valor}

    respuesta = cliente.post(URL, json=datos)

    assert respuesta.status_code == 422
    assert respuesta.json()["detail"][0]["campo"] == campo
    assert cliente.get(URL).json() == []


def test_borrar_un_ingreso(cliente, ingresar):
    ingreso = ingresar()

    assert cliente.delete(f"{URL}/{ingreso['id']}").status_code == 204
    assert cliente.get(URL).json() == []
    assert cliente.delete(f"{URL}/{ingreso['id']}").status_code == 404


def test_cada_cuenta_ve_y_borra_solo_sus_ingresos(cliente, otro_cliente, ingresar):
    ingreso = ingresar()

    assert otro_cliente.get(URL).json() == []
    assert otro_cliente.delete(f"{URL}/{ingreso['id']}").status_code == 404
    assert len(cliente.get(URL).json()) == 1


@pytest.mark.parametrize("ruta", [URL, SALDO])
def test_los_ingresos_exigen_sesion(anonimo, ruta):
    assert anonimo.get(ruta).status_code == 401


def test_el_saldo_resta_los_gastos_a_los_ingresos(cliente, ingresar, crear):
    ingresar(monto="1000.10")
    ingresar(monto="500", fecha="2026-05-31")  # otro mes: no cuenta
    crear(monto="250.05")
    crear(monto="0.05")

    respuesta = cliente.get(SALDO, params={"mes": "2026-06"})

    assert respuesta.status_code == 200
    assert respuesta.json() == {
        "mes": "2026-06",
        "ingresos": 1000.1,
        "gastos": 250.1,
        "saldo": 750.0,
        "ahorro_porcentaje": 75.0,
    }


def test_el_saldo_puede_ser_negativo(cliente, ingresar, crear):
    ingresar(monto="100")
    crear(monto="150")

    datos = cliente.get(SALDO, params={"mes": "2026-06"}).json()

    assert (datos["saldo"], datos["ahorro_porcentaje"]) == (-50.0, -50.0)


def test_sin_ingresos_no_hay_porcentaje_de_ahorro(cliente, crear):
    crear(monto="40")

    datos = cliente.get(SALDO).json()

    assert datos == {
        "mes": "2026-06",
        "ingresos": 0.0,
        "gastos": 40.0,
        "saldo": -40.0,
        "ahorro_porcentaje": None,
    }


def test_el_saldo_solo_mira_lo_propio(otro_cliente, ingresar, crear):
    ingresar()
    crear()

    datos = otro_cliente.get(SALDO).json()

    assert (datos["ingresos"], datos["gastos"]) == (0.0, 0.0)
