import secrets

from django.db import models


class PrinterConfig(models.Model):
    """Configuración de la impresora térmica (wizard de Configuración).

    Una sola fila por instancia: el destino (PC o tablet), los datos que salen
    en el ticket y el token que usa la app de la tablet / el poller de la PC.
    """

    TARGET_PC = 'pc'
    TARGET_TABLET = 'tablet'
    TARGETS = [
        (TARGET_PC, 'PC (Windows / Linux)'),
        (TARGET_TABLET, 'Tablet Android'),
    ]

    DEFAULT_STORE_NAME = 'LAVAMASTER'
    DEFAULT_PHONE = '5658477700'
    DEFAULT_SERVICE_LINE = 'Contamos con servicio a domicilio'
    DEFAULT_PROMO_MESSAGE = (
        'Promocion Junta 10 tickets y llevate 2 kg gratis o $30 pesos de descuento'
    )

    target = models.CharField(
        'Destino de impresión', max_length=10, choices=TARGETS,
        default=TARGET_PC,
    )
    sucursal_id = models.PositiveIntegerField('ID de sucursal', unique=True)
    store_name = models.CharField(
        'Nombre del negocio', max_length=120, default=DEFAULT_STORE_NAME,
    )
    address = models.CharField('Dirección', max_length=200, blank=True, default='')
    phone = models.CharField('Teléfono', max_length=40, blank=True, default='')
    service_line = models.CharField(
        'Línea de servicios', max_length=200, blank=True, default='',
    )
    promo_message = models.CharField(
        'Mensaje de promoción', max_length=255, blank=True, default='',
    )
    token = models.CharField(
        'Token de impresión', max_length=64, unique=True, blank=True,
    )
    created_at = models.DateTimeField('Creado', auto_now_add=True)
    updated_at = models.DateTimeField('Actualizado', auto_now=True)

    class Meta:
        verbose_name = 'Configuración de impresora'
        verbose_name_plural = 'Configuraciones de impresora'

    def __str__(self):
        return f'SUC {self.sucursal_id} · {self.store_name} ({self.get_target_display()})'

    def save(self, *args, **kwargs):
        if not self.sucursal_id:
            self.sucursal_id = self.next_sucursal_id()
        if not self.token:
            self.token = self.new_token()
        super().save(*args, **kwargs)

    @staticmethod
    def new_token():
        return secrets.token_urlsafe(32)

    @classmethod
    def next_sucursal_id(cls):
        last = cls.objects.aggregate(models.Max('sucursal_id'))['sucursal_id__max']
        return (last or 0) + 1

    @classmethod
    def current(cls):
        return cls.objects.order_by('id').first()

    @classmethod
    def ticket_defaults(cls):
        """Datos del ticket: los de la configuración o los de fábrica."""
        cfg = cls.current()
        if cfg:
            return {
                'sucursal_id': cfg.sucursal_id,
                'store_name': cfg.store_name,
                'address': cfg.address,
                'phone': cfg.phone,
                'service_line': cfg.service_line,
                'promo_message': cfg.promo_message,
            }
        return {
            'sucursal_id': 1,
            'store_name': cls.DEFAULT_STORE_NAME,
            'address': '',
            'phone': cls.DEFAULT_PHONE,
            'service_line': cls.DEFAULT_SERVICE_LINE,
            'promo_message': cls.DEFAULT_PROMO_MESSAGE,
        }
