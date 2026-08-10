#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Impresor térmico LAVAMASTER (Windows).

Mini-servidor local que recibe la señal del botón "Imprimir ticket" del POS,
busca la orden por número de ticket, baja el PDF (el mismo template térmico que
muestra el navegador) y lo imprime en la impresora térmica.

Modos:
  listener.py                servidor HTTP (por defecto puerto 8765)
  listener.py --once 000004  imprime un solo ticket y termina
  listener.py --scan         bucle manual: escanea/escribe número + Enter
"""

import argparse
import configparser
import json
import logging
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import requests

APP_NAME = "lavamaster"
CONFIG_FILE = os.environ.get(
    "CONFIG_FILE",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.ini"),
)
TOKEN_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "lavamaster"
)
TOKEN_FILE = os.path.join(TOKEN_DIR, "token.json")

log = logging.getLogger("lavamaster-ticket")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler()],
)


def load_config():
    cfg = configparser.ConfigParser()
    if not os.path.exists(CONFIG_FILE):
        log.error("No existe config.ini. Copia config.ini.example a config.ini y edítalo.")
        sys.exit(1)
    cfg.read(CONFIG_FILE)
    section = cfg["lavamaster"]
    return {
        "server": section.get("server", "http://5.75.162.179:8086").rstrip("/"),
        "username": section.get("username", ""),
        "password": section.get("password", ""),
        "printer": section.get("printer", ""),
        "port": int(section.get("port", "8765")),
        "dpi": int(section.get("dpi", "0")),
        "secret": section.get("secret", ""),
    }


class LavamasterAPI:
    """Cliente JWT para la API de Lavamaster."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.access = None
        self._lock = threading.Lock()

    def _load_token(self):
        try:
            with open(TOKEN_FILE, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, json.JSONDecodeError):
            return None

    def _save_token(self, token):
        os.makedirs(TOKEN_DIR, exist_ok=True)
        with open(TOKEN_FILE, "w", encoding="utf-8") as fh:
            json.dump(token, fh)

    def _password(self):
        password = self.cfg.get("password")
        if password:
            return password
        import getpass
        return getpass.getpass(
            f"Contraseña de '{self.cfg['username']}' (solo la primera vez): "
        )

    def login(self):
        password = self._password()
        resp = requests.post(
            f"{self.cfg['server']}/api/auth/token/",
            json={"username": self.cfg["username"], "password": password},
            timeout=20,
        )
        resp.raise_for_status()
        token = resp.json()
        token["password"] = password
        self._save_token(token)
        self.access = token["access"]
        log.info("Sesión iniciada.")

    def _ensure_token(self):
        token = self._load_token()
        if token:
            self.access = token.get("access")
            refresh = token.get("refresh")
            if refresh and self.access:
                return
            if not refresh:
                self.login()
                return
        # validar el access; si expiró, refrescar
        try:
            verify = requests.post(
                f"{self.cfg['server']}/api/auth/token/verify/",
                json={"token": self.access or ""},
                timeout=15,
            )
            if verify.status_code == 200:
                return
        except requests.RequestException:
            pass
        if token and token.get("refresh"):
            try:
                resp = requests.post(
                    f"{self.cfg['server']}/api/auth/token/refresh/",
                    json={"refresh": token["refresh"]},
                    timeout=15,
                )
                resp.raise_for_status()
                token["access"] = resp.json()["access"]
                self._save_token(token)
                self.access = token["access"]
                return
            except requests.RequestException:
                pass
        self.login()

    def _auth_get(self, url):
        self._ensure_token()
        resp = requests.get(
            url,
            headers={"Authorization": f"Bearer {self.access}"},
            timeout=30,
        )
        if resp.status_code == 401:
            self.login()
            resp = requests.get(
                url,
                headers={"Authorization": f"Bearer {self.access}"},
                timeout=30,
            )
        return resp

    def find_order(self, number):
        """Devuelve el pk de la orden por su número de ticket."""
        resp = self._auth_get(
            f"{self.cfg['server']}/api/orders/?number={int(number)}"
        )
        resp.raise_for_status()
        results = resp.json().get("results", [])
        if not results:
            raise ValueError(f"No se encontró la orden #{number}.")
        return results[0]["id"]

    def fetch_ticket_pdf(self, order_id):
        resp = self._auth_get(
            f"{self.cfg['server']}/api/orders/{order_id}/ticket_pdf/"
        )
        resp.raise_for_status()
        return resp.content


