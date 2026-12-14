# Generated manually for El Telar - Módulo de Reclasificación, Comprobantes y Notificaciones

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('actividades', '0019_notification_actividades_user_id_78c675_idx'),
        ('movil', '0003_dispositivo_ultima_bateria_and_more'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='documentonotificacioncliente',
            name='canal_deposito',
            field=models.CharField(
                blank=True,
                choices=[
                    ('BANCO', 'Cuenta Bancaria'),
                    ('CAJA_RURAL', 'Caja Rural'),
                    ('TRANSFERENCIA', 'Transferencia Bancaria'),
                ],
                default='BANCO',
                max_length=25,
                verbose_name='Canal de Depósito',
            ),
        ),
        migrations.AddField(
            model_name='documentonotificacioncliente',
            name='depositado_por',
            field=models.CharField(
                blank=True,
                choices=[
                    ('COBRADOR', 'Cobrador'),
                    ('CLIENTE', 'Cliente'),
                    ('OFICINA', 'Personal de Oficina'),
                ],
                default='COBRADOR',
                max_length=20,
                verbose_name='Depositado Por',
            ),
        ),
        migrations.AddField(
            model_name='documentonotificacioncliente',
            name='documento_actividad',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='boletas_movil',
                to='actividades.documentonotificacioncliente',
                verbose_name='Documento en Notificaciones al Cliente',
            ),
        ),
        migrations.AddField(
            model_name='documentonotificacioncliente',
            name='es_validacion_manual',
            field=models.BooleanField(
                default=False,
                verbose_name='Validación Manual (sin reporte oportuno)',
            ),
        ),
        migrations.AddField(
            model_name='documentonotificacioncliente',
            name='notificacion_cliente',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='boletas_movil',
                to='actividades.notificationcustomer',
                verbose_name='Notificación al Cliente',
            ),
        ),
        migrations.AddField(
            model_name='documentonotificacioncliente',
            name='observaciones',
            field=models.TextField(
                blank=True,
                default='',
                verbose_name='Observaciones del Comprobante',
            ),
        ),
        migrations.AddField(
            model_name='gestioncobro',
            name='canal_deposito',
            field=models.CharField(
                blank=True,
                choices=[
                    ('BANCO', 'Cuenta Bancaria'),
                    ('CAJA_RURAL', 'Caja Rural'),
                    ('TRANSFERENCIA', 'Transferencia Bancaria'),
                ],
                default='',
                max_length=25,
                verbose_name='Canal de Depósito',
            ),
        ),
        migrations.AddField(
            model_name='gestioncobro',
            name='depositado_por',
            field=models.CharField(
                blank=True,
                choices=[
                    ('COBRADOR', 'Cobrador'),
                    ('CLIENTE', 'Cliente'),
                    ('OFICINA', 'Personal de Oficina'),
                ],
                default='',
                max_length=20,
                verbose_name='Depositado Por',
            ),
        ),
        migrations.AddField(
            model_name='gestioncobro',
            name='reclasificado_en',
            field=models.DateTimeField(
                blank=True,
                null=True,
                verbose_name='Fecha de Reclasificación',
            ),
        ),
        migrations.AddField(
            model_name='gestioncobro',
            name='reclasificado_por',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='cobros_movil_reclasificados',
                to=settings.AUTH_USER_MODEL,
                verbose_name='Reclasificado Por',
            ),
        ),
    ]
