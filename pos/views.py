import base64
import hmac
import io
import json
import re
import zipfile
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from customers.models import Customer
from erp.models import SystemSetting
from orders.models import (
    Order,
    OrderLine,
    Payment,
    PrintJob,
    ACTIVE_STATUSES,
    ALLOWED_TRANSITIONS,
)
from pos import printing
from pos.device import (
    DEVICE_TABLET,
    VALID_DEVICES,
    effective_device_mode,
    get_device_mode,
    require_device,
    set_device_cookie,
    suggest_device,
)
from pos.models import PrinterConfig
from pricing.models import Promo, ServiceCategory, ServiceType

STATUS_CHIPS = [
    ('', 'Todos', '📋'),
    ('received', 'Recibido', '📥'),
    ('on_wash', 'En lavado', '🫧'),
    ('ready_to_delivery', 'Listo para entregar', '📦'),
    ('delivered', 'Entregado', '✅'),
]


def _parse_weight(raw):
    try:
        value = Decimal(str(raw).replace(',', '.'))
    except InvalidOperation:
        return None
    return value if value > 0 else None


def _service_label(st):
    """Etiqueta de una opción no agrupada (pieza / kg simple)."""
    unit_txt = 'kg' if st.unit == ServiceType.Unit.KG else 'pieza'
    return f'{st.name} · ${st.rate_per_kg}/{unit_txt}'


def default_delivery_date():
    """Entrega por defecto: hoy + 2 días; si cae domingo, salta al lunes."""
    today = timezone.localdate()
    delivery = today + timedelta(days=2)
    if delivery.weekday() == 6:
        delivery += timedelta(days=1)
    return delivery


def delivery_level(days_left, thresholds=None):
    """Nivel de urgencia según días que faltan para la entrega."""
    if days_left is None:
        return ''
    thresholds = thresholds or SystemSetting.delivery_thresholds()
    if days_left <= 0 or days_left <= thresholds['urgent']:
        return 'red'
    if days_left <= thresholds['soon']:
        return 'yellow'
    return 'green'


def _find_or_create_customer(name, phone):
    """Busca al cliente por nombre (+teléfono) y evita duplicados."""
    name = (name or '').strip()
    phone = (phone or '').strip()
    existing = None
    if phone:
        existing = Customer.objects.filter(name__iexact=name, phone=phone).first()
    else:
        existing = Customer.objects.filter(name__iexact=name).first()
    if existing:
        return existing, True
    return Customer.objects.create(name=name, phone=phone), False


def _build_service_options():
    """Estructura del select agrupado por categoría + datos para el JS.

    Los servicios por rango se agrupan en una sola opción con el nombre
    (p. ej. 'Lavado general'); la lista de tramos va en tier_map para que
    el popup muestre la tabla de rangos y resuelva cuál aplica según el peso.
    """
    active = list(
        ServiceType.objects.filter(active=True)
        .select_related('category')
        .order_by('category__sort_order', 'sort_order', 'name')
    )
    categories = list(ServiceCategory.objects.all().order_by('sort_order', 'name'))
    uncategorized = [st for st in active if st.category_id is None]

    rates, units, tier_map = {}, {}, {}
    group_rows = {}
    for st in active:
        if st.is_tier and st.category_id:
            group_rows.setdefault((st.category_id, st.name), []).append(st)
        rates[st.pk] = str(st.rate_per_kg)
        units[st.pk] = st.unit

    for key, members in group_rows.items():
        members.sort(
            key=lambda m: (m.min_weight_kg is None, m.min_weight_kg or Decimal('0'), m.pk)
        )
        rep = members[0]
        band_list = [
            {
                'pk': m.pk,
                'rate': str(m.rate_per_kg),
                'min': str(m.min_weight_kg) if m.min_weight_kg is not None else None,
                'max': str(m.max_weight_kg) if m.max_weight_kg is not None else None,
            }
            for m in members
        ]
        tier_map[rep.pk] = band_list

    option_groups = []
    emitted = set()
    for cat in categories:
        opts = []
        for st in active:
            if st.category_id != cat.pk:
                continue
            if st.is_tier:
                key = (cat.pk, st.name)
                if key in emitted:
                    continue
                emitted.add(key)
                rep = group_rows[key][0]
                opts.append({'pk': rep.pk, 'label': rep.name})
            else:
                opts.append({'pk': st.pk, 'label': _service_label(st)})
        option_groups.append({'emoji': cat.emoji, 'name': cat.name, 'options': opts})

    if uncategorized:
        opts = [{'pk': st.pk, 'label': _service_label(st)} for st in uncategorized]
        if opts:
            option_groups.append({'emoji': '', 'name': 'Sin categoría', 'options': opts})

    return {
        'service_groups': option_groups,
        'rates': rates,
        'units': units,
        'tier_map': tier_map,
    }


