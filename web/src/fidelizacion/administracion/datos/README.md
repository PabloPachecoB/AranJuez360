# Datos de la vista administrativa

## Fuente

`proveedor.ts` lee el API real del sorteo (solo rol ADMIN), armado en `backend/sorteo/ranking.py`:

- `GET /api/v1/sorteo/admin/participantes/?campania=&q=&pagina=` — ranking de una campaña (por defecto la que está en
  curso; si no hay, la última lanzada), 10 por página, con resumen de toda la campaña.
- `GET /api/v1/sorteo/admin/participantes/<id>/?campania=` — ficha con todas sus compras (también las devueltas).
- `GET /api/v1/sorteo/admin/participantes/<id>/pdf/?campania=` — historial en PDF con las fotos (queda auditado).
- `GET /api/v1/sorteo/compras/<id>/foto/` — foto del ticket (carpeta privada; se baja con la sesión y se muestra como blob).

El ranking se vuelve a pedir cada 10 s mientras la pestaña está a la vista. Ya no hay datos de ejemplo: si el API falla, la pantalla lo dice (no muestra datos ficticios).

## Lista de participantes (no elige ganador)

Es un sorteo: cada ticket es una oportunidad y el ganador sale **al azar** el día del sorteo, en otro sistema, con
la lista oficial de tickets que exporta la campaña cerrada. Esta lista solo ordena a los participantes por tickets
(con los mismos tickets, quien compró más; con el mismo monto, quien llegó primero). Solo cuentan las compras
aprobadas de esa campaña. El número que se ve al buscar es la posición real en toda la campaña; no decide quién gana.

## Historial y comprobante

El historial filtra en el navegador las compras de la ficha (local, fechas y estado) con parámetros `historial*`,
separados de la búsqueda del ranking. La lectura automática del ticket (OCR) todavía no existe: se muestra «pendiente».
