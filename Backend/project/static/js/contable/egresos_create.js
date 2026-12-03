/* ==========================================================================
   REGISTRO DE EGRESOS - INTERACTIVIDAD, VALIDACIÓN Y NOTIFICACIONES
   ========================================================================== */

const OPCIONES_COLABORADORES = [
    'EDGAR ARMANDO ALVARADO ',
    'LUISA FERNANDA CHEN PACAY',
    'ELIZABETH ANDREA ESPERANZA TOT CANAHUI',
    'GRECIA MAYARI RODRIGUEZ ROQUEL',
    'JALINNE ANAGALY BERRÍOS DE LA CRUZ',
    'FREDY ROLANDO ORTIZ VIDAURRE'
];

const OPCIONES_PAGO_SALARIO = [
    'PRIMERA QUINCENA',
    'SEGUNDA QUINCENA',
    'AGUINALDO ',
    'BONO 14 ',
    'HORAS EXTRA',
    'OTRAS BONIFICACIONES ',
    'OTROS PAGOS',
];

const OPCIONES_TIPO_GASTO = [
    'PAGO DE HONORARIOS POR DESEMBOLSO ',
    'CERTIFICACIONES',
    'OTROS DOCUMENTOS',
];

const OPCIONES_TIPO_IMPUESTO = [
    'IVA',
    'ISR',
    'ISO',
    'OTROS IMPUETOS TASAS Y ABITRIOS',
    'PLANILLA DE IGSS',
];

const CAMPOS_FISCALES = [
    'fecha',
    'monto',
    'numero_referencia',
    'fecha_doc_fiscal',
    'numero_doc',
    'nit',
    'monto_doc',
    'boleta',
    'documento',
    'observaciones',
];

const CONFIG_CATEGORIAS = {
    'SALARIOS': {
        campos: ['fecha', 'nombre', 'pago_correspondiente_select', 'monto', 'numero_referencia', 'boleta'],
        panelFiscal: false,
        ayuda: 'Registre el pago de planilla indicando colaborador, período correspondiente, monto y boleta.',
        labelDocumento: 'Documento de Respaldo',
    },
    'ALQUILER': {
        campos: ['fecha', 'monto', 'numero_referencia', 'boleta'],
        panelFiscal: false,
        ayuda: 'Registre el pago de alquiler indicando fecha, monto, número de referencia y comprobante.',
        labelDocumento: 'Documento de Respaldo',
    },
    'GASTOS POR DESEMBOLSOS': {
        campos: ['fecha', 'tipo_gasto', 'monto', 'numero_referencia', 'boleta', 'observaciones'],
        panelFiscal: false,
        ayuda: 'Registre honorarios, certificaciones u otros documentos asociados a desembolsos.',
        labelDocumento: 'Documento de Respaldo',
    },
    'OTROS GASTOS GENERALES': {
        campos: ['fecha', 'pago_correspondiente_text', 'monto', 'numero_referencia', 'boleta', 'documento', 'observaciones'],
        panelFiscal: false,
        ayuda: 'Indique a quién se realizó el pago, adjunte la boleta/documento y detalle las observaciones.',
        labelDocumento: 'Documento de Respaldo',
    },
    'PAGO DE IMPUESTOS': {
        campos: ['fecha', 'tipo_impuesto', 'monto', 'numero_referencia', 'boleta', 'documento', 'observaciones'],
        panelFiscal: false,
        ayuda: 'Seleccione el tipo de impuesto y adjunte el comprobante y la foto de boleta de pago.',
        labelDocumento: 'Foto Boleta De Pago',
    },
    'COMBUSTIBLES': {
        campos: CAMPOS_FISCALES,
        panelFiscal: true,
        ayuda: 'Incluye respaldo fiscal (fecha, número de documento, NIT y monto del documento).',
        labelDocumento: 'Documento / Factura',
    },
    'PAPELERIA Y UTILES': {
        campos: CAMPOS_FISCALES,
        panelFiscal: true,
        ayuda: 'Incluye respaldo fiscal para compras de papelería y útiles de oficina.',
        labelDocumento: 'Documento / Factura',
    },
    'ALIMENTACIÓN': {
        campos: CAMPOS_FISCALES,
        panelFiscal: true,
        ayuda: 'Incluye respaldo fiscal para gastos de alimentación.',
        labelDocumento: 'Documento / Factura',
    },
    'GASTOS DE MANTENIMIENTO': {
        campos: CAMPOS_FISCALES,
        panelFiscal: true,
        ayuda: 'Incluye respaldo fiscal para mantenimiento de instalaciones o equipos.',
        labelDocumento: 'Documento / Factura',
    },
    'EQUIPO DE COMPUTACIÓN': {
        campos: CAMPOS_FISCALES,
        panelFiscal: true,
        ayuda: 'Incluye respaldo fiscal para adquisición o repuestos de equipo de cómputo.',
        labelDocumento: 'Documento / Factura',
    },
    'SERVICIOS TERCEROS': {
        campos: CAMPOS_FISCALES,
        panelFiscal: true,
        ayuda: 'Incluye respaldo fiscal para contratación de servicios externos.',
        labelDocumento: 'Documento / Factura',
    },
    'COMUNICACIONES': {
        campos: CAMPOS_FISCALES,
        panelFiscal: true,
        ayuda: 'Incluye respaldo fiscal para telefonía, internet y comunicaciones.',
        labelDocumento: 'Documento / Factura',
    },
};