@login_required
@require_device
@require_http_methods(['GET', 'POST'])
def pos_home(request):
    if request.method == 'POST':
        customer_id = request.POST.get('customer_id')
        customer_name = request.POST.get('customer_name', '').strip()
        customer_phone = request.POST.get('customer_phone', '').strip()

        if customer_id:
            customer = get_object_or_404(Customer, pk=customer_id)
        elif customer_name:
            customer, was_duplicate = _find_or_create_customer(
                customer_name, customer_phone
            )
            if was_duplicate:
                messages.warning(
                    request,
                    f'Cliente ya registrado: {customer.name} — se vincula a su '
                    f'historial ({customer.orders.count()} órdenes).',
                )
        else:
            messages.error(request, 'Selecciona un cliente o captura un nombre.')
            return redirect('pos_home')

        service_ids = request.POST.getlist('service_type')
        raw_values = request.POST.getlist('weight')

        lines = []
        for service_id, raw in zip(service_ids, raw_values):
            if not service_id:
                continue
            service = ServiceType.objects.filter(pk=service_id, active=True).first()
            if not service:
                continue
            parsed = _parse_weight(raw)
            if parsed is None:
                continue
            resolved = service.resolve_for(parsed)
            if resolved.unit == ServiceType.Unit.PIECE:
                qty = int(parsed)
                if qty != parsed or qty < 1:
                    continue
                lines.append((resolved, 'piece', qty))
            else:
                lines.append((resolved, 'kg', parsed))

        if not lines:
            messages.error(request, 'Agrega al menos una línea con peso o cantidad válidos.')
            return redirect('pos_home')

        order = Order.objects.create(customer=customer, received_by=request.user)
        delivery_date = request.POST.get('delivery_date', '').strip()
        if delivery_date:
            try:
                order.promised_at = date.fromisoformat(delivery_date)
                order.save(update_fields=['promised_at'])
            except ValueError:
                pass
        for service_type, unit, amount in lines:
            if unit == 'piece':
                OrderLine.objects.create(
                    order=order, service_type=service_type, unit='piece',
                    quantity=amount, weight_kg=0,
                )
            else:
                OrderLine.objects.create(
                    order=order, service_type=service_type, unit='kg',
                    weight_kg=amount,
                )
        order.refresh_totals()

        promo_id = request.POST.get('promo_id', '')
        if promo_id:
            promo = Promo.valid_queryset().filter(pk=promo_id).first()
            if promo:
                order.apply_promo(promo)

        payment_amount = _parse_weight(request.POST.get('payment_amount') or '0')
        payment_method = request.POST.get(
            'payment_method', Payment.Method.CASH
        )
        if payment_amount and payment_amount > 0:
            if payment_amount <= order.balance_due:
                Payment.objects.create(
                    order=order, amount=payment_amount, method=payment_method,
                    received_by=request.user,
                )
            else:
                messages.warning(request, 'El pago excede el saldo; se omite.')

        messages.success(
            request,
            f'Orden {printing.ticket_label(order.ticket_number)} creada 🎉',
        )
        return redirect('pos_order_detail', pk=order.pk)

    options = _build_service_options()
    return render(request, 'pos/home.html', {
        'service_groups': options['service_groups'],
        'rates_json': json.dumps(options['rates']),
        'units_json': json.dumps(options['units']),
        'tiers_json': json.dumps(options['tier_map']),
        'customers': Customer.objects.order_by('name'),
        'promos': Promo.valid_queryset(),
        'default_delivery_date': default_delivery_date().isoformat(),
        'today_iso': timezone.localdate().isoformat(),
        'device_mode': effective_device_mode(request),
        'active_page': 'pos',
    })


