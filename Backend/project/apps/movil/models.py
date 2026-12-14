from decimal import Decimal
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.customers.models import Customer
from apps.financings.models import Credit, Payment, PaymentPlan
from apps.subsidiaries.models import Subsidiary


class Dispositivo(models.Model):
    """
    Dispositivo móvil vinculado a un cobrador/usuario para habilitar operación offline
    y permitir revocación remota en caso de pérdida o robo.
    """

    cobrador = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="dispositivos_moviles",
        verbose_name="Cobrador / Usuario",
    )
    device_id = models.UUIDField(
        db_index=True,
        verbose_name="ID del Dispositivo (UUID)",
    )
    nombre = models.CharField(
        max_length=120,
        blank=True,
        default="",
        verbose_name="Nombre del Equipo",
    )
    pin_salt = models.CharField(
        max_length=128,
        blank=True,
        default="",
        verbose_name="Salt del PIN (PBKDF2)",
    )
    pin_hash = models.CharField(
        max_length=256,
        blank=True,
        default="",
        verbose_name="Hash del PIN (PBKDF2)",
    )
    pin_configurado_en = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Fecha Configuración PIN",
    )
    requiere_cambio_pin = models.BooleanField(
        default=False,
        verbose_name="Requiere Cambio de PIN",
    )
    ultimo_acceso = models.DateTimeField(
        auto_now=True,
        verbose_name="Último Acceso",
    )
    creado_en = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Fecha de Registro",
    )
    revocado = models.BooleanField(
        default=False,
        verbose_name="Revocado",
    )
    revocado_en = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Fecha de Revocación",
    )
    revocado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="dispositivos_revocados",
        verbose_name="Revocado Por",
    )
    ultima_latitud = models.DecimalField(
        max_digits=10,
        decimal_places=7,
        null=True,
        blank=True,
        verbose_name="Última Latitud",
    )
    ultima_longitud = models.DecimalField(
        max_digits=10,
        decimal_places=7,
        null=True,
        blank=True,
        verbose_name="Última Longitud",
    )
    ultima_precision_metros = models.FloatField(
        null=True,
        blank=True,
        verbose_name="Última Precisión (m)",
    )
    ultima_bateria = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        verbose_name="Última Batería (%)",
    )
    ultima_ubicacion_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name="Fecha Última Ubicación",
    )

    class Meta:
        verbose_name = "Dispositivo Móvil"
        verbose_name_plural = "Dispositivos Móviles"
        unique_together = ("cobrador", "device_id")
        ordering = ["-ultimo_acceso"]

    @property
    def tiene_pin(self) -> bool:
        return bool(self.pin_salt and self.pin_hash and not self.requiere_cambio_pin)

    @property
    def google_maps_url(self) -> str | None:
        if self.ultima_latitud is None or self.ultima_longitud is None:
            return None
        return f"https://www.google.com/maps?q={self.ultima_latitud},{self.ultima_longitud}"

    def __str__(self):
        estado = "REVOCADO" if self.revocado else "ACTIVO"
        return f"{self.cobrador} · {self.nombre or self.device_id} ({estado})"


