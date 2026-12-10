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
