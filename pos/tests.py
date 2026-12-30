from decimal import Decimal
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from pricing.models import ServiceCategory, ServiceType


class PosCreateOrderTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'admin', 'admin@test.local', 'pass', role=User.Role.ADMIN
        )
        self.client.force_login(self.admin)

        self.cat = ServiceCategory.objects.create(name='Lavado general', emoji='🧺')
        self.t1 = ServiceType.objects.create(
            name='Lavado general', category=self.cat, unit='kg',
            min_weight_kg='0.50', max_weight_kg='5.00', rate_per_kg='25.00',
        )
        self.t2 = ServiceType.objects.create(
            name='Lavado general', category=self.cat, unit='kg',
            min_weight_kg='5.00', max_weight_kg='10.00', rate_per_kg='22.00',
        )
        self.camisa = ServiceType.objects.create(
            name='Camisa', unit='piece', rate_per_kg='25.00'
        )

    def test_create_order_with_piece_and_tier_lines(self):
        response = self.client.post('/pos/', {
            'customer_name': 'Carlos Ruiz',
            'service_type': [str(self.camisa.pk), str(self.t1.pk)],
            'weight': ['3', '7.5'],
            'payment_amount': '0.00',
            'payment_method': 'cash',
        })
        self.assertEqual(response.status_code, 302)

        from orders.models import Order, OrderLine
        order = Order.objects.latest('id')
        lines = {l.service_type_id: l for l in order.lines.all()}
        self.assertEqual(lines[self.camisa.pk].unit, 'piece')
        self.assertEqual(lines[self.camisa.pk].quantity, 3)
        self.assertEqual(lines[self.t2.pk].unit, 'kg')
        self.assertEqual(lines[self.t2.pk].weight_kg, Decimal('7.50'))
        self.assertEqual(lines[self.t2.pk].rate_per_kg, Decimal('22.00'))
        self.assertEqual(order.total_weight_kg, Decimal('7.50'))
        self.assertEqual(order.subtotal, Decimal('240.00'))

    def test_invalid_quantity_ignored(self):
        from orders.models import Order
        self.client.post('/pos/', {
            'customer_name': 'Carlos Ruiz',
            'service_type': [str(self.camisa.pk)],
            'weight': ['2.5'],
            'payment_amount': '0.00',
            'payment_method': 'cash',
        })
        self.assertFalse(Order.objects.exists())

    def test_pos_home_groups_tier_services(self):
        response = self.client.get('/pos/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<option value="1">Lavado general</option>')
        self.assertContains(response, 'Camisa · $25.00/pieza')
        self.assertNotContains(response, 'Lavado general 0.50–5.00 kg')
        self.assertNotContains(response, 'desde $')

    def test_tier_map_covers_rep_and_bands(self):
        from pos.views import _build_service_options
        data = _build_service_options()
        for pk, bands in data['tier_map'].items():
            self.assertIn(int(pk), {b['pk'] for b in bands})
            self.assertGreaterEqual(len(bands), 2)

    def test_orders_list_page(self):
        from orders.models import Order, OrderLine
        self.client.post('/pos/', {
            'customer_name': 'Lista Test',
            'service_type': [str(self.camisa.pk)],
            'weight': ['2'],
            'payment_amount': '0.00', 'payment_method': 'cash',
        })
        response = self.client.get('/pos/orders/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Órdenes')
        self.assertContains(response, 'Lista Test')
        self.assertContains(response, 'Todos')
        OrderLine.objects.filter(order__customer__name='Lista Test').delete()
        Order.objects.filter(customer__name='Lista Test').delete()

    def test_orders_list_visible_for_cashier(self):
        cashier = User.objects.create_user(
            'caja2', password='pass', role=User.Role.CASHIER
        )
        self.client.force_login(cashier)
        self.assertEqual(self.client.get('/pos/orders/').status_code, 200)

    def test_pos_home_has_no_orders_table(self):
        response = self.client.get('/pos/')
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Órdenes</h2>')
        self.assertNotContains(response, 'date=today')


class PosPrinterDocsTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'admin', 'admin@test.local', 'pass', role=User.Role.ADMIN
        )
        self.client.force_login(self.admin)

    def test_docs_page_shows_install_guide(self):
        response = self.client.get('/pos/docs/impresora/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Instalar impresora de tickets')
        self.assertContains(response, 'setup.bat')
        self.assertContains(response, 'config.ini')

    def test_docs_page_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.get('/pos/docs/impresora/').status_code, 302)

    def test_docs_page_has_tablet_section(self):
        response = self.client.get('/pos/docs/impresora/')
        self.assertContains(response, 'Lavamaster Impresora')
        self.assertContains(response, 'Tablet Android')

    def test_apk_download_served(self):
        response = self.client.get('/pos/docs/impresora/apk/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['Content-Type'],
            'application/vnd.android.package-archive',
        )
        self.assertGreater(len(response.content), 1000)

    def test_download_zip_contains_package_and_prefills_server(self):
        import zipfile
        from io import BytesIO

        response = self.client.get('/pos/docs/impresora/descargar/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/zip')
        self.assertEqual(
            response['Content-Disposition'], 'attachment; filename="impresor-ticket.zip"'
        )

        with zipfile.ZipFile(BytesIO(response.content)) as zf:
            names = zf.namelist()
            for expected in ('poller.py', 'setup.bat', 'requirements.txt', 'README.md'):
                self.assertIn(f'impresor-ticket/{expected}', names)
            self.assertIn('impresor-ticket/config.ini.example', names)
            self.assertIn('impresor-ticket/config.ini', names)

            example = zf.read('impresor-ticket/config.ini.example').decode()
            config = zf.read('impresor-ticket/config.ini').decode()
        self.assertIn('server = http://testserver', example)
        self.assertIn('server = http://testserver', config)

    def test_download_requires_login(self):
        self.client.logout()
        self.assertEqual(
            self.client.get('/pos/docs/impresora/descargar/').status_code, 302
        )


class PrintQueueTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'admin', 'admin@test.local', 'pass', role=User.Role.ADMIN
        )
        self.client.force_login(self.admin)

        self.cat = ServiceCategory.objects.create(name='Lavado general', emoji='🧺')
        self.t1 = ServiceType.objects.create(
            name='Lavado general', category=self.cat, unit='kg',
            min_weight_kg='0.50', max_weight_kg='5.00', rate_per_kg='25.00',
        )
        self.client.post('/pos/', {
            'customer_name': 'María López',
            'service_type': [str(self.t1.pk)],
            'weight': ['2'],
            'payment_amount': '0.00',
            'payment_method': 'cash',
        })
        from orders.models import Order
        self.order = Order.objects.latest('id')

    def _queue(self):
        return self.client.post(
            '/pos/print/queue/',
            data='{"number": "%d"}' % self.order.number,
            content_type='application/json',
        )

    def test_queue_creates_pending_job(self):
        from orders.models import PrintJob
        response = self._queue()
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['success'])
        self.assertTrue(data['job_id'].startswith('print_'))
        job = PrintJob.objects.get(job_id=data['job_id'])
        self.assertEqual(job.order, self.order)
        self.assertEqual(job.status, PrintJob.Status.PENDING)

    def test_queue_requires_login(self):
        self.client.logout()
        response = self.client.post(
            '/pos/print/queue/', data='{"number": "1"}',
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 302)

    def test_queue_unknown_order_404(self):
        response = self.client.post(
            '/pos/print/queue/', data='{"number": "999999"}',
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 404)

    def test_queue_accepts_localized_four_digit_ticket_from_button(self):
        import json
        import re
        from orders.models import PrintJob

        self.order.number = 1000
        self.order.save(update_fields=['number'])
        page = self.client.get('/pos/orders/%d/' % self.order.pk)
        self.assertEqual(page.status_code, 200)
        match = re.search(
            r'data-ticket-number="([^"]+)"', page.content.decode()
        )
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), '1000')
        response = self.client.post(
            '/pos/print/queue/',
            data=json.dumps({'number': match.group(1)}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['success'])
        self.assertTrue(
            PrintJob.objects.filter(order=self.order).exists()
        )

    def test_queue_rejects_non_numeric_number(self):
        response = self.client.post(
            '/pos/print/queue/', data='{"number": "1,000"}',
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 400)

    def test_pending_lists_jobs(self):
        from orders.models import PrintJob
        job = PrintJob.new_job(self.order)
        response = self.client.get('/pos/print/pending/')
        self.assertEqual(response.status_code, 200)
        jobs = response.json()
        self.assertEqual([j['job_id'] for j in jobs], [job.job_id])
        self.assertEqual(jobs[0]['order_id'], self.order.pk)

    def test_pending_expires_old_jobs(self):
        from orders.models import PrintJob
        job = PrintJob.new_job(self.order)
        job.created_at = timezone.now() - timedelta(seconds=700)
        job.save(update_fields=['created_at'])
        response = self.client.get('/pos/print/pending/')
        self.assertEqual(response.json(), [])
        job.refresh_from_db()
        self.assertEqual(job.status, PrintJob.Status.EXPIRED)

    def test_ack_marks_printed(self):
        from orders.models import PrintJob
        job = PrintJob.new_job(self.order)
        response = self.client.post('/pos/print/ack/%s/' % job.job_id)
        self.assertEqual(response.status_code, 200)
        job.refresh_from_db()
        self.assertEqual(job.status, PrintJob.Status.PRINTED)
        self.assertIsNotNone(job.printed_at)
        self.assertEqual(self.client.get('/pos/print/pending/').json(), [])

    def test_ticket_json_has_layout_data(self):
        response = self.client.get(
            '/pos/print/ticket/%d/json/' % self.order.pk
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['ticket_number'], self.order.ticket_number)
        self.assertEqual(data['customer'], 'María López')
        self.assertEqual(len(data['lines']), 1)
        self.assertEqual(data['lines'][0]['service'], 'Lavado general')
        self.assertEqual(data['subtotal'], 50.0)
        self.assertIn('balance_due', data)
        self.assertIn('payments', data)


class PosDeliveryFlowTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'admin3', 'admin3@test.local', 'pass', role=User.Role.ADMIN
        )
        self.client.force_login(self.admin)
        self.camisa = ServiceType.objects.create(
            name='Camisa', unit='piece', rate_per_kg='25.00'
        )

    def _create(self, name, phone='', delivery=None):
        data = {
            'customer_name': name,
            'customer_phone': phone,
            'service_type': [str(self.camisa.pk)],
            'weight': ['2'],
            'payment_amount': '0.00',
            'payment_method': 'cash',
        }
        if delivery:
            data['delivery_date'] = delivery
        return self.client.post('/pos/', data)

    def test_default_delivery_skips_sunday(self):
        from pos.views import default_delivery_date
        today = timezone.localdate()
        result = default_delivery_date()
        self.assertEqual(result.weekday() != 6, True)
        self.assertIn((result - today).days, (2, 3))

    def test_create_order_with_delivery_date(self):
        from orders.models import Order
        today = timezone.localdate()
        delivery = today + timedelta(days=5)
        response = self._create('Ent Carlos', delivery=delivery.isoformat())
        self.assertEqual(response.status_code, 302)
        order = Order.objects.latest('id')
        self.assertEqual(order.promised_at, delivery)

    def test_duplicate_customer_auto_linked(self):
        from customers.models import Customer
        from orders.models import Order
        self._create('Juan Duplicado', phone='5550001111')
        self.assertEqual(Customer.objects.count(), 1)
        self._create('Juan Duplicado', phone='5550001111')
        self.assertEqual(Customer.objects.count(), 1)
        customer = Customer.objects.get(name='Juan Duplicado')
        self.assertEqual(customer.orders.count(), 2)
        self.assertEqual(Order.objects.count(), 2)

    def test_orders_list_delivery_filters(self):
        today = timezone.localdate()
        self._create('Entrega Hoy', delivery=today.isoformat())
        self._create('Entrega Manana', delivery=(today + timedelta(days=1)).isoformat())
        self._create('Entrega Futura', delivery=(today + timedelta(days=6)).isoformat())
        self.client.get('/pos/orders/?date=all')  # consume mensajes

        response = self.client.get('/pos/orders/?delivery=today&date=all')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '000001')
        self.assertNotContains(response, '000002')
        self.assertNotContains(response, '000003')

        response = self.client.get('/pos/orders/?delivery=3days&date=all')
        self.assertContains(response, '000001')
        self.assertContains(response, '000002')
        self.assertNotContains(response, '000003')

    def test_delivery_level_intervals(self):
        from pos.views import delivery_level
        self.assertEqual(delivery_level(None), '')
        self.assertEqual(delivery_level(-1), 'red')
        self.assertEqual(delivery_level(0), 'red')
        self.assertEqual(delivery_level(1), 'red')
        self.assertEqual(delivery_level(2), 'yellow')
        self.assertEqual(delivery_level(3), 'yellow')
        self.assertEqual(delivery_level(4), 'green')
        self.assertEqual(delivery_level(10), 'green')

    def test_urgency_map_on_orders_list(self):
        from orders.models import Order
        today = timezone.localdate()
        self._create('Urgente Cliente', delivery=today.isoformat())
        order = Order.objects.latest('id')
        response = self.client.get('/pos/orders/?date=all')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'urgency-red')
        self.assertContains(response, 'u-red')

    def test_orders_list_filters_by_client(self):
        from customers.models import Customer
        self._create('Cliente Uno', phone='5551110000')
        self._create('Cliente Uno', phone='5551110000')
        self._create('Otra Persona', phone='5559998888')
        customer = Customer.objects.get(name='Cliente Uno')
        self.client.get('/pos/orders/?date=all')  # consume mensajes
        response = self.client.get(f'/pos/orders/?customer={customer.pk}&date=all')
        self.assertEqual(response.status_code, 200)
        # 2 filas de la tabla + 1 opción en el select
        self.assertContains(response, 'Cliente Uno', count=3)
        # Otra Persona solo aparece en el select (sin órdenes mostradas)
        self.assertContains(response, 'Otra Persona', count=1)

        response = self.client.get('/pos/orders/?customer=999999&date=all')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Sin órdenes aquí')

    def test_create_order_with_promo(self):
        from orders.models import Order
        from pricing.models import Promo
        promo = Promo.objects.create(
            name='10%', promo_type='percent', value='10.00'
        )
        response = self._create('Promo Cliente', delivery=None)
        order = Order.objects.latest('id')
        self.assertEqual(order.promo, None)
        self.assertEqual(order.discount_amount, 0)

        response = self.client.post('/pos/', {
            'customer_name': 'Promo Cliente',
            'service_type': [str(self.camisa.pk)],
            'weight': ['2'],
            'payment_amount': '0.00',
            'payment_method': 'cash',
            'promo_id': str(promo.pk),
        })
        self.assertEqual(response.status_code, 302)
        order = Order.objects.latest('id')
        self.assertEqual(order.promo, promo)
        # Camisa: 2 × 25 = 50.00, 10% = 5.00
        self.assertEqual(order.discount_amount, 5.00)
        self.assertEqual(order.total, 45.00)
        self.assertEqual(order.balance_due, 45.00)

    def test_ticket_json_includes_promo(self):
        from orders.models import Order
        from pricing.models import Promo
        promo = Promo.objects.create(
            name='10%', promo_type='percent', value='10.00'
        )
        self.client.post('/pos/', {
            'customer_name': 'Ticket Promo',
            'service_type': [str(self.camisa.pk)],
            'weight': ['2'],
            'payment_amount': '0.00',
            'payment_method': 'cash',
            'promo_id': str(promo.pk),
        })
        order = Order.objects.latest('id')
        response = self.client.get(f'/pos/print/ticket/{order.pk}/json/')
        data = response.json()
        self.assertEqual(data['promo_name'], '10%')
        self.assertEqual(data['discount_amount'], 5.0)
        self.assertEqual(data['total'], 45.0)
        self.assertEqual(data['balance_due'], 45.0)


