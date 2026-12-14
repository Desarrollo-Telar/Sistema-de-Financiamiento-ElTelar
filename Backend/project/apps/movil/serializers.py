from decimal import Decimal

from rest_framework import serializers

from apps.customers.models import Cobranza, CreditCounselor, Customer
from apps.financings.models import Credit, PaymentPlan
from apps.users.models import User
from .models import (
    CierreCajaCobrador,
    Dispositivo,
    DocumentoNotificacionCliente,
    GestionCobro,
    UbicacionCobrador,
)
from .services import obtener_permisos_usuario_movil


class PerfilMovilSerializer(serializers.ModelSerializer):
    nombre = serializers.SerializerMethodField()
    rol = serializers.SerializerMethodField()
    sucursal_id = serializers.SerializerMethodField()
    sucursal_nombre = serializers.SerializerMethodField()
    permisos = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "nombre",
            "email",
            "rol",
            "sucursal_id",
            "sucursal_nombre",
            "permisos",
        ]

    def get_nombre(self, obj):
        return obj.get_full_name()

    def get_rol(self, obj):
        return getattr(getattr(obj, "rol", None), "role_name", None) or "SIN_ROL"

    def get_sucursal_id(self, obj):
        return obj.sucursal_id

    def get_sucursal_nombre(self, obj):
        return getattr(getattr(obj, "sucursal", None), "nombre", None)

    def get_permisos(self, obj):
        return obtener_permisos_usuario_movil(obj)


class LoginMovilSerializer(serializers.Serializer):
    usuario = serializers.CharField(required=False, allow_blank=False)
    username = serializers.CharField(required=False, allow_blank=False)
    password = serializers.CharField(required=True, write_only=True)
    device_id = serializers.UUIDField(required=True)
    nombre = serializers.CharField(required=False, allow_blank=True, default="")
    nombre_equipo = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        usuario = (attrs.get("usuario") or attrs.get("username") or "").strip()
        if not usuario:
            raise serializers.ValidationError({"usuario": "Debe ingresar el nombre de usuario."})
        attrs["usuario"] = usuario
        attrs["nombre_equipo"] = (
            attrs.get("nombre_equipo") or attrs.get("nombre") or ""
        ).strip()[:120]
        return attrs


class RefreshMovilSerializer(serializers.Serializer):
    refresh = serializers.CharField(required=True)


class LogoutMovilSerializer(serializers.Serializer):
    refresh = serializers.CharField(required=False, allow_blank=True, default="")


class RegistrarPinMovilSerializer(serializers.Serializer):
    device_id = serializers.UUIDField(required=False)
    pin_salt = serializers.CharField(required=True, max_length=128)
    pin_hash = serializers.CharField(required=True, max_length=256)

    def validate_pin_salt(self, value):
        v = value.strip()
        if len(v) < 8:
            raise serializers.ValidationError("El pin_salt no tiene un formato válido.")
        return v

    def validate_pin_hash(self, value):
        v = value.strip()
        if len(v) < 16:
            raise serializers.ValidationError("El pin_hash no tiene un formato válido.")
        return v


class DispositivoSerializer(serializers.ModelSerializer):
    cobrador_nombre = serializers.SerializerMethodField()
    cobrador_username = serializers.CharField(source="cobrador.username", read_only=True)
    tiene_pin = serializers.BooleanField(read_only=True)
    google_maps_url = serializers.CharField(read_only=True)

    class Meta:
        model = Dispositivo
        fields = [
            "id",
            "device_id",
            "cobrador",
            "cobrador_username",
            "cobrador_nombre",
            "nombre",
            "tiene_pin",
            "requiere_cambio_pin",
            "pin_configurado_en",
            "revocado",
            "revocado_en",
            "ultimo_acceso",
            "ultima_latitud",
            "ultima_longitud",
            "ultima_precision_metros",
            "ultima_bateria",
            "ultima_ubicacion_at",
            "google_maps_url",
            "creado_en",
        ]

    def get_cobrador_nombre(self, obj):
        return obj.cobrador.get_full_name()


