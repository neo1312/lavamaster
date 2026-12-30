from decimal import Decimal, InvalidOperation
from datetime import date
from pathlib import Path

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from accounts.models import User
from customers.models import Customer
from erp.models import SystemSetting
from pricing.models import Promo, ServiceCategory, ServiceType


def _parse_decimal(raw, min_value=None):
    raw = str(raw or '').strip().replace(',', '.')
    if not raw:
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    if min_value is not None and value < min_value:
        return None
    return value

MODULES = [
    {
        'title': 'POS',
        'emoji': '🛒',
        'sub': 'Cobrar y recibir órdenes',
        'url': 'pos_home',
        'cls': 'm-pos',
    },
    {
        'title': 'Órdenes',
        'emoji': '📋',
        'sub': 'Seguimiento y filtros',
        'url': 'pos_orders_list',
        'cls': 'm-orders',
    },
    {
        'title': 'Recepcionistas',
        'emoji': '👥',
        'sub': 'Usuarios del mostrador',
        'url': 'erp_receptionists',
        'cls': 'm-users',
    },
    {
        'title': 'Tarifas',
        'emoji': '💲',
        'sub': 'Tipos de servicio y precio/kg',
        'url': 'erp_service_types',
        'cls': 'm-pricing',
    },
    {
        'title': 'Clientes',
        'emoji': '📇',
        'sub': 'Directorio de clientes',
        'url': 'erp_customers',
        'cls': 'm-customers',
    },
    {
        'title': 'Promociones',
        'emoji': '🏷️',
        'sub': 'Descuentos y promos',
        'url': 'erp_promos',
        'cls': 'm-promos',
    },
]

RESOURCE_MODULES = [
    {
        'title': 'Impresora',
        'emoji': '🖨️',
        'sub': 'Instalar impresor térmico',
        'url': 'pos_printer_docs',
        'cls': 'm-printer',
    },
    {
        'title': 'App Impresora',
        'emoji': '📲',
        'sub': 'Descargar Lavamaster Impresora (APK)',
        'url': 'pos_printer_apk',
        'cls': 'm-printer',
    },
    {
        'title': 'App POS',
        'emoji': '📺',
        'sub': 'Descargar Lavamaster POS (kiosco)',
        'url': 'pos_app_apk',
        'cls': 'm-pos',
    },
    {
        'title': 'Django Admin',
        'emoji': '⚙️',
        'sub': 'Administración del sistema',
        'url': 'admin:index',
        'cls': 'm-admin',
    },
    {
        'title': 'API',
        'emoji': '🔌',
        'sub': 'Endpoints del sistema',
        'href': '/api/service-types/',
        'target': '_blank',
        'cls': 'm-api',
    },
]


@login_required
def home(request):
    if request.user.is_superuser or request.user.role == User.Role.ADMIN:
        return redirect('dashboard')
    return redirect('pos_home')


@login_required
def dashboard(request):
    if not (request.user.is_superuser or request.user.role == User.Role.ADMIN):
        return redirect('pos_home')
    return render(request, 'erp/dashboard.html', {
        'modules': MODULES,
        'resource_modules': RESOURCE_MODULES,
        'receptionists_count': User.objects.filter(role=User.Role.CASHIER).count(),
        'customers_count': Customer.objects.count(),
        'service_types_count': ServiceType.objects.count(),
        'active_page': 'dashboard',
    })