class GestionCobro(models.Model):
    """
    Cobro registrado en campo desde la app móvil (offline-first).
    Los montos se almacenan como enteros en centavos para evitar errores de punto flotante.
    """

    METODO_EFECTIVO = "EFECTIVO"
    METODO_BOLETA = "BOLETA"
    METODO_TRANSFERENCIA = "TRANSFERENCIA"
    METODOS_PAGO = [
        (METODO_EFECTIVO, "Efectivo"),
        (METODO_BOLETA, "Boleta"),
        (METODO_TRANSFERENCIA, "Transferencia"),
    ]

    CONV_SIN_CONVERTIR = "SIN_CONVERTIR"
    CONV_EN_TRAMITE = "EN_TRAMITE_DEPOSITO"
    CONV_CONVERTIDO = "CONVERTIDO"
    ESTADOS_CONVERSION = [
        (CONV_SIN_CONVERTIR, "Sin Convertir"),
        (CONV_EN_TRAMITE, "En Trámite de Depósito"),
        (CONV_CONVERTIDO, "Convertido"),
    ]

    CANAL_BANCO = "BANCO"
    CANAL_CAJA_RURAL = "CAJA_RURAL"
    CANAL_TRANSFERENCIA = "TRANSFERENCIA"
    CANALES_DEPOSITO = [
        (CANAL_BANCO, "Cuenta Bancaria"),
        (CANAL_CAJA_RURAL, "Caja Rural"),
        (CANAL_TRANSFERENCIA, "Transferencia Bancaria"),
    ]

    DEPOSITADO_COBRADOR = "COBRADOR"
    DEPOSITADO_CLIENTE = "CLIENTE"
    DEPOSITADO_OFICINA = "OFICINA"
    ORIGENES_DEPOSITO = [
        (DEPOSITADO_COBRADOR, "Cobrador"),
        (DEPOSITADO_CLIENTE, "Cliente"),
        (DEPOSITADO_OFICINA, "Personal de Oficina"),
    ]

    uuid_origen_movil = models.UUIDField(
        unique=True,
        default=uuid.uuid4,
        verbose_name="UUID Origen Móvil",
    )
    cobrador = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="gestiones_cobro_movil",
        verbose_name="Cobrador",
    )
    device_id = models.UUIDField(
        null=True,
        blank=True,
        verbose_name="UUID Dispositivo",
    )
    sucursal = models.ForeignKey(
        Subsidiary,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="gestiones_cobro_movil",
        verbose_name="Sucursal",
    )
    cliente = models.ForeignKey(
        Customer,
        on_delete=models.PROTECT,
        related_name="gestiones_cobro_movil",
        verbose_name="Cliente",
    )
    credito = models.ForeignKey(
        Credit,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="gestiones_cobro_movil",
        verbose_name="Crédito",
    )
    cuota = models.ForeignKey(
        PaymentPlan,
        on_delete=models.PROTECT,
        related_name="gestiones_cobro_movil",
        verbose_name="Cuota",
    )
    monto_centavos = models.BigIntegerField(
        verbose_name="Monto (centavos)",
    )
    metodo_pago = models.CharField(
        max_length=25,
        choices=METODOS_PAGO,
        default=METODO_EFECTIVO,
        verbose_name="Método de Pago",
    )
    metodo_pago_original = models.CharField(
        max_length=25,
        choices=METODOS_PAGO,
        default=METODO_EFECTIVO,
        verbose_name="Método de Pago Original",
    )
    estado_conversion = models.CharField(
        max_length=30,
        choices=ESTADOS_CONVERSION,
        default=CONV_SIN_CONVERTIR,
        db_index=True,
        verbose_name="Estado de Conversión",
    )
    canal_deposito = models.CharField(
        max_length=25,
        choices=CANALES_DEPOSITO,
        blank=True,
        default="",
        verbose_name="Canal de Depósito",
    )
    depositado_por = models.CharField(
        max_length=20,
        choices=ORIGENES_DEPOSITO,
        blank=True,
        default="",
        verbose_name="Depositado Por",
    )
    reclasificado_en = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Fecha de Reclasificación",
    )
    reclasificado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="cobros_movil_reclasificados",
        verbose_name="Reclasificado Por",
    )
    observaciones = models.TextField(
        blank=True,
        default="",
        verbose_name="Observaciones",
    )
    latitud = models.DecimalField(
        max_digits=10,
        decimal_places=7,
        null=True,
        blank=True,
        verbose_name="Latitud del Cobro",
    )
    longitud = models.DecimalField(
        max_digits=10,
        decimal_places=7,
        null=True,
        blank=True,
        verbose_name="Longitud del Cobro",
    )
    creado_local_at = models.DateTimeField(
        default=timezone.now,
        verbose_name="Fecha/Hora Captura en Campo",
    )
    creado_en = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Fecha de Sincronización",
    )
    actualizado_en = models.DateTimeField(
        auto_now=True,
        db_index=True,
        verbose_name="Última Actualización",
    )

    class Meta:
        verbose_name = "Gestión de Cobro Móvil"
        verbose_name_plural = "Gestiones de Cobro Móvil"
        ordering = ["-creado_local_at"]
        indexes = [
            models.Index(fields=["cobrador", "actualizado_en"]),
            models.Index(fields=["cobrador", "creado_local_at"]),
        ]

    @property
    def monto_quetzales(self) -> Decimal:
        return (Decimal(self.monto_centavos or 0) / Decimal("100")).quantize(Decimal("0.01"))

    def __str__(self):
        return f"Cobro #{self.id} · {self.cliente} · Q {self.monto_quetzales} ({self.estado_conversion})"


