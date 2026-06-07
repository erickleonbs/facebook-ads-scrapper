import logging
import random
import time

logger = logging.getLogger(__name__)


def heuristic_scroll(page, steps: int = 3, wait_for_selector: str = None) -> bool:
    """
    Scrollea hacia abajo simulando rueda de ratón.
    Retorna False si detecta que no hay más contenido (fin de resultados).
    """
    prev_height = page.evaluate("document.body.scrollHeight")

    for step in range(steps):
        scroll_amount = random.randint(800, 1200)
        page.mouse.wheel(0, scroll_amount)
        delay = random.uniform(1.5, 3.0)
        time.sleep(delay)

        new_height = page.evaluate("document.body.scrollHeight")
        if new_height <= prev_height and step > 0:
            logger.info("Scroll reached bottom (no height change after %d steps)", step + 1)
            return False

        prev_height = new_height

    return True


def smooth_scroll_to_bottom(
    page,
    max_scrolls: int = 150,
    stale_limit: int = 3,
    on_scroll: callable = None,
) -> int:
    """
    Scrollea hasta el final de la página con delays largos para permitir
    lazy loading de FB Ads Library.
    Cada 3 scrolls hace un pequeño scroll-up para trigger de carga.
    on_scroll(page, scroll_count) se llama después de cada scroll si se proporciona.
    Retorna el número total de scrolls realizados.
    """
    prev_height = page.evaluate("document.body.scrollHeight")
    stale_count = 0

    for i in range(max_scrolls):
        scroll_amount = random.randint(800, 1200)
        page.mouse.wheel(0, scroll_amount)

        time.sleep(random.uniform(3.0, 5.0))

        if i % 3 == 0:
            page.mouse.wheel(0, -random.randint(50, 150))
            time.sleep(random.uniform(0.5, 1.0))
            page.mouse.wheel(0, scroll_amount)
            time.sleep(random.uniform(1.0, 2.0))

        new_height = page.evaluate("document.body.scrollHeight")

        if new_height > prev_height:
            stale_count = 0
        else:
            stale_count += 1

        prev_height = new_height

        if on_scroll:
            try:
                on_scroll(page, i + 1)
            except Exception as e:
                logger.warning("on_scroll callback failed at scroll %d: %s", i + 1, e)

        if stale_count >= stale_limit:
            logger.info(
                "End of content after %d scrolls (%d stale, height=%d)",
                i + 1, stale_count, new_height
            )
            return i + 1

    logger.warning("Reached max scrolls (%d) without reaching end", max_scrolls)
    return max_scrolls


def fast_pagination(
    page,
    max_pages: int = 100,
    on_page: callable = None,
) -> int:
    """
    Paginación rápida: scroll masivo al fondo + espera ~1s + click 'Ver más'.
    on_page(page, page_num) se llama después de cada scroll.
    Retorna el número de páginas procesadas.
    """
    for page_num in range(max_pages):
        page.mouse.wheel(0, 50000)

        time.sleep(0.5)
        page.mouse.wheel(0, 50000)

        time.sleep(0.3)

        if on_page:
            try:
                on_page(page, page_num)
            except Exception as e:
                logger.warning("on_page callback failed at page %d: %s", page_num + 1, e)

        from src.main import _click_see_more, _dismiss_overlays
        _dismiss_overlays(page)
        if not _click_see_more(page, quick=True):
            logger.info("End after %d pages", page_num + 1)
            return page_num + 1

        time.sleep(random.uniform(0.3, 0.8))

    logger.warning("Reached max pages (%d)", max_pages)
    return max_pages