@login_required
@require_http_methods(['GET', 'POST'])
def receptionists(request):
    if not (request.user.is_superuser or request.user.role == User.Role.ADMIN):
        return redirect('pos_home')

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'create':
            username = request.POST.get('username', '').strip()
            full_name = request.POST.get('full_name', '').strip()
            password = request.POST.get('password', '')
            if not username or not password:
                messages.error(request, 'Usuario y contraseña son obligatorios.')
            elif User.objects.filter(username=username).exists():
                messages.error(request, 'Ese usuario ya existe.')
            else:
                User.objects.create_user(
                    username=username, password=password,
                    first_name=full_name, role=User.Role.CASHIER,
                )
                messages.success(request, f'Recepcionista {username} creado 🎉')
        elif action == 'toggle':
            user = get_object_or_404(User, pk=request.POST.get('user_id'))
            user.is_active = not user.is_active
            user.save()
            messages.success(
                request,
                f'{user.username} {"activado" if user.is_active else "desactivado"}.',
            )
        elif action == 'reset_password':
            user = get_object_or_404(User, pk=request.POST.get('user_id'))
            new_password = request.POST.get('password', '')
            if not new_password:
                messages.error(request, 'Ingresa una nueva contraseña.')
            else:
                user.set_password(new_password)
                user.save()
                messages.success(request, f'Contraseña de {user.username} actualizada.')
        elif action == 'edit':
            user = get_object_or_404(User, pk=request.POST.get('user_id'))
            user.first_name = request.POST.get('full_name', '').strip()
            user.save()
            messages.success(request, 'Cambios guardados.')
        return redirect('erp_receptionists')

    return render(request, 'erp/receptionists.html', {
        'receptionists': User.objects.filter(role=User.Role.CASHIER).order_by('username'),
        'active_page': 'erp',
    })


@login_required
@require_http_methods(['GET', 'POST'])
def service_types(request):
    if not (request.user.is_superuser or request.user.role == User.Role.ADMIN):
        return redirect('pos_home')

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'create':
            name = request.POST.get('name', '').strip()
            unit = request.POST.get('unit', 'kg')
            rate = _parse_decimal(request.POST.get('rate_per_kg'), min_value=Decimal('0.01'))
            days_raw = request.POST.get('estimated_days', '1').strip()
            try:
                days_int = int(days_raw)
            except ValueError:
                days_int = None
            if not name or rate is None or days_int is None or unit not in ('kg', 'piece'):
                messages.error(request, 'Revisa los datos: nombre, tarifa y días son obligatorios.')
            else:
                category = None
                category_id = request.POST.get('category', '') or None
                if category_id:
                    category = ServiceCategory.objects.filter(pk=category_id).first()
                new_category = request.POST.get('new_category_name', '').strip()
                if new_category:
                    category, _ = ServiceCategory.objects.get_or_create(
                        name__iexact=new_category,
                        defaults={'name': new_category, 'emoji': request.POST.get('new_category_emoji', '').strip()},
                    )
                ServiceType.objects.create(
                    name=name, category=category, unit=unit,
                    min_weight_kg=(
                        _parse_decimal(request.POST.get('min_weight_kg'))
                        if unit == 'kg' else None
                    ),
                    max_weight_kg=(
                        _parse_decimal(request.POST.get('max_weight_kg'))
                        if unit == 'kg' else None
                    ),
                    rate_per_kg=rate, estimated_days=days_int,
                )
                messages.success(request, f'Tarifa {name} creada 💲')
        elif action == 'update':
            st = get_object_or_404(ServiceType, pk=request.POST.get('id'))
            st.name = request.POST.get('name', st.name).strip()
            unit = request.POST.get('unit', st.unit)
            if unit in ('kg', 'piece'):
                st.unit = unit
            category_id = request.POST.get('category', '') or None
            st.category = (
                ServiceCategory.objects.filter(pk=category_id).first()
                if category_id else None
            )
            rate = _parse_decimal(request.POST.get('rate_per_kg'), min_value=Decimal('0.01'))
            if rate is not None:
                st.rate_per_kg = rate
            days_raw = request.POST.get('estimated_days', '').strip()
            if days_raw.isdigit() and int(days_raw) > 0:
                st.estimated_days = int(days_raw)
            if st.unit == 'kg':
                st.min_weight_kg = _parse_decimal(request.POST.get('min_weight_kg'))
                st.max_weight_kg = _parse_decimal(request.POST.get('max_weight_kg'))
            else:
                st.min_weight_kg = None
                st.max_weight_kg = None
            st.active = 'active' in request.POST
            st.save()
            messages.success(request, 'Tarifa actualizada.')
        elif action == 'delete':
            st = get_object_or_404(ServiceType, pk=request.POST.get('id'))
            try:
                st.delete()
                messages.success(request, 'Tarifa eliminada.')
            except ProtectedError:
                messages.error(
                    request,
                    f"No se puede eliminar «{st.name}»: se usa en órdenes. Desactívala en su lugar.",
                )
        elif action == 'category_create':
            name = request.POST.get('name', '').strip()
            if not name:
                messages.error(request, 'El nombre de la categoría es obligatorio.')
            elif ServiceCategory.objects.filter(name__iexact=name).exists():
                messages.error(request, 'Ya existe una categoría con ese nombre.')
            else:
                ServiceCategory.objects.create(
                    name=name, emoji=request.POST.get('emoji', '').strip(),
                )
                messages.success(request, f'Categoría {name} creada 🏷️')
        elif action == 'category_update':
            cat = get_object_or_404(ServiceCategory, pk=request.POST.get('id'))
            name = request.POST.get('name', '').strip()
            if name:
                cat.name = name
            cat.emoji = request.POST.get('emoji', '').strip()
            cat.save()
            messages.success(request, 'Categoría actualizada.')
        elif action == 'category_delete':
            cat = get_object_or_404(ServiceCategory, pk=request.POST.get('id'))
            cat.delete()
            messages.success(
                request, 'Categoría eliminada (sus tarifas quedan sin categoría).'
            )
        return redirect('erp_service_types')

    categories = []
    for cat in ServiceCategory.objects.order_by('sort_order', 'name'):
        categories.append((
            cat,
            ServiceType.objects.filter(category=cat).order_by('sort_order', 'name'),
        ))
    uncategorized = ServiceType.objects.filter(
        category__isnull=True
    ).order_by('sort_order', 'name')

    return render(request, 'erp/service_types.html', {
        'categories': categories,
        'uncategorized': uncategorized,
        'category_list': ServiceCategory.objects.order_by('sort_order', 'name'),
        'active_page': 'erp',
    })


