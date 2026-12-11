# Cupones PDF y numeración por campaña

## Datos del cupón

El registro web solicita nombres, apellidos, cédula, fecha de nacimiento, correo y
celular. La cédula conserva su complemento; una fecha futura se rechaza. Los dos
campos nuevos son opcionales en la API para no romper clientes anteriores y se
borran al dar de baja la tarjeta. Su corrección en el admin técnico conserva las
restricciones y la auditoría de los otros datos personales.

El PDF se rellena desde `CuentaFidelizacion` y `TicketSorteo`, con el mismo número
en el cupón y en el talón. Los campos antiguos que aún no estén registrados se
indican como «Sin registrar»; no se inventan. Las campañas de Santa/Navidad usan
el arte proporcionado por el equipo; las demás tienen un cupón neutro.

Al aprobar una compra, los tickets nuevos se adjuntan al correo después de
confirmarse la transacción. El PDF se genera en memoria y solo se envía al correo
verificado de una cuenta activa; no existe un enlace público al documento. Una
cuenta verificada únicamente por celular no recibe identidad en un correo sin
verificar. Estos datos nuevos nunca se incluyen en Google ni Apple Wallet.

## Cómo se impiden números repetidos

- La numeración es única **dentro de cada campaña**, conforme a la decisión del
  responsable. Una nueva campaña puede comenzar nuevamente en 1; el PDF incluye
  tanto la campaña como el código del ticket para distinguirlas.
- La emisión abre una transacción y bloquea la fila de `Campania` con
  `select_for_update`. Lee de nuevo el contador, aunque el llamador tenga una
  instancia antigua, y reserva los números mientras conserva el bloqueo.
- La restricción de PostgreSQL `sorteo_ticket_numero_unico` impide insertar dos
  filas con la misma pareja `(campania, numero)`, incluso desde otro código.
- La clave idempotente de la compra hace que un doble envío devuelva la compra
  original y no emita tickets ni otro correo. NIT + número de factura también
  impiden acreditar dos veces un mismo comprobante.
- Anular una compra anula los tickets que sobren; el contador no retrocede y esos
  números no vuelven a usarse. Copiar o reenviar un PDF no crea participaciones.

Antes de mezclar tickets digitales con cupones físicos ya entregados hay que
registrar estos últimos y acordar el inicio del contador. Este cambio no importa
cupones ni modifica la numeración de una campaña en producción.

## Verificación y límites

Se prueba la aprobación simultánea con PostgreSQL real en contenedores aislados,
la restricción de duplicados, el uso de una instancia antigua, el reintento de la
misma compra y el reenvío del correo. El flujo de navegador comprueba registro,
aprobación y PDF adjunto.

El correo usa SMTP con un plazo de conexión de 12 segundos. Un fallo de correo no
anula ni vuelve a emitir tickets, y el cliente conserva sus números en la tarjeta
web. El envío actual sigue siendo posterior al commit en el proceso web: no hay
cola durable ni reintento automático de SMTP. Cada PDF agrupa hasta 50 tickets.

## Lista oficial para el sorteo final (fase 3)

El sorteo del 1.º y 2.º lugar (y suplentes) se hace **en otro sistema**: este solo entrega la lista.

- Panel → Participantes → «Tickets para el sorteo (CSV)». API: `GET /api/v1/sorteo/admin/exportar/tickets/?campania=<id>`,
  solo rol ADMIN.
- Solo con la campaña **CERRADA** (409 si está activa o en pausa), para que la lista no cambie después.
- Y **después de la hora de corte de revisión** del día del sorteo (`fecha_sorteo` + `hora_cierre_validacion`):
  cerrada, recepción todavía puede aprobar envíos pendientes hasta esa hora. Antes responde 409
  `revision_en_curso` con la fecha y la hora. Sin fecha de sorteo no hay revisión posible y se exporta al cerrar.
- Entran los tickets **VÁLIDOS** de cuentas **ACTIVAS**, ordenados por número. Quedan fuera los anulados por
  devolución, las cuentas bloqueadas y las dadas de baja.
- Columnas: Ticket (`N-000001`), Número, Nombres, Apellidos, Cédula («Sin registrar» si falta), Celular, Emitido.
  Formato del resto de exportaciones: `;`, BOM UTF-8 y celdas que empiezan con `= + - @` neutralizadas con `'`.
  Si el otro sistema pide otras columnas o formato, se ajusta `exportar.tickets_csv`.
