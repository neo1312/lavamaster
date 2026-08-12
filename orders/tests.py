from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from accounts.models import User
from customers.models import Customer
from orders.models import Order, OrderLine, Payment
from pricing.models import Promo, ServiceCategory, ServiceType


class OrderFlowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='recep', password='pass', role=User.Role.CASHIER
        )
        self.customer = Customer.objects.create(name='Juan Pérez', phone='5551234567')
        self.ropa = ServiceType.objects.create(
            name='Ropa normal', rate_per_kg='25.00'
        )
        self.toallas = ServiceType.objects.create(
            name='Toallas', rate_per_kg='28.00'
        )

    def _create_order(self, **kwargs):
        order = Order.objects.create(customer=self.customer, **kwargs)
        OrderLine.objects.create(
            order=order, service_type=self.ropa, weight_kg='4.00'
        )
        OrderLine.objects.create(
            order=order, service_type=self.toallas, weight_kg='2.00'
        )
        order.refresh_totals()
        return order

    def test_sequential_ticket_numbers(self):
        o1 = self._create_order()
        o2 = self._create_order()
        self.assertEqual(o1.ticket_number, '000001')
        self.assertEqual(o2.ticket_number, '000002')
        self.assertEqual(o2.number, o1.number + 1)

    def test_totals_and_balance(self):
        order = self._create_order()
        self.assertEqual(order.total_weight_kg, Decimal('6.00'))
        self.assertEqual(order.subtotal, Decimal('156.00'))
        self.assertEqual(order.balance_due, Decimal('156.00'))

    def test_line_rate_snapshot_from_service_type(self):
        order = Order.objects.create(customer=self.customer)
        line = OrderLine.objects.create(
            order=order, service_type=self.ropa, weight_kg='1.00'
        )
        self.assertEqual(Decimal(line.rate_per_kg), Decimal('25.00'))
        self.assertEqual(line.subtotal, Decimal('25.00'))

    def test_payment_types(self):
        order = self._create_order()
        p1 = Payment.objects.create(
            order=order, amount='56.00', method=Payment.Method.CASH,
            received_by=self.user,
        )
        self.assertEqual(p1.payment_type, Payment.Type.ADVANCE)
        self.assertEqual(order.balance_due, Decimal('100.00'))
        p2 = Payment.objects.create(
            order=order, amount='100.00', method=Payment.Method.CARD,
            received_by=self.user,
        )
        self.assertEqual(p2.payment_type, Payment.Type.FINAL)
        self.assertEqual(order.balance_due, Decimal('0.00'))

    def test_payment_cannot_exceed_balance(self):
        order = self._create_order()
        with self.assertRaises(ValidationError):
            payment = Payment(order=order, amount='200.00', method=Payment.Method.CASH)
            payment.full_clean()

    def test_status_transitions(self):
        order = self._create_order()
        with self.assertRaises(ValidationError):
            order.transition_status(Order.Status.READY_TO_DELIVERY)
        order.transition_status(Order.Status.ON_WASH)
        self.assertEqual(order.status, Order.Status.ON_WASH)
        self.assertIsNotNone(order.in_wash_at)
        order.transition_status(Order.Status.READY_TO_DELIVERY)
        self.assertIsNotNone(order.ready_at)

    def test_cannot_deliver_with_balance(self):
        order = self._create_order()
        order.transition_status(Order.Status.ON_WASH)
        order.transition_status(Order.Status.READY_TO_DELIVERY)
        with self.assertRaises(ValidationError):
            order.transition_status(Order.Status.DELIVERED)

    def test_deliver_after_payment(self):
        order = self._create_order()
        Payment.objects.create(
            order=order, amount=order.subtotal, method=Payment.Method.CASH,
            received_by=self.user,
        )
        for status in (
            Order.Status.ON_WASH,
            Order.Status.READY_TO_DELIVERY,
            Order.Status.DELIVERED,
        ):
            order.transition_status(status)
        self.assertEqual(order.status, Order.Status.DELIVERED)
        self.assertIsNotNone(order.delivered_at)


class PieceLineTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='recep', password='pass', role=User.Role.CASHIER
        )
        self.customer = Customer.objects.create(name='Ana Torres')
        self.camisa = ServiceType.objects.create(
            name='Camisa', unit='piece', rate_per_kg='25.00'
        )
        self.ropa = ServiceType.objects.create(
            name='Ropa normal', rate_per_kg='25.00'
        )

    def test_piece_line_subtotal(self):
        order = Order.objects.create(customer=self.customer)
        line = OrderLine.objects.create(
            order=order, service_type=self.camisa, unit='piece',
            quantity=3, weight_kg=0,
        )
        self.assertEqual(line.unit, 'piece')
        self.assertEqual(line.subtotal, Decimal('75.00'))

    def test_unit_copied_from_service(self):
        order = Order.objects.create(customer=self.customer)
        line = OrderLine.objects.create(
            order=order, service_type=self.camisa, quantity=2,
        )
        self.assertEqual(line.unit, 'piece')

    def test_mixed_order_totals(self):
        order = Order.objects.create(customer=self.customer)
        OrderLine.objects.create(
            order=order, service_type=self.camisa, unit='piece',
            quantity=2, weight_kg=0,
        )
        OrderLine.objects.create(
            order=order, service_type=self.ropa, unit='kg', weight_kg='4.00',
        )
        order.refresh_totals()
        self.assertEqual(order.total_weight_kg, Decimal('4.00'))
        self.assertEqual(order.subtotal, Decimal('150.00'))


class PromoDiscountTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='cajero', password='pass', role=User.Role.CASHIER
        )
        self.customer = Customer.objects.create(name='Juan Pérez', phone='5551234567')
        self.ropa = ServiceType.objects.create(
            name='Ropa normal', rate_per_kg='25.00'
        )
        self.toallas = ServiceType.objects.create(
            name='Toallas', rate_per_kg='28.00'
        )

    def _order(self):
        order = Order.objects.create(customer=self.customer)
        OrderLine.objects.create(
            order=order, service_type=self.ropa, weight_kg='4.00'
        )  # 100.00
        OrderLine.objects.create(
            order=order, service_type=self.toallas, weight_kg='2.00'
        )  # 56.00
        order.refresh_totals()
        return order

    def test_percent_discount(self):
        promo = Promo.objects.create(
            name='10%', promo_type='percent', value='10.00'
        )
        order = self._order()
        discount = order.apply_promo(promo)
        self.assertEqual(discount, Decimal('15.60'))
        self.assertEqual(order.total, Decimal('140.40'))
        self.assertEqual(order.balance_due, Decimal('140.40'))

    def test_money_discount(self):
        promo = Promo.objects.create(
            name='$20 off', promo_type='money', value='20.00'
        )
        order = self._order()
        discount = order.apply_promo(promo)
        self.assertEqual(discount, Decimal('20.00'))
        self.assertEqual(order.total, Decimal('136.00'))

    def test_money_discount_capped_at_subtotal(self):
        promo = Promo.objects.create(
            name='$500 off', promo_type='money', value='500.00'
        )
        order = self._order()
        discount = order.apply_promo(promo)
        self.assertEqual(discount, order.subtotal)
        self.assertEqual(order.total, Decimal('0.00'))

    def test_weight_discount_uses_average_rate(self):
        promo = Promo.objects.create(
            name='2 kg gratis', promo_type='weight', value='2.00'
        )
        order = self._order()
        # subtotal 156.00 / 6 kg = 26.00/kg → 2 kg = 52.00
        discount = order.apply_promo(promo)
        self.assertEqual(discount, Decimal('52.00'))
        self.assertEqual(order.total, Decimal('104.00'))

    def test_promo_applies_only_to_selected_services(self):
        promo = Promo.objects.create(
            name='Solo toallas 50%', promo_type='percent',
            value='50.00', apply_to_all=False,
        )
        promo.services.set([self.toallas])
        order = self._order()
        discount = order.apply_promo(promo)
        self.assertEqual(discount, Decimal('28.00'))
        self.assertEqual(order.total, Decimal('128.00'))

    def test_promo_removed(self):
        promo = Promo.objects.create(
            name='10%', promo_type='percent', value='10.00'
        )
        order = self._order()
        order.apply_promo(promo)
        self.assertEqual(order.total, Decimal('140.40'))
        order.apply_promo(None)
        self.assertEqual(order.discount_amount, Decimal('0.00'))
        self.assertEqual(order.total, order.subtotal)

    def test_balance_respects_discount_for_payment(self):
        promo = Promo.objects.create(
            name='10%', promo_type='percent', value='10.00'
        )
        order = self._order()
        order.apply_promo(promo)
        Payment.objects.create(
            order=order, amount='40.00', method=Payment.Method.CASH,
            received_by=self.user,
        )
        self.assertEqual(order.balance_due, Decimal('100.40'))

    def test_valid_queryset_filters_by_period_and_active(self):
        from django.utils import timezone
        today = timezone.localdate()
        Promo.objects.create(name='Activa', promo_type='percent', value='10', active=True)
        Promo.objects.create(name='Vencida', promo_type='percent', value='10', active=True, valid_until=today - timezone.timedelta(days=1))
        Promo.objects.create(name='Futura', promo_type='percent', value='10', active=True, valid_from=today + timezone.timedelta(days=1))
        Promo.objects.create(name='Inactiva', promo_type='percent', value='10', active=False)
        names = set(Promo.valid_queryset().values_list('name', flat=True))
        self.assertEqual(names, {'Activa'})