class TabletPrintQueueTests(TestCase):
    def setUp(self):
        from pos.models import PrinterConfig
        self.admin = User.objects.create_superuser(
            'admin', 'admin@test.local', 'pass', role=User.Role.ADMIN
        )
        self.client.force_login(self.admin)
        self.cfg = PrinterConfig.objects.create(
            target=PrinterConfig.TARGET_PC,
            store_name='LAVAMASTER TEST',
            address='Calle 1 #23',
            phone='5658477700',
            service_line='Servicio a domicilio',
            promo_message='Promo 10',
        )
        self.cat = ServiceCategory.objects.create(name='Lavado general', emoji='🧺')
        self.t1 = ServiceType.objects.create(
            name='Lavado general', category=self.cat, unit='kg',
            min_weight_kg='0.50', max_weight_kg='5.00', rate_per_kg='25.00',
        )
        self.client.post('/pos/', {
            'customer_name': 'María López',
            'service_type': [str(self.t1.pk)],
            'weight': ['2'],
            'payment_amount': '0.00',
            'payment_method': 'cash',
        })
        from orders.models import Order
        self.order = Order.objects.latest('id')

    def _queue(self):
        return self.client.post(
            '/pos/print/queue/',
            data='{"number": "%d"}' % self.order.number,
            content_type='application/json',
        )

    def _headers(self):
        return {'HTTP_X_PRINT_TOKEN': self.cfg.token}

    def test_queue_uses_pc_target_by_default(self):
        from orders.models import PrintJob
        job = PrintJob.objects.get(job_id=self._queue().json()['job_id'])
        self.assertEqual(job.target, 'pc')
        self.assertEqual(
            self.client.get('/pos/print-jobs/pending/', **self._headers()).json(),
            [],
        )
        self.assertEqual(
            len(self.client.get('/pos/print/pending/', **self._headers()).json()),
            1,
        )

    def test_tablet_target_and_escpos_bytes(self):
        import base64
        from orders.models import PrintJob
        from pos.models import PrinterConfig
        self.cfg.target = PrinterConfig.TARGET_TABLET
        self.cfg.save()
        job_id = self._queue().json()['job_id']
        self.assertEqual(
            self.client.get('/pos/print/pending/', **self._headers()).json(), [],
        )
        pending = self.client.get(
            '/pos/print-jobs/pending/', **self._headers()
        ).json()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]['job_id'], job_id)
        raw = base64.b64decode(pending[0]['data_b64'])
        self.assertTrue(raw.startswith(b'\x1b\x40'))
        # Sin pagos: no abre el cajón
        self.assertNotIn(b'\x1b\x70\x00\x19\xfa', raw)
        self.assertTrue(raw.endswith(b'\x1d\x56\x00'))
        text = raw.decode('cp437')
        self.assertIn('LAVAMASTER TEST', text)
        self.assertIn('Calle 1 #23', text)
        self.assertIn('TICKET SUC 1 · 000001', text)
        self.assertIn('Cliente: Maria Lopez', text)
        job = PrintJob.objects.get(job_id=job_id)
        self.assertEqual(job.status, PrintJob.Status.PROCESSING)
        self.assertEqual(
            self.client.get('/pos/print-jobs/pending/', **self._headers()).json(),
            [],
        )

    def test_queue_target_follows_device_cookie(self):
        from orders.models import PrintJob
        self.client.cookies['lm_device_80'] = 'tablet'
        job = PrintJob.objects.get(job_id=self._queue().json()['job_id'])
        self.assertEqual(job.target, 'tablet')

    def test_drawer_opens_only_with_payments(self):
        import base64
        from decimal import Decimal
        from orders.models import Payment
        from pos.models import PrinterConfig
        self.cfg.target = PrinterConfig.TARGET_TABLET
        self.cfg.save()
        Payment.objects.create(order=self.order, amount=Decimal('10.00'), method='cash')
        self._queue()
        pending = self.client.get(
            '/pos/print-jobs/pending/', **self._headers()
        ).json()
        raw = base64.b64decode(pending[0]['data_b64'])
        self.assertTrue(raw.endswith(b'\x1b\x70\x00\x19\xfa\x1d\x56\x00'))

    def test_tablet_token_required(self):
        self.assertEqual(self.client.get('/pos/print-jobs/pending/').status_code, 401)
        self.assertEqual(self.client.get('/pos/print-jobs/ping/').status_code, 401)
        self.assertEqual(self.client.get('/pos/print/pending/').status_code, 401)
        self.assertEqual(
            self.client.get('/pos/print/ticket/%d/json/' % self.order.pk).status_code,
            401,
        )
        self.assertEqual(
            self.client.get('/pos/print-jobs/ping/', **self._headers()).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                '/pos/print/pending/', HTTP_X_PRINT_TOKEN='bad',
            ).status_code,
            401,
        )

    def test_tablet_ping_payload(self):
        data = self.client.get('/pos/print-jobs/ping/', **self._headers()).json()
        self.assertEqual(data['store'], 'LAVAMASTER TEST')
        self.assertEqual(data['sucursal'], 1)

    def test_tablet_ack_marks_printed(self):
        from orders.models import PrintJob
        from pos.models import PrinterConfig
        self.cfg.target = PrinterConfig.TARGET_TABLET
        self.cfg.save()
        job_id = self._queue().json()['job_id']
        self.client.get('/pos/print-jobs/pending/', **self._headers())
        response = self.client.post(
            '/pos/print-jobs/%s/ack/' % job_id, **self._headers(),
        )
        self.assertEqual(response.status_code, 200)
        job = PrintJob.objects.get(job_id=job_id)
        self.assertEqual(job.status, PrintJob.Status.PRINTED)
        self.assertIsNotNone(job.printed_at)

    def test_tablet_fail_retry_and_permanent(self):
        from orders.models import PrintJob
        from pos.models import PrinterConfig
        self.cfg.target = PrinterConfig.TARGET_TABLET
        self.cfg.save()
        job_id = self._queue().json()['job_id']
        self.client.get('/pos/print-jobs/pending/', **self._headers())
        response = self.client.post(
            '/pos/print-jobs/%s/fail/' % job_id,
            data='{"error": "sin papel", "retry": true}',
            content_type='application/json', **self._headers(),
        )
        self.assertEqual(response.json()['status'], 'pending')
        job = PrintJob.objects.get(job_id=job_id)
        self.assertEqual(job.status, PrintJob.Status.PENDING)
        self.assertEqual(job.error, 'sin papel')
        self.client.get('/pos/print-jobs/pending/', **self._headers())
        response = self.client.post(
            '/pos/print-jobs/%s/fail/' % job_id,
            data='{"error": "rota", "retry": false}',
            content_type='application/json', **self._headers(),
        )
        self.assertEqual(response.json()['status'], 'failed')
        job.refresh_from_db()
        self.assertEqual(job.status, PrintJob.Status.FAILED)

    def test_installer_zip_has_prefilled_config(self):
        import io
        import zipfile
        response = self.client.get('/pos/docs/impresora/descargar/')
        self.assertEqual(response.status_code, 200)
        zf = zipfile.ZipFile(io.BytesIO(response.content))
        names = zf.namelist()
        self.assertIn('impresor-ticket/config.ini', names)
        ini = zf.read('impresor-ticket/config.ini').decode()
        self.assertIn('store_name = LAVAMASTER TEST', ini)
        self.assertIn('sucursal_id = 1', ini)
        self.assertIn('address = Calle 1 #23', ini)
        self.assertIn('token = ' + self.cfg.token, ini)
        self.assertTrue(any(n.endswith('poller.py') for n in names))

    def test_ticket_pages_show_sucursal(self):
        self.client.cookies['lm_device_80'] = 'pc'
        detail = self.client.get('/pos/orders/%d/' % self.order.pk)
        self.assertContains(detail, 'SUC 1 · 000001')
        ticket = self.client.get('/pos/orders/%d/ticket/' % self.order.pk)
        self.assertContains(ticket, 'TICKET SUC 1 · 000001')
        lst = self.client.get('/pos/orders/')
        self.assertContains(lst, 'SUC 1 · 000001')

    def test_ticket_text_matches_poller(self):
        import importlib.util
        from pathlib import Path
        from django.conf import settings
        from orders.models import Order
        from pos import printing
        path = Path(settings.BASE_DIR) / 'ticket_printer' / 'poller.py'
        spec = importlib.util.spec_from_file_location('poller_mod', path)
        mod = importlib.util.module_from_spec(spec)
        import sys
        import types
        try:
            import requests  # noqa: F401
        except ModuleNotFoundError:
            sys.modules['requests'] = types.ModuleType('requests')
        spec.loader.exec_module(mod)
        from pos.views import _ticket_json
        data = _ticket_json(Order.objects.get(pk=self.order.pk))
        server_text = printing.format_ticket(
            data, 'LAVAMASTER TEST', '5658477700', 'Servicio a domicilio',
            'Promo 10', 'Calle 1 #23', 1,
        )
        poller_text = mod.format_ticket(
            data, 'LAVAMASTER TEST', '5658477700', 'Servicio a domicilio',
            'Promo 10', 'Calle 1 #23', 1,
        )
        self.assertEqual(server_text, poller_text)
        self.assertIn('TICKET SUC 1 · 000001', server_text)