@login_required
@require_http_methods(['GET', 'POST'])
def customers(request):
    if not (request.user.is_superuser or request.user.role == User.Role.ADMIN):
        return redirect('pos_home')

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'create':
            name = request.POST.get('name', '').strip()
            if not name:
                messages.error(request, 'El nombre es obligatorio.')
            else:
                Customer.objects.create(
                    name=name,
                    phone=request.POST.get('phone', '').strip(),
                    email=request.POST.get('email', '').strip(),
                    rfc=request.POST.get('rfc', '').strip(),
                )
                messages.success(request, f'Cliente {name} creado 📇')
        elif action == 'update':
            customer = get_object_or_404(Customer, pk=request.POST.get('id'))
            customer.name = request.POST.get('name', customer.name).strip()
            customer.phone = request.POST.get('phone', customer.phone).strip()
            customer.email = request.POST.get('email', customer.email).strip()
            customer.rfc = request.POST.get('rfc', customer.rfc).strip()
            customer.blacklisted = 'blacklisted' in request.POST
            customer.save()
            messages.success(request, 'Cliente actualizado.')
        elif action == 'delete':
            customer = get_object_or_404(Customer, pk=request.POST.get('id'))
            customer.delete()
            messages.success(request, 'Cliente eliminado.')
        return redirect('erp_customers')

    query = request.GET.get('q', '').strip()
    customers_qs = Customer.objects.order_by('name')
    if query:
        customers_qs = customers_qs.filter(
            name__icontains=query
        ) | customers_qs.filter(phone__icontains=query)

    return render(request, 'erp/customers.html', {
        'customers': customers_qs,
        'query': query,
        'active_page': 'erp',
    })


def _validate_sucursal_id(raw, exclude_pk=None):
    from pos.models import PrinterConfig

    raw = str(raw or '').strip()
    if not raw.isdigit() or int(raw) < 1:
        return None, 'El número de sucursal debe ser un entero positivo.'
    value = int(raw)
    qs = PrinterConfig.objects.filter(sucursal_id=value)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    if qs.exists():
        return None, 'Ese número de sucursal ya está en uso.'
    return value, None


DELIVERY_SETTINGS_KEYS = ('delivery_urgent_days', 'delivery_soon_days')
APK_PATH = Path(settings.BASE_DIR) / 'static' / 'apk' / 'lavamaster-impresora.apk'
POS_APK_PATH = Path(settings.BASE_DIR) / 'static' / 'apk' / 'lavamaster-pos.apk'


