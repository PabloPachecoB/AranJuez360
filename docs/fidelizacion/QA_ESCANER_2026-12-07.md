# QA del escáner y la aprobación de compras · 7 de diciembre de 2026

Pruebas de la tarea «Crear el escáner y la aprobación en la web de negocios» (issue #45) hechas por Brenda.
Rama probada: `integracion-equipo` (commit `d3f20d1`), en local, con la campaña «Sorteo QA (prueba local)» en curso.
Reglas que se tomaron como referencia: [`FIDELIZACION_EQUIPO.md`](../FIDELIZACION_EQUIPO.md).

## Resumen

| Qué | Resultado |
|---|---|
| `manage.py test sorteo` | 320 pruebas OK |
| `makemigrations --check` | Sin cambios |
| `npm run build` (web) | OK |
| Flujo completo (cliente, negocio, aprobar, ver puntos) | OK: Bs 150 + Bs 80 = 1 punto y Bs 30 de sobrante |
| Casos de error en el escáner | OK: todos se rechazan con un mensaje claro |
| Aislamiento entre locales y roles | OK |
| Devolución y baja de tarjeta | OK |
| Hallazgos | 2 de gravedad media, 3 bajas, 1 cosmético, 2 preguntas de diseño |

## Hallazgos

Gravedad: **Media** = se puede saltar una regla del negocio. **Baja** = mejora o caso poco probable. **Cosmético** = solo texto.

| ID | Gravedad | Dónde | Qué pasa | Cómo repetirlo | Propuesta |
|---|---|---|---|---|---|
| QA-01 | Media | `backend/sorteo/serializers.py:119` | La foto del ticket es **opcional en la API** (`required=False`). La pantalla la exige, pero una petición directa registra la compra sin evidencia. | `CompraSerializer(data={codigo, comprobante, monto, clave}).is_valid()` da `True`. | Hacer la foto obligatoria en el servidor (el flujo del documento incluye la evidencia) y agregar una prueba. |
| QA-02 | Media | `backend/sorteo/compras.py:28-30` | El comprobante no se normaliza del todo: `B-001`, `B–001` (guion largo), `ｂ-００１` (ancho completo) y `B` + espacio de ancho cero + `-001` cuentan como tickets distintos. El mismo ticket se puede registrar dos veces en el mismo local. | `normalizar_comprobante("B​-001")` devuelve algo distinto de `B-001`. | Normalizar con `unicodedata.normalize("NFKC", ...)`, quitar caracteres de ancho cero y unificar guiones antes de comparar. |
| QA-03 | Baja | `backend/sorteo/compras.py:33-40` | `_monto` acepta formas raras que `Decimal` entiende: `1e5` (= Bs 100.000), `1E2`, `1_000`, `1e-2`, dígitos árabes (`١٥٠`) y de ancho completo (`１５０`), espacios y salto de línea (`150\n`), `+150`. La pantalla sí rechaza `1e5`; solo se cuela por la API. | `POST /api/v1/sorteo/negocio/compras/` con `monto=1e5` responde 201 y suma Bs 100.000. | Aceptar solo con una expresión como `^\d{1,6}([.,]\d{1,2})?$` antes de convertir a `Decimal`. |
| QA-04 | Baja | `backend/sorteo/views.py:231` | El historial del local devuelve solo las **últimas 50 compras** (`[:50]`) y no hay paginación. Una compra más antigua no se puede devolver desde la pantalla. | Registrar más de 50 compras en un local: las primeras dejan de verse. | Paginar o agregar búsqueda por comprobante. |
| QA-05 | Baja | `web/src/fidelizacion/negocio/EscanearPage.tsx` (aviso de monto) | Con un monto mayor a Bs 100.000 (por ejemplo `100001`) la pantalla no avisa; solo lo frena el servidor al confirmar. | Escribir `100001` en «Monto de la compra». | Mostrar el aviso mientras se escribe, como ya se hace con `abc`, `0` o `10.999`. |
| QA-06 | Cosmético | `web/src/fidelizacion/negocio/EscanearPage.tsx:382` | El ejemplo del código dice `PA-XXXXXXX` (7 X), pero los códigos reales son `PA-` + 6 caracteres (`PA-KC73B3`). | Abrir «Escribir código». | Cambiar el ejemplo a `PA-XXXXXX`. |

## Preguntas de diseño (no son errores, pero hay que decidirlas)

1. **¿Un cajero puede devolver cualquier compra de su local?** Hoy `PuedeDevolverCompra` deja devolver a cualquier cajero del local, no solo al dueño. Si se quiere que solo el dueño o el admin devuelvan, hay que cambiar el permiso.
2. **¿Cuántos Bs vale un punto?** El sistema y el documento usan 200. En un audio del equipo se mencionó 300.
3. **¿Se debe poder registrar compras cuando no hay sorteo en curso?** Hoy el servidor las rechaza con «No hay un sorteo en curso: esta compra no suma puntos.» Confirmar que es lo que se quiere.
4. **¿El tope de Bs 100.000 por compra es el correcto?**

## Lo que funcionó bien

- Comprobante repetido en el mismo local: «El comprobante B-001 ya fue registrado en este local.» El mismo número en otro local sí se acepta.
- Doble clic con la misma clave: no suma dos veces.
- Monto `0`, negativo, texto, con más de 2 decimales o sobre el tope: se rechaza con mensaje claro.
- Foto de 300×200: «La foto es muy chica y el ticket no se leería…».
- Código de tarjeta inexistente o dada de baja: «Esta tarjeta no es válida…».
- Un local no ve ni puede devolver las compras de otro (404). El rol CLIENTE recibe 403 y sin sesión, 401.
- La tarjeta suma compras de varios locales (Café y emprendimiento) en un solo total.
- Devolución con motivo (mínimo 5 letras): resta puntos; repetirla no duplica nada.
- Dar de baja la tarjeta: borra nombre, correo y celular, anula el código y la sesión, y deja las compras sin datos personales.

## No se pudo probar

- La cámara y el escaneo del QR (el navegador de pruebas la bloquea; se probó escribiendo el código).
- Google Wallet: en local faltan `GOOGLE_WALLET_ISSUER_ID`, `GOOGLE_WALLET_KEY_PATH` y `GOOGLE_WALLET_LOGO_URL`, y el botón responde 503 («Google Wallet aún no está disponible»). Falta probar en un entorno con credenciales y un Android real: que el pase se cree y que el banner de progreso se actualice tras una compra.
- Apple Wallet (marcado «pronto» en la tarjeta).
- El celular real como cliente (la red del router no lo dejó llegar a la PC).
- Concurrencia real (varias cajas aprobando a la vez).
- El panel del cajero y de otro local en pantalla (se probaron por API).

## Nota para quien pruebe en el celular

Si abres la web desde el celular por la IP de la PC, el backend responde «Algo salió mal» mientras esa IP no esté en `ALLOWED_HOSTS`. Para probar, arranca el backend con la variable de entorno, sin tocar archivos:

```powershell
$env:ALLOWED_HOSTS = "localhost,127.0.0.1,<IP-de-tu-PC>"
.venv\Scripts\python.exe manage.py runserver 0.0.0.0:8001
```

Los datos de prueba (tarjetas, compras, la campaña «Sorteo QA») son de la base local y no afectan a producción.