function poblarSelect(selectEl, opciones) {
    if (!selectEl) return;
    const valorInicial = selectEl.dataset.initial || '';
    selectEl.innerHTML = '';

    const placeholder = document.createElement('option');
    placeholder.value = '';
    placeholder.textContent = '-- Seleccione una opción --';
    selectEl.appendChild(placeholder);

    opciones.forEach((op) => {
        const optionEl = document.createElement('option');
        optionEl.value = op;
        optionEl.textContent = op.trim();
        if (valorInicial && valorInicial.trim() === op.trim()) {
            optionEl.selected = true;
        }
        selectEl.appendChild(optionEl);
    });
}

function formatearMonedaQ(valor) {
    const num = parseFloat(valor);
    if (isNaN(num) || num < 0) return 'Q 0.00';
    return 'Q ' + num.toLocaleString('es-GT', {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
    });
}

function formatearTamanoArchivo(bytes) {
    if (!bytes && bytes !== 0) return '';
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function escaparHtml(texto) {
    return String(texto || '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

document.addEventListener('DOMContentLoaded', () => {
    const form = document.getElementById('frmRegistroEgreso');
    if (!form) return;

    const selectCodigo = document.getElementById('id_codigo_egreso');
    const emptyState = document.getElementById('egreso_empty_state');
    const camposDinamicos = document.getElementById('egreso_campos_dinamicos');
    const panelFiscal = document.getElementById('panel_documento_fiscal');
    const badgeCategoria = document.getElementById('badge_categoria_activa');
    const ayudaCategoria = document.getElementById('descripcion_categoria_ayuda');
    const resumenMonto = document.getElementById('resumen_monto_valor');
    const resumenCategoria = document.getElementById('resumen_categoria_texto');
    const labelDocumentoTexto = document.getElementById('label_documento_texto');
    const alertBanner = document.getElementById('egreso_alert_banner');
    const alertTitle = document.getElementById('egreso_alert_title');
    const alertList = document.getElementById('egreso_alert_list');
    const btnCerrarAlerta = document.getElementById('btn_cerrar_alerta');
    const btnLimpiar = document.getElementById('btn_limpiar_egreso');
    const btnRegistro = document.getElementById('btn_registro');
    const inputMonto = document.getElementById('id_monto');
    const esEdicion = form.dataset.esEdicion === 'true';
    const originalBtnHtml = btnRegistro ? btnRegistro.innerHTML : '';

    // Poblar selects dinámicos
    poblarSelect(document.getElementById('id_nombre'), OPCIONES_COLABORADORES);
    poblarSelect(document.getElementById('id_pago_correspondiente_select'), OPCIONES_PAGO_SALARIO);
    poblarSelect(document.getElementById('id_tipo_gasto'), OPCIONES_TIPO_GASTO);
    poblarSelect(document.getElementById('id_tipo_impuesto'), OPCIONES_TIPO_IMPUESTO);

    function limpiarErroresUI() {
        form.querySelectorAll('.is-invalid').forEach((el) => el.classList.remove('is-invalid'));
        form.querySelectorAll('.field-error-msg').forEach((el) => {
            el.textContent = '';
            el.classList.remove('visible');
        });
        if (alertBanner) alertBanner.style.display = 'none';
        if (alertList) alertList.innerHTML = '';
    }

    function mostrarErrorCampo(nombreCampo, mensaje) {
        const inputs = form.querySelectorAll(`[name="${nombreCampo}"]:not(:disabled)`);
        inputs.forEach((inp) => inp.classList.add('is-invalid'));

        const errorContainers = form.querySelectorAll(`.field-error-msg[data-error-for="${nombreCampo}"]`);
        errorContainers.forEach((box) => {
            const wrapper = box.closest('.campo-egreso');
            if (!wrapper || wrapper.style.display !== 'none') {
                box.textContent = mensaje;
                box.classList.add('visible');
            }
        });
    }

    function mostrarBannerErrores(titulo, listaErrores) {
        if (!alertBanner || !alertList) return;
        if (alertTitle) alertTitle.textContent = titulo || 'No se pudo registrar el egreso';
        alertList.innerHTML = '';
        (listaErrores || []).forEach((item) => {
            const li = document.createElement('li');
            li.textContent = item;
            alertList.appendChild(li);
        });
        alertBanner.style.display = 'block';
        alertBanner.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }

    function actualizarResumenMonto() {
        if (resumenMonto && inputMonto) {
            resumenMonto.textContent = formatearMonedaQ(inputMonto.value);
        }
    }

    function aplicarCategoria(codigo) {
        const cfg = CONFIG_CATEGORIAS[codigo];

        if (!cfg) {
            if (emptyState) emptyState.style.display = 'block';
            if (camposDinamicos) camposDinamicos.style.display = 'none';
            if (badgeCategoria) badgeCategoria.innerHTML = '<i class="bi bi-funnel"></i> Seleccione una categoría';
            if (resumenCategoria) resumenCategoria.textContent = 'Sin categoría seleccionada';
            if (ayudaCategoria) {
                ayudaCategoria.innerHTML = '<i class="bi bi-info-circle text-danger me-1"></i> Seleccione el tipo de egreso para desplegar los campos correspondientes.';
            }
            return;
        }

        if (emptyState) emptyState.style.display = 'none';
        if (camposDinamicos) camposDinamicos.style.display = 'block';
        if (badgeCategoria) badgeCategoria.innerHTML = `<i class="bi bi-check2-circle"></i> ${escaparHtml(codigo)}`;
        if (resumenCategoria) resumenCategoria.textContent = codigo;
        if (ayudaCategoria) {
            ayudaCategoria.innerHTML = `<i class="bi bi-info-circle text-danger me-1"></i> ${escaparHtml(cfg.ayuda)}`;
        }
        if (labelDocumentoTexto) {
            labelDocumentoTexto.innerHTML = `<i class="bi bi-file-earmark-pdf text-danger me-1"></i> ${escaparHtml(cfg.labelDocumento)}`;
        }
        if (panelFiscal) {
            panelFiscal.style.display = cfg.panelFiscal ? 'block' : 'none';
        }

        const activos = new Set(cfg.campos);
        form.querySelectorAll('.campo-egreso').forEach((wrapper) => {
            const key = wrapper.dataset.campo;
            const visible = activos.has(key);
            wrapper.style.display = visible ? '' : 'none';

            wrapper.querySelectorAll('input, select, textarea').forEach((control) => {
                control.disabled = !visible;
                if (!visible) {
                    control.classList.remove('is-invalid');
                }
            });
        });
    }

    // Preview de archivos adjuntos
    function configurarUploadPreview(inputId, boxId, metaId) {
        const input = document.getElementById(inputId);
        const box = document.getElementById(boxId);
        const meta = document.getElementById(metaId);
        if (!input || !box || !meta) return;

        const actualizar = () => {
            const file = input.files && input.files[0];
            if (file) {
                box.classList.add('has-file');
                meta.classList.add('visible');
                const nameSpan = meta.querySelector('.file-name');
                if (nameSpan) {
                    nameSpan.textContent = `${file.name} (${formatearTamanoArchivo(file.size)})`;
                }
            } else {
                box.classList.remove('has-file');
                meta.classList.remove('visible');
            }
        };

        input.addEventListener('change', actualizar);
        actualizar();
    }

    configurarUploadPreview('id_boleta', 'upload_box_boleta', 'meta_boleta');
    configurarUploadPreview('id_documento', 'upload_box_documento', 'meta_documento');

    form.querySelectorAll('.btn-clear-file').forEach((btn) => {
        btn.addEventListener('click', () => {
            const target = document.getElementById(btn.dataset.target);
            if (target) {
                target.value = '';
                target.dispatchEvent(new Event('change'));
            }
        });
    });

    if (btnCerrarAlerta) {
        btnCerrarAlerta.addEventListener('click', () => {
            if (alertBanner) alertBanner.style.display = 'none';
        });
    }

    if (selectCodigo) {
        selectCodigo.addEventListener('change', () => {
            limpiarErroresUI();
            aplicarCategoria(selectCodigo.value);
        });
    }

    if (inputMonto) {
        inputMonto.addEventListener('input', actualizarResumenMonto);
    }

    if (btnLimpiar) {
        btnLimpiar.addEventListener('click', () => {
            const codigoActual = selectCodigo ? selectCodigo.value : '';
            form.reset();
            if (selectCodigo) selectCodigo.value = codigoActual;
            limpiarErroresUI();
            aplicarCategoria(codigoActual);
            actualizarResumenMonto();
            ['id_boleta', 'id_documento'].forEach((id) => {
                const el = document.getElementById(id);
                if (el) el.dispatchEvent(new Event('change'));
            });
        });
    }

    // Validación rápida en cliente antes de enviar
    function validarCliente() {
        const errores = [];
        const codigo = (selectCodigo ? selectCodigo.value : '').trim();
        if (!codigo || !CONFIG_CATEGORIAS[codigo]) {
            mostrarErrorCampo('codigo_egreso', 'Debe seleccionar un código de egreso.');
            errores.push('Código de Egreso: Debe seleccionar una categoría.');
            return errores;
        }

        const fecha = document.getElementById('id_fecha');
        if (fecha && !fecha.disabled && !fecha.value) {
            mostrarErrorCampo('fecha', 'La fecha del egreso es obligatoria.');
            errores.push('Fecha del Egreso: Este campo es obligatorio.');
        }

        const monto = document.getElementById('id_monto');
        if (monto && !monto.disabled) {
            const raw = (monto.value || '').trim();
            const val = parseFloat(raw);
            if (!raw || isNaN(val) || val <= 0) {
                mostrarErrorCampo('monto', 'Ingrese un monto válido mayor a Q 0.00.');
                errores.push('Monto: Ingrese un valor mayor a Q 0.00.');
            } else if (!/^\d+(\.\d{1,2})?$/.test(raw)) {
                mostrarErrorCampo('monto', 'El monto debe tener como máximo 2 decimales.');
                errores.push('Monto: Máximo 2 decimales permitidos.');
            }
        }

        const montoDoc = document.getElementById('id_monto_doc');
        if (montoDoc && !montoDoc.disabled && (montoDoc.value || '').trim() !== '') {
            const rawDoc = montoDoc.value.trim();
            const valDoc = parseFloat(rawDoc);
            if (isNaN(valDoc) || valDoc < 0) {
                mostrarErrorCampo('monto_doc', 'Ingrese un monto de documento válido.');
                errores.push('Monto del Documento: Valor numérico inválido.');
            } else if (!/^\d+(\.\d{1,2})?$/.test(rawDoc)) {
                mostrarErrorCampo('monto_doc', 'El monto del documento debe tener como máximo 2 decimales.');
                errores.push('Monto del Documento: Máximo 2 decimales permitidos.');
            }
        }

        const ref = document.getElementById('id_numero_referencia');
        if (ref && !ref.disabled && !(ref.value || '').trim()) {
            mostrarErrorCampo('numero_referencia', 'El número de referencia es obligatorio.');
            errores.push('Número de Referencia: Este campo es obligatorio.');
        }

        // Selects obligatorios según categoría
        if (codigo === 'SALARIOS') {
            const nom = document.getElementById('id_nombre');
            const pago = document.getElementById('id_pago_correspondiente_select');
            if (nom && !nom.disabled && !nom.value) {
                mostrarErrorCampo('nombre', 'Seleccione el colaborador.');
                errores.push('Nombre del Colaborador: Seleccione un colaborador.');
            }
            if (pago && !pago.disabled && !pago.value) {
                mostrarErrorCampo('pago_correspondiente', 'Seleccione el pago correspondiente.');
                errores.push('Pago Correspondiente: Seleccione una opción.');
            }
        } else if (codigo === 'GASTOS POR DESEMBOLSOS') {
            const tg = document.getElementById('id_tipo_gasto');
            if (tg && !tg.disabled && !tg.value) {
                mostrarErrorCampo('tipo_gasto', 'Seleccione el tipo de gasto.');
                errores.push('Tipo de Gasto: Seleccione una opción.');
            }
        } else if (codigo === 'PAGO DE IMPUESTOS') {
            const ti = document.getElementById('id_tipo_impuesto');
            if (ti && !ti.disabled && !ti.value) {
                mostrarErrorCampo('tipo_impuesto', 'Seleccione el tipo de impuesto.');
                errores.push('Tipo de Impuesto: Seleccione una opción.');
            }
        }

        return errores;
    }

    function setLoading(cargando) {
        if (!btnRegistro) return;
        btnRegistro.disabled = cargando;
        if (cargando) {
            btnRegistro.innerHTML = `<span class="spinner-border spinner-border-sm" role="status" aria-hidden="true"></span> <span class="btn-label">${esEdicion ? 'Guardando...' : 'Registrando...'}</span>`;
        } else {
            btnRegistro.innerHTML = originalBtnHtml;
        }
    }

    // Envío AJAX con notificación clara de éxito o falla
    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        limpiarErroresUI();

        const erroresCliente = validarCliente();
        if (erroresCliente.length > 0) {
            mostrarBannerErrores('Revise los campos obligatorios antes de continuar:', erroresCliente);
            if (typeof Swal !== 'undefined') {
                Swal.fire({
                    icon: 'warning',
                    title: 'Datos incompletos o inválidos',
                    html: `<ul class="text-start small mb-0">${erroresCliente.map((e) => `<li>${escaparHtml(e)}</li>`).join('')}</ul>`,
                    confirmButtonText: 'Revisar formulario',
                    confirmButtonColor: '#BA181B',
                });
            }
            return;
        }

        setLoading(true);
        const formData = new FormData(form);
        const listUrl = form.dataset.listUrl || '/contable/egresos/';

        try {
            const response = await fetch(form.action || window.location.href, {
                method: 'POST',
                headers: {
                    'X-Requested-With': 'XMLHttpRequest',
                },
                body: formData,
                credentials: 'same-origin',
            });

            let data = null;
            const contentType = response.headers.get('content-type') || '';
            if (contentType.includes('application/json')) {
                data = await response.json();
            }

            if (response.ok && data && data.ok) {
                if (typeof Swal !== 'undefined') {
                    if (esEdicion) {
                        await Swal.fire({
                            icon: 'success',
                            title: '¡Egreso actualizado!',
                            text: data.message || 'Los cambios se guardaron correctamente.',
                            confirmButtonText: 'Ver detalle del egreso',
                            confirmButtonColor: '#059669',
                        });
                        window.location.href = data.redirect_url || listUrl;
                        return;
                    }

                    const result = await Swal.fire({
                        icon: 'success',
                        title: '¡Egreso registrado con éxito!',
                        text: data.message || 'El egreso fue guardado correctamente.',
                        showCancelButton: true,
                        confirmButtonText: 'Ir al listado de egresos',
                        cancelButtonText: 'Registrar otro egreso',
                        confirmButtonColor: '#059669',
                        cancelButtonColor: '#64748b',
                    });

                    if (result.isConfirmed) {
                        window.location.href = data.redirect_url || listUrl;
                        return;
                    }

                    // Reset para registrar otro egreso
                    form.reset();
                    limpiarErroresUI();
                    aplicarCategoria('');
                    actualizarResumenMonto();
                    ['id_boleta', 'id_documento'].forEach((id) => {
                        const el = document.getElementById(id);
                        if (el) el.dispatchEvent(new Event('change'));
                    });
                } else {
                    window.location.href = data.redirect_url || listUrl;
                }
                return;
            }

            // Manejo de errores devueltos por Django
            const erroresMapa = (data && data.errors) ? data.errors : {};
            const erroresLista = (data && Array.isArray(data.error_list) && data.error_list.length > 0)
                ? data.error_list
                : [data && (data.detail || data.message) ? (data.detail || data.message) : `Error HTTP ${response.status}: No se pudo registrar el egreso.`];

            Object.entries(erroresMapa).forEach(([campo, msgs]) => {
                if (campo !== '__all__' && Array.isArray(msgs) && msgs.length > 0) {
                    mostrarErrorCampo(campo, msgs.join(' '));
                }
            });

            mostrarBannerErrores(
                (data && data.message) || 'No se pudo registrar el egreso',
                erroresLista,
            );

            if (typeof Swal !== 'undefined') {
                Swal.fire({
                    icon: 'error',
                    title: 'No se pudo registrar el egreso',
                    html: `<p class="small text-muted mb-2">${escaparHtml((data && data.message) || 'Se detectaron los siguientes inconvenientes:')}</p>` +
                        `<ul class="text-start small mb-0">${erroresLista.map((e) => `<li>${escaparHtml(e)}</li>`).join('')}</ul>`,
                    confirmButtonText: 'Entendido',
                    confirmButtonColor: '#BA181B',
                });
            }
        } catch (error) {
            const msgRed = `No se pudo comunicar con el servidor (${error.message || 'error de red'}).`;
            mostrarBannerErrores('Error de conexión', [msgRed]);
            if (typeof Swal !== 'undefined') {
                Swal.fire({
                    icon: 'error',
                    title: 'Error de conexión',
                    text: msgRed,
                    confirmButtonText: 'Reintentar',
                    confirmButtonColor: '#BA181B',
                });
            }
        } finally {
            setLoading(false);
        }
    });

    // Inicialización
    aplicarCategoria(selectCodigo ? selectCodigo.value : '');
    actualizarResumenMonto();
});
