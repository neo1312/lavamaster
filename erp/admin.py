from django.contrib import admin

from erp.models import SystemSetting


@admin.register(SystemSetting)
class SystemSettingAdmin(admin.ModelAdmin):
    list_display = ('key', 'value', 'label')
    search_fields = ('key', 'label')
