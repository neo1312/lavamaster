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
