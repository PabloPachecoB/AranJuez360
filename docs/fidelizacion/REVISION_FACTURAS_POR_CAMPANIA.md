# Facturas pendientes: campaña original y cierre

Actualizado: 2026-12-09. Rama: `feature/wallet-sincronizacion`. PR: [#70](https://github.com/PabloPachecoB/AranJuez360/pull/70).

## Problema corregido

La factura enviada por el cliente ya guardaba su campaña, pero la aprobación buscaba el sorteo activo del momento.
Eso tenía dos consecuencias: tras el cierre real del trabajador devolvía `409 sin_sorteo`; si había otro sorteo
activo con fechas compatibles, podía crear la compra y sus tickets en esa otra campaña.

La prueba anterior de «aprobar después del cierre» solo cambiaba la fecha límite. No cambiaba el estado a
`CERRADA`, como sí hace el trabajador. Ahora se prueban ambos casos y el cambio completo entre campañas.

## Regla que aplica el servidor

Cada envío conserva `FacturaEnviada.campania_id`. La compra aprobada debe tener ese mismo identificador.
La fecha impresa, el día en que el cliente envió la factura, el mínimo por factura, los Bs por ticket y el prefijo
se validan o calculan con **esa campaña**, aunque ya haya otra activa. Los tickets y el sobrante no pasan al sorteo nuevo.

| Estado de la campaña original | Compras o envíos nuevos | Revisar un envío pendiente presentado a tiempo |
|---|---|---|
| ACTIVA | Dentro del período permitido | Sí |
| PAUSADA | No | No; se mantiene `409 sorteo_en_pausa` |
| CERRADA | No | Sí, en la campaña original |
| BORRADOR | No | No |

Cerrar termina la recepción de facturas nuevas; no traslada ni elimina las que estaban esperando revisión.
Antes de exportar la lista definitiva de tickets o hacer el sorteo, recepción debe terminar de revisar la bandeja
de esa campaña. La excepción permite completar esa revisión; no vuelve a abrir la campaña.

### Pendiente del PR: corte de emisión de tickets

Alan señaló que falta impedir en el servidor las aprobaciones posteriores al sorteo. Se preparó y probó
localmente un límite desde las **00:00 de `fecha_sorteo`, en America/La_Paz**, con la campaña bloqueada y sin
crear compras ni tickets al rechazar la operación. Esa propuesta no está publicada ni desplegada.

La propuesta también rechaza aprobar sin fecha configurada y conserva los reintentos de aprobaciones previas.
Sin embargo, los PDF recibidos después describen una promoción hasta el **6 de enero de 2027** y un sorteo a
las **19:00**: medianoche no es una hora de corte indicada por esas bases.

Antes de publicar ese cambio se debe confirmar la versión definitiva de las bases y resolver la hora de cierre
de recepción y de la lista final. Ver [Referencia de los cupones físicos](REFERENCIA_VIAJE_CON_SANTA.md).
Mientras tanto, el PR sigue en borrador: exportar no congela la lista y no se certifica que esté lista para el sorteo.

## Cambios de código

- `envios.aprobar` toma la campaña guardada en el envío y bloquea las filas en el orden campaña → cuenta → envío.
  Rechazar bloquea cuenta → envío, compatible con la baja de una tarjeta.
- `compras.registrar_envio` recibe un envío leído por el servidor y exige el rol `VALIDADOR`. El código de tarjeta,
  la clave idempotente, la foto, la campaña y el día del envío se obtienen del registro, no del formulario.
- `compras.registrar` conserva el contrato de compras nuevas: requiere sorteo activo y mantiene las validaciones
  de la caja y de recepción. No acepta seleccionar una campaña cerrada ni un envío mediante la API de compras nuevas.
- El núcleo compartido vuelve a validar fechas, estado, mínimo y cuenta con las filas bloqueadas. Una tarjeta
  bloqueada no puede sumar. Se conservan `Decimal`, la transacción, los límites de intentos y los permisos existentes.
- La misma aprobación no crea otra compra ni otros tickets. Una clave que ya identifica una compra de otra campaña
  o cuenta devuelve un error genérico; no vincula esa compra al envío.
- Aprobar sigue encolando los pases de Wallet y enviando el correo con los tickets de la campaña original.
  Si hay otro sorteo activo, su progreso continúa separado y empieza en cero para esa cuenta.

## Verificación

`backend/sorteo/tests/test_envios.py` cubre el cierre real del trabajador, campañas con períodos solapados,
fecha de factura válida solo para la campaña original, corrección de fecha fuera de ese período, envío tardío,
pausa, intento de eludir el cierre por la API de compras nuevas, reintento idempotente, cuenta bloqueada y colisión
de clave con una compra de otra campaña. Las pruebas previas de permisos y aislamiento siguen vigentes.

`e2e/tests/facturas-cliente.spec.ts` conserva el flujo normal y añade: subir factura → cerrar campaña → lanzar otra
con otra regla → aprobar en recepción → ver el envío aprobado y el progreso del sorteo nuevo en cero.

Validación local del 2026-12-09:

- Backend completo: **770 pruebas, 769 aprobadas y 1 omitida** porque requiere PostgreSQL con bloqueo de filas.
- Navegador: **41/41 e2e aprobadas**, incluidos el flujo normal y el cambio entre campañas.
- `python manage.py makemigrations --check --dry-run`: **No changes detected**.
- `python manage.py check`: sin incidencias.

La propuesta local de corte, todavía sin publicar, pasó después **775 pruebas de backend: 774 aprobadas y una
omitida**. Incluye cinco regresiones de fecha, zona horaria, ausencia de fecha y reintentos. En los ocho e2e
afectados pasaron siete inicialmente; recepción falló por un selector que coincidía con dos nombres del
historial. Se limitó el selector al formulario de la factura y esa prueba pasó al repetirla con el historial
existente. No se repitió la suite completa de 41 casos para este último ajuste.

La prueba con teléfonos físicos y la de concurrencia con PostgreSQL real siguen pendientes; la prueba omitida
en SQLite no las certifica. No se usó Docker ni se modificó el VPS.

## Alcance para desplegar

Esta corrección no añade campos, migraciones, dependencias ni variables de entorno. El PR completo conserva
la migración `sorteo.0016_pasewallet_version_cambios` de la corrección anterior de Wallet.

No se modificaron datos del VPS ni se trasladan automáticamente compras aprobadas por una versión anterior.
Si existiera un caso histórico mal asociado, necesita revisión auditada antes de cambiar sus tickets o saldos.
El despliegue sigue requiriendo revisión humana, versión etiquetada y respaldo según `docs/FLUJO_DE_TRABAJO.md`.
