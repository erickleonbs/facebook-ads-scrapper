#!/usr/bin/env python3
"""
Camoufox Action Recorder — graba acciones del navegador y genera código Python.
"""
import logging
import time
import json
import os
from datetime import datetime

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
logger = logging.getLogger("recorder")

from src.config import settings
from src.browser.manager import create_browser

camoufox, browser, context, page = create_browser()

RECORDINGS = []
RECORD_IDX = 0

# Inyectar script que captura clics, inputs y navegación
page.add_init_script("""
window.__recordedActions = [];
const origAddEventListener = EventTarget.prototype.addEventListener;
EventTarget.prototype.addEventListener = function(type, listener, options) {
    if (type === 'click' || type === 'input' || type === 'change' || type === 'submit') {
        const wrapped = function(e) {
            try {
                const tag = (e.target.tagName || '').toLowerCase();
                const text = (e.target.textContent || '').trim().substring(0, 80);
                const placeholder = e.target.placeholder || '';
                const ariaLabel = e.target.getAttribute('aria-label') || '';
                const href = e.target.href || '';
                const selector = getSelector(e.target);
                window.__recordedActions.push({
                    ts: Date.now(),
                    type: e.type,
                    tag: tag,
                    text: text,
                    placeholder: placeholder,
                    ariaLabel: ariaLabel,
                    href: href,
                    value: e.target.value || '',
                    selector: selector,
                    url: location.href,
                });
            } catch(e) {}
            return listener.call(this, e);
        };
        return origAddEventListener.call(this, type, wrapped, options);
    }
    return origAddEventListener.call(this, type, listener, options);
};

function getSelector(el) {
    if (el.id) return '#' + el.id;
    if (el.getAttribute('data-testid')) return '[data-testid="' + el.getAttribute('data-testid') + '"]';
    if (el.getAttribute('role') && el.getAttribute('aria-label'))
        return '[role="' + el.getAttribute('role') + '"][aria-label="' + el.getAttribute('aria-label') + '"]';
    let path = [];
    while (el && el.nodeType === 1) {
        let selector = el.tagName.toLowerCase();
        if (el.id) { path.unshift('#' + el.id); break; }
        if (el.className && typeof el.className === 'string') {
            const cls = el.className.trim().split(/\\s+/).filter(c => !c.startsWith('x'))[0];
            if (cls) selector += '.' + cls;
        }
        path.unshift(selector);
        el = el.parentElement;
    }
    return path.join(' > ');
}
""")

page.on("framenavigated", lambda frame: (
    RECORDINGS.append({
        "ts": time.time(),
        "type": "navigation",
        "url": getattr(frame, 'url', ''),
        "title": getattr(frame, 'title', ''),
    })
) if getattr(frame, 'is_main_frame', lambda: False)() else None)

page.goto("about:blank")

print("=" * 70)
print("🎬  CAMOUFOX ACTION RECORDER")
print("=" * 70)
print("El navegador está abierto. Realiza las acciones que quieras grabar.")
print("Ejemplos: navegar, hacer clic, escribir, seleccionar filtros.")
print()
print("Comandos en esta terminal:")
print("  ENTER       — mostrar acciones grabadas hasta ahora")
print("  g           — generar código Python y salir")
print("  q           — salir sin generar")
print("  c           — limpiar acciones grabadas")
print("=" * 70)