class DocumentoNotificacionSerializer(serializers.ModelSerializer):
    id_servidor = serializers.IntegerField(source="id", read_only=True)
    cobro_id = serializers.IntegerField(source="cobro.id", read_only=True)
    cobro_uuid = serializers.UUIDField(source="cobro.uuid_origen_movil", read_only=True)
    cliente_nombre = serializers.SerializerMethodField()
    url_imagen_remota = serializers.SerializerMethodField()

    class Meta:
        model = DocumentoNotificacionCliente
        fields = [
            "id",
            "id_servidor",
            "uuid_origen_movil",
            "cobro_id",
            "cobro_uuid",
            "cliente_nombre",
            "numero_referencia",
            "canal_deposito",
            "depositado_por",
            "es_validacion_manual",
            "observaciones",
            "url_imagen_remota",
            "estado_validacion",
            "motivo_rechazo",
            "validado_at",
            "pago_vinculado",
            "documento_actividad",
            "notificacion_cliente",
            "creado_local_at",
            "creado_en",
            "actualizado_en",
        ]

    def get_cliente_nombre(self, obj):
        return obj.cobro.cliente.get_full_name() if obj.cobro_id and obj.cobro.cliente_id else ""

    def get_url_imagen_remota(self, obj):
        return obj.get_url_imagen()


class GestionCobroSerializer(serializers.ModelSerializer):
    id_servidor = serializers.IntegerField(source="id", read_only=True)
    monto_quetzales = serializers.SerializerMethodField()
    cliente_nombre = serializers.SerializerMethodField()
    codigo_credito = serializers.SerializerMethodField()
    numero_cuota = serializers.SerializerMethodField()
    reclasificado_por_nombre = serializers.SerializerMethodField()
    fue_reclasificado = serializers.SerializerMethodField()
    documentos = DocumentoNotificacionSerializer(many=True, read_only=True)

    class Meta:
        model = GestionCobro
        fields = [
            "id",
            "id_servidor",
            "uuid_origen_movil",
            "cobrador",
            "device_id",
            "sucursal",
            "cliente",
            "cliente_nombre",
            "credito",
            "codigo_credito",
            "cuota",
            "numero_cuota",
            "monto_centavos",
            "monto_quetzales",
            "metodo_pago",
            "metodo_pago_original",
            "estado_conversion",
            "canal_deposito",
            "depositado_por",
            "reclasificado_en",
            "reclasificado_por",
            "reclasificado_por_nombre",
            "fue_reclasificado",
            "observaciones",
            "latitud",
            "longitud",
            "creado_local_at",
            "creado_en",
            "actualizado_en",
            "documentos",
        ]

    def get_monto_quetzales(self, obj):
        return f"{obj.monto_quetzales:.2f}"

    def get_cliente_nombre(self, obj):
        return obj.cliente.get_full_name() if obj.cliente_id else ""

    def get_codigo_credito(self, obj):
        return obj.credito.codigo_credito if obj.credito_id else None

    def get_numero_cuota(self, obj):
        return obj.cuota.mes if obj.cuota_id else None

    def get_reclasificado_por_nombre(self, obj):
        return obj.reclasificado_por.get_full_name() if obj.reclasificado_por_id else None

    def get_fue_reclasificado(self, obj):
        return bool(
            obj.reclasificado_en
            or (obj.metodo_pago_original and obj.metodo_pago != obj.metodo_pago_original)
        )


