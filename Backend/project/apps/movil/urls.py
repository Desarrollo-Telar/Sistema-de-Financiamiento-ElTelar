from django.urls import path

from .views import (
    CarteraMovilAPIView,
    CierreCajaHoyAPIView,
    CobranzaMovilDetailUpdateAPIView,
    CobranzaMovilListCreateAPIView,
    DispositivosListAPIView,
    DocumentoBoletaListCreateAPIView,
    GestionCobroDetailDeleteAPIView,
    GestionCobroListCreateAPIView,
    LoginMovilAPIView,
    LogoutMovilAPIView,
    MarcarDepositoAPIView,
    MeMovilAPIView,
    ReclasificarCobroAPIView,
    RefreshMovilAPIView,
    RegistrarLogMovilAPIView,
    RegistrarPinMovilAPIView,
    RegistrarUbicacionMovilAPIView,
    RestablecerPinDispositivoAPIView,
    RevocarDispositivoAPIView,
    RutaCobradorAPIView,
    SubirImagenBoletaAPIView,
    SyncPullMovilAPIView,
    UbicacionesActivasAPIView,
    ValidacionManualCobroAPIView,
    ValidarBoletaAPIView,
)

app_name = "movil"

urlpatterns = [
    # Capítulo 1: Autenticación con y sin conexión
    path("auth/login/", LoginMovilAPIView.as_view(), name="auth_login"),
    path("auth/pin/", RegistrarPinMovilAPIView.as_view(), name="auth_pin"),
    path("auth/refresh/", RefreshMovilAPIView.as_view(), name="auth_refresh"),
    path("auth/me/", MeMovilAPIView.as_view(), name="auth_me"),
    path("auth/logout/", LogoutMovilAPIView.as_view(), name="auth_logout"),

    # Catálogo offline y pull de sincronización
    path("movil/cartera/", CarteraMovilAPIView.as_view(), name="cartera"),
    path("movil/sync/pull/", SyncPullMovilAPIView.as_view(), name="sync_pull"),

    # Gestión de dispositivos (backoffice)
    path("movil/dispositivos/", DispositivosListAPIView.as_view(), name="dispositivos_list"),
    path("movil/dispositivos/<int:pk>/revocar/", RevocarDispositivoAPIView.as_view(), name="dispositivo_revocar"),
    path("movil/dispositivos/<int:pk>/restablecer-pin/", RestablecerPinDispositivoAPIView.as_view(), name="dispositivo_restablecer_pin"),

    # Cobros idempotentes, detalle/eliminación, acción "Voy a depositar", reclasificación y validación manual
    path("cobros/", GestionCobroListCreateAPIView.as_view(), name="cobros_list_create"),
    path("cobros/<uuid:uuid_local>/", GestionCobroDetailDeleteAPIView.as_view(), name="cobro_detail_delete"),
    path("cobros/<uuid:uuid_local>/marcar-deposito/", MarcarDepositoAPIView.as_view(), name="cobro_marcar_deposito"),
    path("cobros/<uuid:uuid_local>/reclasificar/", ReclasificarCobroAPIView.as_view(), name="cobro_reclasificar"),
    path("cobros/<uuid:uuid_local>/validacion-manual/", ValidacionManualCobroAPIView.as_view(), name="cobro_validacion_manual"),

    # Boletas (metadatos, cola separada de imágenes y validación backoffice)
    path("boletas/", DocumentoBoletaListCreateAPIView.as_view(), name="boletas_list_create"),
    path("boletas/<int:boleta_id>/imagen/", SubirImagenBoletaAPIView.as_view(), name="boleta_subir_imagen"),
    path("boletas/<int:boleta_id>/validar/", ValidarBoletaAPIView.as_view(), name="boleta_validar"),

    # Cierre de caja oficial
    path("cierre-caja/hoy/", CierreCajaHoyAPIView.as_view(), name="cierre_caja_hoy"),

    # Localización GPS en vivo y ruta del cobrador
    path("movil/ubicacion/", RegistrarUbicacionMovilAPIView.as_view(), name="ubicacion_registrar"),
    path("movil/ubicaciones/activas/", UbicacionesActivasAPIView.as_view(), name="ubicaciones_activas"),
    path("movil/ubicaciones/ruta/<int:cobrador_id>/", RutaCobradorAPIView.as_view(), name="ubicacion_ruta"),

    # Gestión de cobranza en campo (promesas de pago, visitas sin pago, seguimiento)
    path("movil/cobranzas/", CobranzaMovilListCreateAPIView.as_view(), name="cobranzas_list_create"),
    path("movil/cobranzas/<int:pk>/", CobranzaMovilDetailUpdateAPIView.as_view(), name="cobranzas_detail_update"),

    # Reporte y consulta de logs de fallos de la app móvil
    path("movil/logs/", RegistrarLogMovilAPIView.as_view(), name="logs_movil"),
]