class DeviceModeTests(TestCase):
    def setUp(self):
        from pos.models import PrinterConfig
        self.admin = User.objects.create_superuser(
            'admin', 'admin@test.local', 'pass', role=User.Role.ADMIN
        )
        self.client.force_login(self.admin)
        self.cfg = PrinterConfig.objects.create(
            target=PrinterConfig.TARGET_PC, store_name='LAVAMASTER TEST',
        )

    def test_pos_does_not_force_picker_without_cookie(self):
        response = self.client.get('/pos/')
        self.assertEqual(response.status_code, 200)
        response = self.client.get('/pos/orders/')
        self.assertEqual(response.status_code, 200)

    def test_picker_page_shows_options(self):
        response = self.client.get('/pos/device/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Configurar este dispositivo')
        self.assertContains(response, 'Tablet (Touch)')
        self.assertContains(response, 'PC (Escritorio)')

    def test_picker_sets_cookie_and_touch_mode(self):
        response = self.client.post('/pos/device/', {
            'mode': 'tablet', 'next': '/pos/orders/',
        })
        self.assertRedirects(response, '/pos/orders/')
        self.assertEqual(self.client.cookies['lm_device_80'].value, 'tablet')
        home = self.client.get('/pos/')
        self.assertEqual(home.status_code, 200)
        self.assertContains(home, 'touch-mode')
        orders = self.client.get('/pos/orders/')
        self.assertContains(orders, 'touch-mode')

    def test_pc_mode_has_no_touch_class(self):
        self.client.cookies['lm_device_80'] = 'pc'
        response = self.client.get('/pos/')
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '<body class="touch-mode')
        self.assertNotContains(response, 'touch-pos')

    def test_touch_mode_order_detail(self):
        self.client.cookies['lm_device_80'] = 'tablet'
        cat = ServiceCategory.objects.create(name='Lavado', emoji='🧺')
        st = ServiceType.objects.create(
            name='Lavado', category=cat, unit='kg',
            min_weight_kg='0.50', max_weight_kg='5.00', rate_per_kg='25.00',
        )
        self.client.post('/pos/', {
            'customer_name': 'Cliente Touch',
            'service_type': [str(st.pk)],
            'weight': ['2'],
            'payment_amount': '0.00',
            'payment_method': 'cash',
        })
        from orders.models import Order
        order = Order.objects.latest('id')
        detail = self.client.get('/pos/orders/%d/' % order.pk)
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, 'touch-mode')

    def test_picker_rejects_bad_next(self):
        response = self.client.post('/pos/device/', {
            'mode': 'tablet', 'next': '//evil.example/',
        })
        self.assertRedirects(response, '/pos/')
        self.assertEqual(self.client.cookies['lm_device_80'].value, 'tablet')

    def test_picker_rejects_invalid_mode(self):
        response = self.client.post('/pos/device/', {'mode': 'toaster'})
        self.assertRedirects(response, '/pos/device/')
        self.assertNotIn('lm_device_80', self.client.cookies)

    def test_device_cookie_is_scoped_per_port(self):
        from django.test import override_settings
        with override_settings(ALLOWED_HOSTS=['5.75.162.179', 'testserver']):
            self.client.cookies['lm_device_8085'] = 'tablet'
            response = self.client.get('/pos/', HTTP_HOST='5.75.162.179:8089')
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, '<body class="touch-mode')
            response = self.client.post(
                '/pos/device/', {'mode': 'tablet'},
                HTTP_HOST='5.75.162.179:8089',
            )
            self.assertIn('lm_device_8089', response.cookies)

    def test_static_assets_are_cache_busted(self):
        self.client.cookies['lm_device_80'] = 'pc'
        response = self.client.get('/pos/')
        self.assertContains(response, 'css/app.css?v=')

    def test_picker_suggests_tablet_for_android_ua(self):
        response = self.client.get(
            '/pos/device/', HTTP_USER_AGENT='Mozilla/5.0 (Linux; Android 10) Mobile',
        )
        self.assertContains(response, 'suggested" data-device="tablet"', html=False)