class GestionCobroCreateSerializer(serializers.Serializer):
    uuid_origen_movil = serializers.UUIDField(required=True)
    cliente_id = serializers.IntegerField(required=False)
    cuota_id = serializers.IntegerField(required=False, allow_null=True)
    credito_id = serializers.IntegerField(required=False, allow_null=True)
    monto_centavos = serializers.IntegerField(required=True, min_value=1)
    metodo_pago = serializers.ChoiceField(
        choices=GestionCobro.METODOS_PAGO,
        default=GestionCobro.METODO_EFECTIVO,
    )
    metodo_pago_original = serializers.ChoiceField(
        choices=GestionCobro.METODOS_PAGO,
        required=False,
    )
    observaciones = serializers.CharField(required=False, allow_blank=True, default="")
    # Datos opcionales de comprobante al momento de registrar el cobro
    numero_referencia = serializers.CharField(required=False, allow_blank=True, default="", max_length=120)
    boleta_uuid = serializers.UUIDField(required=False, allow_null=True)
    canal_deposito = serializers.ChoiceField(
        choices=GestionCobro.CANALES_DEPOSITO,
        required=False,
        allow_blank=True,
        default="",
    )
    depositado_por = serializers.ChoiceField(
        choices=GestionCobro.ORIGENES_DEPOSITO,
        required=False,
        allow_blank=True,
        default="",
    )
    observaciones_comprobante = serializers.CharField(required=False, allow_blank=True, default="")
    latitud = serializers.DecimalField(
        max_digits=10,
        decimal_places=7,
        required=False,
        allow_null=True,
        min_value=Decimal("-90"),
        max_value=Decimal("90"),
    )
    longitud = serializers.DecimalField(
        max_digits=10,
        decimal_places=7,
        required=False,
        allow_null=True,
        min_value=Decimal("-180"),
        max_value=Decimal("180"),
    )
    creado_local_at = serializers.DateTimeField(required=False)

    def validate(self, attrs):
        from django.utils import timezone
        from apps.movil.views.cobros import determinar_cuota_vigente_de_lista

        credito = None
        if attrs.get("credito_id"):
            credito = Credit.objects.select_related("customer_id").filter(id=attrs["credito_id"]).first()
            if credito is None:
                raise serializers.ValidationError({"credito_id": "El crédito indicado no existe."})

        cuota = None
        if attrs.get("cuota_id"):
            cuota = PaymentPlan.objects.select_related("credit_id", "credit_id__customer_id").filter(
                id=attrs["cuota_id"]
            ).first()
            if cuota is None:
                raise serializers.ValidationError({"cuota_id": "La cuota indicada no existe."})
            if credito is None and cuota.credit_id_id:
                credito = cuota.credit_id
        elif credito is not None:
            # Si solo enviaron credito_id, resolver automáticamente la cuota vigente
            cuotas_cred = list(
                PaymentPlan.objects.filter(credit_id=credito, status=False).order_by("mes", "due_date", "id")
            )
            cuota = determinar_cuota_vigente_de_lista(
                cuotas_cred, timezone.localtime(timezone.now()).date()
            )
            if cuota is None:
                raise serializers.ValidationError(
                    {"cuota_id": "El crédito indicado no tiene una cuota vigente pendiente."}
                )
        else:
            raise serializers.ValidationError(
                {"cuota_id": "Debe indicar cuota_id o credito_id para registrar el cobro."}
            )

        cliente = None
        if attrs.get("cliente_id"):
            cliente = Customer.objects.filter(id=attrs["cliente_id"]).first()
            if cliente is None:
                raise serializers.ValidationError({"cliente_id": "El cliente indicado no existe."})
        elif credito and credito.customer_id_id:
            cliente = credito.customer_id

        if cliente is None:
            raise serializers.ValidationError({"cliente_id": "Debe indicar un cliente válido para el cobro."})

        if credito and cuota.credit_id_id and cuota.credit_id_id != credito.id:
            raise serializers.ValidationError({"cuota_id": "La cuota no pertenece al crédito indicado."})

        attrs["cuota_obj"] = cuota
        attrs["credito_obj"] = credito
        attrs["cliente_obj"] = cliente
        if not attrs.get("metodo_pago_original"):
            attrs["metodo_pago_original"] = attrs["metodo_pago"]
        return attrs


class DocumentoNotificacionCreateSerializer(serializers.Serializer):
    uuid_origen_movil = serializers.UUIDField(required=True)
    cobro_uuid = serializers.UUIDField(required=False, allow_null=True)
    cobro_id = serializers.IntegerField(required=False, allow_null=True)
    numero_referencia = serializers.CharField(required=True, max_length=120)
    canal_deposito = serializers.ChoiceField(
        choices=GestionCobro.CANALES_DEPOSITO,
        required=False,
        default=GestionCobro.CANAL_BANCO,
    )
    depositado_por = serializers.ChoiceField(
        choices=GestionCobro.ORIGENES_DEPOSITO,
        required=False,
        default=GestionCobro.DEPOSITADO_COBRADOR,
    )
    observaciones = serializers.CharField(required=False, allow_blank=True, default="")
    creado_local_at = serializers.DateTimeField(required=False)

    def validate(self, attrs):
        cobro_uuid = attrs.get("cobro_uuid")
        cobro_id = attrs.get("cobro_id")
        if not cobro_uuid and not cobro_id:
            raise serializers.ValidationError(
                {"cobro_uuid": "Debe enviar cobro_uuid o cobro_id para vincular la boleta."}
            )

        cobro = None
        if cobro_uuid:
            cobro = GestionCobro.objects.filter(uuid_origen_movil=cobro_uuid).first()
        elif cobro_id:
            cobro = GestionCobro.objects.filter(id=cobro_id).first()

        if cobro is None:
            raise serializers.ValidationError(
                {"cobro_uuid": "No se encontró el cobro asociado. Sincronice el cobro primero."}
            )

        attrs["cobro_obj"] = cobro
        attrs["numero_referencia"] = attrs["numero_referencia"].strip()
        return attrs