class DocumentoNotificacionCliente(models.Model):
    """
    Boleta o comprobante de depósito asociado a una `GestionCobro`.
    Se crea primero con metadatos (número de referencia) y luego recibe la imagen vía multipart.
    """

    VAL_PENDIENTE = "PENDIENTE"
    VAL_VALIDADA = "VALIDADA"
    VAL_RECHAZADA = "RECHAZADA"
    ESTADOS_VALIDACION = [
        (VAL_PENDIENTE, "Pendiente"),
        (VAL_VALIDADA, "Validada"),
        (VAL_RECHAZADA, "Rechazada"),
    ]

    uuid_origen_movil = models.UUIDField(
        unique=True,
        default=uuid.uuid4,
        verbose_name="UUID Origen Móvil",
    )
    cobro = models.ForeignKey(
        GestionCobro,
        on_delete=models.CASCADE,
        related_name="documentos",
        verbose_name="Gestión de Cobro",
    )
    numero_referencia = models.CharField(
        max_length=120,
        db_index=True,
        verbose_name="Número de Referencia",
    )
    canal_deposito = models.CharField(
        max_length=25,
        choices=GestionCobro.CANALES_DEPOSITO,
        blank=True,
        default=GestionCobro.CANAL_BANCO,
        verbose_name="Canal de Depósito",
    )
    depositado_por = models.CharField(
        max_length=20,
        choices=GestionCobro.ORIGENES_DEPOSITO,
        blank=True,
        default=GestionCobro.DEPOSITADO_COBRADOR,
        verbose_name="Depositado Por",
    )
    es_validacion_manual = models.BooleanField(
        default=False,
        verbose_name="Validación Manual (sin reporte oportuno)",
    )
    observaciones = models.TextField(
        blank=True,
        default="",
        verbose_name="Observaciones del Comprobante",
    )
    imagen = models.ImageField(
        upload_to="movil/boletas/",
        blank=True,
        null=True,
        verbose_name="Imagen de Boleta",
    )
    estado_validacion = models.CharField(
        max_length=20,
        choices=ESTADOS_VALIDACION,
        default=VAL_PENDIENTE,
        db_index=True,
        verbose_name="Estado de Validación",
    )
    motivo_rechazo = models.TextField(
        blank=True,
        default="",
        verbose_name="Motivo de Rechazo",
    )
    validado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="boletas_movil_validadas",
        verbose_name="Validado Por",
    )
    validado_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Fecha de Validación",
    )
    pago_vinculado = models.ForeignKey(
        Payment,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="documentos_movil",
        verbose_name="Pago Vinculado en Financings",
    )
    documento_actividad = models.ForeignKey(
        "actividades.DocumentoNotificacionCliente",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="boletas_movil",
        verbose_name="Documento en Notificaciones al Cliente",
    )
    notificacion_cliente = models.ForeignKey(
        "actividades.NotificationCustomer",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="boletas_movil",
        verbose_name="Notificación al Cliente",
    )
    creado_local_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Fecha Captura en Campo",
    )
    creado_en = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Fecha de Creación",
    )
    actualizado_en = models.DateTimeField(
        auto_now=True,
        db_index=True,
        verbose_name="Última Actualización",
    )

    class Meta:
        verbose_name = "Boleta / Documento de Notificación"
        verbose_name_plural = "Boletas / Documentos de Notificación"
        ordering = ["-creado_en"]

    def get_url_imagen(self) -> str | None:
        if not self.imagen or not self.imagen.name:
            return None

        storage_backend = getattr(settings, "DEFAULT_FILE_STORAGE", "")
        if "s3" in str(storage_backend).lower():
            try:
                from datetime import timedelta
                from project.database_store import minio_client

                bucket = getattr(settings, "AWS_STORAGE_BUCKET_NAME", "asiatrip") or "asiatrip"
                return minio_client.presigned_get_object(
                    bucket_name=bucket,
                    object_name=self.imagen.name,
                    expires=timedelta(hours=1),
                )
            except Exception:
                pass

        try:
            url = self.imagen.url
            if url.startswith("https://https://"):
                url = url.replace("https://https://", "https://", 1)
            elif url.startswith("http://https://"):
                url = url.replace("http://https://", "https://", 1)
            return url
        except Exception:
            media_url = getattr(settings, "MEDIA_URL", "/media/")
            return f"{media_url}{self.imagen.name}"

    def __str__(self):
        return f"Boleta #{self.id} · Ref {self.numero_referencia} ({self.estado_validacion})"