@login_required
@require_http_methods(['GET', 'POST'])
def pos_device_setup(request):
    """Selector por dispositivo: Tablet (touch + cola tablet) o PC (escritorio + poller)."""
    next_url = request.POST.get('next') or request.GET.get('next') or ''
    if not next_url.startswith('/') or next_url.startswith('//'):
        next_url = ''
    if request.method == 'POST':
        mode = request.POST.get('mode', '')
        if mode not in VALID_DEVICES:
            messages.error(request, 'Selecciona Tablet o PC.')
            return redirect('pos_device_setup')
        response = redirect(next_url or 'pos_home')
        return set_device_cookie(response, request, mode)
    return render(request, 'pos/device_setup.html', {
        'next': next_url,
        'suggested': suggest_device(request),
        'current_mode': get_device_mode(request),
        'printer_config': PrinterConfig.current(),
        'pos_apk_available': POS_APK_PATH.exists(),
        'active_page': 'pos',
    })


@login_required
@require_device
@require_http_methods(['GET'])
def orders_list(request):
    valid_statuses = dict(Order.Status.choices)
    status_filter = request.GET.get('status', '')
    if status_filter not in valid_statuses:
        status_filter = ''

    date_filter = request.GET.get('date', 'today')
    delivery_labels = {
        'all': 'Todas',
        'today': 'Hoy',
        'tomorrow': 'Mañana',
        '3days': 'Próximos 3 días',
    }
    delivery_filter = request.GET.get('delivery', 'all')
    if delivery_filter not in delivery_labels:
        delivery_filter = 'all'

    customer_filter = request.GET.get('customer', '')
    if customer_filter:
        try:
            customer_filter = str(int(customer_filter))
        except ValueError:
            customer_filter = ''

    orders = Order.objects.select_related('customer', 'promo').order_by('-number')
    if status_filter:
        orders = orders.filter(status=status_filter)
    if date_filter == 'today':
        orders = orders.filter(received_at__date=timezone.localdate())
    if customer_filter:
        orders = orders.filter(customer_id=customer_filter)

    today = timezone.localdate()
    if delivery_filter == 'today':
        orders = orders.filter(promised_at=today)
    elif delivery_filter == 'tomorrow':
        orders = orders.filter(promised_at=today + timedelta(days=1))
    elif delivery_filter == '3days':
        orders = orders.filter(
            promised_at__range=(today, today + timedelta(days=3))
        )

    thresholds = SystemSetting.delivery_thresholds()
    urgency = {
        o.pk: delivery_level((o.promised_at - today).days, thresholds)
        for o in orders
        if o.promised_at and o.status != Order.Status.DELIVERED
    }

    return render(request, 'pos/orders_list.html', {
        'orders': orders,
        'status_chips': STATUS_CHIPS,
        'status_filter': status_filter,
        'date_filter': date_filter,
        'delivery_filter': delivery_filter,
        'delivery_labels': delivery_labels,
        'customer_filter': customer_filter,
        'customers': Customer.objects.order_by('name'),
        'urgency': urgency,
        'sucursal_id': printing.sucursal_id(),
        'device_mode': effective_device_mode(request),
        'active_page': 'orders',
    })


