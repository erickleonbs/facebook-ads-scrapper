import logging
import threading
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

from camoufox import Camoufox

from src.config import settings

logger = logging.getLogger(__name__)

MAX_USES_PER_BROWSER = 100


@dataclass
class BrowserInstance:
    id: int
    camoufox: Camoufox
    browser: object
    context: object
    page: object
    use_count: int = 0


def create_browser() -> tuple:
    vw, vh = settings.random_viewport
    launch_kwargs = {
        "headless": settings.camoufox_headless,
        "humanize": True,
        "geoip": False,
    }

    proxy = settings.proxy_dict
    if proxy:
        launch_kwargs["proxy"] = proxy

    camoufox = Camoufox(**launch_kwargs)
    browser = camoufox.start()
    context = browser.new_context(
        user_agent=settings.user_agent,
        locale=settings.locale,
        viewport={"width": vw, "height": vh},
    )

    context.add_init_script(
        """
        Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
        Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
        Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en', 'es'] });
        """
    )

    page = context.new_page()
    page.goto("about:blank")

    return camoufox, browser, context, page


class BrowserPool:
    def __init__(self, size: int):
        self._size = size
        self._instances: deque[BrowserInstance] = deque()
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._closed = False
        self._next_id = 0
        self._created_count = 0

    def _spawn_one(self) -> BrowserInstance:
        bid = self._next_id
        self._next_id += 1
        self._created_count += 1
        logger.info("Spawning browser #%d (%d/%d)", bid, self._created_count, self._size)
        camoufox, browser, context, page = create_browser()
        return BrowserInstance(
            id=bid,
            camoufox=camoufox,
            browser=browser,
            context=context,
            page=page,
        )

    def _destroy(self, inst: BrowserInstance) -> None:
        try:
            inst.browser.close()
        except Exception as e:
            logger.warning("Error closing browser #%d: %s", inst.id, e)
        try:
            inst.camoufox._playwright.stop()
        except Exception as e:
            logger.warning("Error stopping playwright for #%d: %s", inst.id, e)
        self._created_count -= 1

    def acquire(self) -> BrowserInstance:
        with self._cond:
            while True:
                if self._closed:
                    raise RuntimeError("BrowserPool is closed")

                if self._instances:
                    inst = self._instances.popleft()
                    if inst.use_count >= MAX_USES_PER_BROWSER:
                        logger.info("Browser #%d reached max uses, recycling", inst.id)
                        self._destroy(inst)
                        inst = self._spawn_one()
                    inst.use_count += 1
                    return inst

                if self._created_count < self._size:
                    inst = self._spawn_one()
                    inst.use_count += 1
                    return inst

                self._cond.wait()

    def release(self, inst: BrowserInstance) -> None:
        with self._cond:
            if self._closed:
                self._destroy(inst)
                return
            self._instances.append(inst)
            self._cond.notify()

    def close_all(self) -> None:
        logger.info("Closing browser pool")
        with self._cond:
            self._closed = True
            instances = list(self._instances)
            self._instances.clear()
            self._cond.notify_all()
        for inst in instances:
            self._destroy(inst)
        logger.info("Browser pool closed")


_pool: Optional[BrowserPool] = None
_pool_lock = threading.Lock()


def get_pool() -> BrowserPool:
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = BrowserPool(settings.browser_pool_size)
                logger.info("Browser pool created (lazy, size=%d)", settings.browser_pool_size)
    return _pool


def reset_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close_all()
            _pool = None
