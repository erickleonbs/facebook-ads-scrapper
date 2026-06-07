# Facebook Ads Scrapper & Profile Extractor — Agent Guide

## Project setup

- Python 3.12+ (evitar 3.14 en producción por estabilidad de dependencias binarias), `venv` para aislamiento. Crear: `python3 -m venv venv && source venv/bin/activate`
- Dependencias en `requirements.txt`. Instalar: `pip install -r requirements.txt`
- Playwright con soporte CDP (Chrome DevTools Protocol) conectado a la librería **Camoufox**. El entorno debe inicializarse en Docker mediante `python -m camoufox fetch` para asegurar los binarios nativos parchados en C++. Prohibido el uso de Playwright vanilla.

## Core mission

Ejecutar una extracción automatizada multimisión (Dual-Mode) basada en el tipo de entrada recibido:
1. **Ads Library Mode:** Scrapear el Facebook Ads Library dado un search query (ej. "Departamentos en San Pedro").
2. **Profile Metadata Mode:** Extraer información pública de contacto (Número, Sitio Web, Bio y Categoría) dada una URL directa de perfil/página de Facebook (ej. `https://www.facebook.com/ecoterraoficial/`).

Es obligatorio interceptar la capa de red y aplicar técnicas criptográficas de evasión a nivel de protocolo (TLS/JA3) para mitigar baneos heurísticos de Meta.

## Anti-ban & anti-captcha avanzado

- **Evasión de huellas digitales a nivel de Kernel/V8:** Confiar en el spoofing binario de Camoufox. Forzar inyección de ruido determinista en `HTMLCanvasElement.toDataURL()`, emular AudioContext real y purgar variables globales (`navigator.webdriver`, `window.chrome`) antes de la carga de cualquier documento.
- **Topología de red:** Tráfico 100% enrutado a través de **Proxies Residenciales Rotativos (SOCKS5/HTTP)** con persistencia de sesión estática (*sticky sessions*) de mínimo 600 segundos por lote de ejecución.
- **Intercepción de tráfico asíncrono (GraphQL):** Prohibido el scrapeo basado en selectores CSS visuales. Escuchar eventos `page.on("response")` para capturar los payloads JSON nativos de los endpoints `/ads/library/async/search_ads/`, `/api/graphql/`, y los nodos asíncronos de perfil (`profile_tile_sections`).
- **Estrategia No-Login estricta:** El flujo principal opera sin autenticación para ambos modos. En caso de checkpoint forzado, abortar ejecución del hilo inmediatamente, marcar el nodo IP como comprometido y ejecutar rotación total. WebRTC debe deshabilitarse explícitamente (`disable_non_proxied_udp`).
- **Diversidad de firmas de Hardware:** El contenedor debe autogenerar un perfil de dimensiones de Viewport aleatorio en cada inicio tomado de un preset real (`1920x1080`, `1440x900`, `1366x768`) y aislar estrictamente los directorios de datos de usuario (`user-data-dir`).

## Execution flow

1. Aceptar parámetros de entrada (CLI arg estructurado o variable de entorno). Identificar si el input es un string de búsqueda (Ads Mode) o una URL de Facebook (Profile Mode).
2. Levantar instancia de Camoufox con evasión JA3, cargar un viewport aleatorio del preset y configurar el `browser_context` (User-Agent real Chrome v120+, locale `es-MX`).
3. **Session Warm-Up:** Realizar una petición de navegación señuelo preliminar para cargar recursos estáticos base (CSS/Fuentes) y elevar el *Trust Score* antes de golpear los endpoints objetivos.
4. **Enrutamiento de Misión:**
   - **Si es Ads Mode:** Navegar a `https://www.facebook.com/ads/library/`. Inyectar el query en el campo de búsqueda simulando retrasos basados en distribución Gaussiana: $t = \max(1.0, \mathcal{N}(4.0, 1.5))$ e intervalos de tipeo variables (50ms - 150ms). Ejecutar scroll heurístico intermitente (ej. abajo 300px, pausa, arriba 40px) capturando respuestas de `/async/search_ads/`.
   - **Si es Profile Mode:** Navegar directamente a la URL de la página/perfil provista. Monitorear las respuestas GraphQL buscando los árboles estructurados de información comercial e información de contacto (`profile_tiles` / `about_profile_tiles`).
5. **Parser Fallback:** Si los interceptores de red asíncronos fallan debido a cargas estáticas del servidor, aplicar expresiones regulares (Regex) sobre el HTML inicial (SSR) para extraer la estructura JSON cruda embebida en las variables globales `__payload` o bloques `<script type="application/json">`.
6. Validar los datos extraídos contra sus esquemas estrictos de **Pydantic** (`FacebookAdModel` o `FacebookProfileModel`). Cada registro debe incluir un hash SHA-256 de su payload original para auditoría de cambios.
7. Exportar los resultados en formato JSON estructurado en el subdirectorio asignado.
8. **10-Query/URL Cap Loop:** El bucle principal en `main.py` controlará de forma macro el conteo. Al procesar exactamente **10 consultas o 10 URLs de perfiles**, forzar un cierre controlado del contenedor (`exit 0`).

## Gotchas

- **Ausencia de métricas:** Facebook Ads Library restringe likes/comments en múltiples categorías de anuncios. Así mismo, muchas páginas omiten el teléfono o la web. El modelo de datos debe mapear estos campos ausentes explícitamente como `Optional` o `None`.
- **Mutación del DOM:** Ignorar por completo selectores de clases dinámicas (ej. `div._x193`). La única fuente de verdad para anuncios es el árbol (`adCard` -> `collateral` -> `snapshot`), y para perfiles son las llaves estructuradas `phone`, `websiteUrl` y `bio` dentro del JSON interceptado.
- **Kill-Switch Matrix:** Ante cualquier respuesta HTTP `401`, `403` o redirección hacia rutas que contengan `/challenge/`, congelar el hilo de manera inmediata, purgar cookies del contexto y lanzar un error de rotación con penalización de tiempo (*Exponential Backoff*).
- **Almacenamiento:** Mantener los archivos de salida organizados estrictamente bajo el volumen montado `/data`, utilizando nomenclaturas estandarizadas: `query_timestamp.json` para anuncios y `profile_page_name_timestamp.json` para perfiles.