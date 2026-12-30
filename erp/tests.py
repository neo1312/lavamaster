from django.test import TestCase

from accounts.models import User
from pricing.models import Promo, ServiceCategory, ServiceType


class ErpServiceTypesTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'admin', 'admin@test.local', 'pass', role=User.Role.ADMIN
        )
        self.client.force_login(self.admin)

    def test_create_category_and_service(self):
        self.client.post('/erp/service-types/', {
            'action': 'category_create', 'name': 'Planchado', 'emoji': '👔',
        })
        cat = ServiceCategory.objects.get(name='Planchado')
        self.assertEqual(cat.emoji, '👔')

        self.client.post('/erp/service-types/', {
            'action': 'create',
            'name': 'Camisa', 'category': str(cat.pk), 'unit': 'piece',
            'rate_per_kg': '25.00', 'estimated_days': '1',
        })
        st = ServiceType.objects.get(name='Camisa')
        self.assertEqual(st.category, cat)
        self.assertEqual(st.unit, 'piece')

    def test_create_tiered_service(self):
        self.client.post('/erp/service-types/', {
            'action': 'create',
            'name': 'Lavado general', 'category': '', 'unit': 'kg',
            'min_weight_kg': '0.50', 'max_weight_kg': '5.00',
            'rate_per_kg': '25.00', 'estimated_days': '1',
        })
        st = ServiceType.objects.get(name='Lavado general')
        self.assertEqual(st.min_weight_kg, 0.50)
        self.assertEqual(st.max_weight_kg, 5.00)

    def test_inline_category_and_unit_update(self):
        cat = ServiceCategory.objects.create(name='Blancos', emoji='🤍')
        st = ServiceType.objects.create(name='Ropa blanca', rate_per_kg='30.00')
        self.client.post('/erp/service-types/', {
            'action': 'update', 'id': str(st.pk),
            'name': 'Ropa blanca', 'category': str(cat.pk), 'unit': 'piece',
            'rate_per_kg': '35.00', 'estimated_days': '2', 'active': 'on',
        })
        st.refresh_from_db()
        self.assertEqual(st.category, cat)
        self.assertEqual(st.unit, 'piece')
        self.assertEqual(float(st.rate_per_kg), 35.00)

    def test_service_types_page_renders_grouped(self):
        cat = ServiceCategory.objects.create(name='Planchado', emoji='👔')
        ServiceType.objects.create(name='Camisa', category=cat, unit='piece', rate_per_kg='25.00')
        ServiceType.objects.create(name='Toallas', rate_per_kg='28.00')
        response = self.client.get('/erp/service-types/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Planchado')
        self.assertContains(response, 'Camisa')
        self.assertContains(response, 'Sin categoría')


class ErpSettingsTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'admin', 'admin@test.local', 'pass', role=User.Role.ADMIN
        )
        self.cashier = User.objects.create_user(
            'caja', password='pass', role=User.Role.CASHIER
        )

    def test_settings_page_admin_only(self):
        response = self.client.get('/erp/settings/')
        self.assertEqual(response.status_code, 302)
        self.client.force_login(self.cashier)
        response = self.client.get('/erp/settings/')
        self.assertRedirects(response, '/pos/')
        self.client.force_login(self.admin)
        response = self.client.get('/erp/settings/')
        self.assertEqual(response.status_code, 200)

    def test_settings_save_updates_thresholds(self):
        from erp.models import SystemSetting
        self.client.force_login(self.admin)
        response = self.client.post('/erp/settings/', {
            'delivery_urgent_days': '2',
            'delivery_soon_days': '5',
        })
        self.assertRedirects(response, '/erp/settings/')
        thresholds = SystemSetting.delivery_thresholds()
        self.assertEqual(thresholds, {'urgent': 2, 'soon': 5})

    def test_settings_invalid_input_rejected(self):
        from erp.models import SystemSetting
        self.client.force_login(self.admin)
        self.client.post('/erp/settings/', {
            'delivery_urgent_days': 'abc',
            'delivery_soon_days': '5',
        })
        thresholds = SystemSetting.delivery_thresholds()
        self.assertEqual(thresholds, {'urgent': 1, 'soon': 3})


class ErpPromosTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'admin', 'admin@test.local', 'pass', role=User.Role.ADMIN
        )
        self.cashier = User.objects.create_user(
            'caja', password='pass', role=User.Role.CASHIER
        )
        self.ropa = ServiceType.objects.create(name='Ropa', rate_per_kg='25.00')

    def test_promos_page_admin_only(self):
        response = self.client.get('/erp/promos/')
        self.assertEqual(response.status_code, 302)
        self.client.force_login(self.cashier)
        response = self.client.get('/erp/promos/')
        self.assertRedirects(response, '/pos/')
        self.client.force_login(self.admin)
        response = self.client.get('/erp/promos/')
        self.assertEqual(response.status_code, 200)

    def test_create_promo_all_services(self):
        self.client.force_login(self.admin)
        response = self.client.post('/erp/promos/', {
            'action': 'create',
            'name': 'Jueves 10%',
            'promo_type': 'percent',
            'value': '10',
            'apply_to_all': 'on',
            'active': 'on',
        })
        self.assertRedirects(response, '/erp/promos/')
        promo = Promo.objects.get(name='Jueves 10%')
        self.assertEqual(promo.promo_type, 'percent')
        self.assertEqual(float(promo.value), 10.0)
        self.assertTrue(promo.apply_to_all)
        self.assertEqual(promo.services.count(), 0)

    def test_create_promo_selected_services(self):
        self.client.force_login(self.admin)
        self.client.post('/erp/promos/', {
            'action': 'create',
            'name': 'Solo ropa',
            'promo_type': 'weight',
            'value': '2',
            'services': [str(self.ropa.pk)],
            'active': 'on',
        })
        promo = Promo.objects.get(name='Solo ropa')
        self.assertFalse(promo.apply_to_all)
        self.assertEqual(list(promo.services.all()), [self.ropa])

    def test_create_promo_requires_service_when_not_all(self):
        self.client.force_login(self.admin)
        response = self.client.post('/erp/promos/', {
            'action': 'create',
            'name': 'Sin servicio',
            'promo_type': 'percent',
            'value': '10',
        })
        self.assertRedirects(response, '/erp/promos/')
        self.assertFalse(Promo.objects.filter(name='Sin servicio').exists())

    def test_update_and_delete_promo(self):
        self.client.force_login(self.admin)
        promo = Promo.objects.create(
            name='Vieja', promo_type='money', value='5.00'
        )
        self.client.post('/erp/promos/', {
            'action': 'update',
            'id': str(promo.pk),
            'name': 'Nueva',
            'promo_type': 'percent',
            'value': '15',
            'apply_to_all': 'on',
            'active': 'on',
        })
        promo.refresh_from_db()
        self.assertEqual(promo.name, 'Nueva')
        self.assertEqual(float(promo.value), 15.0)
        self.client.post('/erp/promos/', {
            'action': 'delete', 'id': str(promo.pk),
        })
        self.assertFalse(Promo.objects.filter(pk=promo.pk).exists())


class PrinterWizardTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'admin', 'admin@test.local', 'pass', role=User.Role.ADMIN
        )
        self.cashier = User.objects.create_user(
            'caja', password='pass', role=User.Role.CASHIER
        )

    def test_wizard_shown_when_no_config(self):
        from pos.models import PrinterConfig
        self.client.force_login(self.admin)
        response = self.client.get('/erp/settings/')
        self.assertContains(response, 'Configurar impresora térmica')
        self.assertFalse(PrinterConfig.objects.exists())

    def test_printer_setup_links_to_store_and_ticket(self):
        self.client.force_login(self.admin)
        response = self.client.get('/erp/settings/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Configurar impresora térmica')
        self.assertContains(response, 'value="tablet"')
        self.assertContains(response, '/tienda/')
        self.assertContains(response, '/tienda/ticket/')

    def test_printer_save_creates_tablet_config(self):
        from pos.models import PrinterConfig
        self.client.force_login(self.admin)
        response = self.client.post('/erp/settings/', {
            'action': 'printer_update',
            'target': 'tablet',
            'store_name': 'LAVAMASTER CENTRO',
            'address': 'Av. Juarez 123',
            'phone': '5551234567',
            'service_line': 'Servicio a domicilio',
            'promo_message': 'Promo',
        })
        self.assertRedirects(response, '/erp/settings/?printer=ready')
        cfg = PrinterConfig.objects.get()
        self.assertEqual(cfg.target, 'tablet')
        self.assertEqual(cfg.sucursal_id, 1)
        self.assertEqual(cfg.store_name, 'LAVAMASTER CENTRO')
        self.assertEqual(cfg.address, 'Av. Juarez 123')
        self.assertTrue(cfg.token)
        page = self.client.get('/erp/settings/?printer=ready')
        self.assertContains(page, 'Configuración lista')
        self.assertContains(page, cfg.token)
        self.assertContains(page, 'Lavamaster Impresora')

    def test_printer_save_pc_shows_zip(self):
        from pos.models import PrinterConfig
        self.client.force_login(self.admin)
        self.client.post('/erp/settings/', {
            'action': 'printer_update',
            'target': 'pc',
            'store_name': 'LAVA PC',
        })
        cfg = PrinterConfig.objects.get()
        self.assertEqual(cfg.target, 'pc')
        self.assertEqual(cfg.sucursal_id, 1)
        page = self.client.get('/erp/settings/')
        self.assertContains(page, 'impresor-ticket.zip')

    def test_device_mode_setting_saved(self):
        from erp.models import SystemSetting
        self.client.force_login(self.admin)
        response = self.client.post('/erp/settings/', {
            'action': 'device_mode', 'device_mode': 'tablet',
        })
        self.assertRedirects(response, '/erp/settings/')
        self.assertEqual(SystemSetting.get('device_mode'), 'tablet')

    def test_next_sucursal_increments(self):
        from pos.models import PrinterConfig
        first = PrinterConfig.objects.create(store_name='A', target='pc')
        self.assertEqual(first.sucursal_id, 1)
        self.assertEqual(PrinterConfig.next_sucursal_id(), 2)

    def test_wizard_update_fields_keeps_locked(self):
        from pos.models import PrinterConfig
        cfg = PrinterConfig.objects.create(
            store_name='Vieja', target='pc', address='Dir 1',
        )
        self.client.force_login(self.admin)
        response = self.client.post('/erp/settings/', {
            'action': 'printer_update',
            'store_name': 'Nueva',
            'address': 'Dir 2',
            'phone': '5650000000',
            'service_line': 'Linea',
            'promo_message': 'Promo',
            'target': 'tablet',
        })
        self.assertRedirects(response, '/erp/settings/')
        cfg.refresh_from_db()
        self.assertEqual(cfg.store_name, 'Nueva')
        self.assertEqual(cfg.address, 'Dir 2')
        self.assertEqual(cfg.target, 'pc')
        self.assertEqual(cfg.sucursal_id, 1)

    def test_cashier_blocked_from_wizard(self):
        from pos.models import PrinterConfig
        self.client.force_login(self.cashier)
        response = self.client.post('/erp/settings/', {
            'action': 'printer_wizard_save', 'target': 'pc',
        })
        self.assertRedirects(response, '/pos/')
        self.assertFalse(PrinterConfig.objects.exists())


class DashboardResourcesTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'admin', 'admin@test.local', 'pass', role=User.Role.ADMIN
        )
        self.client.force_login(self.admin)

    def test_recursos_dev_has_app_download_links(self):
        response = self.client.get('/dashboard/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Recursos dev')
        self.assertContains(response, 'App POS')
        self.assertContains(response, '/pos/device/apk/')
        self.assertContains(response, 'App Impresora')
        self.assertContains(response, '/pos/docs/impresora/apk/')
