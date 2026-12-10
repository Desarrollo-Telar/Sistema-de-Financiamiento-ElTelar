from rest_framework import serializers

from apps.customers.models import Customer
from apps.financings.models import Credit, PaymentPlan
from apps.users.models import User
from .models import (
    CierreCajaCobrador,
    Dispositivo,
    DocumentoNotificacionCliente,
    GestionCobro,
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


class DispositivoSerializer(serializers.ModelSerializer):
    cobrador_nombre = serializers.SerializerMethodField()
    cobrador_username = serializers.CharField(source="cobrador.username", read_only=True)

    class Meta:
        model = Dispositivo
        fields = [
            "id",
            "device_id",
            "cobrador",
            "cobrador_username",
            "cobrador_nombre",
            "nombre",
            "revocado",
            "revocado_en",
            "ultimo_acceso",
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
            "url_imagen_remota",
            "estado_validacion",
            "motivo_rechazo",
            "validado_at",
            "pago_vinculado",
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
            "observaciones",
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


class GestionCobroCreateSerializer(serializers.Serializer):
    uuid_origen_movil = serializers.UUIDField(required=True)
    cliente_id = serializers.IntegerField(required=False)
    cuota_id = serializers.IntegerField(required=True)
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
    creado_local_at = serializers.DateTimeField(required=False)

    def validate(self, attrs):
        cuota = PaymentPlan.objects.select_related("credit_id", "credit_id__customer_id").filter(
            id=attrs["cuota_id"]
        ).first()
        if cuota is None:
            raise serializers.ValidationError({"cuota_id": "La cuota indicada no existe."})

        credito = None
        if attrs.get("credito_id"):
            credito = Credit.objects.select_related("customer_id").filter(id=attrs["credito_id"]).first()
            if credito is None:
                raise serializers.ValidationError({"credito_id": "El crédito indicado no existe."})
        elif cuota.credit_id_id:
            credito = cuota.credit_id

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


class ValidarBoletaSerializer(serializers.Serializer):
    accion = serializers.ChoiceField(choices=["VALIDAR", "RECHAZAR"])
    motivo_rechazo = serializers.CharField(required=False, allow_blank=True, default="")
    crear_pago = serializers.BooleanField(required=False, default=False)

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
