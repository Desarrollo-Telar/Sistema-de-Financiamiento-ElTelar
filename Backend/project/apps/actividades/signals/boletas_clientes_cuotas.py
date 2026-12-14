# Modelo
from apps.actividades.models import DocumentoNotificacionCliente
from apps.financings.models import Banco, Payment

# signals
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver

from project.database_store import minio_client  # asegúrate de que esté importado correctamente

# tiempo
from datetime import datetime
from django.utils import timezone

@receiver(post_save, sender=DocumentoNotificacionCliente)
def send_message_status_boleta(sender, instance, created, **kwargs):
    if not created:
        if instance.status is False:
            print('mandar mensaje al cliente')

        if instance.status is True:
           
            if instance.numero_referencia is None:
                return

            if instance.numero_referencia == '3696008759':
                return

            banco = Banco.objects.filter(referencia=instance.numero_referencia).first()

            monto_pago = banco.credito if banco else 0
            fecha_emision = banco.fecha if banco else timezone.now()

            pago = Payment.objects.filter(numero_referencia=instance.numero_referencia).first()

            if pago is None and instance.cuota_id and instance.cuota.credit_id_id:
                # Crear el pago y copiar el documento como boleta
                pago = Payment.objects.create(
                    credit=instance.cuota.credit_id,
                    monto=monto_pago,
                    fecha_emision=fecha_emision,
                    numero_referencia=instance.numero_referencia,
                    descripcion=instance.description,
                    boleta=instance.document,
                    sucursal=instance.sucursal,
                )

        # Sincronizar de vuelta con el módulo móvil si esta boleta está vinculada a un cobro de campo
        if not getattr(instance, "_skip_movil_sync", False) and instance.status in (True, False):
            try:
                from apps.movil.models import (
                    DocumentoNotificacionCliente as BoletaMovil,
                    GestionCobro,
                )
                from apps.movil.services import recalcular_cierre_caja

                boletas_vinculadas = BoletaMovil.objects.filter(
                    documento_actividad=instance
                ).select_related("cobro", "cobro__cobrador")
                pago_ref = Payment.objects.filter(numero_referencia=instance.numero_referencia).first()

                for bm in boletas_vinculadas:
                    cobro = bm.cobro
                    if instance.status is True and bm.estado_validacion != BoletaMovil.VAL_VALIDADA:
                        bm.estado_validacion = BoletaMovil.VAL_VALIDADA
                        bm.validado_at = timezone.now()
                        if pago_ref and not bm.pago_vinculado_id:
                            bm.pago_vinculado = pago_ref
                        bm.save(update_fields=["estado_validacion", "validado_at", "pago_vinculado", "actualizado_en"])
                        if cobro.metodo_pago == GestionCobro.METODO_EFECTIVO:
                            cobro.metodo_pago = GestionCobro.METODO_BOLETA
                        cobro.estado_conversion = GestionCobro.CONV_CONVERTIDO
                        cobro.save(update_fields=["metodo_pago", "estado_conversion", "actualizado_en"])
                        recalcular_cierre_caja(cobro.cobrador, fecha=timezone.localtime(cobro.creado_local_at).date())
                    elif instance.status is False and bm.estado_validacion != BoletaMovil.VAL_RECHAZADA:
                        bm.estado_validacion = BoletaMovil.VAL_RECHAZADA
                        bm.validado_at = timezone.now()
                        if not bm.motivo_rechazo:
                            bm.motivo_rechazo = "Rechazada desde el módulo de Notificaciones al Cliente."
                        bm.save(update_fields=["estado_validacion", "validado_at", "motivo_rechazo", "actualizado_en"])
                        cobro.metodo_pago = cobro.metodo_pago_original or GestionCobro.METODO_EFECTIVO
                        cobro.estado_conversion = GestionCobro.CONV_SIN_CONVERTIR
                        cobro.save(update_fields=["metodo_pago", "estado_conversion", "actualizado_en"])
                        recalcular_cierre_caja(cobro.cobrador, fecha=timezone.localtime(cobro.creado_local_at).date())
            except Exception:
                pass

            






@receiver(post_delete, sender=DocumentoNotificacionCliente)
def eliminar_documento_minio(sender, instance, **kwargs):
    if instance.document:
        try:
            minio_client.remove_object("asiatrip", instance.document.name)
            print(f"Archivo eliminado: {instance.document.name}")
        except Exception as e:
            print(f"Error al eliminar el archivo: {e}")
