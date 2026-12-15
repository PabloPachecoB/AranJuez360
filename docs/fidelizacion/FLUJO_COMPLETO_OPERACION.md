# Fidelización: registro, recepción y seguimiento

Trabajo del 2026-12-10 en `feature/fidelizacion-flujo-completo`, sobre el código de PDF del PR #74.
Este documento describe el cambio en revisión; no certifica su despliegue en producción.

## Quién hace cada cosa

| Persona | Acceso | Qué puede hacer |
|---|---|---|
| Cliente de la tarjeta | `/tarjeta`, sesión propia tras verificar su contacto | Registrar sus datos, enviar una foto de factura, consultar estado, progreso y tickets. Nunca aprobar. |
| Recepción | Cuenta `VALIDADOR`, creada por ADMIN | Registrar facturas en mostrador; revisar la foto y corregir datos de las enviadas; aprobar o rechazar con motivo. |
| Administración | Cuenta `ADMIN` | Crear/desactivar recepción, consultar cuentas desde el alta, campañas, importes aprobados, envíos, evidencia privada, operador y tickets. No obtiene aprobación de facturas por consultar evidencia. |
| Caja del local | Cuenta `NEGOCIO`/`CAJERO` con empresa activa | Conserva su historial y permisos existentes. El registro del sorteo en caja depende de `SORTEO_REGISTRO_EN_CAJA`; no se habilita en producción con este cambio. |
| Portería | Cuenta `PORTERO` | Sus funciones de visitas/eventos. No se convierte en validador de facturas. |

**Decisión confirmada por el responsable:** recepción puede registrar y aprobar. No se crea un rol
intermedio de registrador. Una cuenta de tarjeta es `CuentaFidelizacion`, independiente del usuario
de la app: buscarla en **Fidelización → Cuentas registradas**, no solo en Usuarios.

## Preparación del responsable

1. Revisar e integrar los PR, generar una versión etiquetada y publicar según
   [el flujo del equipo](../FLUJO_DE_TRABAJO.md). El PDF depende de la migración aditiva 0018.
2. Confirmar las bases y configurar/lanzar una campaña en **Campañas del sorteo**.
   No usar valores de demo ni cambiar las reglas de una campaña ya lanzada.
3. Ir a **Equipo del Paseo → Recepción del sorteo**, o pulsar **Gestionar recepción** en Cuentas registradas.
   Crear al personal con nombre y correo correctos. El acceso temporal se envía por el flujo existente.
4. El personal inicia sesión, verifica el código recibido y cambia su contraseña temporal.
   Puede desactivarse sin borrar la trazabilidad. Si el correo falla al crear o reenviar acceso,
   el servidor devuelve 503 sin detalles privados y revierte los cambios; no pierde la clave anterior.

No crear cuentas de personal a partir del formulario público de clientes ni compartir una cuenta entre operadores.
La entrega de SMTP de pruebas es local: comprobar el proveedor real con un destinatario autorizado tras publicar.

## Recorrido de una factura

1. El cliente registra identidad/contactos y verifica su contacto; conserva su código de tarjeta.
2. Envía foto, NIT, número, fecha y monto. El envío queda **Por revisar**: no suma dinero ni emite tickets.
3. Recepción abre **Subidas por clientes**, revisa la imagen y corrige los datos cuando corresponda.
4. **Aprobar factura** muestra un resumen. **Corregir datos** vuelve al formulario;
   **Confirmar aprobación** acredita una sola vez y emite los tickets persistidos correspondientes.
   La interfaz no permite aprobar mientras no haya cargado la foto.
5. Un rechazo exige motivo. Los estados se conservan en la tarjeta del cliente; los tickets nuevos
   se adjuntan como PDF al correo verificado después del commit. Un fallo de SMTP no emite otros tickets.
6. Administración busca por nombre, correo, celular, cédula o código. Ve cuentas sin compras, pendientes
   de verificar o bloqueadas; las bajas no se exponen en el directorio. Los importes y contadores se calculan
   para la campaña seleccionada. Los envíos pendientes/rechazados no se suman al monto aprobado.
7. **Ver ficha** muestra identidad, verificación de contactos, tickets vigentes, últimos 100 envíos,
   sus fotos privadas, historial de compras y quién aprobó. El historial PDF requiere compras.
   La navegación de regreso conserva los filtros del directorio.

El ranking conserva sus reglas previas: no se confunde con el directorio de todas las cuentas ni se modifica
la elección de ganadores como parte de este cambio. No mezclar tickets de sorteo y cupones de canje de Paseo Points.

## Revisión de cada factura en recepción (pasos para el personal)

El QR de la factura solo trae los datos de la tienda (NIT, número, CUF): **no dice a nombre de quién está
ni en qué local se compró**. Eso lo verifica la persona de recepción, mirando la factura (o su foto) y el sistema.
Antes de **Confirmar aprobación** hay que marcar tres casillas; sin ellas el botón no se activa
(mostrador y **Subidas por clientes**) y el servidor rechaza la aprobación (`factura_revisada`).