def _settings_context(request):
    from pos.device import effective_device_mode
    from pos.models import PrinterConfig
    threshold_rows = {
        s.key: s for s in SystemSetting.objects.filter(key__in=DELIVERY_SETTINGS_KEYS)
    }
    cfg = PrinterConfig.current()
    return {
        'urgent_days': threshold_rows.get('delivery_urgent_days').value if threshold_rows.get('delivery_urgent_days') else '1',
        'soon_days': threshold_rows.get('delivery_soon_days').value if threshold_rows.get('delivery_soon_days') else '3',
        'printer_config': cfg,
        'next_sucursal_id': cfg.sucursal_id if cfg else PrinterConfig.next_sucursal_id(),
        'printer_ready': request.GET.get('printer') == 'ready',
        'server_url': f'{request.scheme}://{request.get_host()}',
        'device_mode': effective_device_mode(request),
        'apk_available': APK_PATH.exists(),
        'pos_apk_available': POS_APK_PATH.exists(),
        'wizard_defaults': {
            'store_name': PrinterConfig.DEFAULT_STORE_NAME,
            'address': '',
            'phone': PrinterConfig.DEFAULT_PHONE,
            'service_line': PrinterConfig.DEFAULT_SERVICE_LINE,
            'promo_message': PrinterConfig.DEFAULT_PROMO_MESSAGE,
        },
        'active_page': 'erp',
    }


@login_required
@require_http_methods(['GET', 'POST'])
def settings_page(request):
    from pos.models import PrinterConfig

    if not (request.user.is_superuser or request.user.role == User.Role.ADMIN):
        return redirect('pos_home')

    cfg = PrinterConfig.current()

    if request.method == 'POST':
        action = request.POST.get('action', '')

        if action == 'device_mode':
            mode = request.POST.get('device_mode', '')
            if mode not in ('pc', 'tablet'):
                messages.error(request, 'Selecciona Escritorio o Touch.')
                return redirect('erp_settings')
            SystemSetting.objects.update_or_create(
                key='device_mode',
                defaults={
                    'value': mode,
                    'label': 'Modo del dispositivo',
                    'hint': 'Interfaz y destino de impresión por defecto',
                },
            )
            messages.success(request, 'Modo del dispositivo guardado 📱')
            return redirect('erp_settings')

        if action == 'printer_create':
            if cfg:
                messages.error(request, 'La impresora ya está configurada.')
                return redirect('erp_settings')
            target = request.POST.get('target', PrinterConfig.TARGET_PC)
            if target not in dict(PrinterConfig.TARGETS):
                target = PrinterConfig.TARGET_PC
            PrinterConfig.objects.create(
                target=target,
                store_name=PrinterConfig.DEFAULT_STORE_NAME,
                phone=PrinterConfig.DEFAULT_PHONE,
                service_line=PrinterConfig.DEFAULT_SERVICE_LINE,
                promo_message=PrinterConfig.DEFAULT_PROMO_MESSAGE,
            )
            messages.success(request, 'Impresora configurada ✅')
            return redirect(f"{reverse('erp_settings')}?printer=ready")

        if action == 'printer_update':
            branch_raw = request.POST.get('sucursal_id', '').strip()
            if not cfg:
                target = request.POST.get('target', PrinterConfig.TARGET_PC)
                if target not in dict(PrinterConfig.TARGETS):
                    target = PrinterConfig.TARGET_PC
                branch = PrinterConfig.next_sucursal_id()
                if branch_raw:
                    branch, error = _validate_sucursal_id(branch_raw)
                    if error:
                        messages.error(request, error)
                        return redirect('erp_settings')
                PrinterConfig.objects.create(
                    target=target,
                    sucursal_id=branch,
                    store_name=request.POST.get('store_name', '').strip() or PrinterConfig.DEFAULT_STORE_NAME,
                    address=request.POST.get('address', '').strip(),
                    phone=request.POST.get('phone', '').strip(),
                    service_line=request.POST.get('service_line', '').strip(),
                    promo_message=request.POST.get('promo_message', '').strip(),
                )
                messages.success(request, 'Impresora configurada ✅')
                return redirect(f"{reverse('erp_settings')}?printer=ready")

            branch = cfg.sucursal_id
            if branch_raw:
                branch, error = _validate_sucursal_id(branch_raw, exclude_pk=cfg.pk)
                if error:
                    messages.error(request, error)
                    return redirect('erp_settings')
            cfg.sucursal_id = branch
            cfg.store_name = request.POST.get('store_name', '').strip() or PrinterConfig.DEFAULT_STORE_NAME
            cfg.address = request.POST.get('address', '').strip()
            cfg.phone = request.POST.get('phone', '').strip()
            cfg.service_line = request.POST.get('service_line', '').strip()
            cfg.promo_message = request.POST.get('promo_message', '').strip()
            cfg.save()
            messages.success(request, 'Configuración de impresora guardada 🖨️')
            return redirect('erp_settings')

        # Intervalos de entrega (comportamiento original).
        values = {}
        for key in DELIVERY_SETTINGS_KEYS:
            raw = request.POST.get(key, '').strip()
            if not raw.isdigit() or int(raw) < 1:
                messages.error(request, 'Los intervalos deben ser números enteros mayores a cero.')
                return redirect('erp_settings')
            values[key] = str(int(raw))
        for key, value in values.items():
            row = SystemSetting.objects.filter(key=key).first()
            SystemSetting.objects.update_or_create(
                key=key,
                defaults={
                    'value': value,
                    'label': row.label if row else key,
                    'hint': row.hint if row else '',
                },
            )
        messages.success(request, 'Intervalos de entrega guardados ⚙️')
        return redirect('erp_settings')

    return render(request, 'erp/settings.html', _settings_context(request))


