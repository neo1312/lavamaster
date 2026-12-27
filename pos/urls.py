from django.urls import path

from pos import views

urlpatterns = [
    path('', views.pos_home, name='pos_home'),
    path('device/', views.pos_device_setup, name='pos_device_setup'),
    path('device/apk/', views.pos_app_apk, name='pos_app_apk'),
    path('orders/', views.orders_list, name='pos_orders_list'),
    path('orders/<int:pk>/', views.pos_order_detail, name='pos_order_detail'),
    path('orders/<int:pk>/ticket/', views.pos_order_ticket, name='pos_order_ticket'),
    path('print/queue/', views.print_queue, name='pos_print_queue'),
    path('print/pending/', views.print_pending, name='pos_print_pending'),
    path('print/ack/<str:job_id>/', views.print_ack, name='pos_print_ack'),
    path('print/ticket/<int:pk>/json/', views.print_ticket_json, name='pos_print_ticket_json'),
    path('print-jobs/pending/', views.print_jobs_pending, name='pos_print_jobs_pending'),
    path('print-jobs/ping/', views.print_jobs_ping, name='pos_print_jobs_ping'),
    path('print-jobs/<str:job_id>/ack/', views.print_jobs_ack, name='pos_print_jobs_ack'),
    path('print-jobs/<str:job_id>/fail/', views.print_jobs_fail, name='pos_print_jobs_fail'),
    path('docs/impresora/', views.pos_printer_docs, name='pos_printer_docs'),
    path('docs/impresora/descargar/', views.pos_printer_download, name='pos_printer_download'),
    path('docs/impresora/apk/', views.pos_printer_apk, name='pos_printer_apk'),
]
