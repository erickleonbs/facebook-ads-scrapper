import logging
import random

from src.humanize.delays import sleep_gaussian

logger = logging.getLogger(__name__)


DECOY_URLS = [
    "https://static.xx.fbcdn.net/rsrc.php/yJ/r/9QeGGQEuQN2.css",
    "https://static.xx.fbcdn.net/rsrc.php/yx/r/Fqk0RCP7mtz.css",
    "https://static.xx.fbcdn.net/rsrc.php/yh/r/1rdKv2JrNsf.css",
    "https://static.xx.fbcdn.net/rsrc.php/yn/r/7bRwSDAjSDO.css",
    "https://www.facebook.com/policies/cookies/",
]


def warmup_session(page) -> None:
    for i, url in enumerate(DECOY_URLS):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=15000)
            sleep_gaussian(mean=1.5, std=0.5, min_val=0.5)

            if i == 0:
                page.mouse.move(
                    random.randint(100, 500),
                    random.randint(100, 500),
                )
                sleep_gaussian(mean=0.5, std=0.2, min_val=0.3)
                page.evaluate("window.scrollBy(0, {})".format(random.randint(50, 200)))
                sleep_gaussian(mean=0.5, std=0.2, min_val=0.3)

            logger.debug("Warmup request completed: %s", url)
        except Exception as e:
            logger.debug("Warmup request skipped (%s): %s", url, e)
