# Referencia de los cupones físicos: Viaje con Santa

Revisado el 2026-12-09. Instrucción del responsable: digitalizar los cupones existentes y conservar la
mecánica del juego. Los documentos recibidos sirven como referencia; no autorizan a inventar condiciones.

## Fuentes recibidas

- `CUPONES VIAJE CON SANTA.pdf`: una página con cuatro cupones y sus talones desprendibles. Se revisaron
  el texto y el diseño. No contiene las bases completas.
- `Viaje%20con%20Santa.pdf`: tres páginas, titulado «Proyecto de desarrollo de promoción empresarial
  Paseo Aranjuez». Contiene las bases del proyecto. El nombre del archivo incluye literalmente `%20`.

Los PDF originales se conservan fuera del repositorio. Esta nota describe su contenido; no acredita que
el documento de proyecto sea la versión definitiva aprobada. Esa confirmación sigue pendiente.

## Lo que dicen los documentos

| Tema | Referencia recibida |
|---|---|
| Promoción | Viaje con Santa; auspicio de BOA |
| Período | 5 de diciembre de 2026 al 6 de enero de 2027 |
| Participantes | Personas mayores de 18 años |
| Facturas | Compras en establecimientos del Paseo; mínimo Bs 50 por factura, acumulables |
| Cupones | Un cupón por cada Bs 300 acumulados; otros Bs 300 generan otro cupón |
| Validación | Presentación y revisión de facturas en recepción del centro comercial |
| Participación física | Depositar el cupón en el ánfora de recepción |
| Sorteo | 6 de enero de 2027, a las 19:00, en Paseo Aranjuez, Cochabamba |
| Premios | Dos ganadores, uno por premio; cada premio es un pasaje de ida y vuelta para una persona, Cochabamba–Miami–Cochabamba |
| Emisión de pasajes | Hasta marzo de 2027; reserva, disponibilidad y condiciones según el documento |

Horarios de canje indicados: lunes a viernes 10:00–12:00 y 14:00–21:30; sábado 10:00–13:00 y
15:00–21:30; domingo 11:00–19:30. El horario general del miércoles llega más allá de la hora del sorteo:
el documento no fija por separado la hora de la última validación ni del cierre de la lista.

Cada cupón impreso tiene un número y campos de nombre y apellido, cédula de identidad, fecha de nacimiento
y teléfono. El talón desprendible repite el número y sirve como comprobante. La hoja recibida tiene los
espacios de numeración en blanco; no permite deducir el último número ya entregado.

## Equivalencia digital y diferencias pendientes

- El ticket numerado digital representa el cupón; la tarjeta del cliente permite consultar sus números.
  Wallet representa la tarjeta y su progreso: guardarla no debe generar participaciones adicionales.
- Recepción conserva la validación de la factura. Subir una foto desde la tarjeta no equivale a aprobarla.
- `Campania` ya permite configurar Bs 300 por ticket y Bs 50 de mínimo, y mantener separados los saldos por
  campaña. Sus valores predeterminados son otros: tener esos campos no demuestra que la campaña del VPS
  esté configurada con las bases recibidas. No se modificó su configuración.
- `CuentaFidelizacion` y el formulario web actual guardan nombres, apellidos, correo y celular. No tienen
  cédula ni fecha de nacimiento; el registro actual no verifica el requisito de edad de estas bases.
  Falta acordar e implementar esa equivalencia, con privacidad, validaciones, migración y pruebas.
- La sustitución del depósito en ánfora por la participación digital debe quedar descrita en las bases
  definitivas y en el comprobante al cliente. Estos PDF describen el mecanismo físico; no describen un
  sorteo automático ni una regla técnica para congelar la lista digital.
- Antes de mezclar cupones ya entregados con nuevos tickets digitales, acordar cómo registrar los físicos,
  conservar su numeración y evitar participaciones duplicadas. No se importaron ni renumeraron cupones.
- Tras recibir los PDF, el responsable pidió horarios configurables por el administrador. El PR #70 añade
  [franjas de validación y hora de corte](HORARIOS_VALIDACION.md), sin fijar 19:00 por código. El valor inicial
  conservador es 00:00; administración debe guardar el corte que corresponda antes de usarlo. Las franjas
  diarias y el corte final son independientes. Esto no acredita que las bases de proyecto sean definitivas.
- Las fechas 31 de diciembre y 5 de enero mencionadas en conversaciones anteriores no son las fechas
  de estas bases. Para esta referencia se conserva el 6 de enero, sin modificar campañas ya lanzadas.

## Alcance de esta revisión

Se leyeron ambos PDF y se contrastaron con `backend/sorteo/models.py`, el formulario
`web/src/fidelizacion/pages/RegistroPage.tsx` y el ajuste local de revisión de facturas del PR #70.
La comprobación fue sobre el código local; no certifica la configuración de producción.

No se cambió el juego, el registro de clientes, los premios ni la configuración del VPS a partir de estos
documentos. Las diferencias anteriores son trabajo pendiente, no funcionalidades terminadas.
