import time
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ProxySession:
    url: str
    started_at: float = field(default_factory=time.time)
    compromised: bool = False

    @property
    def elapsed(self) -> float:
        return time.time() - self.started_at


class ProxyRotator:
    def __init__(self, proxies: list[str], sticky_seconds: int = 600):
        self._proxies = proxies
        self._sticky_seconds = sticky_seconds
        self._current: Optional[ProxySession] = None
        self._index = 0

    @property
    def current(self) -> Optional[ProxySession]:
        return self._current

    def acquire(self) -> Optional[str]:
        if self._current and not self._current.compromised:
            if self._current.elapsed < self._sticky_seconds:
                return self._current.url
            self._current = None

        if not self._proxies:
            return None

        url = self._proxies[self._index % len(self._proxies)]
        self._index += 1
        self._current = ProxySession(url=url)
        return url

    def mark_compromised(self) -> None:
        if self._current:
            self._current.compromised = True
            self._current = None

    def rotate(self) -> Optional[str]:
        self._current = None
        return self.acquire()
