from django.contrib import admin
from django.utils import timezone

from .models import (
    CierreCajaCobrador,
    Dispositivo,
    DocumentoNotificacionCliente,
    GestionCobro,
    OperacionIdempotente,
)


@admin.action(description="Revocar dispositivos seleccionados")
def revocar_dispositivos(modeladmin, request, queryset):
    queryset.update(
        revocado=True,
        revocado_en=timezone.now(),
        revocado_por=request.user,
    )


@admin.action(description="Reactivar dispositivos seleccionados")
def reactivar_dispositivos(modeladmin, request, queryset):
    queryset.update(
        revocado=False,
        revocado_en=None,
        revocado_por=None,
    )


@admin.register(Dispositivo)
class DispositivoAdmin(admin.ModelAdmin):
    list_display = ("device_id", "cobrador", "nombre", "revocado", "ultimo_acceso", "revocado_en")
    list_filter = ("revocado",)
    search_fields = ("device_id", "nombre", "cobrador__username", "cobrador__first_name", "cobrador__last_name")
    readonly_fields = ("creado_en", "ultimo_acceso")
    actions = [revocar_dispositivos, reactivar_dispositivos]


@admin.register(GestionCobro)
class GestionCobroAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "uuid_origen_movil",
        "cobrador",
        "cliente",
        "credito",
        "cuota",
        "monto_centavos",
        "metodo_pago",
        "estado_conversion",
        "creado_local_at",
    )
    list_filter = ("metodo_pago", "estado_conversion", "sucursal")
    search_fields = (
        "uuid_origen_movil",
        "cliente__first_name",
        "cliente__last_name",
        "credito__codigo_credito",
        "cobrador__username",
    )
    readonly_fields = ("creado_en", "actualizado_en")


@admin.register(DocumentoNotificacionCliente)
class DocumentoNotificacionClienteAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "numero_referencia",
        "cobro",
        "estado_validacion",
        "validado_por",
        "validado_at",
        "creado_en",
    )
    list_filter = ("estado_validacion",)
    search_fields = ("numero_referencia", "uuid_origen_movil", "cobro__cliente__first_name", "cobro__cliente__last_name")
    readonly_fields = ("creado_en", "actualizado_en")


@admin.register(CierreCajaCobrador)
class CierreCajaCobradorAdmin(admin.ModelAdmin):
    list_display = (
        "fecha",
        "cobrador",
        "sucursal",
        "efectivo_pendiente_centavos",
        "en_tramite_deposito_centavos",
        "depositos_centavos",
        "convertido_centavos",
        "cantidad_cobros",
        "estado",
    )
    list_filter = ("estado", "fecha", "sucursal")
    search_fields = ("cobrador__username", "cobrador__first_name", "cobrador__last_name")
    readonly_fields = ("actualizado_en",)


@admin.register(OperacionIdempotente)
class OperacionIdempotenteAdmin(admin.ModelAdmin):
    list_display = ("idempotency_key", "usuario", "endpoint", "status_code", "creado_en")
    list_filter = ("status_code",)
    search_fields = ("idempotency_key", "endpoint", "usuario__username")
    readonly_fields = ("creado_en",)
