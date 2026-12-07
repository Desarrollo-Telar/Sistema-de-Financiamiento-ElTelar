(function () {
    "use strict";

    const form = document.getElementById("frmComisionGastosAdmin");
    if (!form) return;

    const montoPendiente = parseFloat(form.dataset.montoPendiente || "0") || 0;
    const detailUrl = form.dataset.detailUrl || "/";
    const puedeRegistrar = form.dataset.puedeRegistrar === "true";

    const inputNit = document.getElementById("id_nit_receptor");
    const inputNombre = document.getElementById("id_nombre_receptor");
    const inputCorreo = document.getElementById("id_correo_receptor");
    const inputDescripcion = document.getElementById("id_descripcion");
    const inputPrecio = document.getElementById("id_precio");
    const btnUsarCf = document.getElementById("btn_usar_cf");
    const checkboxesConcepto = Array.from(form.querySelectorAll(".chk-concepto-gasto"));

    const kpiMontoComision = document.getElementById("kpi_monto_comision");
    const kpiDesgloseIva = document.getElementById("kpi_desglose_iva");
    const kpiNuevoSaldo = document.getElementById("kpi_nuevo_saldo");
    const kpiNuevoSaldoSub = document.getElementById("kpi_nuevo_saldo_sub");
    const avisoCf2500 = document.getElementById("aviso_cf_2500");

    const alertBanner = document.getElementById("comision_alert_banner");
    const alertTitle = document.getElementById("comision_alert_title");
    const alertMsg = document.getElementById("comision_alert_msg");
    const btnCerrarAlerta = document.getElementById("btn_cerrar_alerta");

    const btnSubmit = document.getElementById("btnSubmitComision");
    const btnSubmitText = document.getElementById("btnSubmitText");

    let enviando = false;

    function redondear(num) {
        return Math.round((num + Number.EPSILON) * 100) / 100;
    }

    function formatearQ(num) {
        const val = isNaN(num) ? 0 : num;
        return "Q " + val.toLocaleString("es-GT", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2
        });
    }

    function normalizarNit(valor) {
        const limpio = String(valor || "")
            .trim()
            .toUpperCase()
            .replace(/[-\s/]/g, "");
        return limpio === "" ? "CF" : limpio;
    }

    function obtenerConceptosSeleccionados() {
        return checkboxesConcepto
            .filter(function (chk) { return chk.checked; })
            .map(function (chk) {
                return {
                    codigo: chk.value,
                    nombre: chk.dataset.nombre || chk.value,
                    monto: redondear(parseFloat(chk.dataset.monto || "0") || 0)
                };
            });
    }

    function calcularTotalConceptos() {
        const seleccionados = obtenerConceptosSeleccionados();
        const total = seleccionados.reduce(function (acc, item) {
            return redondear(acc + item.monto);
        }, 0);
        return total;
    }

    function setFieldError(fieldName, message) {
        const el = form.querySelector(`[data-error-for="${fieldName}"]`);
        const input = form.querySelector(`[name="${fieldName}"]`);
        if (el) {
            el.textContent = message || "";
            el.classList.toggle("visible", Boolean(message));
        }
        if (input && input.type !== "checkbox") {
            input.classList.toggle("is-invalid", Boolean(message));
        }
    }

    function limpiarErrores() {
        ["nit_receptor", "nombre_receptor", "correo_receptor", "descripcion", "conceptos", "precio"].forEach(function (name) {
            setFieldError(name, "");
        });
        ocultarBannerError();
    }

    function mostrarBannerError(titulo, mensaje) {
        if (!alertBanner) return;
        if (alertTitle) alertTitle.textContent = titulo || "No se pudo completar la operación";
        if (alertMsg) alertMsg.textContent = mensaje || "";
        alertBanner.style.display = "block";
        alertBanner.scrollIntoView({ behavior: "smooth", block: "center" });
    }

    function ocultarBannerError() {
        if (alertBanner) alertBanner.style.display = "none";
    }

    function actualizarResumen() {
        checkboxesConcepto.forEach(function (chk) {
            const card = chk.closest(".concepto-check-card");
            if (card) {
                card.classList.toggle("is-selected", chk.checked);
            }
        });

        const precioValido = calcularTotalConceptos();
        if (inputPrecio) {
            inputPrecio.value = precioValido.toFixed(2);
        }

        const base = redondear(precioValido / 1.12);
        const iva = redondear(precioValido - base);
        const nuevoSaldo = redondear(montoPendiente - precioValido);

        if (kpiMontoComision) kpiMontoComision.textContent = formatearQ(precioValido);
        if (kpiDesgloseIva) {
            kpiDesgloseIva.textContent = `Base: ${formatearQ(base)} · IVA (12%): ${formatearQ(iva)}`;
        }
        if (kpiNuevoSaldo) {
            kpiNuevoSaldo.textContent = formatearQ(nuevoSaldo);
            kpiNuevoSaldo.classList.toggle("saldo-negativo", nuevoSaldo < 0);
            kpiNuevoSaldo.classList.toggle("saldo-positivo", nuevoSaldo >= 0);
        }
        if (kpiNuevoSaldoSub) {
            if (nuevoSaldo < 0) {
                kpiNuevoSaldoSub.textContent = "El monto excede el saldo disponible para desembolsar";
            } else {
                kpiNuevoSaldoSub.textContent = "Saldo restante tras registrar la comisión";
            }
        }

        const nitActual = normalizarNit(inputNit ? inputNit.value : "");
        if (avisoCf2500) {
            avisoCf2500.classList.toggle("visible", nitActual === "CF" && precioValido >= 2500);
        }

        if (precioValido > 0) {
            setFieldError("conceptos", "");
        }

        if (precioValido > montoPendiente) {
            setFieldError(
                "precio",
                `El monto excede el saldo disponible (${formatearQ(montoPendiente)}).`
            );
        } else {
            setFieldError("precio", "");
        }
    }

    function validarFormulario() {
        limpiarErrores();
        let valido = true;

        const nit = normalizarNit(inputNit.value);
        inputNit.value = nit;

        const nombre = String(inputNombre.value || "").trim();
        const correo = String(inputCorreo.value || "").trim();
        const descripcion = String(inputDescripcion.value || "").trim();
        const seleccionados = obtenerConceptosSeleccionados();
        const precio = calcularTotalConceptos();

        if (!nombre) {
            setFieldError("nombre_receptor", "El nombre del receptor es obligatorio.");
            valido = false;
        }

        if (correo && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(correo)) {
            setFieldError("correo_receptor", "Ingrese un correo electrónico válido.");
            valido = false;
        }

        if (!descripcion) {
            setFieldError("descripcion", "La descripción del ítem es obligatoria.");
            valido = false;
        }

        if (seleccionados.length === 0 || precio <= 0) {
            setFieldError("conceptos", "Seleccione al menos un concepto de cobro para facturar.");
            valido = false;
        } else if (redondear(precio) > redondear(montoPendiente)) {
            setFieldError(
                "precio",
                `El monto no puede superar el disponible para desembolsar (${formatearQ(montoPendiente)}).`
            );
            valido = false;
        }

        return valido;
    }

    function setCargando(activo) {
        enviando = activo;
        if (btnSubmit) btnSubmit.disabled = activo || !puedeRegistrar;
        if (btnSubmitText) {
            btnSubmitText.textContent = activo
                ? "Certificando factura FEL..."
                : "Facturar y Registrar Comisión";
        }
    }

    async function enviarFormulario() {
        setCargando(true);

        const csrfInput = form.querySelector('input[name="csrfmiddlewaretoken"]');
        const csrfToken = csrfInput ? csrfInput.value : "";
        const seleccionados = obtenerConceptosSeleccionados();
        const precioTotal = calcularTotalConceptos();

        const payload = {
            nit_receptor: normalizarNit(inputNit.value),
            nombre_receptor: String(inputNombre.value || "").trim(),
            correo_receptor: String(inputCorreo.value || "").trim(),
            cantidad: 1,
            descripcion: String(inputDescripcion.value || "").trim(),
            conceptos: seleccionados.map(function (c) { return c.codigo; }),
            precio: precioTotal.toFixed(2)
        };

        try {
            const response = await fetch(window.location.href, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-Requested-With": "XMLHttpRequest",
                    "X-CSRFToken": csrfToken
                },
                body: JSON.stringify(payload)
            });

            const data = await response.json().catch(function () {
                return { ok: false, error: "Respuesta inesperada del servidor." };
            });

            if (!response.ok || !data.ok) {
                const errMsg = data.error || "No se pudo certificar y registrar la comisión.";
                mostrarBannerError("Error al facturar comisión", errMsg);
                if (typeof Swal !== "undefined") {
                    await Swal.fire({
                        icon: "error",
                        title: "No se pudo completar",
                        text: errMsg,
                        confirmButtonColor: "#A4161A"
                    });
                }
                setCargando(false);
                return;
            }

            // Éxito: factura certificada + desembolso registrado
            const destino = data.redirect_url || detailUrl;
            if (typeof Swal !== "undefined") {
                const detalleHtml = [
                    `<div style="text-align:left; font-size:0.92rem; line-height:1.6;">`,
                    `<p class="mb-2">${data.message || "Comisión registrada y facturada exitosamente."}</p>`,
                    `<ul style="padding-left:1.1rem; margin-bottom:0;">`,
                    `<li><strong>Comisión facturada:</strong> Q ${data.monto_comision_fmt || payload.precio}</li>`,
                    `<li><strong>Nuevo saldo por desembolsar:</strong> Q ${data.nuevo_monto_desembolsar_fmt || "0.00"}</li>`,
                    data.uuid ? `<li><strong>UUID FEL:</strong> <code>${data.uuid}</code></li>` : "",
                    data.serie ? `<li><strong>Serie:</strong> ${data.serie}</li>` : "",
                    `</ul>`,
                    `</div>`
                ].join("");

                const swalOpts = {
                    icon: "success",
                    title: "Comisión Facturada y Registrada",
                    html: detalleHtml,
                    confirmButtonText: "Volver al Crédito",
                    confirmButtonColor: "#059669",
                    allowOutsideClick: false
                };

                if (data.url_pdf) {
                    swalOpts.showDenyButton = true;
                    swalOpts.denyButtonText = "Ver Factura PDF";
                    swalOpts.denyButtonColor = "#A4161A";
                }

                const result = await Swal.fire(swalOpts);
                if (result.isDenied && data.url_pdf) {
                    window.open(data.url_pdf, "_blank", "noopener,noreferrer");
                }
            }

            window.location.href = destino;
        } catch (err) {
            const msg = "Error de comunicación con el servidor. Verifique su conexión e intente nuevamente.";
            mostrarBannerError("Error de conexión", msg);
            if (typeof Swal !== "undefined") {
                await Swal.fire({
                    icon: "error",
                    title: "Error de conexión",
                    text: msg,
                    confirmButtonColor: "#A4161A"
                });
            }
            setCargando(false);
        }
    }

    if (btnUsarCf && inputNit) {
        btnUsarCf.addEventListener("click", function () {
            inputNit.value = "CF";
            actualizarResumen();
        });
    }

    if (btnCerrarAlerta) {
        btnCerrarAlerta.addEventListener("click", ocultarBannerError);
    }

    checkboxesConcepto.forEach(function (chk) {
        chk.addEventListener("change", actualizarResumen);
    });

    if (inputNit) {
        inputNit.addEventListener("input", actualizarResumen);
    }

    form.addEventListener("submit", async function (e) {
        e.preventDefault();
        if (enviando || !puedeRegistrar) return;

        if (!validarFormulario()) {
            mostrarBannerError(
                "Revise los campos requeridos",
                "Seleccione al menos un concepto de cobro y verifique los campos marcados."
            );
            return;
        }

        const seleccionados = obtenerConceptosSeleccionados();
        const precioNum = calcularTotalConceptos();
        const nuevoSaldo = redondear(montoPendiente - precioNum);
        const listaConceptosHtml = seleccionados
            .map(function (c) { return `${c.nombre} (${formatearQ(c.monto)})`; })
            .join(", ");

        if (typeof Swal !== "undefined") {
            const confirmacion = await Swal.fire({
                icon: "question",
                title: "¿Confirmar facturación FEL?",
                html: [
                    `<div style="text-align:left; font-size:0.92rem; line-height:1.6;">`,
                    `<p class="mb-2">Se emitirá una factura electrónica FEL y se descontará del saldo por desembolsar:</p>`,
                    `<ul style="padding-left:1.1rem; margin-bottom:0;">`,
                    `<li><strong>NIT Receptor:</strong> ${normalizarNit(inputNit.value)}</li>`,
                    `<li><strong>Receptor:</strong> ${String(inputNombre.value || "").trim()}</li>`,
                    `<li><strong>Descripción (x1):</strong> ${String(inputDescripcion.value || "").trim()}</li>`,
                    `<li><strong>Conceptos seleccionados:</strong> ${listaConceptosHtml}</li>`,
                    `<li><strong>Monto a facturar:</strong> ${formatearQ(precioNum)}</li>`,
                    `<li><strong>Nuevo saldo por desembolsar:</strong> ${formatearQ(nuevoSaldo)}</li>`,
                    `</ul>`,
                    `</div>`
                ].join(""),
                showCancelButton: true,
                confirmButtonText: "Sí, facturar y registrar",
                cancelButtonText: "Cancelar",
                confirmButtonColor: "#A4161A",
                cancelButtonColor: "#64748b"
            });

            if (!confirmacion.isConfirmed) return;
        }

        await enviarFormulario();
    });

    actualizarResumen();
})();
