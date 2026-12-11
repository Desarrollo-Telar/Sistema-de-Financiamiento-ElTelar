import uuid
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.customers.models import Customer
from apps.financings.models import Credit, Payment, PaymentPlan
from apps.roles.models import Role
from apps.subsidiaries.models import Subsidiary
from apps.users.models import User

from .models import (
    CierreCajaCobrador,
    Dispositivo,
    DocumentoNotificacionCliente,
    GestionCobro,
    UbicacionCobrador,
)


class MovilAPITestCase(TestCase):
    """Pruebas automatizadas del backend móvil (auth, PIN, revocación, idempotencia, boletas y cierre)."""

    def setUp(self):
        self.client = APIClient()

        self.rol_asesor, _ = Role.objects.get_or_create(role_name="Asesor de Crédito")
        self.rol_admin, _ = Role.objects.get_or_create(role_name="Administrador")

        self.sucursal = Subsidiary.objects.create(nombre="Sucursal Central")

        self.cobrador = User.objects.create_user(
            username="cobrador_test",
            email="cobrador_test@eltelar.gt",
            password="Password123!",
            first_name="Carlos",
            last_name="Pérez",
            identification_number="1234567890101",
            user_code="USR-COB-01",
            rol=self.rol_asesor,
            sucursal=self.sucursal,
            status=True,
        )
        self.admin_user = User.objects.create_user(
            username="admin_test",
            email="admin_test@eltelar.gt",
            password="Password123!",
            first_name="Ana",
            last_name="Admin",
            identification_number="9876543210101",
            user_code="USR-ADM-01",
            rol=self.rol_admin,
            sucursal=self.sucursal,
            status=True,
        )

        self.cliente = Customer.objects.create(
            user_id=self.cobrador,
            customer_code="CLI-MOV-001",
            first_name="María",
            last_name="López",
            identification_number="2345678901234",
            email="maria@example.com",
            date_birth=date(1990, 5, 10),
            place_birth="Cobán",
            marital_status="SOLTER@",
            person_type="Individual (PI)",
            sucursal=self.sucursal,
        )

        hoy = timezone.localdate()
        self.credito = Credit.objects.create(
            proposito="Capital de trabajo",
            monto=Decimal("5000.00"),
            plazo=12,
            tasa_interes=Decimal("0.02500"),
            fecha_inicio=hoy,
            fecha_vencimiento=hoy + timedelta(days=365),
            tipo_credito="COMERCIO",
            codigo_credito="CRED-MOV-001",
            customer_id=self.cliente,
            saldo_pendiente=Decimal("5000.00"),
            saldo_actual=Decimal("5000.00"),
            sucursal=self.sucursal,
            is_paid_off=False,
        )

        ahora = timezone.now()
        self.cuota = PaymentPlan.objects.create(
            mes=1,
            start_date=ahora,
            due_date=ahora + timedelta(days=30),
            fecha_limite=ahora + timedelta(days=35),
            outstanding_balance=Decimal("5000.00"),
            principal=Decimal("400.00"),
            interest=Decimal("100.00"),
            installment=Decimal("500.00"),
            saldo_pendiente=Decimal("5000.00"),
            credit_id=self.credito,
            sucursal=self.sucursal,
            status=False,
        )

        self.device_id = str(uuid.uuid4())

    @patch("apps.movil.views.auth.send_email_user_conect_or_disconect")
    def _login(self, user="cobrador_test", password="Password123!", device_id=None, _mock_tg=None):
        resp = self.client.post(
            reverse("movil:auth_login"),
            {
                "usuario": user,
                "password": password,
                "device_id": device_id or self.device_id,
                "nombre": "Samsung A54",
            },
            format="json",
        )
        return resp

    def test_login_guarda_pin_y_no_vuelve_a_pedirlo_en_siguiente_login(self):
        # 1. Primer login: pin.configurado debe ser False
        resp = self._login()
        self.assertEqual(resp.status_code, 200)
        self.assertIn("access", resp.data)
        self.assertIn("refresh", resp.data)
        self.assertFalse(resp.data["pin"]["configurado"])

        access = resp.data["access"]
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access}",
            HTTP_X_DEVICE_ID=self.device_id,
        )

        # 2. Guardar verificador PBKDF2 del PIN
        pin_resp = self.client.post(
            reverse("movil:auth_pin"),
            {
                "pin_salt": "c2FsdF9wcm9iYWRhXzEyMzQ1Ng==",
                "pin_hash": "aGFzaF9wYmtkZjJfc2VndXJvXzEyMzQ1Njc4OTAxMjM0NTY=",
            },
            format="json",
        )
        self.assertEqual(pin_resp.status_code, 200)
        self.assertTrue(pin_resp.data["pin"]["configurado"])

        # 3. Segundo login online con el mismo usuario + dispositivo:
        # devuelve el salt y hash para que Flutter no pida crear PIN de nuevo
        resp2 = self._login()
        self.assertEqual(resp2.status_code, 200)
        self.assertTrue(resp2.data["pin"]["configurado"])
        self.assertEqual(resp2.data["pin"]["pin_salt"], "c2FsdF9wcm9iYWRhXzEyMzQ1Ng==")
        self.assertEqual(
            resp2.data["pin"]["pin_hash"],
            "aGFzaF9wYmtkZjJfc2VndXJvXzEyMzQ1Njc4OTAxMjM0NTY=",
        )

    @patch("apps.movil.views.auth.send_telegram_dispositivo_revocado")
    def test_revocacion_y_restablecimiento_pin_por_supervisor(self, _mock_tg):
        login_resp = self._login()
        access = login_resp.data["access"]
        refresh = login_resp.data["refresh"]
        disp = Dispositivo.objects.get(cobrador=self.cobrador, device_id=self.device_id)

        # Supervisor restablece PIN
        self.client.force_authenticate(user=self.admin_user)
        reset_resp = self.client.post(
            reverse("movil:dispositivo_restablecer_pin", args=[disp.id]),
            {},
            format="json",
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertTrue(reset_resp.data["requiere_cambio_pin"])

        # Supervisor revoca dispositivo
        rev_resp = self.client.post(
            reverse("movil:dispositivo_revocar", args=[disp.id]),
            {"revocado": True},
            format="json",
        )
        self.assertEqual(rev_resp.status_code, 200)
        self.assertTrue(rev_resp.data["revocado"])

        # /auth/me/ y /auth/refresh/ deben rechazar con 403 dispositivo_revocado
        self.client.force_authenticate(user=None)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access}",
            HTTP_X_DEVICE_ID=self.device_id,
        )
        me_resp = self.client.get(reverse("movil:auth_me"))
        self.assertEqual(me_resp.status_code, 403)
        self.assertEqual(me_resp.data["code"], "dispositivo_revocado")

        ref_resp = self.client.post(
            reverse("movil:auth_refresh"),
            {"refresh": refresh},
            format="json",
        )
        self.assertEqual(ref_resp.status_code, 403)
        self.assertEqual(ref_resp.data["code"], "dispositivo_revocado")

    @patch("apps.movil.views.cobros.send_telegram_boleta_movil")
    @patch("apps.movil.services.send_telegram_boleta_movil")
    def test_flujo_completo_idempotencia_cobro_boleta_validacion_y_cierre(self, _m1, _m2):
        login_resp = self._login()
        access = login_resp.data["access"]
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access}",
            HTTP_X_DEVICE_ID=self.device_id,
        )

        # 1. Crear cobro idempotente (Q 500.00 = 50000 centavos)
        cobro_uuid = str(uuid.uuid4())
        idem_key = str(uuid.uuid4())
        payload_cobro = {
            "uuid_origen_movil": cobro_uuid,
            "cliente_id": self.cliente.id,
            "credito_id": self.credito.id,
            "cuota_id": self.cuota.id,
            "monto_centavos": 50000,
            "metodo_pago": "EFECTIVO",
        }
        r1 = self.client.post(
            reverse("movil:cobros_list_create"),
            payload_cobro,
            format="json",
            HTTP_IDEMPOTENCY_KEY=idem_key,
        )
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(GestionCobro.objects.count(), 1)

        # Reintento con mismo Idempotency-Key -> no duplica
        r2 = self.client.post(
            reverse("movil:cobros_list_create"),
            payload_cobro,
            format="json",
            HTTP_IDEMPOTENCY_KEY=idem_key,
        )
        self.assertEqual(r2.status_code, 201)
        self.assertEqual(GestionCobro.objects.count(), 1)

        # Reintento con nuevo Idempotency-Key pero mismo uuid_origen_movil -> 200 already_exists
        r3 = self.client.post(
            reverse("movil:cobros_list_create"),
            payload_cobro,
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(r3.status_code, 200)
        self.assertTrue(r3.data["already_exists"])
        self.assertEqual(GestionCobro.objects.count(), 1)

        # 2. Marcar "Voy a depositar"
        dep_resp = self.client.post(
            reverse("movil:cobro_marcar_deposito", args=[cobro_uuid]),
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(dep_resp.status_code, 200)
        self.assertEqual(dep_resp.data["estado_conversion"], "EN_TRAMITE_DEPOSITO")

        # 3. Crear boleta (metadatos)
        boleta_uuid = str(uuid.uuid4())
        bol_resp = self.client.post(
            reverse("movil:boletas_list_create"),
            {
                "uuid_origen_movil": boleta_uuid,
                "cobro_uuid": cobro_uuid,
                "numero_referencia": "REF-BANCO-9001",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(bol_resp.status_code, 201)
        boleta_id = bol_resp.data["id_servidor"]

        # 4. Supervisor rechaza boleta -> cobro vuelve a SIN_CONVERTIR
        self.client.force_authenticate(user=self.admin_user)
        rej_resp = self.client.post(
            reverse("movil:boleta_validar", args=[boleta_id]),
            {"accion": "RECHAZAR", "motivo_rechazo": "Imagen borrosa"},
            format="json",
        )
        self.assertEqual(rej_resp.status_code, 200)
        self.assertEqual(rej_resp.data["boleta"]["estado_validacion"], "RECHAZADA")
        self.assertEqual(rej_resp.data["cobro"]["estado_conversion"], "SIN_CONVERTIR")

        # 5. Supervisor valida boleta -> cobro CONVERTIDO + Payment creado
        val_resp = self.client.post(
            reverse("movil:boleta_validar", args=[boleta_id]),
            {"accion": "VALIDAR", "crear_pago": True},
            format="json",
        )
        self.assertEqual(val_resp.status_code, 200)
        self.assertEqual(val_resp.data["boleta"]["estado_validacion"], "VALIDADA")
        self.assertEqual(val_resp.data["cobro"]["estado_conversion"], "CONVERTIDO")
        self.assertTrue(Payment.objects.filter(numero_referencia="REF-BANCO-9001").exists())

        # 6. Cierre de caja oficial refleja efectivo_pendiente=0 y convertido=50000
        self.client.force_authenticate(user=None)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access}",
            HTTP_X_DEVICE_ID=self.device_id,
        )
        cierre_resp = self.client.get(reverse("movil:cierre_caja_hoy"))
        self.assertEqual(cierre_resp.status_code, 200)
        self.assertEqual(cierre_resp.data["cierre_caja"]["efectivo_pendiente_centavos"], 0)
        self.assertEqual(cierre_resp.data["cierre_caja"]["convertido_centavos"], 50000)

        # 7. Sync pull devuelve cobros, boletas y cierre oficial
        pull_resp = self.client.get(reverse("movil:sync_pull"))
        self.assertEqual(pull_resp.status_code, 200)
        self.assertEqual(len(pull_resp.data["cobros"]), 1)
        self.assertEqual(len(pull_resp.data["boletas"]), 1)

    def test_ubicacion_en_vivo_lote_offline_y_ruta_del_dia(self):
        login_resp = self._login()
        access = login_resp.data["access"]
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access}",
            HTTP_X_DEVICE_ID=self.device_id,
        )

        ahora = timezone.now()
        hace_10_min = ahora - timedelta(minutes=10)
        hace_5_min = ahora - timedelta(minutes=5)

        # 1. Ping individual actual
        r1 = self.client.post(
            reverse("movil:ubicacion_registrar"),
            {
                "latitud": "15.4694000",
                "longitud": "-90.3711000",
                "precision_metros": 10.5,
                "bateria_porcentaje": 85,
                "evento": "PING",
                "capturado_en": ahora.isoformat(),
            },
            format="json",
        )
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(r1.data["registrados"], 1)

        # 2. Lote offline con puntos más antiguos -> se guardan en historial pero NO pisan la última ubicación
        r2 = self.client.post(
            reverse("movil:ubicacion_registrar"),
            {
                "ubicaciones": [
                    {
                        "latitud": "15.4600000",
                        "longitud": "-90.3600000",
                        "bateria_porcentaje": 90,
                        "evento": "PING",
                        "capturado_en": hace_10_min.isoformat(),
                    },
                    {
                        "latitud": "15.4650000",
                        "longitud": "-90.3650000",
                        "bateria_porcentaje": 88,
                        "evento": "COBRO",
                        "capturado_en": hace_5_min.isoformat(),
                    },
                ]
            },
            format="json",
        )
        self.assertEqual(r2.status_code, 201)
        self.assertEqual(r2.data["registrados"], 2)
        self.assertEqual(UbicacionCobrador.objects.filter(cobrador=self.cobrador).count(), 3)

        disp = Dispositivo.objects.get(cobrador=self.cobrador, device_id=self.device_id)
        self.assertEqual(disp.ultima_latitud, Decimal("15.4694000"))
        self.assertEqual(disp.ultima_bateria, 85)

        # 3. Supervisor consulta ubicaciones activas y ruta del día
        self.client.force_authenticate(user=self.admin_user)
        act_resp = self.client.get(reverse("movil:ubicaciones_activas"))
        self.assertEqual(act_resp.status_code, 200)
        self.assertEqual(act_resp.data["total"], 1)
        self.assertEqual(act_resp.data["en_linea"], 1)
        self.assertEqual(act_resp.data["ubicaciones"][0]["estado_presencia"], "EN_LINEA")

        ruta_resp = self.client.get(reverse("movil:ubicacion_ruta", args=[self.cobrador.id]))
        self.assertEqual(ruta_resp.status_code, 200)
        self.assertEqual(ruta_resp.data["total_puntos"], 3)