@login_required
@require_http_methods(['GET', 'POST'])
def store_info(request):
    from pos.models import PrinterConfig

    is_admin = request.user.is_superuser or request.user.role == User.Role.ADMIN
    cfg = PrinterConfig.current()

    if request.method == 'POST':
        if not is_admin:
            return redirect('pos_home')

        store_name = request.POST.get('store_name', '').strip() or PrinterConfig.DEFAULT_STORE_NAME
        if cfg:
            branch, error = _validate_sucursal_id(request.POST.get('sucursal_id'), exclude_pk=cfg.pk)
        else:
            branch_raw = request.POST.get('sucursal_id', '').strip()
            if branch_raw:
                branch, error = _validate_sucursal_id(branch_raw)
            else:
                branch, error = PrinterConfig.next_sucursal_id(), None
        if error:
            messages.error(request, error)
            return redirect('store_info')

        values = {
            'store_name': store_name,
            'sucursal_id': branch,
            'address': request.POST.get('address', '').strip(),
            'phone': request.POST.get('phone', '').strip(),
        }
        if cfg:
            for key, value in values.items():
                setattr(cfg, key, value)
            cfg.save()
        else:
            PrinterConfig.objects.create(
                target=PrinterConfig.TARGET_PC,
                service_line=PrinterConfig.DEFAULT_SERVICE_LINE,
                promo_message=PrinterConfig.DEFAULT_PROMO_MESSAGE,
                **values,
            )
        messages.success(request, 'Datos de la tienda guardados 🏪')
        return redirect('store_info')

    if cfg:
        values = {
            'store_name': cfg.store_name,
            'sucursal_id': cfg.sucursal_id,
            'address': cfg.address,
            'phone': cfg.phone,
        }
    else:
        values = {
            'store_name': PrinterConfig.DEFAULT_STORE_NAME,
            'sucursal_id': PrinterConfig.next_sucursal_id(),
            'address': '',
            'phone': PrinterConfig.DEFAULT_PHONE,
        }
    return render(request, 'erp/store_info.html', {
        'printer_config': cfg,
        'store_values': values,
        'is_admin': is_admin,
    })