class ReclasificarCobroSerializer(serializers.Serializer):
    """
    Serializer para reclasificar un cobro (EFECTIVO -> BOLETA/TRANSFERENCIA)
    o registrar una validación manual cuando el cliente no reportó el comprobante.
    """

    numero_referencia = serializers.CharField(required=True, max_length=120)
    metodo_pago = serializers.ChoiceField(
        choices=[
            (GestionCobro.METODO_BOLETA, "Boleta"),
            (GestionCobro.METODO_TRANSFERENCIA, "Transferencia"),
        ],
        required=False,
        default=GestionCobro.METODO_BOLETA,
    )
    canal_deposito = serializers.ChoiceField(
        choices=GestionCobro.CANALES_DEPOSITO,
        required=False,
        default=GestionCobro.CANAL_BANCO,
    )
    depositado_por = serializers.ChoiceField(
        choices=GestionCobro.ORIGENES_DEPOSITO,
        required=False,
        default=GestionCobro.DEPOSITADO_COBRADOR,
    )
    observaciones = serializers.CharField(required=False, allow_blank=True, default="")
    boleta_uuid = serializers.UUIDField(required=False, allow_null=True)
    creado_local_at = serializers.DateTimeField(required=False)
    validar_inmediatamente = serializers.BooleanField(required=False, default=False)

    def validate_numero_referencia(self, value):
        v = (value or "").strip()
        if not v:
            raise serializers.ValidationError("Debe indicar el número de referencia del comprobante.")
        return v


class ValidarBoletaSerializer(serializers.Serializer):
    accion = serializers.ChoiceField(choices=["VALIDAR", "RECHAZAR"])
    motivo_rechazo = serializers.CharField(required=False, allow_blank=True, default="")
    crear_pago = serializers.BooleanField(required=False, default=True)

    def validate(self, attrs):
        if attrs["accion"] == "RECHAZAR" and not attrs.get("motivo_rechazo", "").strip():
            raise serializers.ValidationError(
                {"motivo_rechazo": "Debe especificar el motivo del rechazo para notificar al cobrador."}
            )
        return attrs


class CierreCajaSerializer(serializers.ModelSerializer):
    es_estimado = serializers.SerializerMethodField()

    class Meta:
        model = CierreCajaCobrador
        fields = [
            "id",
            "cobrador",
            "sucursal",
            "fecha",
            "efectivo_pendiente_centavos",
            "en_tramite_deposito_centavos",
            "depositos_centavos",
            "convertido_centavos",
            "cantidad_cobros",
            "estado",
            "es_estimado",
            "actualizado_en",
        ]

    def get_es_estimado(self, obj):
        return False


class UbicacionInputSerializer(serializers.Serializer):
    latitud = serializers.DecimalField(
        max_digits=10,
        decimal_places=7,
        min_value=Decimal("-90"),
        max_value=Decimal("90"),
    )
    longitud = serializers.DecimalField(
        max_digits=10,
        decimal_places=7,
        min_value=Decimal("-180"),
        max_value=Decimal("180"),
    )
    precision_metros = serializers.FloatField(required=False, allow_null=True, min_value=0)
    velocidad_mps = serializers.FloatField(required=False, allow_null=True, min_value=0)
    bateria_porcentaje = serializers.IntegerField(required=False, allow_null=True, min_value=0, max_value=100)
    evento = serializers.ChoiceField(
        choices=UbicacionCobrador.EVENTOS,
        required=False,
        default=UbicacionCobrador.EVENTO_PING,
    )
    capturado_en = serializers.DateTimeField(required=False)


class UbicacionCobradorSerializer(serializers.ModelSerializer):
    google_maps_url = serializers.CharField(read_only=True)

    class Meta:
        model = UbicacionCobrador
        fields = [
            "id",
            "cobrador",
            "device_id",
            "latitud",
            "longitud",
            "precision_metros",
            "velocidad_mps",
            "bateria_porcentaje",
            "evento",
            "capturado_en",
            "recibido_en",
            "google_maps_url",
        ]


