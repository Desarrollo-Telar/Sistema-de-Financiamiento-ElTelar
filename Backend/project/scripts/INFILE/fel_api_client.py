import os
import uuid
import xml.etree.ElementTree as ET
import requests
from dotenv import load_dotenv

# modelo
from apps.financings.models import Invoice
from apps.actividades.utils import log_user_action, log_system_event

# Cargar variables de entorno desde el archivo .env
load_dotenv()

DTE_NS = "http://www.sat.gob.gt/dte/fel/0.2.0"


class FELApiClient:
    BASE_URL = "https://certificador.feel.com.gt/fel/procesounificado/transaccion/v2/xml"
    REPORT_URL_TEMPLATE = "https://report.feel.com.gt/ingfacereport/ingfacereport_documento?uuid={uuid}"

    def __init__(self):
        """
        Inicializa el cliente con las credenciales cargadas desde el archivo .env
        """
        self.usuario_firma = os.getenv("USUARIO_FIRMA")
        self.llave_firma = os.getenv("LLAVE_FIRMA")
        self.usuario_api = os.getenv("USUARIO_API")
        self.llave_api = os.getenv("LLAVE_API")

        # Validación básica
        if not all([self.usuario_firma, self.llave_firma, self.usuario_api, self.llave_api]):
            raise ValueError("Faltan variables de entorno para la configuración de la API FEL")

    def _generar_identificador(self) -> str:
        """Genera un identificador único para la transacción."""
        while True:
            identificador = str(uuid.uuid4())
            if not Invoice.objects.filter(identificador=identificador).exists():
                return identificador

    def _crear_headers(self, identificador: str | None = None) -> dict:
        """Crea los headers requeridos por la API FEL."""
        tx_id = identificador or self._generar_identificador()
        return {
            "Content-Type": "application/xml",
            "UsuarioFirma": self.usuario_firma,
            "LlaveFirma": self.llave_firma,
            "UsuarioApi": self.usuario_api,
            "LlaveApi": self.llave_api,
            "identificador": tx_id,
        }

    @staticmethod
    def _extraer_receptor_desde_xml(xml_content: str) -> dict:
        """
        Extrae IDReceptor, NombreReceptor y CorreoReceptor directamente desde el XML FEL.
        Sirve como respaldo cuando no se pasan datos_receptor explícitos.
        """
        datos = {
            "nit_receptor": "",
            "nombre_receptor": "",
            "correo_receptor": "",
        }
        try:
            root = ET.fromstring(xml_content.encode("utf-8"))
            receptor = root.find(f".//{{{DTE_NS}}}Receptor")
            if receptor is not None:
                datos["nit_receptor"] = (receptor.attrib.get("IDReceptor") or "").strip()
                datos["nombre_receptor"] = (receptor.attrib.get("NombreReceptor") or "").strip()
                datos["correo_receptor"] = (receptor.attrib.get("CorreoReceptor") or "").strip()
        except Exception:
            pass
        return datos

    def _guardar_factura_certificada(
        self,
        result_data: dict,
        identificador: str,
        xml_content: str,
        recibo_instance=None,
        datos_receptor: dict | None = None,
        sucursal=None,
    ) -> Invoice:
        """
        Persiste la factura certificada en Invoice tanto para el flujo con Recibo
        como para el flujo directo (sin Recibo).
        """
        serie = result_data.get("serie")
        uuid_autorizacion = result_data.get("uuid")
        xml_certificado = result_data.get("xml_certificado")

        if recibo_instance is not None:
            factura, _ = Invoice.objects.get_or_create(recibo_id=recibo_instance)
            factura.numero_autorizacion = uuid_autorizacion
            factura.serie_autorizacion = serie
            factura.xml_certificado = xml_certificado
            factura.nit_receptor = recibo_instance.cliente.number_nit
            factura.identificador = identificador
            factura.sucursal = sucursal or recibo_instance.sucursal
            factura.save()

            recibo_instance.factura = True
            recibo_instance.save()
            return factura

        # Flujo directo (sin recibo): prioridad a datos_receptor, respaldo desde el XML
        receptor_xml = self._extraer_receptor_desde_xml(xml_content)
        datos_receptor = datos_receptor if isinstance(datos_receptor, dict) else {}

        nit_receptor = (
            datos_receptor.get("nit_receptor")
            or datos_receptor.get("nit")
            or receptor_xml["nit_receptor"]
            or "CF"
        )
        nombre_receptor = (
            datos_receptor.get("nombre_receptor")
            or datos_receptor.get("nombre")
            or receptor_xml["nombre_receptor"]
            or "CONSUMIDOR FINAL"
        )
        correo_receptor = (
            datos_receptor.get("correo_receptor")
            or datos_receptor.get("correo")
            or receptor_xml["correo_receptor"]
            or ""
        )

        factura = Invoice.objects.create(
            numero_factura=0,
            recibo_id=None,
            numero_autorizacion=uuid_autorizacion,
            serie_autorizacion=serie,
            xml_certificado=xml_certificado,
            nit_receptor=str(nit_receptor).strip(),
            nombre_receptor=str(nombre_receptor).strip(),
            correo_receptor=str(correo_receptor).strip(),
            identificador=identificador,
            sucursal=sucursal,
        )
        return factura

    def enviar_xml(
        self,
        xml_content: str,
        recibo_instance=None,
        datos_receptor: dict | None = None,
        sucursal=None,
    ):
        """
        Envía el contenido XML a la API FEL de INFILE y guarda el registro en Invoice
        si la certificación es exitosa.

        - Si `recibo_instance` es proporcionado, mantiene el flujo ligado a Recibo (fact.py).
        - Si `recibo_instance` es None, registra una Invoice directa usando `datos_receptor`
          (o los atributos del nodo <dte:Receptor> del XML) y `sucursal`.
        """
        try:
            identificador = self._generar_identificador()
            headers = self._crear_headers(identificador=identificador)

            response = requests.post(
                self.BASE_URL,
                headers=headers,
                data=xml_content.encode("utf-8"),
                timeout=30,
            )

            # Intentar decodificar la respuesta JSON
            try:
                result_data = response.json()
            except requests.exceptions.JSONDecodeError:
                informacion_error = {
                    "status": "error",
                    "http_code": response.status_code,
                    "response": response.text,
                }
                log_system_event('Error de respuesta JSON', "ERROR", 'Sistema', 'Facturación', f'{informacion_error}', informacion_error)
                return informacion_error

            if response.status_code == 200 and result_data.get("resultado") is True:
                factura = self._guardar_factura_certificada(
                    result_data=result_data,
                    identificador=identificador,
                    xml_content=xml_content,
                    recibo_instance=recibo_instance,
                    datos_receptor=datos_receptor,
                    sucursal=sucursal,
                )

                uuid_autorizacion = result_data.get("uuid")
                result_data["factura_id"] = factura.id
                result_data["numero_factura"] = factura.numero_factura
                if uuid_autorizacion:
                    result_data["url_pdf"] = self.REPORT_URL_TEMPLATE.format(uuid=uuid_autorizacion)

                return result_data

            return {
                "status": "error",
                "http_code": response.status_code,
                "response_data": result_data,
            }

        except Exception as e:
            informacion_error = {"status": "exception", "message": str(e)}
            log_system_event('Error de respuesta', "ERROR", 'Sistema', 'Facturación', f'{informacion_error}', informacion_error)
            return informacion_error
             

    def enviar_xml_manual(
        self,
        xml_content: str,
        datos_receptor: dict | None = None,
        sucursal=None,
    ):
        """
        Alias explícito para certificar XML de facturación directa (sin Recibo).
        """
        return self.enviar_xml(
            xml_content=xml_content,
            recibo_instance=None,
            datos_receptor=datos_receptor,
            sucursal=sucursal,
        )