1. **Fecha.** La fecha impresa en la factura está dentro de la campaña.
2. **Tienda del Paseo.** La factura la emitió un local del Paseo Aranjuez: nombre de la tienda y dirección
   (sucursal) impresos en la factura. Una factura de la misma marca en otro lugar no vale.
   Ayuda automática: si el admin cargó la lista **Tiendas del Paseo** (menú del panel: NIT y sucursal de cada
   local), recepción ve en verde «Tienda del Paseo: …» o un aviso «Este NIT no está en la lista» / «Es de …, pero
   de la sucursal N». El NIT y la sucursal salen del QR (el CUF de las facturas electrónicas trae la sucursal).
   Es solo un aviso: decide recepción. En esa misma pantalla, el admin ve los NIT de facturas ya aprobadas que
   no están en la lista, para completarla rápido.
3. **Apellido.** El nombre de la factura («Nombre/Razón social») tiene el mismo apellido que la cuenta del cliente.
   Recepción ve los **apellidos completos** de la cuenta junto a la factura (la caja de un local sigue viendo
   solo «María G. P.»). Las facturas **sin nombre** («S/N», CI 0, 99001, 99002 o en blanco) no participan.

Si algo no coincide, **recepción aplica su política** y se lo explica al cliente; el sistema no decide por ella.
Para rechazar una factura subida hay motivos listos: «La factura no es de un local del Paseo»,
«La factura no está a tu nombre (el apellido no coincide)» y «La factura no tiene nombre (S/N)».

La misma factura nunca suma dos veces, aunque la traiga otra persona (se bloquea por CUF y por NIT + número).

## Diseño y comportamiento

- Se conserva la paleta y tipografía del producto: índigo para acción, superficies claras para los datos
  y estados con texto explícito. Las acciones de registrar, revisar y aprobar se presentan por separado.
- Filtros adaptados a móvil, controles táctiles, menú lateral oculto cuando está cerrado e iconos SVG locales
  en administración para evitar palabras técnicas si una fuente externa no carga.
- Confirmación de aprobación con cliente, comprobante y monto. Se conserva la opción de corregir antes de acreditar.
- Los importes administrativos conservan los centavos; no se redondean a bolivianos enteros para mostrarlos.
- Ninguna pantalla conectada a datos reales de este flujo debe anunciar «Datos de ejemplo».

Capturas del flujo con **datos ficticios de pruebas**; no son cuentas ni facturas reales:

- [Cuentas registradas en móvil](capturas/cuentas-mobile.png).
- [Confirmación de recepción en móvil](capturas/recepcion-confirmar-mobile.png).
- [Ficha administrativa en escritorio](capturas/ficha-desktop.png).

## Ubicación y comprobación

- API de cuentas paginada: `GET /api/v1/sorteo/admin/cuentas/?q=&estado=&campania=&pagina=`;
  `backend/sorteo/cuentas_admin.py`. Solo ADMIN, respuestas sin caché. Las subconsultas de compras,
  tickets y pendientes son independientes para no multiplicar el monto al unir varias filas.
- Gestión de recepción: `web/src/paseo360/pages/Equipo.jsx`, API existente `/api/v1/admin/validadores/`.
- Ficha: `backend/sorteo/ranking.py` y `web/src/fidelizacion/administracion/`.
  La evidencia de envíos permite lectura a ADMIN/VALIDADOR; aprobar/rechazar sigue reservado a VALIDADORES.
- Pruebas: `test_cuentas_admin.py`, `usuarios/test_validadores_admin.py`, `test_envios.py`, `test_ranking.py`
  y `e2e/tests/fidelizacion-completa.spec.ts`. Esta última recorre alta del personal, correo local,
  cambio de contraseña, registro de cliente, envío, corrección, confirmación, tickets, PDF y ficha.
  Genera capturas de móvil y escritorio y comprueba desbordes, menú y contraste del botón de aprobación.

Antes del PR ejecutar los controles de AGENTS.md. Registrar resultados exactos en el PR y no inferir de
una captura, de correos locales ni de una compilación que producción o un teléfono físico estén verificados.

## Pendientes que este cambio no resuelve

El [relevo del equipo](../RELEVO_EQUIPO_2026-12-10.md) mantiene el estado histórico y los límites:
incorporación de CUF para reforzar duplicados, pase antiguo sin cuenta en la base actual, campaña real
por confirmar/configurar, certificados y prueba de Apple Wallet, y cola durable con reintentos de correo.
Conservar los controles existentes de NIT/comprobante e idempotencia mientras se incorpora CUF.
Este cambio no activa campañas, no modifica saldos ni envía credenciales reales por sí solo.
