"""Modo por dispositivo: tablet (touch) o PC (escritorio).

Se guarda en una cookie de larga duración (2 años) para que Django sepa, del
lado del servidor, qué interfaz renderizar y a qué cola de impresión mandar los
trabajos de este dispositivo. No es un dato sensible: solo UI + destino.
"""

from functools import wraps
from urllib.parse import quote

from django.shortcuts import redirect
from django.urls import reverse

from pos.models import PrinterConfig

DEVICE_COOKIE = 'lm_device'
DEVICE_TABLET = 'tablet'
DEVICE_PC = 'pc'
VALID_DEVICES = (DEVICE_TABLET, DEVICE_PC)
COOKIE_MAX_AGE = 60 * 60 * 24 * 730  # 2 años


def get_device_mode(request):
    """Modo elegido en ESTE dispositivo ('' si todavía no se elige)."""
    mode = request.COOKIES.get(DEVICE_COOKIE, '')
    return mode if mode in VALID_DEVICES else ''


def effective_device_mode(request):
    """Modo del dispositivo; si no hay cookie usa el destino de la config."""
    mode = get_device_mode(request)
    if mode:
        return mode
    cfg = PrinterConfig.current()
    if cfg and cfg.target in VALID_DEVICES:
        return cfg.target
    return DEVICE_PC


def device_chosen(request):
    return bool(get_device_mode(request))


def suggest_device(request):
    """Preselección para el selector: tablets/móviles → tablet, resto → PC."""
    ua = (request.META.get('HTTP_USER_AGENT') or '').lower()
    if any(k in ua for k in ('android', 'ipad', 'iphone', 'mobile', 'tablet')):
        return DEVICE_TABLET
    return DEVICE_PC


def set_device_cookie(response, mode):
    if mode in VALID_DEVICES:
        response.set_cookie(
            DEVICE_COOKIE, mode, max_age=COOKIE_MAX_AGE,
            samesite='Lax', path='/',
        )
    return response


def require_device(view):
    """Si la instancia ya tiene impresora configurada y este dispositivo aún
    no eligió modo, mándalo al selector de dispositivo (solo GET)."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if (
            request.method == 'GET'
            and PrinterConfig.current()
            and not device_chosen(request)
        ):
            next_url = quote(request.get_full_path(), safe='/')
            return redirect(f"{reverse('pos_device_setup')}?next={next_url}")
        return view(request, *args, **kwargs)
    return wrapper
