import { expect, test, type Page } from '@playwright/test';
import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { CARPETA_CORREOS } from '../playwright.config';
import { iniciarSesion } from '../utilidades/login';
import { cedulaUnica, asegurarSorteo, crearTarjeta, enDias, marcarRevision } from '../utilidades/sorteo';

async function sinDesborde(page: Page) {
  const ancho = page.viewportSize()!.width;
  await expect.poll(() => page.evaluate(() => ({ ancho: window.innerWidth, documento: document.documentElement.scrollWidth,
    fuera: [...document.querySelectorAll('main *')].filter((el) => el.getBoundingClientRect().right > window.innerWidth + 1)
      .slice(0, 5).map((el) => `${el.tagName}.${el.className}`),
  }))).toMatchObject({ ancho, documento: ancho, fuera: [] });
}

test('alta del personal, registro del cliente, revisión, correo con PDF y seguimiento administrativo', async ({ page, browser }, testInfo) => {
  test.setTimeout(240_000);
  await asegurarSorteo(page);
  const errores: string[] = [];
  page.on('pageerror', (e) => errores.push(e.message));

  // El administrador crea una cuenta de recepción mediante la interfaz real.
  await page.goto('/equipo?tipo=validadores');
  await page.getByRole('button', { name: 'Agregar validador' }).click();
  const correo = `e2e.recepcion.${Date.now()}@ejemplo.com`;
  await page.getByLabel(/^Nombre/).fill('Rosa');
  await page.getByLabel(/^Apellido/).fill('Recepción');
  await page.getByLabel(/^Correo/).fill(correo);
  await page.getByLabel(/^Celular/).fill('71234567');
  await page.getByRole('button', { name: 'Crear', exact: true }).click();
  await expect(page.getByRole('row').filter({ hasText: correo })).toBeVisible();
  let temporal: string | undefined;
  await expect.poll(() => {
    for (const f of readdirSync(CARPETA_CORREOS)) {
      const texto = readFileSync(path.join(CARPETA_CORREOS, f), 'utf8');
      if (!texto.includes(`To: ${correo}`)) continue;
      temporal = texto.match(/temporal:\s*(\S+)/)?.[1];
      if (temporal) return true;
    }
    return false;
  }).toBe(true);

  const recepcion = await browser.newPage();
  recepcion.on('pageerror', (e) => errores.push(e.message));
  await iniciarSesion(recepcion, correo, temporal!);
  await expect(recepcion.getByRole('heading', { name: 'Crea tu contraseña' })).toBeVisible();
  await recepcion.getByLabel('Contraseña temporal (la del correo)').fill(temporal!);
  await recepcion.getByLabel('Nueva contraseña', { exact: true }).fill('PruebaSeguraCliente-2035');
  await recepcion.getByLabel('Repite la nueva contraseña').fill('PruebaSeguraCliente-2035');
  await recepcion.getByRole('button', { name: 'Guardar contraseña' }).click();
  await expect(recepcion.getByRole('tab', { name: /Subidas por clientes/ })).toBeVisible();

  const cliente = await browser.newPage();
  const cedula = cedulaUnica();
  const codigo = await crearTarjeta(cliente, cedula);
  await page.goto('/fidelizacion/cuentas');
  await page.getByRole('searchbox', { name: 'Buscar cliente' }).fill(codigo);
  await page.getByRole('button', { name: 'Buscar', exact: true }).click();
  const cuenta = page.getByRole('list', { name: 'Cuentas de fidelización' }).getByRole('listitem');
  await expect(cuenta).toHaveCount(1);
  await expect(cuenta).toContainText('Lucía Prueba Compras');
  await expect(cuenta).toContainText(cedula);
  await expect(cuenta).toContainText('Monto aprobadoBs 0');
  await page.setViewportSize({ width: 390, height: 844 });
  const menu = page.getByRole('complementary', { name: 'Navegación del panel administrativo' });
  await expect(menu).not.toBeVisible();
  await page.getByRole('button', { name: 'Abrir menú', exact: true }).click();
  await expect(menu).toBeVisible();
  await menu.getByRole('button', { name: 'Cerrar menú', exact: true }).click();
  await expect(menu).not.toBeVisible();
  await sinDesborde(page);
  await page.screenshot({ path: testInfo.outputPath('cuentas-mobile.png'), fullPage: true });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await sinDesborde(page);
  await page.screenshot({ path: testInfo.outputPath('cuentas-desktop.png'), fullPage: true });

  // El cliente solo envía: no se crean tickets antes de la aprobación.
  const subida = cliente.getByRole('region', { name: 'Sube tus facturas' });
  await subida.getByRole('button', { name: 'Subir', exact: true }).click();
  const numero = `FC${Date.now()}`;
  const cuf = `AB${Date.now().toString(16).toUpperCase().padStart(24, '0')}`; // un CUF real tiene más de 20 caracteres
  await subida.getByLabel(/Foto de la factura/).setInputFiles(path.join(__dirname, '..', 'fixtures', 'ticket.jpg'));
  await subida.getByLabel('NIT de la tienda (arriba, en la factura)').fill('987654321');
  await subida.getByLabel('Número de factura').fill(numero);
  await subida.getByLabel(/CUF de la factura/).fill(cuf);
  await subida.getByLabel('Fecha de la factura').fill(enDias(0));
  await subida.getByLabel('Monto total (Bs)').fill('600,75');
  await subida.getByRole('button', { name: 'Enviar factura' }).click();
  await expect(subida.getByText('Recepción la revisará', { exact: false })).toBeVisible();
  await expect(cliente.getByRole('list', { name: 'Tus números de ticket' })).toHaveCount(0);
  await expect(cliente.getByRole('button', { name: /Aprobar/ })).toHaveCount(0);
  await page.getByRole('button', { name: 'Actualizar', exact: true }).click();
  await expect(cuenta).toContainText('Facturas por revisar1');
  await cuenta.getByRole('link', { name: 'Ver ficha' }).click();
  const envios = page.getByRole('region', { name: 'Facturas enviadas por el cliente' });
  await expect(envios).toContainText(numero);
  await envios.getByRole('button', { name: `Ver foto de ${numero}` }).click();
  await expect(page.getByRole('img', { name: `Factura enviada ${numero}` })).toBeVisible();

  // Recepción revisa y confirma; el monto es el del cliente (si no coincide, se rechaza).
  await recepcion.setViewportSize({ width: 390, height: 844 });
  await recepcion.getByRole('tab', { name: /Subidas por clientes/ }).click();
  await recepcion.getByRole('button', { name: 'Actualizar', exact: true }).click();
  await recepcion.getByRole('button', { name: new RegExp(`Factura ${numero}`) }).click();
  await expect(recepcion.getByRole('img', { name: `Factura ${numero}` })).toBeVisible();
  await expect(recepcion.getByLabel(/Monto total \(Bs\)/)).toHaveValue('600,75');
  await expect(recepcion.getByLabel(/CUF de la factura/)).toHaveValue(cuf);
  await recepcion.getByRole('button', { name: 'Aprobar factura', exact: true }).click();
  await expect(recepcion.getByRole('region', { name: 'Confirmar aprobación de factura' })).toContainText('600,75');
  await marcarRevision(recepcion);
  await expect(recepcion.getByRole('button', { name: 'Confirmar aprobación', exact: true })).toHaveCSS('color', 'rgb(255, 255, 255)');
  await sinDesborde(recepcion);
  await recepcion.screenshot({ path: testInfo.outputPath('recepcion-confirmar-mobile.png'), fullPage: true });
  await recepcion.getByRole('button', { name: 'Confirmar aprobación', exact: true }).click();
  await expect(recepcion.getByText(/Aprobada\./)).toBeVisible();

  await cliente.reload();
  const tickets = cliente.getByRole('list', { name: 'Tus números de ticket' }).getByRole('listitem');
  await expect(tickets.first()).toHaveText(/^[A-Z]{1,3}-\d{6}$/);
  const ticket = (await tickets.first().textContent())!.trim();
  await expect.poll(() => readdirSync(CARPETA_CORREOS).some((f) => {
    const texto = readFileSync(path.join(CARPETA_CORREOS, f), 'utf8');
    return texto.includes(ticket) && texto.includes('Content-Type: application/pdf');
  })).toBe(true);
  await page.reload();
  await expect(page.getByRole('region', { name: 'Tickets vigentes' })).toContainText(ticket);
  await expect(envios).toContainText('Rosa Recepción');
  await expect(page.getByText('Bs 600,75', { exact: true }).first()).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('ficha-desktop.png'), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await sinDesborde(page);
  await page.screenshot({ path: testInfo.outputPath('ficha-mobile.png'), fullPage: true });
  await page.getByRole('link', { name: 'Volver a cuentas registradas' }).click();
  await expect(page.getByRole('searchbox', { name: 'Buscar cliente' })).toHaveValue(codigo);
  await expect(cuenta).toHaveCount(1);
  expect(errores).toEqual([]);
});
