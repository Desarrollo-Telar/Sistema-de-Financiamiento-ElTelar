from django.urls import path

from .views.web import (
    accion_boleta_movil,
    accion_cierre_movil,
    accion_cobro_movil,
    accion_dispositivo_movil,
    eliminar_cobro_movil,
    panel_boletas_movil,
    panel_cierres_movil,
    panel_cobros_movil,
    panel_dispositivos_movil,
    panel_mapa_movil,
)

app_name = "movil_web"

urlpatterns = [
    path("cobros/", panel_cobros_movil, name="cobros_list"),
    path("cobros/<int:cobro_id>/reclasificar/", accion_cobro_movil, name="cobro_reclasificar"),
    path("cobros/<int:cobro_id>/eliminar/", eliminar_cobro_movil, name="cobro_eliminar"),
    path("boletas/", panel_boletas_movil, name="boletas_list"),
    path("boletas/<int:boleta_id>/accion/", accion_boleta_movil, name="boleta_accion"),
    path("cierres/", panel_cierres_movil, name="cierres_list"),
    path("cierres/<int:cierre_id>/accion/", accion_cierre_movil, name="cierre_accion"),
    path("dispositivos/", panel_dispositivos_movil, name="dispositivos_list"),
    path("dispositivos/<int:pk>/accion/", accion_dispositivo_movil, name="dispositivo_accion"),
    path("mapa/", panel_mapa_movil, name="mapa_activos"),
]
