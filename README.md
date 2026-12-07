# Vestia (Bot Ropa)

Asistente que mira el tiempo de tu zona y te recomienda qué ponerte.

## Secciones

| Sección | Estado |
|---|---|
| Portada con todas las funciones | ✅ |
| **¿Qué me pongo?**: outfit según el tiempo, el ánimo, las horas fuera, el cambio de zona, el color, la ocasión y el tipo de prenda | ✅ |
| **Mi armario**: alta por foto, enlace o descripción con identificación automática (marca, modelo, colores y composición), confirmación y edición | ✅ |
| **Mis outfits**: guarda looks con foto y descripción; describe tu plan y te recomienda cuál ponerte (búsqueda con sinónimos) | ✅ |
| **Explorar outfits**: Mi estilo (resumen de tu armario con IA), tus favoritas, tus inspiraciones, explorar marcas, completar outfit y lo que te falta | ✅ |

## Arquitectura (hexagonal)

```
src/bot_ropa/
├── domain/            # Python puro, sin dependencias externas
│   ├── weather.py     # previsión horaria y resumen del periodo
│   ├── catalog.py     # prendas genéricas (hasta que exista "Mi armario")
│   ├── options.py     # ánimos, ocasiones, colores y combinaciones
│   ├── recommender.py # motor de reglas que arma el outfit
│   ├── wardrobe.py    # prendas del usuario y validación de sus datos
│   ├── garment_analysis.py  # composición, marca, tipo y colores a partir de texto
│   ├── identification.py    # une todas las pistas en un borrador de prenda
│   ├── style_catalog.py     # estilos, marcas y referentes (datos curados)
│   ├── explore.py           # recomendaciones: looks, completar, marcas y básicos
│   ├── outfits.py           # outfits guardados y su recomendación
│   └── text_search.py       # buscador en español (BM25 + sinónimos)
├── application/
│   ├── recommend_outfit.py  # caso de uso: ventana horaria, origen + destino
│   └── wardrobe.py          # identificar, guardar, editar y borrar prendas
├── ports/             # interfaces: WeatherProvider, Geocoder, ProductPageReader, repositorios
├── adapters/
│   ├── weather/       # open_meteo.py, demo.py (sin red), cache.py
│   ├── product_page/  # lectura de fichas de producto (JSON-LD / Open Graph)
│   ├── persistence/   # SQLite y fotos en disco
│   └── web/           # API HTTP (FastAPI)
├── web/static/        # interfaz web (HTML/CSS/JS sin build)
└── main.py            # conecta todo
```

Para cambiar de proveedor del tiempo (por ejemplo, AEMET o el plan comercial de Open-Meteo) basta con añadir un adaptador nuevo.