@login_required
@require_device
@require_http_methods(['GET', 'POST'])
def pos_order_detail(request, pk):
    order = get_object_or_404(
        Order.objects.select_related('customer', 'received_by')
        .prefetch_related('lines__service_type', 'payments'),
        pk=pk,
    )

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'payment':
            amount = _parse_weight(request.POST.get('amount') or '0')
            method = request.POST.get('method', Payment.Method.CASH)
            if amount and amount > 0:
                if amount <= order.balance_due:
                    Payment.objects.create(
                        order=order, amount=amount, method=method,
                        received_by=request.user,
                    )
                    messages.success(request, 'Pago registrado 💰')
                else:
                    messages.error(request, 'El pago excede el saldo pendiente.')
            else:
                messages.error(request, 'Monto inválido.')
        elif action == 'status':
            new_status = request.POST.get('status')
            try:
                order.transition_status(new_status)
                messages.success(
                    request,
                    f'Estado: {order.get_status_display()} ✅',
                )
            except ValidationError as exc:
                messages.error(request, exc.messages[0])
        elif action == 'promo':
            promo_id = request.POST.get('promo_id', '')
            if promo_id:
                promo = Promo.valid_queryset().filter(pk=promo_id).first()
                if not promo:
                    messages.error(request, 'Esa promoción ya no está vigente.')
                else:
                    discount = order.apply_promo(promo)
                    messages.success(
                        request,
                        f'Promo aplicada: {promo.name} (-${discount}) 🏷️',
                    )
            else:
                order.apply_promo(None)
                messages.success(request, 'Promoción retirada.')
        return redirect('pos_order_detail', pk=pk)

    next_statuses = [
        (s, dict(Order.Status.choices)[s])
        for s in ALLOWED_TRANSITIONS.get(order.status, ())
    ]

    status_flow = [
        ('received', 'Recibido', '📥', 'received_at'),
        ('on_wash', 'En lavado', '🫧', 'in_wash_at'),
        ('ready_to_delivery', 'Listo para entregar', '📦', 'ready_at'),
        ('delivered', 'Entregado', '✅', 'delivered_at'),
    ]
    current_idx = next(
        i for i, (v, _, _, _) in enumerate(status_flow) if v == order.status
    )
    timeline = []
    for i, (value, label, emoji, field) in enumerate(status_flow):
        state = 'current' if value == order.status else ('done' if i < current_idx else 'pending')
        ts = getattr(order, field) or None
        timeline.append((state, value, label, emoji, ts))

    return render(request, 'pos/order_detail.html', {
        'order': order,
        'next_statuses': next_statuses,
        'timeline': timeline,
        'promos': Promo.valid_queryset(),
        'sucursal_id': printing.sucursal_id(),
        'device_mode': effective_device_mode(request),
        'active_page': 'pos',
    })


@login_required
def pos_order_ticket(request, pk):
    from orders.ticket import ticket_context
    order = get_object_or_404(Order, pk=pk)
    return render(request, 'orders/ticket.html', ticket_context(order))


PRINT_QUEUE_TTL_SECONDS = int(getattr(settings, 'PRINT_QUEUE_TTL_SECONDS', 600))


def _ticket_json(order):
    def line_json(l):
        return {
            'service': l.service_type.name if l.service_type else 'Servicio eliminado',
            'unit': l.unit,
            'quantity': float(l.quantity),
            'weight_kg': float(l.weight_kg),
            'rate_per_kg': float(l.rate_per_kg),
            'subtotal': float(l.subtotal),
        }

    def payment_json(p):
        return {
            'amount': float(p.amount),
            'method': p.get_method_display(),
            'payment_type': p.get_payment_type_display(),
        }

    return {
        'order_id': order.pk,
        'number': order.number,
        'ticket_number': order.ticket_number,
        'customer': order.customer.name if order.customer else 'Público en general',
        'phone': order.customer.phone or '' if order.customer else '',
        'received_at': order.received_at.isoformat(),
        'promised_at': order.promised_at.isoformat() if order.promised_at else None,
        'lines': [line_json(l) for l in order.lines.all()],
        'total_weight_kg': float(order.total_weight_kg),
        'subtotal': float(order.subtotal),
        'promo_name': order.promo.name if order.promo else '',
        'discount_amount': float(order.discount_amount),
        'total': float(order.total),
        'payments': [payment_json(p) for p in order.payments.all()],
        'balance_due': float(order.balance_due),
        'notes': order.notes,
    }


