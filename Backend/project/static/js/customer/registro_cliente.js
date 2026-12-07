(function () {
    "use strict";

    const form = document.getElementById("frmRegistroCliente");
    if (!form) return;

    const esAsesor = form.dataset.esAsesor === "true";
    const urlEnviarCodigo = form.dataset.urlEnviarCodigo || "";
    const urlVerificarCodigo = form.dataset.urlVerificarCodigo || "";
    const csrfInput = form.querySelector('input[name="csrfmiddlewaretoken"]');
    const csrfToken = csrfInput ? csrfInput.value : "";

    const headerEstado = document.getElementById("header_estado_cliente");
    const headerEvaluacion = document.getElementById("header_evaluacion_texto");
    const selectStatus = document.getElementById("id_status");

    // ---------------------------------------------------------
    // 1. GOOGLE MAPS URL -> EXTRACCIÓN AUTOMÁTICA DE COORDENADAS
    // ---------------------------------------------------------
    const inputMapsUrl = document.getElementById("id_direccion_url");
    const inputLatitud = document.getElementById("id_latitud");
    const inputLongitud = document.getElementById("id_longitud");
    const btnAbrirMaps = document.getElementById("btnAbrirGoogleMaps");
    const badgeMapsCoords = document.getElementById("badgeMapsCoords");

    function extraerCoordenadasMaps(urlStr) {
        if (!urlStr) return null;
        const patrones = [
            /@(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)/,
            /!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)/,
            /[?&](?:q|query|ll|destination)=(-?\d+(?:\.\d+)?)(?:,|%2C)\s*(-?\d+(?:\.\d+)?)/i
        ];
        for (let i = 0; i < patrones.length; i++) {
            const match = urlStr.match(patrones[i]);
            if (match) {
                return { lat: match[1], lng: match[2] };
            }
        }
        return null;
    }

    function normalizarUrl(raw) {
        const val = String(raw || "").trim();
        if (!val) return "";
        if (!/^https?:\/\//i.test(val)) {
            return "https://" + val;
        }
        return val;
    }

    function actualizarEstadoMaps() {
        if (!inputMapsUrl) return;
        const raw = String(inputMapsUrl.value || "").trim();
        const urlNormalizada = normalizarUrl(raw);

        let urlValida = false;
        if (urlNormalizada) {
            try {
                const parsed = new URL(urlNormalizada);
                urlValida = parsed.protocol === "http:" || parsed.protocol === "https:";
            } catch (e) {
                urlValida = false;
            }
        }

        if (btnAbrirMaps) {
            if (urlValida) {
                btnAbrirMaps.href = urlNormalizada;
                btnAbrirMaps.classList.remove("disabled");
                btnAbrirMaps.setAttribute("aria-disabled", "false");
            } else {
                btnAbrirMaps.href = "#";
                btnAbrirMaps.classList.add("disabled");
                btnAbrirMaps.setAttribute("aria-disabled", "true");
            }
        }

        const coords = extraerCoordenadasMaps(raw);
        if (coords) {
            if (inputLatitud) inputLatitud.value = coords.lat;
            if (inputLongitud) inputLongitud.value = coords.lng;
            if (badgeMapsCoords) badgeMapsCoords.classList.add("visible");
        } else {
            if (badgeMapsCoords) badgeMapsCoords.classList.remove("visible");
        }
    }

    if (inputMapsUrl) {
        inputMapsUrl.addEventListener("input", actualizarEstadoMaps);
        inputMapsUrl.addEventListener("paste", function () {
            setTimeout(actualizarEstadoMaps, 30);
        });
        inputMapsUrl.addEventListener("blur", function () {
            const val = String(inputMapsUrl.value || "").trim();
            if (val && !/^https?:\/\//i.test(val)) {
                inputMapsUrl.value = "https://" + val;
            }
            actualizarEstadoMaps();
        });
        actualizarEstadoMaps();
    }

    // ---------------------------------------------------------
    // 2. ACTUALIZAR RESUMEN DE ESTADO EN EL HEADER
    // ---------------------------------------------------------
    function actualizarHeaderEstado() {
        if (!headerEstado || !selectStatus) return;
        const valor = selectStatus.value || "Posible Cliente";
        headerEstado.textContent = valor;
    }

    if (selectStatus) {
        selectStatus.addEventListener("change", actualizarHeaderEstado);
        actualizarHeaderEstado();
    }

    // ---------------------------------------------------------
    // 3. FLUJO DE AUTORIZACIÓN POR CÓDIGO (EXCLUSIVO ASESOR)
    // ---------------------------------------------------------
    if (!esAsesor) return;

    const chkOmitir = document.getElementById("chkOmitirEvaluacion");
    const cardSkipEval = document.getElementById("cardSkipEval");
    const panelCodigo = document.getElementById("panelVerificacionCodigo");
    const feedbackBox = document.getElementById("codigoFeedbackBox");
    const bloqueInputCodigo = document.getElementById("bloqueInputCodigo");
    const bloqueVerificado = document.getElementById("bloqueCodigoVerificado");

    const inputCodigo = document.getElementById("id_codigo_autorizacion");
    const btnVerificar = document.getElementById("btnVerificarCodigo");
    const btnReenviar = document.getElementById("btnReenviarCodigo");
    const btnReenviarTexto = document.getElementById("btnReenviarTexto");

    const hiddenSkipEnabled = document.getElementById("id_skip_eval_enabled");
    const hiddenSkipToken = document.getElementById("id_skip_eval_token");
    const badgeAutorizacion = document.getElementById("badge_estado_autorizacion");
    const lblBloqueoStatus = document.getElementById("lblEstadoBloqueoStatus");

    let codigoAutorizado = form.dataset.skipAutorizado === "true" && Boolean(hiddenSkipToken && hiddenSkipToken.value);
    let enviandoCodigo = false;
    let verificandoCodigo = false;
    let cooldownInterval = null;

    function mostrarFeedback(tipo, mensaje) {
        if (!feedbackBox) return;
        feedbackBox.className = `alert alert-${tipo} py-2 px-3 small mb-3`;
        feedbackBox.textContent = mensaje;
        feedbackBox.style.display = "block";
    }

    function ocultarFeedback() {
        if (feedbackBox) feedbackBox.style.display = "none";
    }

    function iniciarCooldown(segundos) {
        if (!btnReenviar || !btnReenviarTexto) return;
        if (cooldownInterval) clearInterval(cooldownInterval);

        let restante = parseInt(segundos, 10) || 30;
        btnReenviar.disabled = true;
        btnReenviarTexto.textContent = `Reenviar (${restante}s)`;

        cooldownInterval = setInterval(function () {
            restante -= 1;
            if (restante <= 0) {
                clearInterval(cooldownInterval);
                cooldownInterval = null;
                btnReenviar.disabled = false;
                btnReenviarTexto.textContent = "Reenviar Código";
            } else {
                btnReenviarTexto.textContent = `Reenviar (${restante}s)`;
            }
        }, 1000);
    }

    function aplicarEstadoUI() {
        const activo = Boolean(chkOmitir && chkOmitir.checked);

        if (cardSkipEval) {
            cardSkipEval.classList.toggle("is-active", activo && !codigoAutorizado);
            cardSkipEval.classList.toggle("is-verified", activo && codigoAutorizado);
        }

        if (panelCodigo) {
            panelCodigo.style.display = activo ? "block" : "none";
        }

        if (activo && codigoAutorizado) {
            if (hiddenSkipEnabled) hiddenSkipEnabled.value = "1";
            if (bloqueInputCodigo) bloqueInputCodigo.style.display = "none";
            if (bloqueVerificado) bloqueVerificado.style.setProperty("display", "flex", "important");
            if (selectStatus) selectStatus.disabled = false;
            if (lblBloqueoStatus) {
                lblBloqueoStatus.innerHTML = '<i class="bi bi-unlock text-success"></i> Habilitado';
            }
            if (badgeAutorizacion) {
                badgeAutorizacion.className = "status-pill status-success";
                badgeAutorizacion.innerHTML = '<i class="bi bi-unlock-fill"></i> Código verificado';
            }
            if (headerEvaluacion) {
                headerEvaluacion.textContent = "Sin evaluación previa (Autorizado)";
            }
        } else {
            if (hiddenSkipEnabled) hiddenSkipEnabled.value = activo ? "1" : "0";
            if (bloqueInputCodigo) bloqueInputCodigo.style.display = "block";
            if (bloqueVerificado) bloqueVerificado.style.setProperty("display", "none", "important");
            if (selectStatus) {
                selectStatus.value = "Posible Cliente";
                selectStatus.disabled = true;
            }
            if (lblBloqueoStatus) {
                lblBloqueoStatus.innerHTML = activo
                    ? '<i class="bi bi-lock text-danger"></i> Ingrese el código para habilitar'
                    : '<i class="bi bi-lock text-secondary"></i> Se guardará como "Posible Cliente"';
            }
            if (badgeAutorizacion) {
                badgeAutorizacion.className = activo ? "status-pill status-danger" : "status-pill status-warning";
                badgeAutorizacion.innerHTML = activo
                    ? '<i class="bi bi-key-fill"></i> Esperando código de autorización'
                    : '<i class="bi bi-lock-fill"></i> Evaluación previa estándar';
            }
            if (headerEvaluacion) {
                headerEvaluacion.textContent = activo
                    ? "Pendiente de código de autorización"
                    : "Con evaluación previa requerida";
            }
        }

        actualizarHeaderEstado();
    }

    async function solicitarCodigo() {
        if (enviandoCodigo || !urlEnviarCodigo) return;
        enviandoCodigo = true;
        mostrarFeedback("info", "Enviando código de autorización a los Administradores y al Programador...");

        if (btnReenviar) btnReenviar.disabled = true;

        try {
            const response = await fetch(urlEnviarCodigo, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-Requested-With": "XMLHttpRequest",
                    "X-CSRFToken": csrfToken
                },
                body: JSON.stringify({})
            });

            const data = await response.json().catch(function () {
                return { ok: false, error: "Respuesta inválida del servidor." };
            });

            if (!response.ok || !data.ok) {
                const err = data.error || "No se pudo enviar el código de autorización.";
                mostrarFeedback("danger", err);
                if (data.cooldown_remaining) {
                    iniciarCooldown(data.cooldown_remaining);
                } else if (btnReenviar) {
                    btnReenviar.disabled = false;
                }
                if (typeof Swal !== "undefined") {
                    Swal.fire({
                        icon: "warning",
                        title: "Aviso",
                        text: err,
                        confirmButtonColor: "#A4161A"
                    });
                }
                return;
            }

            codigoAutorizado = false;
            if (hiddenSkipToken) hiddenSkipToken.value = "";
            mostrarFeedback("success", data.message || "Código enviado correctamente.");
            iniciarCooldown(data.cooldown_seconds || 30);

            if (inputCodigo) {
                inputCodigo.value = "";
                inputCodigo.focus();
            }

            if (typeof Swal !== "undefined") {
                Swal.fire({
                    icon: "info",
                    title: "Código enviado",
                    text: data.message,
                    confirmButtonColor: "#A4161A"
                });
            }
        } catch (err) {
            mostrarFeedback("danger", "Error de conexión al intentar enviar el código.");
            if (btnReenviar) btnReenviar.disabled = false;
        } finally {
            enviandoCodigo = false;
            aplicarEstadoUI();
        }
    }

    async function verificarCodigo() {
        if (verificandoCodigo || !urlVerificarCodigo) return;
        const codigo = String(inputCodigo ? inputCodigo.value : "").trim().replace(/\s+/g, "");

        if (!codigo) {
            mostrarFeedback("warning", "Ingrese el código de verificación recibido por el Administrador o Programador.");
            if (inputCodigo) inputCodigo.focus();
            return;
        }

        verificandoCodigo = true;
        if (btnVerificar) btnVerificar.disabled = true;
        mostrarFeedback("info", "Verificando código...");

        try {
            const response = await fetch(urlVerificarCodigo, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-Requested-With": "XMLHttpRequest",
                    "X-CSRFToken": csrfToken
                },
                body: JSON.stringify({ codigo: codigo })
            });

            const data = await response.json().catch(function () {
                return { ok: false, error: "Respuesta inválida del servidor." };
            });

            if (!response.ok || !data.ok) {
                const err = data.error || "El código ingresado no es válido.";
                mostrarFeedback("danger", err);
                if (typeof Swal !== "undefined") {
                    Swal.fire({
                        icon: "error",
                        title: "Código no válido",
                        text: err,
                        confirmButtonColor: "#A4161A"
                    });
                }
                return;
            }

            codigoAutorizado = true;
            if (hiddenSkipToken) hiddenSkipToken.value = data.verification_token || "";
            ocultarFeedback();
            aplicarEstadoUI();

            if (typeof Swal !== "undefined") {
                Swal.fire({
                    icon: "success",
                    title: "Código verificado",
                    text: data.message || "Ya puede seleccionar el estado del cliente.",
                    confirmButtonColor: "#059669"
                });
            }
        } catch (err) {
            mostrarFeedback("danger", "Error de conexión al verificar el código.");
        } finally {
            verificandoCodigo = false;
            if (btnVerificar) btnVerificar.disabled = false;
        }
    }

    if (chkOmitir) {
        chkOmitir.addEventListener("change", function () {
            if (chkOmitir.checked) {
                aplicarEstadoUI();
                if (!codigoAutorizado) {
                    solicitarCodigo();
                }
            } else {
                ocultarFeedback();
                aplicarEstadoUI();
            }
        });
    }

    if (btnReenviar) {
        btnReenviar.addEventListener("click", solicitarCodigo);
    }

    if (btnVerificar) {
        btnVerificar.addEventListener("click", verificarCodigo);
    }

    if (inputCodigo) {
        inputCodigo.addEventListener("keydown", function (e) {
            if (e.key === "Enter") {
                e.preventDefault();
                verificarCodigo();
            }
        });
    }

    form.addEventListener("submit", function (e) {
        if (chkOmitir && chkOmitir.checked && !codigoAutorizado) {
            e.preventDefault();
            mostrarFeedback(
                "danger",
                "Debe verificar el código de autorización antes de guardar el cliente sin evaluación previa, o desactivar la opción."
            );
            if (typeof Swal !== "undefined") {
                Swal.fire({
                    icon: "warning",
                    title: "Código pendiente de verificación",
                    text: "Ingrese y verifique el código enviado a los Administradores/Programador, o desactive la opción de omitir evaluación previa.",
                    confirmButtonColor: "#A4161A"
                });
            }
            if (inputCodigo) inputCodigo.focus();
        }
    });

    aplicarEstadoUI();
})();
