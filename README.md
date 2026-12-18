# Gestor de gastos

Aplicación web para llevar tus gastos personales: anotas cada gasto y ves en qué se va el dinero, por mes y por categoría. Cada persona tiene su cuenta y solo ve sus propios gastos.

**Stack:** Python · FastAPI · PostgreSQL (Supabase) en producción y SQLite en local · HTML/JS sin framework · Chart.js · desplegado en Render

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/DGO2022/Gestor-Gastos)

![Vista principal: formulario, total del mes, gráficos y lista de gastos](docs/captura-principal.png)

## Arranque rápido

Solo necesitas **Python 3.11 o superior**.

```bash
git clone https://github.com/DGO2022/Gestor-Gastos.git
```

```bash
cd Gestor-Gastos
```

```bash
python run.py
```

Abre <http://127.0.0.1:8000> en el navegador. Para detenerlo, `Ctrl+C`.

La primera vez tarda unos segundos: crea un entorno virtual (`.venv`) e instala las dependencias. Las siguientes arranca al instante.

> Si `python` no existe en tu equipo, usa `python3 run.py` (macOS/Linux) o `py run.py` (Windows).

## Qué hace

- **Cuentas de usuario:** registro e inicio de sesión; los gastos de cada cuenta son privados.
- **Administración de cuentas:** quien es administrador usa la app con sus propios gastos y, además, tiene una sección **Cuentas** para crear, editar (nombre, contraseña, rol) y borrar cuentas.
- **Registrar** gastos con monto, categoría, fecha y nota.
- **Editar y borrar** cualquier gasto (el borrado pide confirmación).
- **Total del mes** y navegación entre meses.
- **Comparación con el mes anterior:** bajo el total se ve cuánto más o menos gastaste (en verde si bajó, en rojo si subió).
- **Presupuesto mensual por categoría:** con **Definir** pones un tope a cada categoría; una barra muestra cuánto llevas, se pone ámbar al llegar al 80 % y roja al pasarte.
- **Ingresos y balance:** anota lo que te entra (sueldo, pagos, ventas) y ve ingresos, gastos y cuánto te queda en el mes, con el porcentaje que ahorras.
- **Ritmo del mes:** cuánto gastas al día en promedio y, en el mes en curso, en cuánto cerrarás el mes si sigues así.
- **Buscar y filtrar:** encima de la lista puedes buscar por nota o categoría (sin importar tildes) y filtrar por categoría; se muestra cuántos gastos coinciden y cuánto suman.
- **Repetir un gasto:** el botón **Repetir** copia un gasto en el formulario con la fecha de hoy, ideal para gastos que se repiten.
- **Exportar a CSV:** el botón **Exportar a CSV** descarga los gastos del mes para abrirlos en Excel (con tildes y ñ correctas).
- **Gráfico por categoría:** en qué se fue el dinero del mes, de mayor a menor.
- **Gráfico por mes:** los 12 meses del año; al hacer clic en un mes, se muestra.
- **Validaciones en el backend**, con el mensaje de error bajo cada campo.
- Tema claro y oscuro (sigue al sistema) y diseño adaptado al móvil.
- Funciona **sin internet**: Chart.js va incluido en el repo.

## Capturas

Los errores de validación llegan del backend y se muestran en el formulario:

![Formulario con errores de validación](docs/captura-validacion.png)

Tema oscuro:

![Vista principal en tema oscuro](docs/captura-oscuro.png)

## Opciones

| Qué | Cómo | Por defecto |
| --- | --- | --- |
| Puerto | `python run.py --puerto 8001` | `8000` |
| Símbolo de moneda | `python run.py --moneda "$"` | `S/` |
| Archivo de datos | variable de entorno `GASTOS_DB` | `gastos.db` en la carpeta del proyecto |

Las categorías y los límites de validación están en [`app/config.py`](app/config.py).

## Despliegue en producción

Arquitectura: un servicio web en **Render** (sirve la página y la API) y la base de datos **PostgreSQL en Supabase**. Todo en planes gratuitos.

```text
Navegador ──https──> Render (FastAPI: web + API) ──> Supabase (PostgreSQL)
```

1. **Base de datos (Supabase).** En el proyecto `gestor-gastos`: *Project Settings → Database → Reset database password* y guarda la contraseña. Luego pulsa **Connect → Session pooler** y copia la URI, poniendo tu contraseña en lugar de `[YOUR-PASSWORD]`. Usa el *Session pooler* (puerto 5432): la conexión directa no funciona desde Render.
2. **Servidor (Render).** Pulsa el botón **Deploy to Render** de arriba (o *New → Blueprint* y elige este repo). Render lee [`render.yaml`](render.yaml), te pide `DATABASE_URL`: pega la URI del paso 1 y pulsa **Apply**.
3. En 2–3 minutos la app queda en `https://gestor-gastos-xxxx.onrender.com`. Crea tu cuenta y listo. Las tablas se crean solas al arrancar.

### Publicación automática al llegar a `main`