class CierreCajaCobrador(models.Model):
    """
    Totales oficiales diarios por cobrador. Reemplaza siempre al estimado local de Flutter.
    """

    ESTADO_ABIERTO = "ABIERTO"
    ESTADO_CERRADO = "CERRADO"
    ESTADO_CONCILIADO = "CONCILIADO"
    ESTADOS = [
        (ESTADO_ABIERTO, "Abierto"),
        (ESTADO_CERRADO, "Cerrado"),
        (ESTADO_CONCILIADO, "Conciliado"),
    ]

    cobrador = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="cierres_caja_movil",
        verbose_name="Cobrador",
    )
    sucursal = models.ForeignKey(
        Subsidiary,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Sucursal",
    )
    fecha = models.DateField(verbose_name="Fecha")
    efectivo_pendiente_centavos = models.BigIntegerField(
        default=0,
        verbose_name="Efectivo Pendiente (centavos)",
    )
    en_tramite_deposito_centavos = models.BigIntegerField(
        default=0,
        verbose_name="En Trámite de Depósito (centavos)",
    )
    depositos_centavos = models.BigIntegerField(
        default=0,
        verbose_name="Depósitos / Boletas (centavos)",
    )
    convertido_centavos = models.BigIntegerField(
        default=0,
        verbose_name="Efectivo Convertido (centavos)",
    )
    cantidad_cobros = models.IntegerField(
        default=0,
        verbose_name="Cantidad de Cobros",
    )
    estado = models.CharField(
        max_length=20,
        choices=ESTADOS,
        default=ESTADO_ABIERTO,
        verbose_name="Estado",
    )
    actualizado_en = models.DateTimeField(
        auto_now=True,
        verbose_name="Última Actualización",
    )

    class Meta:
        verbose_name = "Cierre de Caja de Cobrador"
        verbose_name_plural = "Cierres de Caja de Cobradores"
        unique_together = ("cobrador", "fecha")
        ordering = ["-fecha"]

    def __str__(self):
        return f"Cierre {self.fecha} · {self.cobrador} ({self.estado})"


class OperacionIdempotente(models.Model):
    """
    Registro de cabeceras `Idempotency-Key` enviadas por el Outbox de Flutter
    para responder de forma idéntica ante reintentos por mala señal.
    """

    idempotency_key = models.UUIDField(
        unique=True,
        verbose_name="Clave de Idempotencia",
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="operaciones_idempotentes_movil",
    )
    endpoint = models.CharField(max_length=160)
    status_code = models.IntegerField(default=200)
    response_json = models.JSONField(default=dict)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Operación Idempotente"
        verbose_name_plural = "Operaciones Idempotentes"
        ordering = ["-creado_en"]

    def __str__(self):
        return f"{self.idempotency_key} ({self.endpoint} -> {self.status_code})"


class UbicacionCobrador(models.Model):
    """
    Historial de ubicaciones GPS reportadas por la app móvil (online en tiempo real
    o sincronizadas en lote tras trabajar sin señal).
    """

    EVENTO_PING = "PING"
    EVENTO_LOGIN = "LOGIN"
    EVENTO_COBRO = "COBRO"
    EVENTO_DEPOSITO = "DEPOSITO"
    EVENTO_BOLETA = "BOLETA"
    EVENTOS = [
        (EVENTO_PING, "Ping periódico"),
        (EVENTO_LOGIN, "Inicio de sesión"),
        (EVENTO_COBRO, "Registro de cobro"),
        (EVENTO_DEPOSITO, "En camino a depósito"),
        (EVENTO_BOLETA, "Adjuntar boleta"),
    ]

    cobrador = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="ubicaciones_moviles",
        verbose_name="Cobrador",
    )
    dispositivo = models.ForeignKey(
        Dispositivo,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ubicaciones",
        verbose_name="Dispositivo",
    )
    device_id = models.UUIDField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name="UUID Dispositivo",
    )
    latitud = models.DecimalField(
        max_digits=10,
        decimal_places=7,
        verbose_name="Latitud",
    )
    longitud = models.DecimalField(
        max_digits=10,
        decimal_places=7,
        verbose_name="Longitud",
    )
    precision_metros = models.FloatField(
        null=True,
        blank=True,
        verbose_name="Precisión (m)",
    )
    velocidad_mps = models.FloatField(
        null=True,
        blank=True,
        verbose_name="Velocidad (m/s)",
    )
    bateria_porcentaje = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        verbose_name="Batería (%)",
    )
    evento = models.CharField(
        max_length=20,
        choices=EVENTOS,
        default=EVENTO_PING,
        verbose_name="Evento",
    )
    capturado_en = models.DateTimeField(
        default=timezone.now,
        db_index=True,
        verbose_name="Fecha/Hora Captura GPS",
    )
    recibido_en = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Fecha/Hora Recepción",
    )

    class Meta:
        verbose_name = "Ubicación de Cobrador"
        verbose_name_plural = "Ubicaciones de Cobradores"
        ordering = ["-capturado_en"]
        indexes = [
            models.Index(fields=["cobrador", "capturado_en"]),
        ]

    @property
    def google_maps_url(self) -> str:
        return f"https://www.google.com/maps?q={self.latitud},{self.longitud}"

    def __str__(self):
        return f"{self.cobrador} ({self.latitud}, {self.longitud}) · {self.evento}"
