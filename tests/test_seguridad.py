"""Contraseñas, tokens de sesión y freno de intentos, probados sin pasar por HTTP."""

from app import seguridad


def test_la_clave_correcta_coincide_con_su_hash():
    guardado = seguridad.hash_de_clave("mi-clave-secreta")

    assert seguridad.clave_correcta("mi-clave-secreta", guardado)


def test_una_clave_distinta_no_coincide():
    guardado = seguridad.hash_de_clave("mi-clave-secreta")

    assert not seguridad.clave_correcta("mi-clave-secreto", guardado)
    assert not seguridad.clave_correcta("", guardado)


def test_el_hash_no_contiene_la_clave_y_guarda_su_coste():
    guardado = seguridad.hash_de_clave("mi-clave-secreta")

    assert "mi-clave-secreta" not in guardado
    assert guardado.startswith("scrypt$16$8$1$")  # el coste abaratado de los tests


def test_dos_usuarios_con_la_misma_clave_tienen_hashes_distintos():
    assert seguridad.hash_de_clave("igual") != seguridad.hash_de_clave("igual")


def test_un_hash_creado_con_otro_coste_sigue_valiendo(monkeypatch):
    guardado = seguridad.hash_de_clave("mi-clave-secreta")

    monkeypatch.setattr(seguridad, "COSTE", {"n": 2**5, "r": 8, "p": 1})  # se sube el coste

    assert seguridad.clave_correcta("mi-clave-secreta", guardado)


def test_un_hash_estropeado_nunca_coincide():
    for guardado in ["", "texto-plano", "md5$abc", "scrypt$16$8$1$no-base64$x", "scrypt$a$b$c$d$e"]:
        assert not seguridad.clave_correcta("lo-que-sea", guardado)


def test_los_tokens_son_largos_y_no_se_repiten():
    tokens = {seguridad.nuevo_token() for _ in range(100)}

    assert len(tokens) == 100
    assert all(len(token) >= 43 for token in tokens)  # 32 bytes aleatorios


def test_la_huella_de_un_token_es_estable_y_no_lo_revela():
    token = seguridad.nuevo_token()

    assert seguridad.huella(token) == seguridad.huella(token)
    assert token not in seguridad.huella(token)
    assert len(seguridad.huella(token)) == 64


# --- freno de intentos ---------------------------------------------------


class Reloj:
    def __init__(self):
        self.segundos = 0.0

    def __call__(self) -> float:
        return self.segundos


def test_el_freno_bloquea_al_llegar_al_maximo_de_fallos():
    freno = seguridad.FrenoDeIntentos(maximo=3, segundos=60, reloj=Reloj())

    for _ in range(2):
        freno.anotar_fallo("ana")
    assert not freno.bloqueado("ana")

    freno.anotar_fallo("ana")
    assert freno.bloqueado("ana")


def test_el_freno_es_por_usuario():
    freno = seguridad.FrenoDeIntentos(maximo=1, segundos=60, reloj=Reloj())

    freno.anotar_fallo("ana")

    assert freno.bloqueado("ana")
    assert not freno.bloqueado("beto")


def test_el_freno_se_levanta_al_pasar_el_tiempo():
    reloj = Reloj()
    freno = seguridad.FrenoDeIntentos(maximo=1, segundos=60, reloj=reloj)
    freno.anotar_fallo("ana")

    reloj.segundos = 59
    assert freno.bloqueado("ana")

    reloj.segundos = 60
    assert not freno.bloqueado("ana")


def test_el_freno_olvida_los_fallos_tras_un_acceso_correcto():
    freno = seguridad.FrenoDeIntentos(maximo=2, segundos=60, reloj=Reloj())
    freno.anotar_fallo("ana")

    freno.olvidar("ana")
    freno.anotar_fallo("ana")

    assert not freno.bloqueado("ana")


def test_el_freno_no_acumula_memoria_con_nombres_inventados():
    reloj = Reloj()
    freno = seguridad.FrenoDeIntentos(maximo=5, segundos=60, reloj=reloj)
    for numero in range(10_000):
        freno.anotar_fallo(f"inventado-{numero}")

    reloj.segundos = 61  # todos esos fallos ya caducaron
    freno.anotar_fallo("ana")

    assert len(freno._fallos) == 1
