# Administración de Fidelización

Esta carpeta contiene exclusivamente la vista administrativa de Fidelización: ranking de participantes, ficha e historial de compras y visor de comprobantes. Las páginas públicas de registro y tarjeta permanecen en la raíz de `fidelizacion/`.

## Estructura

- `pages/`: pantallas que conectan rutas, estado de consulta y presentación.
- `components/`: secciones visuales reutilizables dentro del área administrativa, como ranking, filtros e historial.
- `datos/`: tipos, filtros del historial y proveedor de datos (API real del sorteo).

`datos/proveedor.ts` lee el API real del sorteo (ranking, ficha y foto del ticket); el servidor arma el ranking, la búsqueda y las páginas. Contrato y cómo se ordena la lista en [`datos/README.md`](datos/README.md).

La lista de participantes está en `/fidelizacion`. La ficha se abre en `/fidelizacion/participantes/:id` y el comprobante en `/fidelizacion/participantes/:id/compras/:compraId`.

La búsqueda se aplica con **Buscar** o Enter y conserva los filtros en la URL. Los filtros del historial usan parámetros separados para que regresar a la lista mantenga su consulta original.