Cada cambio que llega a `main` se publica solo en Render, **pero únicamente si pasan los tests** de GitHub Actions ([`.github/workflows/tests.yml`](.github/workflows/tests.yml)), que corren contra SQLite y contra PostgreSQL. Cuando pasan, el paso `publicar` avisa a Render con su *Deploy Hook*. Se configura una sola vez:

1. En Render, abre el servicio `gestor-gastos` → **Settings** → **Deploy Hook** y copia la URL. Es secreta: quien la tenga puede lanzar publicaciones.
2. En GitHub, en este repositorio → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**. Nombre: `RENDER_DEPLOY_HOOK_URL`. Valor: la URL del paso 1.

Sin ese secreto, el paso se salta sin fallar. Si alguna vez la URL se filtra, en Render puedes generar una nueva (*Regenerate*) y actualizar el secreto.

### Primer administrador

1. Entra a la app y crea tu cuenta (por ejemplo, `david`).
2. En Render → servicio `gestor-gastos` → **Environment**, añade `GASTOS_ADMIN` con ese nombre de usuario y guarda. Render reinicia la app y, al arrancar, esa cuenta pasa a ser administradora.
3. Vuelve a entrar: arriba aparece el selector **Mis gastos | Cuentas**.

Crea la cuenta **antes** de poner la variable: si la variable nombra una cuenta que aún no existe, nadie la obtiene registrándose después con ese nombre. La variable solo actúa mientras no hay ningún administrador; después puedes renombrar tu cuenta, cambiar tu contraseña o nombrar a otros administradores desde el panel. Si ya tienes tus cuentas, puedes cerrar el registro público con `GASTOS_REGISTRO=cerrado`: desde el panel se pueden seguir creando.

**Límites del plan gratuito:**

- Render apaga el servicio tras 15 minutos sin visitas; la siguiente visita tarda cerca de 1 minuto en despertarlo.
- Supabase pausa el proyecto tras 7 días sin uso; se reactiva desde su panel (*Restore project*).

**Variables de entorno:**

| Variable | Para qué | Por defecto |
| --- | --- | --- |
| `DATABASE_URL` | PostgreSQL de producción. Si no está, se usa SQLite | (vacía) |
| `GASTOS_MONEDA` | Símbolo de moneda | `S/` |
| `GASTOS_REGISTRO` | `cerrado` impide crear cuentas nuevas desde la pantalla de acceso (los administradores sí pueden) | abierto |
| `GASTOS_ADMIN` | Cuenta que pasa a ser la primera administradora al arrancar (ver arriba) | (vacía) |
| `GASTOS_DB` | Ruta del archivo SQLite en local | `gastos.db` |

## Seguridad

- Contraseñas cifradas con **scrypt** y sal propia por usuario; nunca se guardan en claro.
- Sesión en cookie `HttpOnly`, `SameSite=Lax` y `Secure` en https, válida 30 días. En la base solo se guarda la huella SHA-256 del token.
- Tras 10 intentos fallidos, la cuenta queda bloqueada 15 minutos.
- Cada consulta filtra por usuario: los gastos ajenos responden 404, como si no existieran.
- El panel de cuentas solo responde a administradores (`403` para el resto). Muestra cuántos gastos tiene cada cuenta, nunca cuáles.
- Nadie puede borrarse ni quitarse el rol a sí mismo, y la base de datos impide quedarse sin administradores.
- Cambiar la contraseña de una cuenta cierra todas sus sesiones abiertas.
- En Supabase, la seguridad por filas (RLS) cierra las tablas a su API pública.
- Cabeceras `X-Frame-Options`, `X-Content-Type-Options`, HSTS, `Permissions-Policy` y CSP que solo permite archivos del propio servidor y prohíbe incrustar la página en otra web.
- Al exportar a CSV, una nota que empieza con `=`, `+`, `-` o `@` se guarda con un apóstrofo delante, para que Excel no la ejecute como fórmula.

## Tus datos en local

En local todo se guarda en el archivo **`gastos.db`** (no se sube al repo). Si venías usando la versión sin cuentas, tus gastos pasan a la primera cuenta que crees.

## Validaciones

Se aplican siempre en el backend ([`app/esquemas.py`](app/esquemas.py)), se use la web o la API directamente:

| Campo | Regla |
| --- | --- |
| `monto` | Número mayor que 0, con 2 decimales como máximo y hasta 99,999,999.99 |
| `categoria` | Una de la lista: Alimentación, Transporte, Vivienda, Servicios, Salud, Educación, Ocio, Ropa, Otros |
| `fecha` | Formato `AAAA-MM-DD`, una fecha real, del año 2000 en adelante y nunca futura |
| `nota` | Opcional, hasta 200 caracteres (se quitan los espacios sobrantes) |

Si algo no cumple, la API responde `422` con un error por campo:

```json
{
  "detail": [
    { "campo": "monto", "mensaje": "El monto debe ser mayor que 0" },
    { "campo": "fecha", "mensaje": "La fecha no puede ser futura" }
  ]
}
```

## API

Documentación interactiva en <http://127.0.0.1:8000/docs> (necesita internet para cargar su interfaz).