def _print_token_required():
    """Token esperado para la cola de impresión (config o entorno)."""
    env_token = getattr(settings, 'PRINT_API_TOKEN', '') or ''
    if env_token:
        return env_token
    cfg = PrinterConfig.current()
    return cfg.token if cfg else ''


def _print_token_ok(request):
    required = _print_token_required()
    if not required:
        return True
    supplied = request.headers.get('X-Print-Token', '') or ''
    return hmac.compare_digest(supplied, required)


def _print_target():
    cfg = PrinterConfig.current()
    return cfg.target if cfg else PrintJob.TARGET_PC


def _request_print_target(request):
    """Destino de impresión según el modo efectivo del dispositivo/sistema."""
    mode = effective_device_mode(request)
    if mode in (PrintJob.TARGET_PC, PrintJob.TARGET_TABLET):
        return mode
    return _print_target()


@login_required
@csrf_exempt
@require_http_methods(['POST'])
def print_queue(request):
    """Crea un trabajo de impresión para una orden (lo consume el poller o la tablet)."""
    try:
        data = json.loads(request.body)
    except (ValueError, TypeError):
        return JsonResponse({'error': 'JSON inválido'}, status=400)
    raw_number = str(data.get('number', '')).strip()
    if not raw_number:
        return JsonResponse({'error': 'number requerido'}, status=400)
    try:
        number = int(raw_number)
    except ValueError:
        return JsonResponse({'error': 'number inválido'}, status=400)
    order = get_object_or_404(Order, number=number)
    job = PrintJob.new_job(order, target=_request_print_target(request))
    return JsonResponse({'success': True, 'job_id': job.job_id})


def print_pending(request):
    """Lista de trabajos pendientes de la PC (poller.py)."""
    if not _print_token_ok(request):
        return JsonResponse({'error': 'unauthorized'}, status=401)
    horizon = timezone.now() - timedelta(seconds=PRINT_QUEUE_TTL_SECONDS)
    PrintJob.objects.filter(
        target=PrintJob.TARGET_PC,
        status=PrintJob.Status.PENDING, created_at__lt=horizon,
    ).update(status=PrintJob.Status.EXPIRED)
    jobs = PrintJob.objects.filter(
        target=PrintJob.TARGET_PC,
        status=PrintJob.Status.PENDING,
    ).select_related('order').order_by('created_at')
    return JsonResponse(
        [{'job_id': j.job_id, 'order_id': j.order_id} for j in jobs],
        safe=False,
    )


@csrf_exempt
@require_http_methods(['POST'])
def print_ack(request, job_id):
    """Marca un trabajo de la PC como impreso (lo llama el poller)."""
    if not _print_token_ok(request):
        return JsonResponse({'error': 'unauthorized'}, status=401)
    job = get_object_or_404(PrintJob, job_id=job_id)
    if job.status == PrintJob.Status.PENDING:
        job.status = PrintJob.Status.PRINTED
        job.printed_at = timezone.now()
        job.save(update_fields=['status', 'printed_at'])
    return JsonResponse({'success': True})


def print_ticket_json(request, pk):
    """Datos de la orden para que el poller arme el ticket térmico."""
    if not _print_token_ok(request):
        return JsonResponse({'error': 'unauthorized'}, status=401)
    order = get_object_or_404(Order, pk=pk)
    return JsonResponse(_ticket_json(order))


# ─── Cola de impresión para la tablet Android (ESC/POS desde el servidor) ───

