"""ESC/POS builders for the Lavamaster thermal printer.

Same ticket layout as ``ticket_printer/poller.py`` (the PC version), but built
server-side so the Android tablet app only writes raw bytes to the Bluetooth
(SPP) printer. Keep both formatters in sync when changing the layout.
"""

import re
import textwrap
import unicodedata
from datetime import datetime

INIT = b'\x1b\x40'          # ESC @  -> initialize
ALIGN_LEFT = b'\x1b\x61\x00'
CUT = b'\x1d\x56\x00'
DRAWER_KICK = b'\x1b\x70\x00\x19\xfa'  # ESC p 0 25 250 -> abrir cajón (pin 2)

LINE_WIDTH = 32             # 58mm paper, Font A
MONEY_COL = 24


def clean_text(text):
    text = unicodedata.normalize('NFKD', str(text)).encode(
        'ascii', 'ignore'
    ).decode('ascii')
    return re.sub(r'[^a-zA-Z0-9\s\#\$\.\,\-%:()]', '', text)


def title_case(text):
    text = clean_text(text).lower()
    return ' '.join(w.capitalize() for w in text.split())


def _money(value):
    try:
        return '${:,.0f}'.format(round(float(value)))
    except (TypeError, ValueError):
        return '$0'


def _date_str(iso):
    try:
        dt = datetime.fromisoformat(str(iso).replace('Z', '+00:00'))
        return dt.strftime('%d/%m/%Y %H:%M')
    except (ValueError, TypeError):
        return clean_text(iso)


def _amount_line(label, money_str):
    """Línea de totales con el signo $ alineado en la columna MONEY_COL."""
    idx = money_str.find('$')
    label = clean_text(label)[: MONEY_COL - 1]
    pad = max(0, MONEY_COL - len(label) - idx)
    return label + ' ' * pad + money_str


def sucursal_label(ticket_number, sucursal_id):
    """Número de ticket con la sucursal: ``SUC 1 · 000001``."""
    return 'SUC {} \u00b7 {}'.format(sucursal_id, ticket_number)


def format_ticket(data, store_name, phone='', service_line='',
                  promo_message='', address='', sucursal_id=1):
    w = LINE_WIDTH
    lines = []
    store = clean_text(store_name)
    lines.append('')
    lines.append(store.center(w))
    if address:
        for part in textwrap.wrap(clean_text(address), w):
            lines.append(part.center(w))
    if phone:
        lines.append('Tel: {}'.format(clean_text(phone)).center(w))
    lines.append('-' * w)
    lines.append('TICKET {}'.format(
        sucursal_label(data.get('ticket_number', ''), sucursal_id)
    ))
    lines.append('Recibido: {}'.format(_date_str(data.get('received_at', ''))))
    lines.append('Cliente: {}'.format(clean_text(data.get('customer', ''))))
    cust_phone = data.get('phone')
    if cust_phone:
        lines.append('Telefono: {}'.format(clean_text(cust_phone)))
    promised = data.get('promised_at')
    if promised:
        lines.append('Entrega: {}'.format(_date_str(promised)[:10]))
    lines.append('-' * w)

    for line in data.get('lines', []):
        name = title_case(line.get('service', ''))[:w]
        lines.append(name)
        if line.get('unit') == 'piece':
            qty_txt = 'x{}'.format(line.get('quantity', 0))
        else:
            qty_txt = '{} kg'.format(line.get('weight_kg', 0))
        lines.append(
            '  {:<11}{:>9} {:>9}'.format(
                qty_txt, clean_text(_money(line.get('rate_per_kg'))),
                _money(line.get('subtotal')),
            )
        )
    lines.append('-' * w)

    lines.append('Peso total: {} kg'.format(data.get('total_weight_kg', 0)))
    lines.append(_amount_line('SUBTOTAL:', _money(data.get('subtotal'))))
    discount = data.get('discount_amount') or 0
    promo_name = clean_text(data.get('promo_name', '')) or 'PROMO'
    if discount > 0:
        lines.extend(textwrap.wrap('PROMO: {}'.format(promo_name), w))
        lines.append(_amount_line('DESCUENTO:', '-' + _money(discount)))
        lines.append(_amount_line('TOTAL:', _money(data.get('total'))))
    for p in data.get('payments', []):
        label = '{} ({})'.format(p.get('method', ''), p.get('payment_type', ''))
        lines.append(_amount_line(label, _money(p.get('amount'))))
    if not data.get('payments'):
        lines.append(_amount_line('Pagos', _money(0)))
    lines.append(_amount_line('TOTAL A PAGAR:', _money(data.get('balance_due'))))
    lines.append('-' * w)
    if service_line:
        lines.extend(textwrap.wrap(service_line, w))
        lines.append('-' * w)
    if promo_message:
        lines.extend(textwrap.wrap(promo_message, w))
        lines.append('-' * w)
    lines.append('')
    lines.append('Guarda este ticket para recoger tu pedido'.center(w))
    lines.append('')
    return '\n'.join(lines)


def ticket_config(cfg=None):
    """Los datos de ticket que usa ``build_ticket_bytes``."""
    from pos.models import PrinterConfig
    if cfg is None:
        cfg = PrinterConfig.current()
    if cfg is None:
        return PrinterConfig.ticket_defaults()
    return {
        'sucursal_id': cfg.sucursal_id,
        'store_name': cfg.store_name,
        'address': cfg.address,
        'phone': cfg.phone,
        'service_line': cfg.service_line,
        'promo_message': cfg.promo_message,
    }


def paid_total(data):
    """Suma de los pagos registrados en el ticket."""
    total = 0.0
    for p in data.get('payments', []):
        try:
            total += float(p.get('amount', 0) or 0)
        except (TypeError, ValueError):
            continue
    return total


def should_open_drawer(data):
    """Solo abrir el cajón si el ticket tiene dinero (pagos > 0)."""
    return paid_total(data) > 0


def build_ticket_bytes(data, cfg=None):
    """Return the full ESC/POS byte stream for a ticket (base64-ready)."""
    conf = ticket_config(cfg)
    text = format_ticket(data, **conf)
    kick = DRAWER_KICK if should_open_drawer(data) else b''
    return (
        INIT + ALIGN_LEFT + text.encode('cp437', errors='replace')
        + b'\n\n\n' + kick + CUT
    )


def build_test_ticket_bytes(cfg=None):
    """Small print test used by the tablet app / diagnostics."""
    conf = ticket_config(cfg)
    text = '\n   PRUEBA DE IMPRESION   \n\n' \
           '{} - SUC {}\n\n\n'.format(
               clean_text(conf['store_name']), conf['sucursal_id']
           )
    return INIT + ALIGN_LEFT + text.encode('cp437', errors='replace') + CUT


def sucursal_id():
    from pos.models import PrinterConfig
    cfg = PrinterConfig.current()
    return cfg.sucursal_id if cfg else 1


def ticket_label(ticket_number, suc=None):
    """``SUC 1 · 000001`` para la UI web y la app."""
    return sucursal_label(ticket_number, suc if suc is not None else sucursal_id())
