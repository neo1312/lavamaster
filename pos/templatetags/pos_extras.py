from django.template import Library

register = Library()


@register.filter
def get_item(mapping, key):
    try:
        return mapping.get(key)
    except AttributeError:
        return None


@register.simple_tag
def static_v(path):
    """URL de un estático con ?v=<mtime> para romper caché al desplegar."""
    from pathlib import Path
    from django.conf import settings
    from django.templatetags.static import static
    file_path = Path(settings.BASE_DIR) / 'static' / path
    try:
        version = int(file_path.stat().st_mtime)
    except OSError:
        version = 1
    return f'{static(path)}?v={version}'