def _claim_tablet_jobs(limit=10):
    """Expira trabajos viejos y reclama atómicamente los pendientes de tablet."""
    now = timezone.now()
    horizon = now - timedelta(seconds=PRINT_QUEUE_TTL_SECONDS)
    with transaction.atomic():
        PrintJob.objects.filter(
            target=PrintJob.TARGET_TABLET,
            status__in=[PrintJob.Status.PENDING, PrintJob.Status.PROCESSING],
            created_at__lt=horizon,
        ).update(status=PrintJob.Status.EXPIRED, error='expired')
        jobs = list(
            PrintJob.objects.select_for_update()
            .filter(target=PrintJob.TARGET_TABLET, status=PrintJob.Status.PENDING)
            .select_related('order')
            .order_by('created_at')[:limit]
        )
        for job in jobs:
            job.status = PrintJob.Status.PROCESSING
            job.claimed_at = now
            job.save(update_fields=['status', 'claimed_at'])
    return jobs


@csrf_exempt
@require_http_methods(['GET'])
def print_jobs_pending(request):
    """La tablet reclama los trabajos pendientes y recibe los bytes ESC/POS."""
    if not _print_token_ok(request):
        return JsonResponse({'error': 'unauthorized'}, status=401)
    cfg = PrinterConfig.current()
    result = []
    for job in _claim_tablet_jobs():
        try:
            data = _ticket_json(job.order)
            raw = printing.build_ticket_bytes(data, cfg)
        except Exception as e:  # noqa: BLE001
            job.status = PrintJob.Status.FAILED
            job.error = str(e)[:1000]
            job.save(update_fields=['status', 'error'])
            continue
        result.append({
            'job_id': job.job_id,
            'order_id': job.order_id,
            'filename': f'ticket_{job.order.ticket_number}.bin',
            'data_b64': base64.b64encode(raw).decode('ascii'),
        })
    return JsonResponse(result, safe=False)


@csrf_exempt
@require_http_methods(['POST'])
def print_jobs_ack(request, job_id):
    """La tablet confirma que imprimió el trabajo."""
    if not _print_token_ok(request):
        return JsonResponse({'error': 'unauthorized'}, status=401)
    job = get_object_or_404(PrintJob, job_id=job_id)
    job.status = PrintJob.Status.PRINTED
    job.printed_at = timezone.now()
    job.error = ''
    job.save(update_fields=['status', 'printed_at', 'error'])
    return JsonResponse({'success': True})


@csrf_exempt
@require_http_methods(['POST'])
def print_jobs_fail(request, job_id):
    """La tablet reporta un fallo; con ``retry`` el trabajo se reintenta."""
    if not _print_token_ok(request):
        return JsonResponse({'error': 'unauthorized'}, status=401)
    job = get_object_or_404(PrintJob, job_id=job_id)
    error = ''
    retry = False
    try:
        data = json.loads(request.body or '{}')
        error = str(data.get('error', ''))[:1000]
        retry = bool(data.get('retry', False))
    except (ValueError, TypeError):
        pass
    job.error = error
    if retry:
        job.status = PrintJob.Status.PENDING
        job.created_at = timezone.now()
        job.claimed_at = None
        job.save(update_fields=['status', 'error', 'created_at', 'claimed_at'])
    else:
        job.status = PrintJob.Status.FAILED
        job.save(update_fields=['status', 'error'])
    return JsonResponse({'success': True, 'status': job.status})


@csrf_exempt
@require_http_methods(['GET'])
def print_jobs_ping(request):
    """Prueba de conexión/token desde la tablet."""
    if not _print_token_ok(request):
        return JsonResponse({'error': 'unauthorized'}, status=401)
    cfg = PrinterConfig.current()
    return JsonResponse({
        'ok': True,
        'store': cfg.store_name if cfg else PrinterConfig.DEFAULT_STORE_NAME,
        'sucursal': cfg.sucursal_id if cfg else 1,
    })


