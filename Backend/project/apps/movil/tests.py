import uuid
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.actividades.models import (
    DocumentoNotificacionCliente as ActividadDocumentoBoleta,
    NotificationCustomer,
    SystemLog,
)
from apps.customers.models import Cobranza, CreditCounselor, Customer, HistorialCobranza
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
        qr_patch = patch("apps.customers.models.generate_qr")
        qr_patch.start()
        self.addCleanup(qr_patch.stop)

        self.client = APIClient()

        self.rol_asesor, _ = Role.objects.get_or_create(role_name="Asesor de Crédito")
        self.rol_admin, _ = Role.objects.get_or_create(role_name="Administrador")

        self.sucursal = Subsidiary.objects.create(
            nombre="Sucursal Central",
            fecha_apertura=date(2024, 1, 1),
            numero_de_cuenta_banco="3000123456",
        )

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
            number_nit="12345678",
            email="maria@example.com",
            date_birth=date(1990, 5, 10),
            place_birth="Cobán",
            marital_status="SOLTER@",
            profession_trade="Comerciante",
            person_type="Individual (PI)",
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

    def test_cartera_multiples_creditos_busqueda_y_cuota_vigente(self):
        hoy = timezone.localdate()
        ahora = timezone.now()

        # Segundo crédito activo para el mismo cliente (María López)
        credito_2 = Credit.objects.create(
            proposito="Ampliación de negocio",
            monto=Decimal("8000.00"),
            plazo=6,
            tasa_interes=Decimal("0.02500"),
            fecha_inicio=hoy - timedelta(days=40),
            fecha_vencimiento=hoy + timedelta(days=140),
            tipo_credito="COMERCIO",
            codigo_credito="CRED-MOV-002",
            customer_id=self.cliente,
            saldo_pendiente=Decimal("6500.00"),
            saldo_actual=Decimal("6500.00"),
            sucursal=self.sucursal,
            is_paid_off=False,
        )

        # Mes 1: ya pagada (ciclo anterior)
        PaymentPlan.objects.create(
            mes=1,
            start_date=ahora - timedelta(days=40),
            due_date=ahora - timedelta(days=10),
            fecha_limite=ahora - timedelta(days=5),
            outstanding_balance=Decimal("8000.00"),
            principal=Decimal("1300.00"),
            interest=Decimal("200.00"),
            installment=Decimal("1500.00"),
            saldo_pendiente=Decimal("0.00"),
            credit_id=credito_2,
            sucursal=self.sucursal,
            status=True,
        )
        # Mes 2: cuota VIGENTE (start_date <= hoy < fecha_limite)
        cuota_vigente_2 = PaymentPlan.objects.create(
            mes=2,
            start_date=ahora - timedelta(days=4),
            due_date=ahora + timedelta(days=25),
            fecha_limite=ahora + timedelta(days=30),
            outstanding_balance=Decimal("6500.00"),
            principal=Decimal("1300.00"),
            interest=Decimal("200.00"),
            installment=Decimal("1500.00"),
            saldo_pendiente=Decimal("1500.00"),
            credit_id=credito_2,
            sucursal=self.sucursal,
            status=False,
        )
        # Mes 3: futura
        PaymentPlan.objects.create(
            mes=3,
            start_date=ahora + timedelta(days=30),
            due_date=ahora + timedelta(days=60),
            fecha_limite=ahora + timedelta(days=65),
            outstanding_balance=Decimal("5200.00"),
            principal=Decimal("1300.00"),
            interest=Decimal("200.00"),
            installment=Decimal("1500.00"),
            saldo_pendiente=Decimal("1500.00"),
            credit_id=credito_2,
            sucursal=self.sucursal,
            status=False,
        )

        login_resp = self._login()
        access = login_resp.data["access"]
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access}",
            HTTP_X_DEVICE_ID=self.device_id,
        )

        # 1. Buscar por nombre completo del cliente -> trae sus 2 créditos activos
        r_cli = self.client.get(reverse("movil:cartera"), {"q": "María López"})
        self.assertEqual(r_cli.status_code, 200)
        self.assertEqual(len(r_cli.data["clientes"]), 1)
        self.assertEqual(r_cli.data["clientes"][0]["cantidad_creditos"], 2)
        self.assertEqual(len(r_cli.data["creditos"]), 2)

        # 2. Buscar por código de crédito específico -> trae solo CRED-MOV-002 con su cuota vigente (mes 2)
        r_cred = self.client.get(reverse("movil:cartera"), {"q": "CRED-MOV-002"})
        self.assertEqual(r_cred.status_code, 200)
        self.assertEqual(len(r_cred.data["creditos"]), 1)
        cred_data = r_cred.data["creditos"][0]
        self.assertEqual(cred_data["codigo_credito"], "CRED-MOV-002")
        self.assertEqual(cred_data["cuota_vigente_id"], cuota_vigente_2.id)
        self.assertEqual(cred_data["cuota_vigente"]["mes"], 2)
        self.assertTrue(cred_data["cuota_vigente"]["es_cuota_vigente"])

        if "cuotas" in r_cred.data:
            vigentes_en_cuotas = [c for c in r_cred.data["cuotas"] if c["es_cuota_vigente"]]
            self.assertEqual(len(vigentes_en_cuotas), 1)
            self.assertEqual(vigentes_en_cuotas[0]["id"], cuota_vigente_2.id)

        # 3. Registrar cobro enviando solo credito_id (sin cuota_id) -> autoselecciona cuota_vigente_2
        cobro_resp = self.client.post(
            reverse("movil:cobros_list_create"),
            {
                "uuid_origen_movil": str(uuid.uuid4()),
                "credito_id": credito_2.id,
                "monto_centavos": 150000,
                "metodo_pago": "EFECTIVO",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(cobro_resp.status_code, 201)
        self.assertEqual(cobro_resp.data["cuota"], cuota_vigente_2.id)
        self.assertEqual(cobro_resp.data["cliente"], self.cliente.id)

    @patch("apps.movil.views.cobros.send_telegram_boleta_movil")
    @patch("apps.movil.services.send_telegram_boleta_movil")
    def test_comprobante_al_registrar_reclasificacion_validacion_manual_y_notificaciones(self, _m1, _m2):
        login_resp = self._login()
        access = login_resp.data["access"]
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access}",
            HTTP_X_DEVICE_ID=self.device_id,
        )

        # 1. Registrar cobro DIRECTAMENTE con comprobante (Caja Rural depositado por cliente)
        uuid_c1 = str(uuid.uuid4())
        r1 = self.client.post(
            reverse("movil:cobros_list_create"),
            {
                "uuid_origen_movil": uuid_c1,
                "credito_id": self.credito.id,
                "cuota_id": self.cuota.id,
                "monto_centavos": 30000,
                "metodo_pago": "BOLETA",
                "numero_referencia": "CR-2026-0001",
                "canal_deposito": "CAJA_RURAL",
                "depositado_por": "CLIENTE",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(r1.data["estado_conversion"], "EN_TRAMITE_DEPOSITO")
        self.assertEqual(len(r1.data["documentos"]), 1)
        doc1 = r1.data["documentos"][0]
        self.assertEqual(doc1["numero_referencia"], "CR-2026-0001")
        self.assertEqual(doc1["canal_deposito"], "CAJA_RURAL")
        self.assertIsNotNone(doc1["documento_actividad"])
        self.assertIsNotNone(doc1["notificacion_cliente"])
        self.assertTrue(
            ActividadDocumentoBoleta.objects.filter(
                id=doc1["documento_actividad"],
                numero_referencia="CR-2026-0001",
                status__isnull=True,
            ).exists()
        )

        # 2. Registrar cobro en EFECTIVO y luego RECLASIFICARLO a boleta bancaria
        uuid_c2 = str(uuid.uuid4())
        r2 = self.client.post(
            reverse("movil:cobros_list_create"),
            {
                "uuid_origen_movil": uuid_c2,
                "credito_id": self.credito.id,
                "cuota_id": self.cuota.id,
                "monto_centavos": 40000,
                "metodo_pago": "EFECTIVO",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(r2.status_code, 201)

        recl_resp = self.client.post(
            reverse("movil:cobro_reclasificar", args=[uuid_c2]),
            {
                "numero_referencia": "BAN-2026-0002",
                "metodo_pago": "BOLETA",
                "canal_deposito": "BANCO",
                "depositado_por": "COBRADOR",
                "observaciones": "Depositado en Banrural por el cobrador",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(recl_resp.status_code, 200)
        self.assertEqual(recl_resp.data["cobro"]["metodo_pago"], "BOLETA")
        self.assertEqual(recl_resp.data["cobro"]["metodo_pago_original"], "EFECTIVO")
        self.assertTrue(recl_resp.data["cobro"]["fue_reclasificado"])
        self.assertEqual(recl_resp.data["cobro"]["estado_conversion"], "EN_TRAMITE_DEPOSITO")
        self.assertIsNotNone(recl_resp.data["boleta"]["documento_actividad"])
        # Cierre: 30000 (c1) + 40000 (c2) en trámite = 70000; efectivo pendiente = 40000 (solo c2)
        self.assertEqual(recl_resp.data["cierre_caja"]["en_tramite_deposito_centavos"], 70000)
        self.assertEqual(recl_resp.data["cierre_caja"]["efectivo_pendiente_centavos"], 40000)

        # 3. Cobro en EFECTIVO donde el cliente NO reportó comprobante -> VALIDACIÓN MANUAL por supervisor
        uuid_c3 = str(uuid.uuid4())
        r3 = self.client.post(
            reverse("movil:cobros_list_create"),
            {
                "uuid_origen_movil": uuid_c3,
                "credito_id": self.credito.id,
                "cuota_id": self.cuota.id,
                "monto_centavos": 25000,
                "metodo_pago": "EFECTIVO",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(r3.status_code, 201)

        self.client.force_authenticate(user=self.admin_user)
        man_resp = self.client.post(
            reverse("movil:cobro_validacion_manual", args=[uuid_c3]),
            {
                "numero_referencia": "MANUAL-2026-0003",
                "canal_deposito": "CAJA_RURAL",
                "depositado_por": "CLIENTE",
                "observaciones": "Validado manualmente contra estado de cuenta",
                "validar_inmediatamente": True,
            },
            format="json",
        )
        self.assertEqual(man_resp.status_code, 200)
        self.assertTrue(man_resp.data["pago_creado"])
        self.assertTrue(man_resp.data["boleta"]["es_validacion_manual"])
        self.assertEqual(man_resp.data["boleta"]["estado_validacion"], "VALIDADA")
        self.assertEqual(man_resp.data["cobro"]["estado_conversion"], "CONVERTIDO")
        self.assertEqual(man_resp.data["cobro"]["metodo_pago"], "BOLETA")
        self.assertEqual(man_resp.data["cobro"]["metodo_pago_original"], "EFECTIVO")
        self.assertTrue(Payment.objects.filter(numero_referencia="MANUAL-2026-0003").exists())
        self.assertTrue(
            ActividadDocumentoBoleta.objects.filter(
                id=man_resp.data["boleta"]["documento_actividad"],
                status=True,
            ).exists()
        )
        self.assertEqual(NotificationCustomer.objects.filter(cliente=self.cliente).count(), 3)
        # Cierre actualizado: c3 (25000) ya pasó a convertido y depósitos; c2 (40000) sigue pendiente
        self.assertEqual(man_resp.data["cierre_caja"]["convertido_centavos"], 25000)
        self.assertEqual(man_resp.data["cierre_caja"]["depositos_centavos"], 25000)
        self.assertEqual(man_resp.data["cierre_caja"]["efectivo_pendiente_centavos"], 40000)

    def test_registrar_logs_fallos_app_individual_lote_y_sin_sesion(self):
        # 1. Log individual autenticado (sanitiza datos sensibles en context)
        login_resp = self._login()
        access = login_resp.data["access"]
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access}",
            HTTP_X_DEVICE_ID=self.device_id,
        )

        r1 = self.client.post(
            reverse("movil:logs_movil"),
            {
                "level": "error",
                "source": "SyncService",
                "screen": "RegistrarCobroPage",
                "error_type": "StateError",
                "message": "No se pudo sincronizar cobro offline",
                "stack_trace": "#0 SyncService.push (sync.dart:42)",
                "app_version": "1.0.2+5",
                "os_version": "Android 14",
                "device_model": "Samsung A54",
                "offline": True,
                "context": {
                    "cobro_uuid": "abc-123",
                    "password": "secreto_no_guardar",
                    "token": "jwt_no_guardar",
                },
            },
            format="json",
        )
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(r1.data["registrados"], 1)
        log1 = SystemLog.objects.get(id=r1.data["log_ids"][0])
        self.assertEqual(log1.level.name, "ERROR")
        self.assertIn("RegistrarCobroPage", log1.source)
        self.assertEqual(log1.metadata["usuario"]["username"], "cobrador_test")
        self.assertEqual(log1.metadata["context"]["password"], "***REDACTED***")
        self.assertEqual(log1.metadata["context"]["token"], "***REDACTED***")

        # 2. Lote offline de múltiples fallos
        r2 = self.client.post(
            reverse("movil:logs_movil"),
            {
                "logs": [
                    {"level": "WARNING", "source": "DriftDB", "message": "Reintento de escritura local"},
                    {"level": "CRITICAL", "source": "AuthService", "message": "Error fatal al abrir bóveda"},
                ]
            },
            format="json",
        )
        self.assertEqual(r2.status_code, 201)
        self.assertEqual(r2.data["registrados"], 2)

        # 3. Crash sin sesión o con JWT vencido -> debe registrarse igualmente (no devolver 401)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer token_invalido_o_vencido")
        r3 = self.client.post(
            reverse("movil:logs_movil"),
            {
                "level": "ERROR",
                "source": "LoginPage",
                "message": "Timeout al conectar en arranque",
                "device_id": self.device_id,
            },
            format="json",
        )
        self.assertEqual(r3.status_code, 201)
        log3 = SystemLog.objects.get(id=r3.data["log_ids"][0])
        self.assertTrue(log3.metadata["jwt_expirado_o_invalido"])

        # 4. Consulta GET solo para supervisores/programadores
        self.client.credentials()
        self.client.force_authenticate(user=self.cobrador)
        g_forb = self.client.get(reverse("movil:logs_movil"))
        self.assertEqual(g_forb.status_code, 403)

        self.client.force_authenticate(user=self.admin_user)
        g_ok = self.client.get(reverse("movil:logs_movil"), {"level": "ERROR"})
        self.assertEqual(g_ok.status_code, 200)
        self.assertEqual(g_ok.data["total"], 2)

    def test_gestion_cobranza_movil_crear_seguimiento_idempotencia_y_cartera(self):
        asesor = CreditCounselor.objects.create(
            usuario=self.cobrador,
            codigo_asesor="2026-A99",
            identification_number=self.cobrador.identification_number,
            email=self.cobrador.email,
            sucursal=self.sucursal,
        )
        self.credito.asesor_de_credito = asesor
        self.credito.save(update_fields=["asesor_de_credito"])

        login_resp = self._login()
        access = login_resp.data["access"]
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access}",
            HTTP_X_DEVICE_ID=self.device_id,
        )

        # 1. Promesa de pago sin fecha -> 400
        r_bad = self.client.post(
            reverse("movil:cobranzas_list_create"),
            {
                "credito_id": self.credito.id,
                "resultado": "Promesa de pago",
            },
            format="json",
        )
        self.assertEqual(r_bad.status_code, 400)

        # 2. Registrar gestión de cobranza en visita (autocompleta cuota vigente, saldos, asesor y guarda GPS)
        fecha_promesa = (timezone.localdate() + timedelta(days=5)).isoformat()
        idem_key = str(uuid.uuid4())
        payload = {
            "credito_id": self.credito.id,
            "tipo_gestion": "visita",
            "resultado": "Promesa de pago",
            "fecha_promesa_pago": fecha_promesa,
            "observaciones": "Cliente indica que pagará el viernes en caja rural",
            "latitud": "15.4694000",
            "longitud": "-90.3711000",
        }
        r1 = self.client.post(
            reverse("movil:cobranzas_list_create"),
            payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=idem_key,
        )
        self.assertEqual(r1.status_code, 201)
        self.assertTrue(r1.data["creada"])
        cob_id = r1.data["cobranza"]["id"]
        self.assertEqual(r1.data["cobranza"]["cuota_id"], self.cuota.id)
        self.assertEqual(r1.data["cobranza"]["estado_cobranza"], "PENDIENTE")
        self.assertEqual(r1.data["cobranza"]["fecha_promesa_pago"], fecha_promesa)
        self.assertEqual(Cobranza.objects.count(), 1)
        self.assertEqual(HistorialCobranza.objects.filter(cobranza_id=cob_id).count(), 1)
        self.assertEqual(UbicacionCobrador.objects.filter(cobrador=self.cobrador).count(), 1)

        # Reintento idempotente con mismo Idempotency-Key -> no duplica
        r_retry = self.client.post(
            reverse("movil:cobranzas_list_create"),
            payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=idem_key,
        )
        self.assertEqual(r_retry.status_code, 201)
        self.assertEqual(Cobranza.objects.count(), 1)

        # 3. Nuevo POST sobre el mismo crédito/cuota pendiente -> actualiza seguimiento e historial
        nueva_fecha = (timezone.localdate() + timedelta(days=8)).isoformat()
        r2 = self.client.post(
            reverse("movil:cobranzas_list_create"),
            {
                "credito_id": self.credito.id,
                "tipo_gestion": "llamada",
                "resultado": "Reprogramación de fecha",
                "fecha_promesa_pago": nueva_fecha,
                "observaciones": "Reprograma pago para el lunes",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(r2.status_code, 200)
        self.assertFalse(r2.data["creada"])
        self.assertEqual(r2.data["cobranza"]["id"], cob_id)
        self.assertEqual(r2.data["cobranza"]["count"], 2)
        self.assertEqual(HistorialCobranza.objects.filter(cobranza_id=cob_id).count(), 2)

        # 4. PATCH seguimiento directo por ID
        r_patch = self.client.patch(
            reverse("movil:cobranzas_detail_update", args=[cob_id]),
            {
                "tipo_gestion": "whatsapp",
                "observaciones": "Confirmó por WhatsApp que depositará temprano",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(r_patch.status_code, 200)
        self.assertEqual(r_patch.data["cobranza"]["tipo_gestion"], "whatsapp")

        # 5. GET /api/movil/cartera/ incluye cobranza_activa y catalogos_cobranza
        r_cart = self.client.get(reverse("movil:cartera"))
        self.assertEqual(r_cart.status_code, 200)
        self.assertIn("catalogos_cobranza", r_cart.data)
        self.assertIsNotNone(r_cart.data["creditos"][0]["cobranza_activa"])
        self.assertEqual(r_cart.data["creditos"][0]["cobranza_activa"]["id"], cob_id)
        self.assertEqual(r_cart.data["creditos"][0]["cobranza_activa"]["fecha_promesa_pago"], nueva_fecha)

        # 6. GET /api/movil/cobranzas/ solo devuelve las del usuario actual y del mes/año en curso
        otro_asesor = CreditCounselor.objects.create(
            usuario=self.admin_user,
            codigo_asesor="2026-A88",
            identification_number=self.admin_user.identification_number,
            email=self.admin_user.email,
            sucursal=self.sucursal,
        )
        # Cobranza de otro asesor (no debe aparecer)
        Cobranza.objects.create(
            credito=self.credito,
            asesor_credito=otro_asesor,
            cuota=self.cuota,
            tipo_cobranza="normal",
            tipo_gestion="visita",
            resultado="No localizable",
            estado_cobranza="PENDIENTE",
            monto_pendiente=Decimal("500.00"),
            interes_pendiente=Decimal("100.00"),
            mora_pendiente=Decimal("0.00"),
            telefono_contacto="55551111",
        )
        # Cobranza propia de un mes anterior (no debe aparecer)
        cob_vieja = Cobranza.objects.create(
            credito=self.credito,
            asesor_credito=asesor,
            cuota=self.cuota,
            tipo_cobranza="normal",
            tipo_gestion="visita",
            resultado="No localizable",
            estado_cobranza="PENDIENTE",
            monto_pendiente=Decimal("500.00"),
            interes_pendiente=Decimal("100.00"),
            mora_pendiente=Decimal("0.00"),
            telefono_contacto="55551111",
        )
        Cobranza.objects.filter(pk=cob_vieja.pk).update(
            fecha_registro=timezone.now() - timedelta(days=45)
        )

        r_list = self.client.get(reverse("movil:cobranzas_list_create"), {"pendientes": "1"})
        self.assertEqual(r_list.status_code, 200)
        self.assertEqual(r_list.data["total"], 1)
        self.assertEqual(r_list.data["cobranzas"][0]["id"], cob_id)

        # 7. Eliminar cobranza pendiente -> 200 y deja respaldo en HistorialCobranza(accion='eliminacion')
        r_del = self.client.delete(
            reverse("movil:cobranzas_detail_update", args=[cob_id]),
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(r_del.status_code, 200)
        self.assertTrue(r_del.data["eliminada"])
        self.assertFalse(Cobranza.objects.filter(pk=cob_id).exists())
        self.assertTrue(HistorialCobranza.objects.filter(accion="eliminacion").exists())

        # 8. Bloquear eliminación de cobranza COMPLETADA -> 409
        cob_comp = Cobranza.objects.create(
            credito=self.credito,
            asesor_credito=asesor,
            cuota=self.cuota,
            tipo_cobranza="normal",
            tipo_gestion="visita",
            resultado="Pago realizado",
            estado_cobranza="COMPLETADO",
            monto_pendiente=Decimal("0.00"),
            interes_pendiente=Decimal("0.00"),
            mora_pendiente=Decimal("0.00"),
            telefono_contacto="55551111",
        )
        r_del_comp = self.client.delete(reverse("movil:cobranzas_detail_update", args=[cob_comp.id]))
        self.assertEqual(r_del_comp.status_code, 409)

        # 9. Eliminar cobro SIN_CONVERTIR -> 200 y recalcula cierre a 0
        uuid_cobro = str(uuid.uuid4())
        rc = self.client.post(
            reverse("movil:cobros_list_create"),
            {
                "uuid_origen_movil": uuid_cobro,
                "credito_id": self.credito.id,
                "cuota_id": self.cuota.id,
                "monto_centavos": 15000,
                "metodo_pago": "EFECTIVO",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(rc.status_code, 201)

        r_del_cobro = self.client.delete(
            reverse("movil:cobro_detail_delete", args=[uuid_cobro]),
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(r_del_cobro.status_code, 200)
        self.assertTrue(r_del_cobro.data["eliminado"])
        self.assertEqual(r_del_cobro.data["cierre_caja"]["efectivo_pendiente_centavos"], 0)
        self.assertFalse(GestionCobro.objects.filter(uuid_origen_movil=uuid_cobro).exists())

        # 10. Bloquear eliminación de cobro CONVERTIDO -> 409
        cobro_conv = GestionCobro.objects.create(
            uuid_origen_movil=uuid.uuid4(),
            cobrador=self.cobrador,
            sucursal=self.sucursal,
            cliente=self.cliente,
            credito=self.credito,
            cuota=self.cuota,
            monto_centavos=20000,
            metodo_pago=GestionCobro.METODO_BOLETA,
            metodo_pago_original=GestionCobro.METODO_EFECTIVO,
            estado_conversion=GestionCobro.CONV_CONVERTIDO,
        )
        r_del_conv = self.client.delete(
            reverse("movil:cobro_detail_delete", args=[cobro_conv.uuid_origen_movil])
        )
        self.assertEqual(r_del_conv.status_code, 409)
