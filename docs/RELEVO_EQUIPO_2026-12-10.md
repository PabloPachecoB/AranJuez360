# Relevo del equipo: Wallet, cupones PDF y facturas

Fecha de corte: **2026-12-10**. Para personas y agentes de IA que continúen el trabajo.
Continuación en `feature/fidelizacion-flujo-completo`: [recorrido de operación, permisos y diseño](fidelizacion/FLUJO_COMPLETO_OPERACION.md).
Incluye gestión web de recepción y directorio de cuentas desde el alta; no confundir esta rama con producción.
Leer junto con [AGENTS.md](../AGENTS.md), el [flujo de trabajo](FLUJO_DE_TRABAJO.md)
y las [reglas del negocio](FIDELIZACION_EQUIPO.md). Este relevo actualiza el estado;
no sustituye las reglas de seguridad ni autoriza nuevos cambios en producción.

## Estado comprobado en esta sesión

| Área | Estado y límite |
|---|---|
| Producción | Última versión comprobada: `v2026.12.10`, commit `2f366c7d5d5e831fe036db874bf17cde24fd875a`. Sitio `https://paseoaranjuez360.tech/`, backend saludable, PostgreSQL compartido por backend y worker Wallet. |
| Wallet | Publicados el progreso monetario hacia el siguiente ticket y el recordatorio del mínimo por factura. Los importes proceden de la campaña; la barra se conserva. Esto no certifica la actualización de todos los pases antiguos. |
| PDF con datos reales | Implementado y probado en [PR #74](https://github.com/PabloPachecoB/AranJuez360/pull/74), rama `feature/tickets-pdf-datos-reales`. Al corte, abierto hacia `integracion-equipo`, sin merge ni despliegue. Código verificado: `c2d6f2c7eadab5c25db909cbc6892bb0959b0f87`. |
| Correos de ejemplo | Se enviaron simulaciones autorizadas. No crearon compras, saldo ni tickets reales. Un ejemplo recibido no demuestra que el PDF automático esté publicado. |
| Acceso administrativo | Solicitud atendida mediante el flujo existente de contraseña temporal y cambio obligatorio. No compartir destinatarios ni credenciales en Git. |
| Campaña y cuentas en producción | En la última inspección no había campaña ni cuentas/compras/tickets/pases registrados en la base actual. No activar una campaña ni inventar historial para compensarlo. |
| Pase antiguo comunicado por el usuario | Existe en Google, pero no tiene cuenta e historial correspondientes en la base actual ni en los respaldos inspeccionados. El worker no puede actualizarlo desde esa base. |
| Apple Wallet | Hay implementación en código; faltan configuración y verificación en un iPhone real. No declarar compatibilidad verificada en dispositivo. |
| CUF de factura | Propuesta pendiente: no hay campo ni migración ni flujo completo de CUF implementados en este PR. |

El despliegue se realiza en el servidor de producción mediante Compose. La dirección y la ruta de trabajo se consultan en el inventario privado del equipo. Hay referencias históricas a otro servidor: comprobar identidad,
versión y volúmenes antes de cualquier operación autorizada; no desplegar por copiar una IP antigua.
Estos datos son una fotografía de la sesión, no un monitor en tiempo real.

## Decisiones que deben conservarse

- Recoger **cédula y fecha de nacimiento** en el registro para completar el cupón real.
  Los registros antiguos sin esos datos muestran «Sin registrar»; no se rellenan con datos ficticios.
- Numeración de tickets **única dentro de cada campaña**. Otra campaña puede empezar de nuevo en 1.
  Identificar siempre campaña y número; no reutilizar números anulados ni crear tickets al reenviar un PDF.
- Conservar la barra de dinero acumulado y cuánto falta para el siguiente ticket, también en Wallet.
  Mostrar el mínimo por factura según configuración, sin fijarlo en el diseño ni cambiar sus reglas.
- La referencia facilitada de Viaje con Santa usa Bs 300 acumulados por cupón y mínimo Bs 50 por factura
  (inclusive). Bs 500 apareció como ejemplo, no como autorización para cambiar una campaña.
  Confirmar bases definitivas, fechas y valores antes de configurar producción.
- Solo compras **aprobadas** generan saldo y tickets; subir una foto no equivale a aprobarla.
- El PDF usa datos reales de la cuenta y tickets persistidos. El pase Wallet conserva la privacidad:
  sin cédula, fecha de nacimiento, correo, celular ni detalle del comercio.
- El arte navideño proviene del modelo suministrado por el equipo. Consultar la
  [referencia de campaña](fidelizacion/REFERENCIA_VIAJE_CON_SANTA.md); no convertirla en bases oficiales
  nuevas ni imponer edad, fechas o premios sin validación del responsable.

## Qué incluye PR #74 y cómo revisarlo

Detalle funcional y límites en [Cupones PDF y numeración](fidelizacion/CUPONES_PDF_Y_NUMERACION.md).

- Identidad: `backend/sorteo/identidad.py`, modelos/serializadores/servicios/admin y migración aditiva
  `backend/sorteo/migrations/0018_datos_identidad_cupon.py`; registro en
  `web/src/fidelizacion/pages/RegistroPage.tsx`. API compatible con clientes antiguos que omitan campos.
  La baja elimina estos datos y el admin conserva las restricciones/auditoría de datos personales.
- PDF: `backend/sorteo/tickets_pdf.py`, arte en `backend/sorteo/recursos/`.
  Generación en memoria, mismo código en cupón y talón, sin URL pública ni archivo con nombre del cliente.
  Solo acepta tickets guardados, vigentes y de la cuenta/campaña correctas; hasta 50 tickets por PDF.
- Emisión y correo: `backend/sorteo/tickets.py`. Bloqueo y recarga de campaña para reservar numeración;
  unicidad en base por `(campania, numero)`. Correo después del commit, solo a cuenta activa con correo
  verificado. Reenviar un adjunto no modifica tickets. Error SMTP no revierte ni duplica participaciones.
- **Límite pendiente:** SMTP sigue ejecutándose después del commit dentro del proceso web,
  con plazo de 12 segundos. No hay cola durable ni reintento automático de entrega.

Evidencia del código indicado, no de una versión futura ni de producción:

| Validación | Resultado |
|---|---|
| Backend completo con SQLite de pruebas | 802 pruebas, OK, 1 omitida por requerir PostgreSQL. |
| PostgreSQL real, entorno aislado sin datos/volúmenes de producción | 12 pruebas OK, ninguna omitida: concurrencia de tickets y casos de PDF. Recursos temporales eliminados. |
| Migraciones | `makemigrations --check --dry-run`: sin cambios pendientes de generar. |
| Web | `npm run build`: OK; aviso existente de tamaño de bundle. |
| Navegador | 2 E2E OK: `registro-identidad.spec.ts` y `recepcion-tickets.spec.ts`; registro móvil y PDF adjunto comprobados. No se ejecutó toda la suite E2E para este PR. |
| Dispositivos físicos | Sin validación completa de Android/iPhone reales para este cambio. |

Las pruebas específicas están en `backend/sorteo/tests/test_cupon_pdf.py`, `test_tickets.py`
y `test_pase.py`. Al integrar nuevos cambios, repetir los controles exigidos por AGENTS.md
con base de pruebas explícita; nunca ejecutar pruebas contra la base de producción.

## Pendientes por prioridad y criterio de terminado

### 1. Revisar, integrar y publicar el PDF real

Revisión humana del PR #74, integración, pruebas, PR de versión y etiqueta según el flujo del equipo.
El responsable de despliegue debe respaldar, aplicar la migración, publicar backend/web y comprobar salud,
registro, aprobación, numeración y entrega real autorizada. Terminado cuando la versión etiquetada esté
comprobada en producción y se registre qué dispositivos/correos se verificaron. No declarar publicado por hacer push.

### 2. Incorporar CUF para reforzar facturas duplicadas

Puntos de entrada: `backend/sorteo/models.py`, `serializers.py`, `compras.py` y el flujo de facturas enviadas;
`web/src/fidelizacion/negocio/facturaQr.ts`, `EscanearPage.tsx`, `components/SubirFactura.tsx` y tipos de API.

Hoy existe idempotencia por UUID de compra, unicidad de factura aprobada por empresa/comprobante y por
NIT/comprobante no vacío; las enviadas pendientes tienen control por NIT/comprobante. El lector QR extrae
NIT y número pero descarta CUF. No confundir estos controles existentes con un control CUF implementado.

- Guardar y transmitir el CUF normalizado desde QR hasta aprobación y base de datos, con migración compatible.
  Evaluar la interacción entre registros pendientes/aprobados y proteger también las carreras entre ambos flujos.
- El QR SIAT electrónico contiene `nit`, `cuf` y `numero`: ver [documentación oficial del QR](https://siatinfo.impuestos.gob.bo/index.php/facturacion-en-linea/algoritmos-utilizados/codigo-respuesta-rapida-qr)
  y [generación del CUF](https://siatinfo.impuestos.gob.bo/index.php/facturacion-en-linea/algoritmos-utilizados/generacion-cuf).
  No inventar una longitud fija sin contrastar el formato oficial.
- Mantener alternativa manual para facturas sin CUF y compatibilidad con clientes anteriores.
  No deduplicar por número de factura solo; no quitar los controles existentes sin revisar sus casos y migración.
- Validar protocolo y dominio de los QR SIAT reconocidos; el parser actual acepta URLs por sus parámetros.
  No seguir URLs arbitrarias ni considerar que leer CUF autentica la factura o verifica el monto.
- Terminado: un mismo CUF no acredita dos veces aunque cambien cliente/canal o campos editables;
  errores claros sin datos ajenos; pruebas de normalización, casos sin CUF, permisos, revisión humana,
  reintentos y aprobación simultánea con PostgreSQL. Build, migraciones y E2E del flujo completo en verde.

### 3. Preparar campaña e historial real

El responsable confirma bases, fechas, mínimo por factura, importe por ticket y compatibilidad con cupones físicos.
Registrar/importar lo ya emitido y conciliar numeración antes de combinar canales.
Terminado con configuración aprobada, contador conciliado y compra real autorizada que produzca el resultado esperado.

### 4. Resolver el pase antiguo y validar dispositivos

Recuperar el origen de la cuenta/historial o acordar una sustitución verificable con el titular.
No corregir el pase creando saldo ficticio ni cambiando solo su etiqueta. Terminado cuando la cuenta correcta
exista, el worker publique su estado real y el titular compruebe la Wallet. Para Apple, completar certificados
mediante el responsable y probar en iPhone; nunca guardar certificados o claves en Git.

### 5. Hacer durable el envío de correo

Diseñar trabajo en segundo plano con reintentos e idempotencia sobre tickets ya emitidos, plazo SMTP y estado
de entrega observable sin datos sensibles en logs. Terminado cuando una caída de SMTP/proceso no pierda
el envío ni vuelva a emitir tickets y haya pruebas de recuperación. No afirmar que ya existe esta cola.

## Instrucción para dar a otra IA

> Lee AGENTS.md, docs/RELEVO_EQUIPO_2026-12-10.md y las fuentes que enlaza. Comprueba rama, PR y
> código actuales antes de elegir un pendiente. Propón una tarea acotada con criterio de terminado y hazla
> en su rama feature con PR hacia integracion-equipo. Usa Decimal, transacciones, bloqueos e idempotencia;
> conserva permisos, privacidad, límites de intentos y validación de imágenes. No expongas secretos ni
> datos reales, no hagas merge sin revisión humana ni cambies producción. Informa qué implementaste,
> qué probaste y qué sigue pendiente. No confundas simulación, código probado y versión publicada.

Coordinar quién toma cada pendiente antes de editar los mismos modelos/migraciones. Esta guía no asigna
personas, no autoriza envíos adicionales a clientes y no modifica las reglas de AGENTS.md.
