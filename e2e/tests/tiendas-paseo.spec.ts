// Tiendas del Paseo: el admin carga NIT y sucursal; al revisar una factura, recepción ve si es de un local del
// Paseo (el CUF del QR trae NIT y sucursal) o de otra sucursal de la misma marca. Es un aviso, no bloquea.
import { expect, test } from '@playwright/test';
import { iniciarSesion, USUARIOS } from '../utilidades/login';
import { asegurarSorteo, crearTarjeta } from '../utilidades/sorteo';

function modulo11(cadena: string) {
  let suma = 0;
  let peso = 2;
  for (const d of [...cadena].reverse()) {
    suma += peso * Number(d);
    peso = peso < 9 ? peso + 1 : 2;
  }
  const resto = suma % 11;
  return resto === 10 ? '1' : resto === 11 ? '0' : String(resto);
}

/** CUF como lo arma el SIN (NIT, fecha, sucursal, …, número, punto de venta, verificador) + control inventado. */
function armarCuf(nit: string, sucursal: number, numero: string) {
  const cuerpo = nit.padStart(13, '0') + '20261210091432123' + String(sucursal).padStart(4, '0') + '111' + '01'
    + numero.padStart(10, '0') + '0000';
  return BigInt(cuerpo + modulo11(cuerpo)).toString(16).toUpperCase() + 'A1B2C3D4E5F6';
}

test('el admin carga una tienda y recepción ve si la factura es de esa sucursal del Paseo', async ({ page, browser }) => {
  test.setTimeout(120_000);
  await asegurarSorteo(page);
  // NIT nuevo en cada corrida: la base e2e se reutiliza.
  const nit = `7${String(Date.now()).slice(-8)}`;
  const nombre = `Tienda E2E ${nit.slice(-4)}`;

  await page.goto('/tiendas-paseo');
  await expect(page.getByRole('heading', { name: 'Tiendas del Paseo' })).toBeVisible();
  const alta = page.getByRole('form', { name: 'Agregar tienda' });
  await alta.getByLabel('Nombre de la tienda').fill(nombre);
  await alta.getByLabel('NIT').fill(nit);
  await alta.getByLabel('Sucursal (opcional)').fill('35');
  await alta.getByRole('button', { name: 'Agregar' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'agregada' })).toHaveText(`${nombre} agregada.`);
  await expect(page.getByRole('table', { name: 'Tiendas del Paseo' }).getByRole('row', { name: new RegExp(nombre) })).toContainText('35');

  const cliente = await browser.newPage();
  const codigo = await crearTarjeta(cliente);
  const recepcion = await browser.newPage();
  await iniciarSesion(recepcion, USUARIOS.recepcion);

  for (const [sucursal, esperado] of [[35, `Tienda del Paseo: ${nombre} (sucursal 35).`], [12, `Es de ${nombre}, pero de la sucursal 12`]] as const) {
    const numero = String(Date.now()).slice(-6);
    await recepcion.getByRole('button', { name: 'Escribir código' }).first().click();
    await recepcion.getByLabel('Código del cliente').fill(codigo);
    await recepcion.getByRole('button', { name: 'Buscar cliente' }).click();
    await recepcion.getByLabel('NIT de quien emitió la factura').fill(nit);
    await recepcion.getByLabel('Número de factura').fill(numero);
    await recepcion.getByLabel(/CUF/).fill(armarCuf(nit, sucursal, numero));
    await recepcion.getByLabel('Fecha de la factura').fill(new Date().toLocaleDateString('en-CA'));
    await recepcion.getByLabel('Monto de la compra (Bs)').fill('300');
    await recepcion.getByRole('button', { name: 'Continuar' }).click();
    await expect(recepcion.getByRole('note', { name: 'Tienda de la factura' })).toContainText(esperado);
    await recepcion.getByRole('button', { name: 'Cancelar y empezar de nuevo' }).click();
  }
});
