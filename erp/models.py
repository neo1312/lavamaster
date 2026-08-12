from django.db import models

# Create your models here.


class SystemSetting(models.Model):
    key = models.CharField('Clave', max_length=100, unique=True)
    value = models.CharField('Valor', max_length=255, blank=True, default='')
    label = models.CharField('Etiqueta', max_length=200, blank=True)
    hint = models.CharField('Ayuda', max_length=255, blank=True)

    class Meta:
        verbose_name = 'Ajuste del sistema'
        verbose_name_plural = 'Ajustes del sistema'

    def __str__(self):
        return self.label or self.key

    @classmethod
    def get(cls, key, default=''):
        row = cls.objects.filter(key=key).first()
        return row.value if row else default

    @classmethod
    def int_get(cls, key, default):
        try:
            return int(cls.get(key, default))
        except (TypeError, ValueError):
            return default

    @classmethod
    def delivery_thresholds(cls):
        """Días para entregar: rojo hasta 'urgent', amarillo hasta 'soon', verde después."""
        urgent = cls.int_get('delivery_urgent_days', 1)
        soon = cls.int_get('delivery_soon_days', 3)
        if soon < urgent:
            soon = urgent
        return {'urgent': urgent, 'soon': soon}
