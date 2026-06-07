import random
import time


def human_keystroke(
    page,
    selector: str,
    text: str,
    min_interval: int = 50,
    max_interval: int = 150,
) -> None:
    page.click(selector)
    time.sleep(random.uniform(0.3, 0.8))

    for char in text:
        page.keyboard.type(char)
        time.sleep(random.randint(min_interval, max_interval) / 1000)


def bezier_type_fallback(
    page,
    selector: str,
    text: str,
) -> None:
    try:
        human_keystroke(page, selector, text)
    except Exception:
        page.evaluate(
            f"""() => {{
            const el = document.querySelector('{selector}');
            if (el) el.value = '{text.replace("'", "\\'")}';
        }}"""
        )