- Cada descarga queda en el historial de la campaña (`TICKETS_CSV`) con quién, cuántos tickets y la **huella
  SHA-256** del archivo; la misma huella va en la cabecera `X-Huella-SHA256` y el panel la muestra para el acta.
  Dos descargas de la misma campaña cerrada dan la misma huella.
- A diferencia del ranking y las compras, lleva cédula y celular completos: compartirla solo con quien sortea.

## Completar cédula y fecha de nacimiento

Desde el 10/12/2026 el registro **exige** cédula y fecha de nacimiento también en el API (400 si faltan).
Para las tarjetas creadas antes (su cupón dice «Sin registrar»):

- **Titular**: «Mi tarjeta» muestra «Completa tus datos del cupón» cuando `faltan_datos_cupon` no está vacío.
  `POST /sorteo/mi-tarjeta/datos-cupon/` solo completa lo que falta; un dato ya registrado responde 409
  (`datos_cupon_registrados`) y se corrige en recepción.
- **Recepción** (rol VALIDADOR): al escanear la tarjeta, `resolver/` indica qué falta (no los valores) y el
  escáner muestra el formulario. `POST /sorteo/recepcion/datos-cupon/` con el código de la tarjeta; puede corregir.
  Comparte el límite de consultas de `resolver/`.
- **Admin**: Cuentas → «Completar/Corregir datos del cupón». `POST /sorteo/admin/cuentas/<id>/datos-cupon/`.
- Cada cambio queda como `DATOS_CORREGIDOS` con quién y qué campo, sin los valores. Una tarjeta dada de baja no se
  completa.
- **Edad mínima por campaña** (`Campania.edad_minima`, 18 por defecto, 0 = sin límite; regla fija al lanzar):
  - registro y completar datos: se rechaza a quien no tiene la edad de la campaña **en curso** (hoy, en Bolivia;
    nacidos un 29/02 cumplen el 01/03). Sin campaña en curso no se rechaza por edad;
  - subir y **aprobar** una factura: si no tiene la edad de esa campaña → 409 `edad_minima`; sin fecha de
    nacimiento → 409 `falta_fecha_nacimiento` (recepción la completa ahí mismo). Ninguno suma ni crea tickets;
  - lista oficial de tickets: quedan fuera quienes no cumplen la edad **al día del sorteo** o no tienen fecha.
  - `crear_campania_sorteo --edad-minima N` y el API del panel (`edad_minima`) la configuran en el borrador.
  - **Aviso de quién queda fuera:** `GET admin/exportar/tickets/fuera/?campania=` (solo admin) cuenta los tickets
    válidos que la lista dejaría fuera: sin fecha de nacimiento y de menores, y de cuántas personas. El panel lo
    muestra junto al botón de exportar (esas personas ya recibieron su PDF: recepción completa la fecha antes del
    corte) y el evento de la exportación también lo anota.
- **Datos congelados tras el corte:** con la última campaña cerrada y pasada su hora de corte, la lista oficial ya
  no cambia. Para quien tiene tickets en ella, el titular y recepción ya no completan ni corrigen (409
  `datos_cupon_congelados`). Solo el admin corrige, y la auditoría anota el valor previo **enmascarado** (últimos
  3 dígitos de la cédula y año de nacimiento) para poder reconstruir sin guardar el dato completo. Al lanzar otra
  campaña se vuelve a la regla normal.
- Completar los datos no reenvía los PDF ya enviados: el próximo PDF sale con los datos nuevos.

## Ranking por tickets e integridad

- El ranking (`admin/participantes/`) y la ficha traen `tickets`: los tickets **VÁLIDOS guardados**, no los
  calculados. Si no coinciden con `puntos` (lo que corresponde por las compras aprobadas), el panel lo marca ⚠.
- Dashboard → «Sorteo: quién tiene más tickets»: los primeros del ranking con su cantidad, enlace a la ficha (donde
  están sus números N-000001…) y el resultado de la revisión.
- `GET /sorteo/admin/tickets/integridad/?campania=<id>` (solo ADMIN) y `python manage.py verificar_tickets
  [--campania ID]` (sale con código 1 si hay problemas). Revisa: números repetidos (la base ya los impide con
  `sorteo_ticket_numero_unico`), números fuera del contador `ultimo_ticket`, y cuentas cuyos tickets válidos no
  coinciden con `floor(compras aprobadas / Bs por ticket)`. Informa aparte los tickets válidos de cuentas
  bloqueadas o dadas de baja. Devuelve ids de cuenta, nunca datos personales.
- Recomendado: correr `verificar_tickets` antes de exportar la lista oficial del sorteo.
