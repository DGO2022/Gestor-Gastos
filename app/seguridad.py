"""Contraseñas y sesiones. Aquí nunca se guarda ni se compara un secreto en claro."""

import base64
import functools
import hashlib
import hmac
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable

# Coste de scrypt, equivalente al mínimo que recomienda OWASP: unos 32 MB de
# memoria y unas décimas de segundo por contraseña. Así, aunque alguien robara
# la tabla de usuarios, probar millones de contraseñas le saldría carísimo.
COSTE = {"n": 2**15, "r": 8, "p": 3}


def _derivar(clave: str, sal: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(clave.encode(), salt=sal, n=n, r=r, p=p, maxmem=2**27, dklen=32)


def _a_texto(datos: bytes) -> str:
    return base64.b64encode(datos).decode()


def hash_de_clave(clave: str) -> str:
    """Lo que se guarda en la base de datos en lugar de la contraseña.

    Formato: scrypt$n$r$p$sal$resumen. Guardar el coste junto al resumen
    permite subirlo en el futuro sin invalidar las contraseñas ya creadas.
    """
    sal = secrets.token_bytes(16)  # distinta para cada usuario: dos claves iguales no se parecen
    resumen = _derivar(clave, sal, **COSTE)
    return f"scrypt${COSTE['n']}${COSTE['r']}${COSTE['p']}${_a_texto(sal)}${_a_texto(resumen)}"


def clave_correcta(clave: str, guardado: str) -> bool:
    """Comprueba una contraseña contra lo guardado, con el coste con que se creó."""
    try:
        algoritmo, n, r, p, sal, resumen = guardado.split("$")
        if algoritmo != "scrypt":
            return False
        calculado = _derivar(clave, base64.b64decode(sal), int(n), int(r), int(p))
        # compare_digest tarda lo mismo acierte o no: no da pistas midiendo el tiempo.
        return hmac.compare_digest(calculado, base64.b64decode(resumen))
    except ValueError:  # lo guardado no tiene el formato esperado
        return False


@functools.cache
def hash_de_relleno() -> str:
    """Hash de una contraseña que nadie conoce, para comparar cuando el usuario no existe."""
    return hash_de_clave(secrets.token_urlsafe(16))


def nuevo_token() -> str:
    """Identificador de sesión imposible de adivinar. Es lo que viaja en la cookie."""
    return secrets.token_urlsafe(32)


def huella(token: str) -> str:
    """Lo que se guarda de un token: su SHA-256.

    Así, quien llegara a leer la base de datos no podría hacerse pasar por nadie.
    """
    return hashlib.sha256(token.encode()).hexdigest()


class FrenoDeIntentos:
    """Limita los accesos fallidos por usuario, para frenar a quien prueba contraseñas.

    Vive en memoria: se reinicia con el servidor y vale para un solo proceso,
    que es como se despliega esta app.
    """

    def __init__(self, maximo: int, segundos: int, reloj: Callable[[], float] = time.monotonic):
        self._maximo = maximo
        self._segundos = segundos
        self._reloj = reloj
        self._fallos: dict[str, deque[float]] = {}
        self._candado = threading.Lock()  # varias peticiones pueden llegar a la vez

    def _recientes(self, usuario: str) -> deque[float]:
        fallos = self._fallos.setdefault(usuario, deque())
        limite = self._reloj() - self._segundos
        while fallos and fallos[0] <= limite:
            fallos.popleft()
        return fallos

    def bloqueado(self, usuario: str) -> bool:
        with self._candado:
            return len(self._recientes(usuario)) >= self._maximo

    def anotar_fallo(self, usuario: str) -> None:
        with self._candado:
            self._recientes(usuario).append(self._reloj())
            if len(self._fallos) > 10_000:  # que probar nombres inventados no llene la memoria
                for nombre in [n for n in self._fallos if not self._recientes(n)]:
                    del self._fallos[nombre]

    def olvidar(self, usuario: str) -> None:
        with self._candado:
            self._fallos.pop(usuario, None)