@login_required
@require_http_methods(['GET', 'POST'])
def ticket_settings(request):
    from pos.models import PrinterConfig

    is_admin = request.user.is_superuser or request.user.role == User.Role.ADMIN
    cfg = PrinterConfig.current()

    if request.method == 'POST':
        if not is_admin:
            return redirect('pos_home')

        service_line = request.POST.get('service_line', '').strip()
        promo_message = request.POST.get('promo_message', '').strip()
        if cfg:
            cfg.service_line = service_line
            cfg.promo_message = promo_message
            cfg.save()
        else:
            PrinterConfig.objects.create(
                target=PrinterConfig.TARGET_PC,
                store_name=PrinterConfig.DEFAULT_STORE_NAME,
                phone=PrinterConfig.DEFAULT_PHONE,
                service_line=service_line,
                promo_message=promo_message,
            )
        messages.success(request, 'Datos del ticket guardados 🧾')
        return redirect('ticket_settings')

    if cfg:
        values = {
            'service_line': cfg.service_line,
            'promo_message': cfg.promo_message,
        }
    else:
        values = {
            'service_line': PrinterConfig.DEFAULT_SERVICE_LINE,
            'promo_message': PrinterConfig.DEFAULT_PROMO_MESSAGE,
        }
    return render(request, 'erp/ticket_settings.html', {
        'printer_config': cfg,
        'ticket_values': values,
        'is_admin': is_admin,
    })


PROMO_TYPES = ('percent', 'money', 'weight')


@login_required
@require_http_methods(['GET', 'POST'])
def promos(request):
    if not (request.user.is_superuser or request.user.role == User.Role.ADMIN):
        return redirect('pos_home')

    if request.method == 'POST':
        action = request.POST.get('action')
        if action in ('create', 'update'):
            name = request.POST.get('name', '').strip()
            promo_type = request.POST.get('promo_type', 'percent')
            value = _parse_decimal(request.POST.get('value'))
            code = (request.POST.get('code', '').strip()) or None
            apply_to_all = 'apply_to_all' in request.POST
            active = 'active' in request.POST
            valid_from = request.POST.get('valid_from', '').strip() or None
            valid_until = request.POST.get('valid_until', '').strip() or None

            errors = []
            if not name:
                errors.append('El nombre es obligatorio.')
            if promo_type not in PROMO_TYPES:
                errors.append('Tipo de promoción inválido.')
            if value is None or value <= 0:
                errors.append('El valor debe ser mayor a cero.')
            elif promo_type == 'percent' and value > 100:
                errors.append('El porcentaje no puede pasar de 100.')

            try:
                vf = date.fromisoformat(valid_from) if valid_from else None
            except ValueError:
                errors.append('Fecha de inicio inválida.')
                vf = None
            try:
                vu = date.fromisoformat(valid_until) if valid_until else None
            except ValueError:
                errors.append('Fecha de fin inválida.')
                vu = None
            if vf and vu and vf > vu:
                errors.append('La fecha de inicio no puede ser posterior a la de fin.')

            service_ids = request.POST.getlist('services')
            if not apply_to_all and not service_ids:
                errors.append('Selecciona al menos un servicio o marca «aplicar a todos».')

            if errors:
                for err in errors:
                    messages.error(request, err)
                return redirect('erp_promos')

            value = value.quantize(Decimal('0.01'))
            if action == 'create':
                promo = Promo.objects.create(
                    name=name, code=code, promo_type=promo_type, value=value,
                    apply_to_all=apply_to_all, valid_from=vf, valid_until=vu,
                    active=active,
                )
            else:
                promo = get_object_or_404(Promo, pk=request.POST.get('id'))
                promo.name = name
                promo.code = code
                promo.promo_type = promo_type
                promo.value = value
                promo.apply_to_all = apply_to_all
                promo.valid_from = vf
                promo.valid_until = vu
                promo.active = active
                promo.save()
            if apply_to_all:
                promo.services.clear()
            else:
                promo.services.set(service_ids)
            messages.success(request, f'Promoción «{name}» guardada 🏷️')
        elif action == 'delete':
            promo = get_object_or_404(Promo, pk=request.POST.get('id'))
            promo.delete()
            messages.success(request, 'Promoción eliminada.')
        return redirect('erp_promos')

    return render(request, 'erp/promos.html', {
        'promos': Promo.objects.prefetch_related('services')
        .order_by('-active', 'name'),
        'services': ServiceType.objects.filter(active=True)
        .order_by('sort_order', 'name'),
        'promo_types': Promo.Type.choices,
        'active_page': 'erp',
    })
