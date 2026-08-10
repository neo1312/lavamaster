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
            self.assertNotIn('impresor-ticket/config.ini', names)

            example = zf.read('impresor-ticket/config.ini.example').decode()
        self.assertIn('server = http://testserver', example)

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