class TouchLayoutTests(TestCase):
    def setUp(self):
        from pos.models import PrinterConfig
        self.admin = User.objects.create_superuser(
            'admin', 'admin@test.local', 'pass', role=User.Role.ADMIN
        )
        self.client.force_login(self.admin)
        PrinterConfig.objects.create(target='pc', store_name='LAVA')

    def test_touch_home_uses_fixed_one_screen_layout(self):
        self.client.cookies['lm_device_80'] = 'tablet'
        response = self.client.get('/pos/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'touch-pos')
        self.assertContains(response, 'pos-fixed')
        self.assertContains(response, 'touch-cols')
        self.assertContains(response, 'Registrar orden')
        self.assertNotContains(response, 'Tablet · cambiar')
        self.assertNotContains(response, '🏠 Inicio')
        self.assertContains(response, 'class="touch-brand"')
        self.assertContains(response, 'service-modal')
        self.assertContains(response, 'service-tile')
        self.assertContains(response, 'touch-keypad')
        self.assertContains(response, 'payment-modal')
        self.assertContains(response, 'payment-btn')
        self.assertContains(response, 'id="payment-amount" value="0.00"')

    def test_desktop_home_keeps_standard_layout(self):
        self.client.cookies['lm_device_80'] = 'pc'
        response = self.client.get('/pos/')
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'touch-pos')
        self.assertContains(response, 'pos-wrap')

    def test_picker_offers_kiosk_app_and_apk_downloads(self):
        response = self.client.get('/pos/device/')
        self.assertContains(response, 'Lavamaster POS')
        self.assertContains(response, '/pos/device/apk/')
        apk = self.client.get('/pos/device/apk/')
        self.assertEqual(apk.status_code, 200)
        self.assertEqual(
            apk['Content-Type'], 'application/vnd.android.package-archive',
        )
        self.assertGreater(len(apk.content), 1000)