class LogFalloMovilInputSerializer(serializers.Serializer):
    """
    Serializer para recibir reportes de errores, excepciones o fallos desde la app móvil
    (individual o en lote tras operar offline).
    """

    NIVELES = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

    level = serializers.CharField(required=False, default="ERROR", max_length=20)
    message = serializers.CharField(required=True, max_length=4000)
    source = serializers.CharField(required=False, allow_blank=True, default="AppMovil", max_length=80)
    category = serializers.CharField(required=False, allow_blank=True, default="App Móvil", max_length=50)
    screen = serializers.CharField(required=False, allow_blank=True, default="", max_length=120)
    pantalla = serializers.CharField(required=False, allow_blank=True, default="", max_length=120)
    error_type = serializers.CharField(required=False, allow_blank=True, default="", max_length=120)
    stack_trace = serializers.CharField(required=False, allow_blank=True, allow_null=True, default="")
    traceback = serializers.CharField(required=False, allow_blank=True, allow_null=True, default="")
    app_version = serializers.CharField(required=False, allow_blank=True, default="", max_length=50)
    os_version = serializers.CharField(required=False, allow_blank=True, default="", max_length=80)
    device_model = serializers.CharField(required=False, allow_blank=True, default="", max_length=120)
    device_id = serializers.CharField(required=False, allow_blank=True, default="", max_length=64)
    offline = serializers.BooleanField(required=False, allow_null=True, default=None)
    occurred_at = serializers.DateTimeField(required=False, allow_null=True)
    context = serializers.DictField(required=False, default=dict)
    metadata = serializers.DictField(required=False, default=dict)

    def validate_level(self, value):
        v = (value or "ERROR").strip().upper()
        if v not in self.NIVELES:
            raise serializers.ValidationError(
                f"Nivel no válido '{value}'. Use uno de: {', '.join(self.NIVELES)}."
            )
        return v

    def validate(self, attrs):
        attrs["message"] = (attrs.get("message") or "").strip()[:4000]
        if not attrs["message"]:
            raise serializers.ValidationError({"message": "El mensaje del fallo no puede estar vacío."})

        attrs["screen_final"] = (attrs.get("screen") or attrs.get("pantalla") or "").strip()[:120]
        raw_tb = attrs.get("stack_trace") or attrs.get("traceback") or ""
        attrs["traceback_final"] = str(raw_tb)[:15000] if raw_tb else None

        ctx = {}
        if isinstance(attrs.get("metadata"), dict):
            ctx.update(attrs["metadata"])
        if isinstance(attrs.get("context"), dict):
            ctx.update(attrs["context"])
        attrs["context_final"] = ctx
        return attrs


OPCIONES_TIPO_COBRANZA_MOVIL = [
    ("preventiva", "Preventiva"),
    ("normal", "Normal"),
    ("judicial", "Judicial"),
]

OPCIONES_TIPO_GESTION_MOVIL = [
    ("visita", "Visita presencial"),
    ("llamada", "Llamada"),
    ("whatsapp", "WhatsApp"),
    ("correo", "Correo electrónico"),
]

OPCIONES_RESULTADO_COBRANZA_MOVIL = [
    ("Promesa de pago", "Promesa de pago"),
    ("Reprogramación de fecha", "Reprogramación de fecha"),
    ("No localizable", "No localizable"),
    ("Negativa de pago", "Negativa de pago"),
    ("Traslado a Cobro Jurídico", "Traslado a Cobro Jurídico"),
    ("Mensaje 1 Enviado", "Mensaje 1 Enviado"),
]

OPCIONES_ESTADO_COBRANZA_MOVIL = [
    ("PENDIENTE", "Pendiente"),
    ("INCUMPLIDO", "Incumplido"),
    ("COMPLETADO", "Completado"),
]

RESULTADOS_REQUIEREN_FECHA_PROMESA = {
    "Promesa de pago",
    "Reprogramación de fecha",
}

CATALOGOS_COBRANZA_MOVIL = {
    "tipo_cobranza": [{"value": k, "label": v} for k, v in OPCIONES_TIPO_COBRANZA_MOVIL],
    "tipo_gestion": [{"value": k, "label": v} for k, v in OPCIONES_TIPO_GESTION_MOVIL],
    "resultado": [{"value": k, "label": v} for k, v in OPCIONES_RESULTADO_COBRANZA_MOVIL],
    "estado_cobranza": [{"value": k, "label": v} for k, v in OPCIONES_ESTADO_COBRANZA_MOVIL],
}