## Arrancar en local

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env              # WEATHER_PROVIDER=demo para trabajar sin red
uvicorn bot_ropa.main:app --reload --app-dir src
# abre http://localhost:8000
```

La geolocalización del navegador solo funciona en `localhost` o con HTTPS.

## Mi armario: identificar una prenda por foto con IA

Si la IA está activada, las fotos (prenda, etiqueta de marca y etiqueta de composición) se envían a un modelo
con visión (`domain/vision_identify.py`): reconoce el tipo de prenda, lee la marca y la composición de las
etiquetas y saca los colores. La respuesta tiene un esquema fijo y se valida: la composición solo se marca como
exacta si se leyó en la etiqueta y suma 100 %. Si hay enlace del producto, la ficha de la tienda manda en
nombre, marca, referencia y foto. Con Claude Haiku cuesta alrededor de 0,0005 $ por prenda. Con Ollama hace falta un
modelo de visión (`OLLAMA_VISION_MODEL=qwen2.5vl:7b`). Si la IA no está o falla, se usa el lector gratuito:

## Mi armario: lector gratuito (sin IA)

Todo el proceso es gratuito: no se usa ninguna API de pago.

1. El usuario sube hasta 3 fotos: la prenda, la etiqueta de marca y la etiqueta de composición.
   El navegador las reduce y quita los metadatos EXIF (incluida la ubicación GPS).
2. **En el navegador** (en el dispositivo del usuario):
   - los **colores** se calculan a partir de los píxeles de la foto de la prenda, ignorando el fondo;
   - las **etiquetas** se leen con OCR ([Tesseract.js](https://github.com/naptha/tesseract.js), Apache 2.0).
     La primera vez se descargan unos 8 MB del CDN jsdelivr; después quedan en caché.
3. **En el servidor**, con reglas (`domain/garment_analysis.py`):
   - la composición se extrae del texto de la etiqueta: entiende varios idiomas, códigos como "CO/PES"
     y secciones como forro o relleno;
   - el tipo de prenda se deduce del nombre o la descripción;
   - si hay **enlace del producto**, se lee la ficha de la tienda (datos estructurados JSON-LD / Open
     Graph) para sacar el nombre, la marca, la referencia, el color y el material. Algunas tiendas bloquean
     las lecturas automáticas; entonces se pide completar los datos a mano.
4. Cada dato indica de dónde sale (etiqueta, foto, ficha web o descripción) y el usuario confirma o
   corrige antes de guardar.

Lo que **no** hace: reconocer el modelo exacto solo mirando la foto de la prenda. Para eso haría falta IA
de pago. El modelo exacto viene del enlace del producto.

De momento cada armario va ligado a una cookie anónima del navegador. Si se borra la cookie, se pierde
el acceso al armario. Cuando haya cuentas de usuario se asociará a la cuenta.

## Explorar outfits

Seis pestañas, todas conectadas: salen de tu armario (con tus favoritas) y de tus inspiraciones, así que
cambian en cuanto añades una prenda, marcas una favorita o eliges una marca o un referente.

- **Mi estilo** (la principal): la IA resume tu estilo a partir de tus prendas: estilos principales, prendas
  que te definen, colores, marcas y consejos. Los datos (prendas, favoritas, colores, marcas, peso de cada
  estilo) se calculan sin IA. El resumen se guarda en caché y se rehace solo cuando cambia el armario.
- **Tus favoritos:** marcas con un corazón las prendas que más te gustan o te pones. En «¿Qué me pongo?» suman
  puntos al elegir candidatas (`FAVORITE_BONUS`) y la IA sabe cuáles son, para proponerlas más a menudo.
  También pesan más en Mi estilo y en lo que te falta.
- **Tus inspiraciones:** estilos y corrientes, marcas favoritas, referentes, texto libre y preferencias
  (presupuesto, sostenible, segunda mano). Se usan en todas las recomendaciones.
- **Explorar marcas:** eliges el precio que buscas (€, €€, €€€ o cualquiera) y la IA te propone unas 12 marcas
  parecidas a las de tu armario y a tus favoritas, más 6 tiendas online (multimarca como ASOS o Farfetch,
  segunda mano, outlets…). Con «Otras marcas» te enseña otras distintas sin repetir las ya vistas. También
  puedes describir lo que buscas con tus palabras. Esta pestaña usa un modelo superior
  (`ANTHROPIC_EXPLORE_MODEL`, por defecto Claude Sonnet 5.5, ~0,04 $ por consulta), más exhaustivo y variado.
- **Completar outfit:** eliges prendas de tu armario en al menos dos de las tres partes (arriba, abajo,
  calzado) y la IA te propone prendas genéricas que combinan, empezando por la parte que falta, con marcas y
  enlaces de búsqueda para encontrarlas.
- **Lo que te falta:** la IA revisa todas tus prendas y propone prendas genéricas que no tienes y que te
  darían más variedad, diciendo con qué prendas tuyas combinarían.
- **Dónde comprar:** son enlaces de búsqueda en la web de cada marca (vía Google), en Google Shopping y,
  si te interesa, en Vinted. No se extraen datos de las tiendas.

Sin IA, todo funciona con reglas (afinidad de estilos, catálogo de marcas y básicos de cada estilo).

Los datos de estilos, ~120 marcas y ~75 referentes (influencers españoles e internacionales, famosos e iconos)
están en `domain/style_catalog.py` y son orientativos.

## Mis outfits: cómo elige qué ponerte (sin coste)

Guardas outfits con fotos y una descripción (más ocasión, temporada y prendas del armario, si quieres).
Cuando describes tu plan, `domain/text_search.py` lo compara con tus outfits:

- normaliza el texto (minúsculas, sin acentos, sin plurales, sin palabras vacías);
- agrupa sinónimos en conceptos: «boda», «ceremonia» y «gala» cuentan como `#etiqueta`; «julio» y
  «playa» como `#verano`; «gym» y «correr» como `#deporte`…;
- puntúa con BM25, el algoritmo clásico de los buscadores;
- ajusta el resultado: favorece los outfits de la temporada actual y penaliza los que te pusiste hace
  menos de una semana, para variar.

Para añadir sinónimos, amplía `CONCEPTS` en `text_search.py`.

## IA: "¿Qué me pongo?" con tu propia ropa

La app funciona sin IA (con reglas). Con IA, elige entre **tus prendas** teniendo en cuenta tu plan
(escrito con tus palabras), tu ánimo, tu estilo y el tiempo, y lo explica.

