def store_name(request):
    from pos.models import PrinterConfig

    try:
        cfg = PrinterConfig.current()
    except Exception:
        cfg = None
    return {
        'store_name': cfg.store_name if cfg else PrinterConfig.DEFAULT_STORE_NAME,
    }