def generate_code(actions):
    lines = []
    lines.append("from src.browser.manager import create_browser")
    lines.append("from src.humanize.delays import sleep_gaussian")
    lines.append("")
    lines.append("camoufox, browser, context, page = create_browser()")
    lines.append("")

    nav_count = 0
    for a in actions:
        ts = a.get("ts", 0)
        typ = a.get("type", "")
        tag = a.get("tag", "")
        text = a.get("text", "")
        url = a.get("url", "")
        sel = a.get("selector", "")
        val = a.get("value", "")
        aria = a.get("ariaLabel", "")
        placeholder = a.get("placeholder", "")
        href = a.get("href", "")

        if typ == "navigation":
            if url and nav_count == 0:
                lines.append(f"# Navigation")
                lines.append(f'page.goto("{url}", wait_until="domcontentloaded", timeout=30000)')
                lines.append(f"sleep_gaussian(mean=2.0, std=0.5, min_val=1.0)")
                lines.append("")
                nav_count += 1

        elif typ == "click":
            if href and "facebook.com" in href and "/ads/" not in href and "/login/" not in href:
                lines.append(f"# Click profile link: {text or href}")
                lines.append(f'page.goto("{href}", wait_until="domcontentloaded", timeout=20000)')
                lines.append(f"sleep_gaussian(mean=2.0, std=0.5, min_val=1.0)")
                lines.append("")
            elif aria:
                lines.append(f"# Click: {aria}")
                lines.append(f'page.get_by_role("{tag or "button"}", name="{aria}").click()')
                lines.append(f"sleep_gaussian(mean=1.0, std=0.3, min_val=0.5)")
                lines.append("")
            elif text:
                safe_text = text[:40].replace('"', '\\"')
                if sel:
                    lines.append(f"# Click: {safe_text}")
                    lines.append(f'page.locator("{sel}").click()')
                else:
                    lines.append(f"# Click text: {safe_text}")
                    lines.append(f'page.get_by_text("{safe_text}", exact=True).click()')
                lines.append(f"sleep_gaussian(mean=1.0, std=0.3, min_val=0.5)")
                lines.append("")

        elif typ == "input" or typ == "change":
            if val and (aria or placeholder):
                label = aria or placeholder
                lines.append(f"# Type: {val[:30]}")
                lines.append(f'page.get_by_role("textbox", name="{label}").fill("{val[:50]}")')
                lines.append(f"sleep_gaussian(mean=0.5, std=0.2, min_val=0.3)")
                lines.append("")

    lines.append("# ── End of recorded actions ──")
    return "\n".join(lines)

try:
    while True:
        try:
            cmd = input("> ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n\n👋 Saliendo...")
            break
        if cmd == "":
            actions = page.evaluate("window.__recordedActions || []") if not page.is_closed() else []
            all_actions = RECORDINGS + (actions if isinstance(actions, list) else [])
            print(f"\\n📋 {len(all_actions)} acciones grabadas:")
            for i, a in enumerate(all_actions[-15:]):
                ts = datetime.fromtimestamp(a.get("ts", time.time())).strftime("%H:%M:%S")
                typ = a.get("type", "?")
                if typ == "navigation":
                    print(f"  {ts} 🌐 NAV: {a.get('url','')[:80]}")
                elif typ == "click":
                    print(f"  {ts} 🖱️ CLICK: {a.get('text','') or a.get('ariaLabel','') or a.get('selector','')[:60]}")
                elif typ in ("input", "change"):
                    print(f"  {ts} ⌨️ INPUT: {a.get('value','')[:30]}")
                else:
                    print(f"  {ts} {typ}: {str(a)[:60]}")
            print()

        elif cmd == "g":
            actions_js = page.evaluate("window.__recordedActions || []") if not page.is_closed() else []
            all_actions = RECORDINGS + (actions_js if isinstance(actions_js, list) else [])

            code = generate_code(all_actions)
            fname = f"recorded_actions_{int(time.time())}.py"
            with open(fname, "w") as f:
                f.write(code)
            print(f"\\n✅ Código generado: {fname}")
            print(code)
            break

        elif cmd == "c":
            page.evaluate("window.__recordedActions = []") if not page.is_closed() else None
            RECORDINGS.clear()
            print("\\n🗑️ Acciones limpiadas")

        elif cmd == "q":
            print("\n👋 Saliendo sin generar código")
            break

finally:
    try:
        browser.close()
        camoufox._playwright.stop()
    except:
        pass