| Método | Ruta | Qué hace |
| --- | --- | --- |
| `POST` | `/api/cuentas` | Crea una cuenta e inicia sesión |
| `POST` | `/api/sesion` | Inicia sesión |
| `GET` | `/api/sesion` | Quién tiene la sesión iniciada y si es administrador |
| `DELETE` | `/api/sesion` | Cierra la sesión |
| `GET` | `/api/gastos?mes=AAAA-MM` | Lista los gastos, del más reciente al más antiguo (`mes` es opcional) |
| `POST` | `/api/gastos` | Crea un gasto |
| `GET` | `/api/gastos/{id}` | Devuelve un gasto |
| `PUT` | `/api/gastos/{id}` | Reemplaza un gasto |
| `DELETE` | `/api/gastos/{id}` | Borra un gasto |
| `GET` | `/api/resumen/mensual?anio=AAAA` | Total de cada uno de los 12 meses del año |
| `GET` | `/api/resumen/categorias?mes=AAAA-MM` | Total por categoría, de mayor a menor |
| `GET` | `/api/resumen/comparacion?mes=AAAA-MM` | El mes frente al anterior, en total y por categoría |
| `GET` | `/api/presupuestos` | Tus topes de gasto mensual por categoría |
| `PUT` | `/api/presupuestos` | Fija o cambia el tope de una categoría (`{"categoria", "monto"}`) |
| `DELETE` | `/api/presupuestos/{categoria}` | Quita el tope de una categoría |
| `GET` | `/api/gastos/exportar?mes=AAAA-MM` | Descarga los gastos en CSV (`mes` es opcional) |
| `GET` | `/api/ingresos?mes=AAAA-MM` | Tus ingresos, del más reciente al más antiguo (`mes` es opcional) |
| `POST` | `/api/ingresos` | Anota un ingreso (`{"monto", "fecha", "nota"}`) |
| `DELETE` | `/api/ingresos/{id}` | Borra un ingreso |
| `GET` | `/api/resumen/saldo?mes=AAAA-MM` | Ingresos, gastos y saldo del mes |
| `GET` | `/api/admin/cuentas` | Lista las cuentas (solo administradores) |
| `POST` | `/api/admin/cuentas` | Crea una cuenta, opcionalmente administradora |
| `PATCH` | `/api/admin/cuentas/{id}` | Cambia nombre, contraseña o rol (lo que no se envía queda igual) |
| `DELETE` | `/api/admin/cuentas/{id}?pasar_gastos=true` | Borra la cuenta; con `pasar_gastos=true` sus gastos pasan a la tuya, si no se borran |
| `GET` | `/api/config` | Moneda, categorías y límites que usa la web |
| `GET` | `/api/salud` | Comprueba que el servidor responde |

Todas las rutas de gastos y resúmenes exigen sesión iniciada (si no, responden `401`).

## Tests

Con el entorno que creó `run.py`, instala las dependencias de desarrollo y ejecuta pytest.

macOS / Linux:

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
```

```bash
.venv/bin/python -m pytest
```

Windows:

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
```

```powershell
.venv\Scripts\python -m pytest
```

Son unos 350 tests que cubren validaciones, cuentas y sesiones, roles y permisos, aislamiento entre usuarios, la API completa, los resúmenes, la base de datos y la web. Cada test usa una base temporal: nunca tocan tus datos. Para correrlos también contra PostgreSQL:

```bash
GASTOS_TEST_POSTGRES=postgresql://usuario:clave@localhost:5432/gastos_test pytest
```

## Estructura

```text
run.py                  Arranque local con un solo comando
render.yaml             Despliegue en Render
.github/workflows/      Tests automáticos en cada push
requirements.txt        Dependencias para ejecutar
requirements-dev.txt    Dependencias para los tests
app/
  main.py               Rutas HTTP: la API, las cuentas y la página
  seguridad.py          Contraseñas, sesiones y freno de intentos
  esquemas.py           Qué datos son válidos (validaciones)
  db.py                 SQLite o PostgreSQL: conexión, tablas y consultas
  config.py             Categorías, límites y ajustes
  static/               La web: index.html, estilos.css, app.js y Chart.js
tests/                  Tests con pytest
docs/                   Capturas de este README
```

## Decisiones técnicas

- **Dinero en céntimos enteros.** En coma flotante `0.1 + 0.2` no da `0.3`. Los montos se guardan y se suman como enteros, y solo se convierten a decimales al mostrarlos.
- **El mismo SQL para SQLite y PostgreSQL, sin ORM.** SQLite en local (cero instalación) y PostgreSQL en producción (datos persistentes). Una clase pequeña oculta las tres diferencias entre motores.
- **Categorías en lista cerrada.** Evita que "comida", "Comida" y "comidas" aparezcan como tres barras distintas en el gráfico.
- **Barras en lugar de gráfico de dona** para las categorías: con barras ordenadas se comparan mejor los montos, sobre todo los parecidos.
- **Las reglas viven solo en el backend.** La web no las repite: envía los datos y muestra los mensajes que recibe.
- **Las notas se pintan como texto, nunca como HTML**, y la página solo carga archivos de su propio servidor (CSP), para que una nota no pueda inyectar código.

## Ideas para seguir

- Categorías personalizadas desde la web.
- Recuperar la contraseña por correo.
