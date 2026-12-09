# Horarios para validar facturas

Fecha: 2026-12-09. PR #70. Solicitado por el responsable: administración define cuándo se validan las
facturas; la tarjeta del cliente y Wallet continúan disponibles.

## Uso desde el panel

1. Entrar como administrador en **Fidelización → Campañas del sorteo → Horario de validación**.
2. Activar **Limitar a franjas diarias**. Por ejemplo: **10:00–12:00 y 14:00–23:00**.
3. Indicar el **corte el día del sorteo**. Es independiente de las franjas habituales: si el sorteo se
   realiza el 6 de enero a las 19:00, configurar un corte acorde antes de realizarlo, aunque los demás días
   recepción atienda hasta las 23:00.
4. Escribir el motivo y guardar. El historial conserva administrador, momento, motivo y horarios anterior y nuevo.

Se admiten hasta cuatro franjas diarias, ordenadas y sin solapamientos. Se repiten todos los días; esta
versión no define horarios distintos por día de la semana. Las horas son de **America/La_Paz**, aunque el
servidor o el teléfono estén en otra zona. El inicio es inclusivo y el final exclusivo: a las 10:00 se puede
validar; a las 12:00, no. Las franjas no atraviesan medianoche.

Desactivar la limitación permite validar a cualquier hora **hasta el corte definitivo**; no quita el corte,
las fechas de la campaña, una pausa ni los permisos. Una vez vencido el corte, ni cambiar horarios ni
extender las fechas permite reabrirlo. La configuración también se puede guardar en un borrador y, antes
del corte, en una campaña cerrada para terminar pendientes; no vuelve a admitir envíos nuevos en esa campaña.

## Qué se restringe

- Aprobaciones de facturas en el mostrador, en la bandeja y en la caja de un local si esa vía está habilitada.
  El servidor comprueba la hora después de bloquear la campaña, dentro de la transacción que crea la compra.
- Fuera de horario devuelve `409 fuera_de_horario` con las franjas. Después del corte devuelve
  `409 revision_finalizada`. No crea compra ni tickets y no marca el envío como aprobado.
- Reintentar una aprobación que ya se completó devuelve la misma operación, incluso fuera de horario,
  sin emitir tickets adicionales.

Consultar la tarjeta, conservarla en Google/Apple Wallet y recibir actualizaciones de la cola no depende
del horario de recepción. Subir una factura tampoco queda limitado por estas franjas: se admite mientras
la campaña acepte envíos y recepción la revisa después. Esto no amplía las fechas del sorteo.

## Código y despliegue

- `sorteo.horarios`: validación de franjas, zona horaria y corte.
- Migración aditiva `sorteo.0017_horarios_validacion`: campos por campaña `horarios_validacion` y
  `hora_cierre_validacion`. No añade dependencias ni variables de entorno.
- `POST /api/v1/sorteo/admin/campanias/<id>/horarios/`: solo administrador; cuerpo con ambas configuraciones
  y un motivo. El endpoint conserva las reglas económicas y la fecha del sorteo. El admin técnico de Django
  muestra estos campos como solo lectura para que se cambien desde el panel con auditoría.

**Configuración inicial:** las campañas existentes y nuevas empiezan sin restricción diaria y con corte
a las **00:00 del día del sorteo**. Es un valor conservador, no la hora de las bases de Viaje con Santa.
El responsable debe revisar y guardar la hora correcta antes de utilizar la validación en producción;
esta migración no configura automáticamente 19:00 ni las franjas de ejemplo. No se modificó el VPS.

## Verificación

Las pruebas de `test_horarios.py` cubren permisos de admin/recepción/otro negocio/titular, franjas inválidas,
auditoría, límites exactos, aprobación por mostrador y bandeja, reintentos, corte final, intento de reabrir,
zona horaria, subida de facturas y tarjeta disponible fuera de horario. `test_envios.py` conserva las
regresiones del cierre y la campaña original.

El e2e `horarios-validacion.spec.ts` configura las franjas desde el panel, recarga para comprobar la
persistencia, revisa el diálogo en escritorio y móvil, y verifica el rechazo en recepción con la tarjeta
del cliente accesible. La comprobación en teléfonos físicos y PostgreSQL real se informa por separado.

Resultados locales del 2026-12-09: **787 pruebas backend (786 aprobadas, una omitida por requerir PostgreSQL)**,
**42/42 e2e aprobadas** y repetición de la prueba de horarios aprobada tras ajustar el diálogo. Compilación
web correcta, `manage.py check` sin incidencias y `makemigrations --check --dry-run` sin cambios pendientes.
Las capturas revisadas cubren 1280×720 y 390×844; no certifican teléfonos físicos ni servicios Wallet reales.