TICKET_PRINTER_DIR = Path(settings.BASE_DIR) / 'ticket_printer'
INSTALLER_ZIP_EXCLUDES = {'.venv', '__pycache__'}


def _installer_config_ini(server_url, cfg):
    """config.ini ya lleno con los datos de la configuración de impresora."""
    lines = [
        '[lavamaster]',
        f'server = {server_url}',
        'printer = ferre',
        f'store_name = {cfg.store_name if cfg else PrinterConfig.DEFAULT_STORE_NAME}',
        f'sucursal_id = {cfg.sucursal_id if cfg else 1}',
        f'address = {cfg.address if cfg else ""}',
        f'phone = {cfg.phone if cfg else PrinterConfig.DEFAULT_PHONE}',
        'service_line = ' + (
            cfg.service_line if cfg else PrinterConfig.DEFAULT_SERVICE_LINE
        ),
        'promo_message = ' + (
            cfg.promo_message if cfg else PrinterConfig.DEFAULT_PROMO_MESSAGE
        ),
        f'token = {cfg.token if cfg else ""}',
        '',
    ]
    return '\n'.join(lines)


def _build_installer_zip(server_url):
    """Zip con el paquete del impresor, listo para descomprimir en Windows."""
    cfg = PrinterConfig.current()
    buf = io.BytesIO()
    root = 'impresor-ticket'
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(TICKET_PRINTER_DIR.rglob('*')):
            if path.is_dir():
                continue
            parts = set(path.relative_to(TICKET_PRINTER_DIR).parts)
            if parts & INSTALLER_ZIP_EXCLUDES:
                continue
            if path.name == 'config.ini' or path.suffix == '.log':
                continue
            if path.name == 'config.ini.example':
                text = re.sub(
                    r'(?m)^server = .*',
                    f'server = {server_url}',
                    path.read_text(encoding='utf-8'),
                )
                zf.writestr(f'{root}/config.ini.example', text)
                continue
            zf.write(path, f'{root}/{path.name}')
        zf.writestr(f'{root}/config.ini', _installer_config_ini(server_url, cfg))
    return buf.getvalue()


APK_PATH = Path(settings.BASE_DIR) / 'static' / 'apk' / 'lavamaster-impresora.apk'
POS_APK_PATH = Path(settings.BASE_DIR) / 'static' / 'apk' / 'lavamaster-pos.apk'


@login_required
@require_http_methods(['GET'])
def pos_printer_docs(request):
    cfg = PrinterConfig.current()
    return render(request, 'pos/printer_docs.html', {
        'active_page': 'docs',
        'server_url': f'{request.scheme}://{request.get_host()}',
        'printer_config': cfg,
        'apk_available': APK_PATH.exists(),
    })


@login_required
@require_http_methods(['GET'])
def pos_printer_download(request):
    server_url = f'{request.scheme}://{request.get_host()}'
    response = HttpResponse(
        _build_installer_zip(server_url), content_type='application/zip'
    )
    response['Content-Disposition'] = 'attachment; filename="impresor-ticket.zip"'
    return response


@login_required
@require_http_methods(['GET'])
def pos_printer_apk(request):
    if not APK_PATH.exists():
        return JsonResponse({'error': 'APK no disponible'}, status=404)
    response = HttpResponse(
        APK_PATH.read_bytes(),
        content_type='application/vnd.android.package-archive',
    )
    response['Content-Disposition'] = 'attachment; filename="lavamaster-impresora.apk"'
    return response


@login_required
@require_http_methods(['GET'])
def pos_app_apk(request):
    if not POS_APK_PATH.exists():
        return JsonResponse({'error': 'APK no disponible'}, status=404)
    response = HttpResponse(
        POS_APK_PATH.read_bytes(),
        content_type='application/vnd.android.package-archive',
    )
    response['Content-Disposition'] = 'attachment; filename="lavamaster-pos.apk"'
    return response