- **Las reglas** deciden qué partes del cuerpo hay que cubrir y con cuánto abrigo, y preseleccionan las
  prendas candidatas (`domain/wardrobe_picker.py`).
- **La IA** elige entre esas candidatas y explica por qué.
- **Las reglas validan la respuesta**: solo prendas que existen, una por parte del cuerpo, y completan lo
  que falte. Si la IA no responde, eligen las reglas.

Proveedores (`LLM_PROVIDER` en `.env`):

| Valor | Para qué | Coste |
|---|---|---|
| `ollama` | Desarrollo: modelos abiertos en tu PC ([Ollama](https://ollama.com)), p. ej. `ollama pull qwen2.5:14b` | Gratis |
| `anthropic` | Producción: Claude Haiku 5.5 por defecto (`ANTHROPIC_API_KEY`) | ~0,001 $ por consulta (orientativo) |
| `none` | Solo reglas | Gratis |

Cada usuario tiene un límite diario de consultas con IA (`AI_DAILY_LIMIT`), compartido por todas las
funciones con IA.

### Explorar con IA: detalles

- **Ideas de artículos:** pides algo con tus palabras («algo para una boda de invierno») y propone prendas
  concretas, con color, motivo, precio orientativo y enlaces de búsqueda. También en «Completar un look».
- **Marcas:** parecidas a tus favoritas, otras que quizá no conoces y algunas para tu estilo. Las que no están
  en el catálogo se marcan como «sugerida por la IA» y se enlazan con una búsqueda, nunca con una URL inventada.
- **Tendencias del mes:** se generan una vez al mes y se comparten entre todos los usuarios.
- **Marcas y personas añadidas a mano:** se buscan pruebas reales: primero la web oficial probable de la
  marca (`nombre.com`, `nombre.es`…, solo si el título coincide y habla de ropa), luego Wikipedia (solo si el
  artículo es de verdad sobre eso), Wikidata (fichas cortas que cubren a muchos más influencers, probando
  variantes de nombres de usuario como «byCalitos» → «by Calitos») o el enlace que pegue el usuario. Después la IA las clasifica: qué son,
  estilos, precio y si son sostenibles. Sin IA, se clasifican por palabras clave. A partir de ahí cuentan
  para tu afinidad de estilo, las marcas recomendadas («Si te gusta…»), los enlaces de compra y las
  instrucciones que recibe la IA. Los resultados se comparten en caché 90 días.
- Las respuestas se guardan en caché (tabla `ai_cache`) para no repetir consultas. Sin IA, se muestran
  recomendaciones por reglas.

## Nombre de tu ubicación

Cuando el navegador da tu ubicación, la app muestra el nombre de la zona («Madrid») gracias a Nominatim de
OpenStreetMap (gratis; atribución «© OpenStreetMap contributors»). Para respetar su política de uso, guarda
el nombre por zona (~1 km) y hace como mucho una petición por segundo.

## Cuentas de usuario

Cada persona tiene su cuenta (email y contraseña) y solo ve y modifica **su** armario, sus fotos, sus outfits,
su perfil de estilo y su cupo diario de IA. Con la misma cuenta ves lo mismo en el móvil y en el PC.

- **El primer usuario que se registra se queda con todo lo que ya había** en la base de datos (lo creado
  antes de que existieran las cuentas).
- Las contraseñas se guardan con `scrypt` y sal aleatoria (nunca en claro). La sesión dura 30 días en una
  cookie `HttpOnly`; en la base de datos solo se guarda el hash del token.
- Tras 8 intentos fallidos desde la misma IP y email, el inicio de sesión se bloquea 15 minutos.
- `REGISTRATION_CODE` (opcional): código de invitación necesario para crear cuenta.
- `REQUIRE_LOGIN=false` desactiva las cuentas (cada navegador tiene sus datos con una cookie anónima).
- Aún no hay recuperación de contraseña por email.

## Verla en el móvil

**Para probar con tu Ollama (recomendado mientras desarrollas):** la app sigue en tu PC y la abres desde el
móvil con un túnel HTTPS gratuito de Cloudflare. Con HTTPS funciona también la ubicación del móvil.

```powershell
winget install --id Cloudflare.cloudflared      # solo la primera vez
uvicorn bot_ropa.main:app --app-dir src          # en una ventana
cloudflared tunnel --url http://localhost:8000   # en otra: te da https://xxxx.trycloudflare.com
```

Abre en el móvil la dirección `https://….trycloudflare.com` que te muestre. Ten en cuenta que funciona
mientras el PC esté encendido, que la dirección cambia cada vez y que cualquiera que la tenga puede
entrar: no la compartas.

**En la misma wifi, sin túnel:** `uvicorn bot_ropa.main:app --app-dir src --host 0.0.0.0` y abre
`http://IP-de-tu-PC:8000`. El móvil no dará la ubicación (exige HTTPS), pero puedes escribir tu ciudad.

**Publicada en internet (Render):** `render.yaml` deja el despliegue listo ("New +" → "Blueprint"). Cada
persona entra con su cuenta; opcionalmente puedes exigir un código de invitación (`REGISTRATION_CODE`) o
añadir un candado común para toda la web (`BASIC_AUTH_USER`, `BASIC_AUTH_PASSWORD`). Render te pide además la
clave de Anthropic. Allí no hay Ollama: usa Claude Haiku; sin clave, funciona con
reglas. En el plan gratuito los datos se borran en cada despliegue o reinicio y el servicio se duerme si nadie
lo usa (el primer acceso tarda un poco).

## Guardar los datos en Supabase

En Render gratuito el disco se borra a menudo, así que los datos van a [Supabase](https://supabase.com)
(plan gratuito): **Postgres** para el armario, los outfits, el perfil y la caché de la IA, y **Storage** (bucket
privado `vestia-fotos`, que la app crea sola) para las fotos. Sin estas variables, la app usa el fichero SQLite
local y la carpeta `data/photos`, como en tu PC.

| Variable | Dónde se encuentra en Supabase |
|---|---|
| `DATABASE_URL` | Botón **Connect** → **Session pooler** (compatible con Render). Sustituye `[YOUR-PASSWORD]` por la contraseña de la base de datos. |
| `SUPABASE_URL` | **Project Settings → Data API**: la *Project URL* (`https://xxxx.supabase.co`). |
| `SUPABASE_SERVICE_KEY` | **Project Settings → API Keys**: la clave secreta (*secret* o *service_role*). Solo va en el servidor. |

Con acceso por usuario y contraseña, los datos van ligados a ese usuario: se ven los mismos en el móvil y en
el PC. Para probar contra un Postgres local:
`VESTIA_TEST_PG=postgresql://usuario@host:puerto/base pytest tests/test_postgres.py`.

## Servicios externos y respaldos

En hostings gratuitos (Render) las IPs se comparten con muchas apps, y los servicios gratuitos que limitan por
IP (Open-Meteo) o bloquean IPs de la nube (Nominatim) pueden fallar. Por eso cada uno tiene respaldo:

| Para qué | Principal | Respaldo |
|---|---|---|
| Previsión del tiempo | Open-Meteo | **MET Norway** (gratis, permite uso comercial, CC BY 4.0) |
| Buscar ciudades | Open-Meteo | Photon (Komoot, OpenStreetMap) |
| Nombre de tu ubicación | Nominatim (OpenStreetMap) | Photon |

Un servicio que falla se aparta 10 minutos. MET Norway da las horas en UTC: la app usa la zona horaria del
navegador. **`/api/diagnostics`** dice qué servicio funciona y cuál falla (y por qué) desde el servidor.

## Tests

```bash
pytest
```

## API

- `GET /api/auth/config`, `GET /api/auth/me`, `POST /api/auth/register|login|logout`: cuentas
- `GET /api/options`: ánimos, ocasiones, colores y tipos de prenda
- `GET /api/locations?q=Madrid`: buscador de zonas
- `POST /api/outfit`: recomendación (ver `adapters/web/schemas.py`)
- `POST /api/wardrobe/analyze`: analizar una prenda (JSON: `label_text`, `brand_lines`, `photo_colors`, `product_url`, `description`)
- `GET /api/explore/catalog`, `GET|PUT /api/explore/profile`, `POST /api/explore/ai/summary|brand-explore|complete|gaps`
- `PUT /api/wardrobe/items/{id}/favorite`: marcar o quitar una favorita
- `GET|POST /api/outfits`, `PUT|DELETE /api/outfits/{id}`, `POST /api/outfits/{id}/worn`, `POST /api/outfits/search`
- `GET|POST /api/wardrobe/items`, `PUT|DELETE /api/wardrobe/items/{id}`, `GET /api/wardrobe/items/{id}/photos/{n}`

## Aviso de licencias

El plan gratuito de Open-Meteo es **solo para uso no comercial**. Antes de cobrar hay que contratar su plan comercial (`OPEN_METEO_API_KEY`) o usar otro proveedor. Los datos están bajo licencia CC BY 4.0, y la fuente se muestra en el pie de página.
