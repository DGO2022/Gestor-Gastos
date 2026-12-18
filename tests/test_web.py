"""La página web y sus archivos se sirven desde la propia app."""

import re

import pytest

from app.config import CARPETA_WEB

INDEX = (CARPETA_WEB / "index.html").read_text(encoding="utf-8")
ARCHIVOS_ENLAZADOS = sorted(set(re.findall(r'(?:src|href)="(/static/[^"]+)"', INDEX)))


def test_la_raiz_devuelve_la_pagina(cliente):
    respuesta = cliente.get("/")

    assert respuesta.status_code == 200
    assert respuesta.headers["content-type"].startswith("text/html")
    assert "<title>Gestor de gastos</title>" in respuesta.text


def test_la_pagina_enlaza_su_estilo_y_su_script():
    assert "/static/estilos.css" in ARCHIVOS_ENLAZADOS
    assert "/static/app.js" in ARCHIVOS_ENLAZADOS


@pytest.mark.parametrize("ruta", ARCHIVOS_ENLAZADOS)
def test_cada_archivo_que_enlaza_la_pagina_existe(cliente, ruta):
    respuesta = cliente.get(ruta)

    assert respuesta.status_code == 200
    assert respuesta.content


def test_la_pagina_no_depende_de_internet():
    """Sin CDN ni recursos externos: la app funciona sin conexión."""
    assert not re.findall(r'(?:src|href)="(?:https?:)?//', INDEX)


@pytest.mark.parametrize("ruta", ["/", "/static/app.js", "/api/gastos"])
def test_el_navegador_siempre_comprueba_si_hay_version_nueva(cliente, ruta):
    assert cliente.get(ruta).headers["cache-control"] == "no-cache"


def test_un_archivo_que_no_existe_devuelve_404(cliente):
    assert cliente.get("/static/no-existe.js").status_code == 404


def test_no_se_puede_salir_de_la_carpeta_web(cliente):
    respuesta = cliente.get("/static/../config.py")

    assert respuesta.status_code == 404
    assert "ruta_db" not in respuesta.text


@pytest.mark.parametrize("ruta", ["/", "/static/app.js", "/api/config"])
def test_las_respuestas_llevan_cabeceras_de_seguridad(anonimo, ruta):
    cabeceras = anonimo.get(ruta).headers

    assert cabeceras["x-content-type-options"] == "nosniff"
    assert cabeceras["x-frame-options"] == "DENY"
    assert cabeceras["referrer-policy"] == "same-origin"
    assert "strict-transport-security" not in cabeceras  # solo tiene sentido con https


def test_salud_comprueba_tambien_la_base_de_datos(anonimo):
    respuesta = anonimo.get("/api/salud")

    assert respuesta.status_code == 200
    assert respuesta.json() == {"estado": "ok"}


def test_cada_elemento_que_busca_el_script_existe_en_la_pagina():
    """Un id mal escrito en app.js rompería la web sin que lo notara ningún otro test."""
    script = (CARPETA_WEB / "app.js").read_text(encoding="utf-8")
    buscados = set(re.findall(r'\$\("([^"]+)"\)', script))
    existentes = set(re.findall(r'id="([^"]+)"', INDEX))

    assert buscados
    assert buscados - existentes == set()


def test_la_pagina_tiene_el_panel_de_cuentas_oculto_al_cargar():
    assert re.search(r'<main id="admin"[^>]*hidden', INDEX)
    assert re.search(r'<nav class="vistas"[^>]*hidden', INDEX)


def test_la_pagina_no_se_puede_incrustar_ni_cargar_codigo_ajeno(anonimo):
    politica = anonimo.get("/").headers["content-security-policy"]

    assert "default-src 'self'" in politica
    assert "frame-ancestors 'none'" in politica
    assert "object-src 'none'" in politica


def test_ninguna_pagina_puede_pedir_camara_microfono_ni_ubicacion(anonimo):
    politica = anonimo.get("/api/salud").headers["permissions-policy"]

    assert politica == "camera=(), microphone=(), geolocation=()"


def test_la_pagina_tiene_el_boton_de_exportar_oculto_al_cargar():
    assert 'href="/api/gastos/exportar" download hidden' in INDEX


def test_la_pagina_tiene_el_dialogo_de_presupuestos_cerrado_al_cargar():
    assert re.search(r'<dialog id="dialogo-presupuestos"', INDEX)
    assert 'id="editar-presupuestos"' in INDEX


def test_la_busqueda_y_el_ritmo_empiezan_ocultos_hasta_que_hay_gastos():
    assert '<div class="filtros" id="filtros" role="search" hidden>' in INDEX
    assert '<p class="ritmo" id="total-ritmo" hidden></p>' in INDEX
    assert re.search(r'id="sin-coincidencias" hidden', INDEX)
    assert 'id="filtro-categoria"' in INDEX


def test_la_pagina_tiene_el_balance_y_el_formulario_de_ingresos():
    assert '<dl class="saldo" id="saldo"' in INDEX
    assert '<form id="form-ingreso"' in INDEX
    for campo in ("monto", "fecha", "nota"):
        assert f'id="ing-{campo}"' in INDEX
        assert f'id="error-ing-{campo}"' in INDEX