def print_pdf(pdf_bytes, printer_name="", dpi_override=0):
    """Renderiza el PDF y lo imprime en la impresora (solo Windows)."""
    try:
        import win32con
        import win32ui
    except ImportError:
        raise RuntimeError(
            "pywin32 no está instalado. Ejecuta: pip install -r requirements.txt"
        )
    try:
        import fitz  # PyMuPDF
    except ImportError:
        raise RuntimeError(
            "PyMuPDF no está instalado. Ejecuta: pip install -r requirements.txt"
        )
    try:
        from PIL import Image, ImageWin
    except ImportError:
        raise RuntimeError(
            "Pillow no está instalado. Ejecuta: pip install -r requirements.txt"
        )

    hdc = win32ui.CreateDC(printer_name or None)
    hdc.StartDoc("Ticket LAVAMASTER")

    # Resolución nativa del driver (dpi físico de la térmica)
    dpi = max(hdc.GetDeviceCaps(win32con.LOGPIXELSX), dpi_override or 0)
    if dpi <= 0:
        dpi = dpi_override or 203

    doc = fitz.open("pdf", pdf_bytes)
    try:
        for page in doc:
            mat = fitz.Matrix(dpi / 72.0, dpi / 72.0)
            pix = page.get_pixmap(matrix=mat, colorspace=fitz.csGRAY)
            img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
            img = img.convert("1", dither=Image.NONE)

            # tamaño físico del PDF en píxeles del dispositivo
            w_dev = int(page.rect.width * dpi / 72.0)
            h_dev = int(page.rect.height * dpi / 72.0)

            hdc.StartPage()
            dib = ImageWin.Dib(img)
            dib.draw(hdc, (0, 0, w_dev, h_dev))
            hdc.EndPage()
    finally:
        doc.close()
        hdc.EndDoc()
        hdc.DeleteDC()


def handle_number(number, cfg, api):
    number = str(number).strip()
    if not number:
        return {"ok": False, "error": "Número vacío."}
    number = number.lstrip("0") or "0"
    log.info("Buscando ticket #%s…", number)
    order_id = api.find_order(number)
    log.info("Orden %s encontrada (pk=%s). Descargando PDF…", number, order_id)
    pdf = api.fetch_ticket_pdf(order_id)
    log.info("PDF descargado (%d bytes). Imprimiendo…", len(pdf))
    print_pdf(pdf, cfg["printer"], cfg["dpi"])
    log.info("Ticket #%s impreso ✅", number)
    return {"ok": True, "ticket": number}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        log.info("%s %s", self.address_string(), fmt % args)

    def _json(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._json(200, {"ok": True})

    def do_GET(self):
        parsed = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(parsed.query).items()}

        if parsed.path.rstrip("/") == "/health":
            self._json(200, {"ok": True, "service": "lavamaster-ticket"})
            return

        if parsed.path.rstrip("/") == "/print":
            number = query.get("number", "").strip()
            secret = query.get("secret", "").strip()
            if self.server.cfg["secret"] and secret != self.server.cfg["secret"]:
                self._json(403, {"ok": False, "error": "Secreto inválido."})
                return
            try:
                result = handle_number(number, self.server.cfg, self.server.api)
                self._json(200, result)
            except ValueError as exc:
                log.error("Error: %s", exc)
                self._json(404, {"ok": False, "error": str(exc)})
            except Exception as exc:  # noqa: BLE001
                log.exception("Error al imprimir")
                self._json(500, {"ok": False, "error": str(exc)})
            return

        self._json(404, {"ok": False, "error": "Ruta no encontrada."})


def run_server(cfg):
    api = LavamasterAPI(cfg)
    api._ensure_token()
    server = ThreadingHTTPServer(("0.0.0.0", cfg["port"]), Handler)
    server.cfg = cfg
    server.api = api
    log.info("Escuchando en http://0.0.0.0:%d (CORS habilitado).", cfg["port"])
    log.info("Impresora: %s", cfg["printer"] or "(predeterminada de Windows)")
    log.info("Servidor: %s", cfg["server"])
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("Deteniendo…")
        server.shutdown()


def run_scan(cfg):
    api = LavamasterAPI(cfg)
    api._ensure_token()
    log.info("Modo escaneo. Escribe/escanéa el número de ticket y pulsa Enter (vacío para salir).")
    while True:
        try:
            line = input("Ticket #> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            break
        try:
            handle_number(line, cfg, api)
        except ValueError as exc:
            log.error("Error: %s", exc)
        except Exception as exc:  # noqa: BLE001
            log.exception("Error al imprimir")


def main():
    parser = argparse.ArgumentParser(description="Impresor térmico LAVAMASTER")
    parser.add_argument("--once", metavar="NÚMERO", help="imprime un ticket y termina")
    parser.add_argument("--scan", action="store_true", help="bucle manual por consola")
    args = parser.parse_args()

    cfg = load_config()

    if args.once:
        api = LavamasterAPI(cfg)
        api._ensure_token()
        handle_number(args.once, cfg, api)
        return
    if args.scan:
        run_scan(cfg)
        return
    run_server(cfg)


if __name__ == "__main__":
    main()
