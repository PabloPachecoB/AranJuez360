# Datos de la vista administrativa

## Fuente

`proveedor.ts` lee el API real del sorteo (solo rol ADMIN), armado en `backend/sorteo/ranking.py`:

- `GET /api/v1/sorteo/admin/participantes/?campania=&q=&pagina=` — ranking de una campaña (por defecto la que está en
  curso; si no hay, la última lanzada), 10 por página, con resumen de toda la campaña.
- `GET /api/v1/sorteo/admin/participantes/<id>/?campania=` — ficha con todas sus compras (también las devueltas).
- `GET /api/v1/sorteo/admin/participantes/<id>/pdf/?campania=` — historial en PDF con las fotos (queda auditado).
- `GET /api/v1/sorteo/compras/<id>/foto/` — foto del ticket (carpeta privada; se baja con la sesión y se muestra como blob).

El ranking se vuelve a pedir cada 10 s mientras la pestaña está a la vista. Ya no hay datos de ejemplo: si el API falla, la pantalla lo dice (no muestra datos ficticios).

## Ranking y ganador

Gana quien tiene más puntos. Con los mismos puntos, quien compró más; con el mismo monto, quien llegó primero
(su última compra aprobada es la más antigua). Solo cuentan las compras aprobadas de esa campaña. El puesto que se ve
al buscar es el real de toda la campaña. El ganador es oficial cuando el sorteo está cerrado.

## Historial y comprobante

El historial filtra en el navegador las compras de la ficha (local, fechas y estado) con parámetros `historial*`,
separados de la búsqueda del ranking. La lectura automática del ticket (OCR) todavía no existe: se muestra «pendiente».
