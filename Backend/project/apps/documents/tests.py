import os
import tempfile
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import TestCase, override_settings

from apps.accountings.models import Egress
from apps.actividades.models import DocumentoNotificacionCliente as ActividadDocumentoBoleta
from apps.customers.models import Customer
from apps.documents.models import (
    Document,
    DocumentCustomer,
    DocumentSistema,
)
from apps.financings.models import Payment
from apps.pictures.models import Imagen, ImagenCustomer, ImagenOther, ImagenSubsidiary
from apps.subsidiaries.models import Subsidiary


# PNG válido mínimo de 1x1 píxel para ImageField
TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


class StorageCleanupTestCase(TestCase):
    """Verifica la eliminación completa de archivos e imágenes en storage local y MinIO (asiatrip)."""

    def setUp(self):
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp_dir.cleanup)

        override = override_settings(MEDIA_ROOT=self._tmp_dir.name)
        override.enable()
        self.addCleanup(override.disable)

        qr_patch = patch("apps.customers.signals.generate_qr")
        qr_patch.start()
        self.addCleanup(qr_patch.stop)

        self.sucursal = Subsidiary.objects.create(
            nombre="Sucursal Central",
            codigo_establecimiento="01",
            fecha_apertura=date(2024, 1, 1),
            numero_de_cuenta_banco="1234567890",
        )

    def _create_customer(self, code_suffix="01"):
        return Customer.objects.create(
            customer_code=f"CLI-TEST-{code_suffix}",
            first_name="Ana",
            last_name="López",
            identification_number=f"99887766550{code_suffix}",
            date_birth=date(1990, 5, 10),
            place_birth="Cobán",
            marital_status="Soltera",
            person_type="Individual (PI)",
            sucursal=self.sucursal,
            numero_identificacion_sucursal=f"01-99887766550{code_suffix}-0001-16001",
        )

    def test_delete_imagen_removes_file_and_does_not_reinsert_row(self):
        img_file = SimpleUploadedFile("foto.png", TINY_PNG, content_type="image/png")
        imagen = Imagen.objects.create(image=img_file, description="Foto prueba")
        stored_name = imagen.image.name
        stored_path = os.path.join(self._tmp_dir.name, stored_name)
        self.assertTrue(os.path.isfile(stored_path))

        with self.captureOnCommitCallbacks(execute=True):
            imagen.delete()

        self.assertFalse(Imagen.objects.filter(pk=imagen.pk).exists())
        self.assertEqual(Imagen.objects.count(), 0)
        self.assertFalse(os.path.exists(stored_path))

    @override_settings(
        DEFAULT_FILE_STORAGE="storages.backends.s3boto3.S3Boto3Storage",
        AWS_STORAGE_BUCKET_NAME="asiatrip",
    )
    def test_delete_document_calls_minio_remove_object_on_asiatrip(self):
        doc = Document.objects.create(description="Contrato")
        # Asignamos una ruta simulada para no requerir red al crear el registro
        Document.objects.filter(pk=doc.pk).update(document="documents/contrato_test.pdf")
        doc.refresh_from_db()

        with patch("project.database_store.minio_client.remove_object") as mock_remove, patch(
            "django.core.files.storage.FileSystemStorage.delete"
        ):
            with self.captureOnCommitCallbacks(execute=True):
                doc.delete()

        mock_remove.assert_called_once_with("asiatrip", "documents/contrato_test.pdf")
        self.assertEqual(Document.objects.count(), 0)

    def test_replace_and_clear_file_deletes_previous_file(self):
        doc = DocumentSistema.objects.create(
            description="Manual v1",
            document=SimpleUploadedFile("manual_v1.pdf", b"v1-bytes", content_type="application/pdf"),
        )
        first_path = os.path.join(self._tmp_dir.name, doc.document.name)
        self.assertTrue(os.path.isfile(first_path))

        # Actualizar solo descripción no debe eliminar el archivo
        with self.captureOnCommitCallbacks(execute=True):
            doc.description = "Manual v1 actualizado"
            doc.save()
        self.assertTrue(os.path.isfile(first_path))

        # Reemplazar el archivo debe eliminar el anterior y conservar el nuevo
        with self.captureOnCommitCallbacks(execute=True):
            doc.document = SimpleUploadedFile("manual_v2.pdf", b"v2-bytes", content_type="application/pdf")
            doc.save()
        second_path = os.path.join(self._tmp_dir.name, doc.document.name)
        self.assertFalse(os.path.exists(first_path))
        self.assertTrue(os.path.isfile(second_path))

        # Limpiar el campo debe eliminar el archivo restante
        with self.captureOnCommitCallbacks(execute=True):
            doc.document = None
            doc.save()
        self.assertFalse(os.path.exists(second_path))

    def test_delete_model_with_multiple_file_fields_and_queryset_delete(self):
        egreso = Egress.objects.create(
            fecha=date(2026, 1, 15),
            monto=Decimal("100.00"),
            monto_doc=Decimal("100.00"),
            codigo_egreso="EG-001",
            numero_referencia="REF-EG-001",
            boleta=SimpleUploadedFile("boleta.pdf", b"boleta", content_type="application/pdf"),
            documento=SimpleUploadedFile("factura.pdf", b"factura", content_type="application/pdf"),
        )
        boleta_path = os.path.join(self._tmp_dir.name, egreso.boleta.name)
        doc_path = os.path.join(self._tmp_dir.name, egreso.documento.name)
        self.assertTrue(os.path.isfile(boleta_path))
        self.assertTrue(os.path.isfile(doc_path))

        with self.captureOnCommitCallbacks(execute=True):
            Egress.objects.filter(pk=egreso.pk).delete()

        self.assertFalse(os.path.exists(boleta_path))
        self.assertFalse(os.path.exists(doc_path))

    def test_delete_subsidiary_image_removes_file(self):
        sucursal = Subsidiary.objects.create(
            nombre="Sucursal Norte",
            fecha_apertura=date(2024, 1, 1),
            numero_de_cuenta_banco="1234567890",
        )
        img_sub = ImagenSubsidiary.objects.create(
            subsidiary=sucursal,
            image=SimpleUploadedFile("sucursal.png", TINY_PNG, content_type="image/png"),
            description="Fachada",
        )
        file_path = os.path.join(self._tmp_dir.name, img_sub.image.name)
        self.assertTrue(os.path.isfile(file_path))

        with self.captureOnCommitCallbacks(execute=True):
            img_sub.delete()

        self.assertFalse(os.path.exists(file_path))

    def test_delete_imagen_customer_removes_orphan_imagen_and_file(self):
        customer = self._create_customer("02")
        imagen = Imagen.objects.create(
            image=SimpleUploadedFile("dpi.png", TINY_PNG, content_type="image/png"),
            description="DPI",
        )
        file_path = os.path.join(self._tmp_dir.name, imagen.image.name)
        link = ImagenCustomer.objects.create(customer_id=customer, image_id=imagen)

        with self.captureOnCommitCallbacks(execute=True):
            link.delete()

        self.assertFalse(Imagen.objects.filter(pk=imagen.pk).exists())
        self.assertFalse(os.path.exists(file_path))

    def test_delete_one_link_keeps_shared_imagen_until_last_link_removed(self):
        customer = self._create_customer("03")
        imagen = Imagen.objects.create(
            image=SimpleUploadedFile("casa.png", TINY_PNG, content_type="image/png"),
            description="Casa",
        )
        file_path = os.path.join(self._tmp_dir.name, imagen.image.name)
        link_customer = ImagenCustomer.objects.create(customer_id=customer, image_id=imagen)
        link_other = ImagenOther.objects.create(
            description="Respaldo",
            image_id=imagen,
            customer_id=customer,
        )

        with self.captureOnCommitCallbacks(execute=True):
            link_customer.delete()

        # Aún existe el enlace en ImagenOther, debe conservarse
        self.assertTrue(Imagen.objects.filter(pk=imagen.pk).exists())
        self.assertTrue(os.path.isfile(file_path))

        with self.captureOnCommitCallbacks(execute=True):
            link_other.delete()

        self.assertFalse(Imagen.objects.filter(pk=imagen.pk).exists())
        self.assertFalse(os.path.exists(file_path))

    def test_delete_document_customer_removes_orphan_document_and_file(self):
        customer = self._create_customer("04")
        doc = Document.objects.create(
            description="Recibo luz",
            document=SimpleUploadedFile("luz.pdf", b"pdf-content", content_type="application/pdf"),
        )
        file_path = os.path.join(self._tmp_dir.name, doc.document.name)
        link = DocumentCustomer.objects.create(customer_id=customer, document_id=doc)

        with self.captureOnCommitCallbacks(execute=True):
            link.delete()

        self.assertFalse(Document.objects.filter(pk=doc.pk).exists())
        self.assertFalse(os.path.exists(file_path))

    def test_shared_file_across_models_is_preserved_until_last_reference_deleted(self):
        boleta_actividad = ActividadDocumentoBoleta.objects.create(
            document=SimpleUploadedFile("boleta_compartida.pdf", b"shared-pdf", content_type="application/pdf"),
            numero_referencia="REF-SHARED-001",
        )
        shared_name = boleta_actividad.document.name
        file_path = os.path.join(self._tmp_dir.name, shared_name)
        self.assertTrue(os.path.isfile(file_path))

        # Payment apunta al mismo archivo (como ocurre en el flujo de aprobación de boletas)
        pago = Payment.objects.create(
            monto=Decimal("250.00"),
            numero_referencia="REF-SHARED-001",
            boleta=shared_name,
        )

        # Al eliminar la boleta de notificación, el archivo debe seguir vivo para Payment
        with self.captureOnCommitCallbacks(execute=True):
            boleta_actividad.delete()
        self.assertTrue(os.path.isfile(file_path))

        # Al eliminar también el Payment, ahora sí se elimina el archivo físicamente
        with self.captureOnCommitCallbacks(execute=True):
            pago.delete()
        self.assertFalse(os.path.exists(file_path))

    def test_rollback_does_not_delete_file(self):
        doc = Document.objects.create(
            description="Documento transaccional",
            document=SimpleUploadedFile("rollback.pdf", b"keep-me", content_type="application/pdf"),
        )
        doc_pk = doc.pk
        file_path = os.path.join(self._tmp_dir.name, doc.document.name)
        self.assertTrue(os.path.isfile(file_path))

        try:
            with self.captureOnCommitCallbacks(execute=True):
                with transaction.atomic():
                    doc.delete()
                    raise RuntimeError("Forzar rollback")
        except RuntimeError:
            pass

        self.assertTrue(Document.objects.filter(pk=doc_pk).exists())
        self.assertTrue(os.path.isfile(file_path))

    @override_settings(
        DEFAULT_FILE_STORAGE="storages.backends.s3boto3.S3Boto3Storage",
        AWS_STORAGE_BUCKET_NAME="asiatrip",
    )
    def test_delete_customer_removes_qr_from_asiatrip(self):
        customer = self._create_customer("05")
        expected_qr = f"qr/codigoQr_{customer.customer_code}.png"

        with patch("project.database_store.minio_client.remove_object") as mock_remove, patch(
            "django.core.files.storage.FileSystemStorage.delete"
        ):
            with self.captureOnCommitCallbacks(execute=True):
                customer.delete()

        mock_remove.assert_any_call("asiatrip", expected_qr)
