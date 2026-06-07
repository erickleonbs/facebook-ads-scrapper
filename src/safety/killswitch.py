import logging
import random

logger = logging.getLogger(__name__)


KILL_STATUSES = {401, 403}
KILL_PATH_PATTERNS = {"/challenge/"}
LOGIN_SAFE_PATHS = {"/login/", "login.php", "/checkpoint/"}


class KillSwitchError(Exception):
    pass


def check_response(response) -> bool:
    url_str = str(response.url)

    if response.status in KILL_STATUSES:
        if any(p in url_str for p in LOGIN_SAFE_PATHS):
            return False
        logger.warning("Kill-switch triggered: HTTP %d on %s", response.status, response.url)
        return True

    for pattern in KILL_PATH_PATTERNS:
        if pattern in url_str:
            logger.warning("Kill-switch triggered: challenge path in %s", url_str)
            return True

    return False


def should_backoff(attempt: int) -> float:
    return min(300, (2 ** attempt)) + random.uniform(0, 1)
