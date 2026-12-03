import os
import django
from django.utils import timezone
import uuid

# Configura Django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "project.settings")  # <-- Ajusta si tu settings está en otro path
django.setup()

from apps.financings.models import AccountStatement
from apps.customers.models import Customer

from scripts.generadores.generate_qr import generate_qr_servidor

if __name__ == "__main__":
    print("Pruebas. 021-")


    account_statements = AccountStatement.objects.create(description='Ajuste contable mediante nota de crédito para anular la aplicación errónea del pago con referencia 744867586 (fecha 30/11/2026, monto Q 1,175.00), derivado de un error de digitación, y proceder con su acreditación a la cuenta correcta.', credit_id = 899, 
                                                         numero_referencia = str(uuid.uuid4())                                                )
    