class CobranzaMovilSerializer(serializers.ModelSerializer):
    credito_id = serializers.IntegerField(source="credito.id", read_only=True)
    codigo_credito = serializers.SerializerMethodField()
    cliente_id = serializers.SerializerMethodField()
    cliente_nombre = serializers.SerializerMethodField()
    cuota_id = serializers.IntegerField(source="cuota.id", read_only=True)
    numero_cuota = serializers.SerializerMethodField()
    asesor_nombre = serializers.SerializerMethodField()
    dias_restantes = serializers.SerializerMethodField()

    class Meta:
        model = Cobranza
        fields = [
            "id",
            "codigo_gestion",
            "credito_id",
            "codigo_credito",
            "cliente_id",
            "cliente_nombre",
            "cuota_id",
            "numero_cuota",
            "asesor_credito",
            "asesor_nombre",
            "tipo_cobranza",
            "tipo_gestion",
            "resultado",
            "estado_cobranza",
            "monto_pendiente",
            "interes_pendiente",
            "mora_pendiente",
            "fecha_limite_cuota",
            "fecha_gestion",
            "fecha_promesa_pago",
            "fecha_seguimiento",
            "telefono_contacto",
            "observaciones",
            "count",
            "dias_restantes",
            "fecha_registro",
            "fecha_actualizacion",
        ]

    def get_codigo_credito(self, obj):
        return obj.credito.codigo_credito if obj.credito_id else None

    def get_cliente_id(self, obj):
        return obj.credito.customer_id_id if obj.credito_id else None

    def get_cliente_nombre(self, obj):
        if obj.credito_id and obj.credito.customer_id_id:
            return obj.credito.customer_id.get_full_name()
        return ""

    def get_numero_cuota(self, obj):
        return obj.cuota.mes if obj.cuota_id else None

    def get_asesor_nombre(self, obj):
        if not obj.asesor_credito_id:
            return None
        return f"{obj.asesor_credito.nombre or ''} {obj.asesor_credito.apellido or ''}".strip()

    def get_dias_restantes(self, obj):
        try:
            return obj.calcular_dias()
        except Exception:
            return None


