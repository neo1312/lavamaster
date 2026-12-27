#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Impresor térmico LAVAMASTER.

Consulta la cola de impresión del servidor, arma el ticket en texto plano y lo
imprime directo en la impresora térmica (sin PDF).

Flujo:
  POS (navegador) → POST /pos/print/queue/   → deja el trabajo en el servidor
  poller.py        → GET  /pos/print/pending/ → recoge el trabajo
  poller.py        → GET  /pos/print/ticket/<id>/json/ → datos de la orden
  poller.py        → imprime el ticket (ESC/POS crudo) y confirma el trabajo

Modos:
  poller.py                bucle infinito: consulta cada 5 segundos
  poller.py --once         imprime todo lo pendiente y termina (prueba)

Config (config.ini):
  [lavamaster]
  server        = https://5.75.162.179   ; servidor LAVAMASTER
  printer       = ferre                  ; nombre de la impresora térmica
  store_name    = LAVAMASTER             ; nombre que sale en el ticket
  phone         = 5658477700             ; telefono debajo del nombre
  service_line  = Contamos con servicio a domicilio
  promo_message = Promocion Junta 10 tickets y llevate 2 kg gratis o $30 pesos de descuento
"""

import argparse
import configparser
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import time
import unicodedata
from datetime import datetime

import requests


APP_NAME = "lavamaster"
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.ini")
POLL_INTERVAL = 5
INIT = b"\x1b\x40"
ALIGN_LEFT = b"\x1b\x61\x00"
CUT = b"\x1d\x56\x00"
DRAWER_KICK = b"\x1b\x70\x00\x19\xfa"  # ESC p 0 25 250 -> abrir cajón (pin 2)


def load_config():
    cfg = configparser.ConfigParser()
    if not os.path.exists(CONFIG_FILE):
        raise SystemExit(
            "No existe config.ini. Copia config.ini.example a config.ini y edítalo."
        )
    cfg.read(CONFIG_FILE)
    section = cfg["lavamaster"]
    return {
        "server": section.get("server", "").rstrip("/"),
        "printer": section.get("printer", ""),
        "store_name": section.get("store_name", APP_NAME),
        "sucursal_id": section.get("sucursal_id", "1"),
        "address": section.get("address", ""),
        "phone": section.get("phone", "5658477700"),
        "service_line": section.get(
            "service_line", "Contamos con servicio a domicilio"
        ),
        "promo_message": section.get(
            "promo_message",
            "Promocion Junta 10 tickets y llevate 2 kg gratis o $30 pesos de descuento",
        ),
        "token": section.get("token", ""),
    }


def clean_text(text):
    text = unicodedata.normalize("NFKD", str(text)).encode(
        "ascii", "ignore"
    ).decode("ascii")
    return re.sub(r"[^a-zA-Z0-9\s\#\$\.\,\-%:()]", "", text)


def title_case(text):
    text = clean_text(text).lower()
    return " ".join(w.capitalize() for w in text.split())


def _money(value):
    try:
        return "${:,.0f}".format(round(float(value)))
    except (TypeError, ValueError):
        return "$0"


def _date_str(iso):
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return dt.strftime("%d/%m/%Y %H:%M")
    except (ValueError, TypeError):
        return clean_text(iso)


MONEY_COL = 24


def _amount_line(label, money_str):
    """Linea de totales con el signo $ alineado en la columna MONEY_COL."""
    idx = money_str.find("$")
    label = clean_text(label)[: MONEY_COL - 1]
    pad = max(0, MONEY_COL - len(label) - idx)
    return label + " " * pad + money_str


def sucursal_label(ticket_number, sucursal_id):
    return "SUC {} \u00b7 {}".format(sucursal_id, ticket_number)


def format_ticket(data, store_name, phone="", service_line="", promo_message="",
                  address="", sucursal_id=1):
    w = 32
    lines = []
    store = clean_text(store_name)
    lines.append("")
    lines.append(store.center(w))
    if address:
        for part in textwrap.wrap(clean_text(address), w):
            lines.append(part.center(w))
    if phone:
        lines.append("Tel: {}".format(clean_text(phone)).center(w))
    lines.append("-" * w)
    lines.append("TICKET {}".format(
        sucursal_label(data.get("ticket_number", ""), sucursal_id)
    ))
    lines.append("Recibido: {}".format(_date_str(data.get("received_at", ""))))
    lines.append("Cliente: {}".format(clean_text(data.get("customer", ""))))
    cust_phone = data.get("phone")
    if cust_phone:
        lines.append("Telefono: {}".format(clean_text(cust_phone)))
    promised = data.get("promised_at")
    if promised:
        lines.append("Entrega: {}".format(_date_str(promised)[:10]))
    lines.append("-" * w)

    for line in data.get("lines", []):
        name = title_case(line.get("service", ""))[:w]
        lines.append(name)
        if line.get("unit") == "piece":
            qty_txt = "x{}".format(line.get("quantity", 0))
        else:
            qty_txt = "{} kg".format(line.get("weight_kg", 0))
        lines.append(
            "  {:<11}{:>9} {:>9}".format(
                qty_txt, clean_text(_money(line.get("rate_per_kg"))),
                _money(line.get("subtotal")),
            )
        )
    lines.append("-" * w)

    lines.append("Peso total: {} kg".format(data.get("total_weight_kg", 0)))
    lines.append(_amount_line("SUBTOTAL:", _money(data.get("subtotal"))))
    discount = data.get("discount_amount") or 0
    promo_name = clean_text(data.get("promo_name", "")) or "PROMO"
    if discount > 0:
        lines.extend(textwrap.wrap("PROMO: {}".format(promo_name), w))
        lines.append(_amount_line("DESCUENTO:", "-" + _money(discount)))
        lines.append(_amount_line("TOTAL:", _money(data.get("total"))))
    for p in data.get("payments", []):
        label = "{} ({})".format(p.get("method", ""), p.get("payment_type", ""))
        lines.append(_amount_line(label, _money(p.get("amount"))))
    if not data.get("payments"):
        lines.append(_amount_line("Pagos", _money(0)))
    lines.append(_amount_line("TOTAL A PAGAR:", _money(data.get("balance_due"))))
    lines.append("-" * w)
    if service_line:
        lines.extend(textwrap.wrap(service_line, w))
        lines.append("-" * w)
    if promo_message:
        lines.extend(textwrap.wrap(promo_message, w))
        lines.append("-" * w)
    lines.append("")
    lines.append("Guarda este ticket para recoger tu pedido".center(w))
    lines.append("")
    return "\n".join(lines)


def print_raw(raw, printer_name):
    """Imprime bytes crudos ESC/POS. Windows: win32print RAW; si no, CUPS lp."""
    try:
        import win32print
    except ImportError:
        pass
    else:
        _print_raw_windows(raw, printer_name, win32print)
        return
    _print_raw_lp(raw, printer_name)


def _print_raw_windows(raw, printer_name, win32print):
    h = win32print.OpenPrinter(printer_name or None)
    try:
        job = win32print.StartDocPrinter(h, 1, ("Ticket", None, "RAW"))
        try:
            win32print.StartPagePrinter(h)
            win32print.WritePrinter(h, raw)
            win32print.EndPagePrinter(h)
        finally:
            win32print.EndDocPrinter(h)
    finally:
        win32print.ClosePrinter(h)


def _print_raw_lp(raw, printer_name):
    with tempfile.NamedTemporaryFile(
        mode="wb", suffix=".bin", delete=False
    ) as f:
        f.write(raw)
        temp_path = f.name
    result = subprocess.run(
        ["lp", "-d", printer_name, "-o", "raw", temp_path],
        capture_output=True, text=True, timeout=30,
    )
    os.unlink(temp_path)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "lp failed")


def paid_total(data):
    total = 0.0
    for p in data.get("payments", []):
        try:
            total += float(p.get("amount", 0) or 0)
        except (TypeError, ValueError):
            continue
    return total


def should_open_drawer(data):
    return paid_total(data) > 0


def print_ticket_text(text, printer_name, open_drawer=True):
    raw = INIT + ALIGN_LEFT + text.encode("cp437", errors="replace")
    raw += b"\n\n\n"
    if open_drawer:
        raw += DRAWER_KICK
    raw += CUT
    print_raw(raw, printer_name)


def _headers(token):
    return {"X-Print-Token": token} if token else {}


def fetch_pending(server, token=""):
    resp = requests.get(
        server + "/pos/print/pending/", headers=_headers(token), timeout=15
    )
    resp.raise_for_status()
    return resp.json()


def fetch_ticket(server, order_id, token=""):
    resp = requests.get(
        server + "/pos/print/ticket/{}/json/".format(order_id),
        headers=_headers(token), timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


def ack(server, job_id, token=""):
    requests.post(
        server + "/pos/print/ack/{}/".format(job_id),
        headers=_headers(token), timeout=15,
    )


def process_once(cfg):
    server = cfg["server"]
    printer = cfg["printer"]
    store = cfg["store_name"]
    token = cfg["token"]
    jobs = fetch_pending(server, token)
    if not jobs:
        print("Sin trabajos pendientes.")
        return 0
    printed = 0
    for job in jobs:
        try:
            data = fetch_ticket(server, job["order_id"], token)
            text = format_ticket(
                data, store, cfg["phone"], cfg["service_line"], cfg["promo_message"],
                cfg["address"], cfg["sucursal_id"],
            )
            print("Imprimiendo {} (orden #{})...".format(job["job_id"], job["order_id"]))
            print_ticket_text(text, printer, should_open_drawer(data))
            ack(server, job["job_id"], token)
            print("Impreso: {} OK".format(job["job_id"]))
            printed += 1
        except Exception as e:  # noqa: BLE001
            print("FALLO {}: {}".format(job["job_id"], e))
    return printed


def main():
    parser = argparse.ArgumentParser(description="Impresor térmico LAVAMASTER")
    parser.add_argument(
        "--once", action="store_true", help="imprime lo pendiente y termina"
    )
    args = parser.parse_args()

    cfg = load_config()
    if not cfg["server"]:
        raise SystemExit("Falta 'server' en config.ini")

    if args.once:
        process_once(cfg)
        return

    print("Consultando cola cada {}s en {}".format(POLL_INTERVAL, cfg["server"]))
    print("Impresora: {}".format(cfg["printer"] or "(predeterminada de Windows)"))
    while True:
        try:
            process_once(cfg)
        except requests.RequestException as e:
            print("Servidor inalcanzable: {}".format(e))
        except Exception as e:  # noqa: BLE001
            print("Error: {}".format(e))
        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()
