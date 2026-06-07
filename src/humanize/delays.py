import random
import time
import math


def gaussian_delay(mean: float = 4.0, std: float = 1.5, min_val: float = 1.0) -> float:
    return max(min_val, random.gauss(mean, std))


def sleep_gaussian(mean: float = 4.0, std: float = 1.5, min_val: float = 1.0) -> None:
    t = gaussian_delay(mean, std, min_val)
    time.sleep(t)
