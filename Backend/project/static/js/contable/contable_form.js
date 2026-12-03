/* ==========================================================================
   FORMULARIOS CONTABLES GLASS (Acreedores, Seguros, Ingresos, Boletas)
   Validación visual, resumen de monto y envío AJAX con SweetAlert2
   ========================================================================== */

function formatearMonedaQ(valor) {
    const num = parseFloat(valor);
    if (isNaN(num) || num < 0) return 'Q 0.00';
    return 'Q ' + num.toLocaleString('es-GT', {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
    });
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
    const form = document.getElementById('frmContableGlass');
    if (!form) return;

    const esEdicion = form.dataset.esEdicion === 'true';
    const volverUrl = form.dataset.volverUrl || '';
    const alertBanner = document.getElementById('contable_alert_banner');
    const alertTitle = document.getElementById('contable_alert_title');
    const alertList = document.getElementById('contable_alert_list');
    const btnCerrarAlerta = document.getElementById('btn_cerrar_alerta_contable');
    const btnRegistro = document.getElementById('btn_registro');
    const resumenMonto = document.getElementById('contable_resumen_monto');
    const summaryBox = document.getElementById('contable_summary_box');
    const inputMonto = form.querySelector('input[name="monto"]');
    const originalSubmitHtml = btnRegistro ? btnRegistro.innerHTML : '';

    // Actualizar resumen de monto en el banner
    if (inputMonto && resumenMonto) {
        const actualizarMonto = () => {
            resumenMonto.textContent = formatearMonedaQ(inputMonto.value);
        };
        inputMonto.addEventListener('input', actualizarMonto);
        actualizarMonto();
    } else if (summaryBox && !inputMonto) {
        summaryBox.style.display = 'none';
    }

    // Resaltar caja de archivo cuando el usuario elige un archivo
    form.querySelectorAll('input[type="file"]').forEach((fileInput) => {
        const box = fileInput.closest('.glass-upload-box');
        if (!box) return;
        fileInput.addEventListener('change', () => {
            if (fileInput.files && fileInput.files.length > 0) {
                box.classList.add('has-file');
            } else {
                box.classList.remove('has-file');
            }
        });
    });

    if (btnCerrarAlerta && alertBanner) {
        btnCerrarAlerta.addEventListener('click', () => {
            alertBanner.style.display = 'none';
        });
    }

    form.addEventListener('reset', () => {
        setTimeout(() => {
            limpiarErroresUI();
            if (inputMonto && resumenMonto) resumenMonto.textContent = 'Q 0.00';
            form.querySelectorAll('.glass-upload-box.has-file').forEach((b) => b.classList.remove('has-file'));
            if (typeof $ !== 'undefined') {
                $(form).find('select.select2-hidden-accessible').val(null).trigger('change');
            }
        }, 0);
    });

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
        const control = form.querySelector(`[name="${nombreCampo}"]`);
        if (control) control.classList.add('is-invalid');
        const msgBox = form.querySelector(`.field-error-msg[data-error-for="${nombreCampo}"]`);
        if (msgBox) {
            msgBox.textContent = mensaje;
            msgBox.classList.add('visible');
        }
    }

    function mostrarBannerErrores(titulo, listaErrores) {
        if (!alertBanner || !alertList) return;
        if (alertTitle) alertTitle.textContent = titulo || 'No se pudo completar la operación';
        alertList.innerHTML = '';
        (listaErrores || []).forEach((item) => {
            const li = document.createElement('li');
            li.textContent = item;
            alertList.appendChild(li);
        });
        alertBanner.style.display = 'block';
        alertBanner.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }

    function setLoading(cargando) {
        if (!btnRegistro) return;
        btnRegistro.disabled = cargando;
        if (cargando) {
            btnRegistro.innerHTML = '<span class="spinner-border spinner-border-sm" role="status" aria-hidden="true"></span> <span>Guardando...</span>';
        } else {
            btnRegistro.innerHTML = originalSubmitHtml;
        }
    }

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        limpiarErroresUI();

        // Validación HTML5 básica de campos requeridos
        const erroresLocales = [];
        form.querySelectorAll('input[required], select[required], textarea[required]').forEach((ctrl) => {
            if (ctrl.disabled) return;
            const val = (ctrl.value || '').trim();
            if (!val) {
                const grp = ctrl.closest('.contable-field-group');
                const lbl = grp ? (grp.querySelector('label')?.textContent || ctrl.name).replace('*', '').trim() : ctrl.name;
                mostrarErrorCampo(ctrl.name, 'Este campo es obligatorio.');
                erroresLocales.push(`${lbl}: Este campo es obligatorio.`);
            }
        });

        if (erroresLocales.length > 0) {
            mostrarBannerErrores('Complete los campos obligatorios antes de guardar:', erroresLocales);
            if (typeof Swal !== 'undefined') {
                Swal.fire({
                    icon: 'warning',
                    title: 'Datos incompletos',
                    html: `<ul class="text-start small mb-0">${erroresLocales.map((e) => `<li>${escaparHtml(e)}</li>`).join('')}</ul>`,
                    confirmButtonText: 'Revisar formulario',
                    confirmButtonColor: '#BA181B',
                });
            }
            return;
        }

        setLoading(true);
        const formData = new FormData(form);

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
                            title: '¡Cambios guardados!',
                            text: data.message || 'El registro fue actualizado correctamente.',
                            confirmButtonText: 'Ver detalle',
                            confirmButtonColor: '#059669',
                        });
                        window.location.href = data.redirect_url || volverUrl || window.location.href;
                    } else {
                        const result = await Swal.fire({
                            icon: 'success',
                            title: '¡Registro completado!',
                            text: data.message || 'El registro fue creado con éxito.',
                            showCancelButton: true,
                            confirmButtonText: 'Ir al listado',
                            cancelButtonText: 'Registrar otro',
                            confirmButtonColor: '#059669',
                            cancelButtonColor: '#64748b',
                        });
                        if (result.isConfirmed) {
                            window.location.href = data.redirect_url || volverUrl || window.location.href;
                        } else {
                            form.reset();
                        }
                    }
                } else {
                    window.location.href = (data && data.redirect_url) || volverUrl || window.location.href;
                }
                return;
            }

            const erroresMapa = (data && data.errors) ? data.errors : {};
            const erroresLista = (data && Array.isArray(data.error_list) && data.error_list.length > 0)
                ? data.error_list
                : [data && (data.detail || data.message) ? (data.detail || data.message) : `Error HTTP ${response.status}: No se pudo guardar el registro.`];

            Object.entries(erroresMapa).forEach(([campo, msgs]) => {
                if (campo !== '__all__' && Array.isArray(msgs) && msgs.length > 0) {
                    mostrarErrorCampo(campo, msgs.join(' '));
                }
            });

            mostrarBannerErrores(
                (data && data.message) || 'No se pudo completar el registro',
                erroresLista,
            );

            if (typeof Swal !== 'undefined') {
                Swal.fire({
                    icon: 'error',
                    title: 'No se pudo guardar',
                    html: `<p class="small text-muted mb-2">${escaparHtml((data && data.message) || 'Revise los siguientes detalles:')}</p>` +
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
});
