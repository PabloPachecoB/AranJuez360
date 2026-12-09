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

### Corte de emisión de tickets y horarios

Alan señaló que faltaba impedir en el servidor las aprobaciones posteriores al sorteo. Después, el responsable
pidió que administración pudiera definir las franjas diarias y el corte. El PR incorpora ambos controles:
ver [Horarios de validación](HORARIOS_VALIDACION.md). El corte combina `fecha_sorteo` con una hora configurable
en America/La_Paz; se comprueba con la campaña bloqueada. Los reintentos no emiten tickets nuevos.

Los PDF describen sorteo el **6 de enero de 2027 a las 19:00**. Administración debe configurar el corte que
corresponda: el valor inicial de las campañas es 00:00 y no se presenta como una hora extraída de las bases.
La excepción de una campaña CERRADA permite revisar pendientes únicamente dentro del horario y antes del corte.
Sin fecha de sorteo no se aprueba un pendiente. Exportar antes del corte no congela la lista por sí solo.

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

- Backend completo tras añadir horarios: **787 pruebas, 786 aprobadas y 1 omitida** porque requiere PostgreSQL con bloqueo de filas.
- Navegador: **42/42 e2e aprobadas**, incluidos el flujo normal, el cambio entre campañas y los horarios.
- `python manage.py makemigrations --check --dry-run`: **No changes detected**.
- `python manage.py check`: sin incidencias.

Incluye cinco regresiones del corte y doce de horarios, permisos y disponibilidad de la tarjeta. La prueba
de horarios se repitió y pasó después de ajustar el desplazamiento del diálogo en móvil. Se comprobó
visualmente en 1280×720 y 390×844. `npm run build` pasó; mantiene el aviso de tamaño de paquetes de Vite.

La prueba con teléfonos físicos y la de concurrencia con PostgreSQL real siguen pendientes; la prueba omitida
en SQLite no las certifica. No se usó Docker ni se modificó el VPS.

## Alcance para desplegar

La corrección original de campaña no añade campos. El PR completo incluye la migración
`sorteo.0016_pasewallet_version_cambios` y ahora `sorteo.0017_horarios_validacion` para las franjas y el corte.
No se añaden dependencias ni variables de entorno.

No se modificaron datos del VPS ni se trasladan automáticamente compras aprobadas por una versión anterior.
Si existiera un caso histórico mal asociado, necesita revisión auditada antes de cambiar sus tickets o saldos.
El despliegue sigue requiriendo revisión humana, versión etiquetada y respaldo según `docs/FLUJO_DE_TRABAJO.md`.