class CobranzaMovilCreateSerializer(serializers.Serializer):
    """
    Serializer móvil offline-first para registrar una gestión de cobranza
    (`apps.customers.models.Cobranza`) cuando el cliente no realiza pago en la visita.
    Autocompleta cuota vigente, saldos, fecha límite, teléfono y asesor si no se envían.
    """

    credito_id = serializers.IntegerField(required=False, allow_null=True)
    cuota_id = serializers.IntegerField(required=False, allow_null=True)
    tipo_cobranza = serializers.ChoiceField(
        choices=OPCIONES_TIPO_COBRANZA_MOVIL,
        required=False,
        allow_blank=True,
    )
    tipo_gestion = serializers.ChoiceField(
        choices=OPCIONES_TIPO_GESTION_MOVIL,
        required=False,
        default="visita",
    )
    resultado = serializers.ChoiceField(
        choices=OPCIONES_RESULTADO_COBRANZA_MOVIL,
        required=False,
        default="Promesa de pago",
    )
    estado_cobranza = serializers.ChoiceField(
        choices=OPCIONES_ESTADO_COBRANZA_MOVIL,
        required=False,
        default="PENDIENTE",
    )
    fecha_gestion = serializers.DateTimeField(required=False, allow_null=True)
    fecha_promesa_pago = serializers.DateField(required=False, allow_null=True)
    fecha_seguimiento = serializers.DateTimeField(required=False, allow_null=True)
    telefono_contacto = serializers.CharField(required=False, allow_blank=True, default="", max_length=75)
    observaciones = serializers.CharField(required=False, allow_blank=True, default="")
    monto_pendiente = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True)
    interes_pendiente = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True)
    mora_pendiente = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True)
    actualizar_existente = serializers.BooleanField(required=False, default=True)
    latitud = serializers.DecimalField(
        max_digits=10,
        decimal_places=7,
        required=False,
        allow_null=True,
        min_value=Decimal("-90"),
        max_value=Decimal("90"),
    )
    longitud = serializers.DecimalField(
        max_digits=10,
        decimal_places=7,
        required=False,
        allow_null=True,
        min_value=Decimal("-180"),
        max_value=Decimal("180"),
    )

    def validate(self, attrs):
        from django.utils import timezone
        from apps.movil.views.cobros import determinar_cuota_vigente_de_lista

        credito = None
        if attrs.get("credito_id"):
            credito = Credit.objects.select_related("customer_id", "asesor_de_credito").filter(
                id=attrs["credito_id"]
            ).first()
            if credito is None:
                raise serializers.ValidationError({"credito_id": "El crédito indicado no existe."})

        cuota = None
        if attrs.get("cuota_id"):
            cuota = PaymentPlan.objects.select_related("credit_id", "credit_id__customer_id").filter(
                id=attrs["cuota_id"]
            ).first()
            if cuota is None:
                raise serializers.ValidationError({"cuota_id": "La cuota indicada no existe."})
            if credito is None and cuota.credit_id_id:
                credito = cuota.credit_id
        elif credito is not None:
            cuotas_cred = list(
                PaymentPlan.objects.filter(credit_id=credito, status=False).order_by("mes", "due_date", "id")
            )
            cuota = determinar_cuota_vigente_de_lista(
                cuotas_cred, timezone.localtime(timezone.now()).date()
            )
            if cuota is None:
                cuota = PaymentPlan.objects.filter(credit_id=credito).order_by("-id").first()
            if cuota is None:
                raise serializers.ValidationError(
                    {"cuota_id": "El crédito indicado no tiene cuotas registradas para gestionar cobranza."}
                )
        else:
            raise serializers.ValidationError(
                {"credito_id": "Debe indicar credito_id o cuota_id para registrar la gestión de cobranza."}
            )

        if credito and cuota.credit_id_id and cuota.credit_id_id != credito.id:
            raise serializers.ValidationError({"cuota_id": "La cuota no pertenece al crédito indicado."})

        resultado = attrs.get("resultado") or "Promesa de pago"
        fecha_promesa = attrs.get("fecha_promesa_pago")
        fecha_seg = attrs.get("fecha_seguimiento")

        if resultado in RESULTADOS_REQUIEREN_FECHA_PROMESA and not fecha_promesa and not fecha_seg:
            raise serializers.ValidationError(
                {
                    "fecha_promesa_pago": (
                        f"Debe indicar la fecha promesa de pago o seguimiento cuando el resultado es '{resultado}'."
                    )
                }
            )

        # Sugerencia automática de tipo_cobranza si no se envió
        if not attrs.get("tipo_cobranza"):
            if getattr(credito, "estado_judicial", False):
                attrs["tipo_cobranza"] = "judicial"
            elif getattr(cuota, "cuota_vencida", False):
                attrs["tipo_cobranza"] = "normal"
            else:
                attrs["tipo_cobranza"] = "preventiva"

        attrs["credito_obj"] = credito
        attrs["cuota_obj"] = cuota
        return attrs


class CobranzaMovilUpdateSerializer(serializers.Serializer):
    """Actualización / seguimiento desde móvil sobre una `Cobranza` existente."""

    tipo_cobranza = serializers.ChoiceField(choices=OPCIONES_TIPO_COBRANZA_MOVIL, required=False)
    tipo_gestion = serializers.ChoiceField(choices=OPCIONES_TIPO_GESTION_MOVIL, required=False)
    resultado = serializers.ChoiceField(choices=OPCIONES_RESULTADO_COBRANZA_MOVIL, required=False)
    estado_cobranza = serializers.ChoiceField(choices=OPCIONES_ESTADO_COBRANZA_MOVIL, required=False)
    fecha_gestion = serializers.DateTimeField(required=False, allow_null=True)
    fecha_promesa_pago = serializers.DateField(required=False, allow_null=True)
    fecha_seguimiento = serializers.DateTimeField(required=False, allow_null=True)
    telefono_contacto = serializers.CharField(required=False, allow_blank=True, max_length=75)
    observaciones = serializers.CharField(required=False, allow_blank=True)
    latitud = serializers.DecimalField(
        max_digits=10,
        decimal_places=7,
        required=False,
        allow_null=True,
        min_value=Decimal("-90"),
        max_value=Decimal("90"),
    )
    longitud = serializers.DecimalField(
        max_digits=10,
        decimal_places=7,
        required=False,
        allow_null=True,
        min_value=Decimal("-180"),
        max_value=Decimal("180"),
    )
