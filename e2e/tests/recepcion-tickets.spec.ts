// Campaña con tickets: recepción del Paseo valida facturas de cualquier local (NIT + número) y entrega
// tickets numerados. La misma factura no suma dos veces.
import { expect, test, type Page } from '@playwright/test';
import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { CARPETA_CORREOS } from '../playwright.config';
import { iniciarSesion, USUARIOS } from '../utilidades/login';
import { asegurarSorteo, crearTarjeta, marcarRevision } from '../utilidades/sorteo';

async function llenarFactura(page: Page, nit: string, numero: string, monto: string) {
  await page.getByLabel('NIT de quien emitió la factura').fill(nit);
  await page.getByLabel('Número de factura').fill(numero);
  await page.getByLabel('Fecha de la factura').fill(new Date().toLocaleDateString('en-CA'));
  await page.getByLabel('Monto de la compra (Bs)').fill(monto);
  await page.getByRole('button', { name: 'Continuar' }).click();
  await marcarRevision(page);
  await page.getByRole('button', { name: 'Confirmar aprobación' }).click();
}

test('recepción valida facturas de varios locales y el cliente recibe tickets numerados', async ({ page, browser }) => {
  test.setTimeout(120_000);
  await asegurarSorteo(page);

  const cliente = await browser.newPage();
  const codigo = await crearTarjeta(cliente);

  const recepcion = await browser.newPage();
  await iniciarSesion(recepcion, USUARIOS.recepcion);
  await expect(recepcion.getByRole('heading', { name: 'Sorteo Paseo · validar facturas' })).toBeVisible();

  await recepcion.getByRole('button', { name: 'Escribir código' }).first().click();
  await recepcion.getByLabel('Código del cliente').fill(codigo);
  await recepcion.getByRole('button', { name: 'Buscar cliente' }).click();
  // El historial puede contener otros clientes con el mismo nombre reducido.
  const formulario = recepcion.locator('form').filter({ has: recepcion.getByLabel('Monto de la compra (Bs)') });
  await expect(formulario.getByText('Lucía P. C.', { exact: true })).toBeVisible();
  await expect(recepcion.getByRole('button', { name: 'Escanear QR de la factura' })).toBeVisible();

  // Factura de un local: sin foto (en recepción es opcional).
  const sello = String(Date.now()).slice(-6);
  await llenarFactura(recepcion, '1020304025', `A${sello}`, '150');
  await expect(recepcion.getByText('Factura validada')).toBeVisible();

  // Otra factura de la misma persona, de otro local: completa tickets.
  await recepcion.getByRole('button', { name: /Otra factura de/ }).click();
  await llenarFactura(recepcion, '998877665', `B${sello}`, '450');
  await expect(recepcion.getByText(/tickets? nuevos?/i)).toBeVisible();
  await expect(recepcion.getByText(/[A-Z]{1,3}-\d{6}/).first()).toBeVisible();

  // La misma factura (mismo NIT y número) no suma dos veces.
  await recepcion.getByRole('button', { name: /Otra factura de/ }).click();
  await llenarFactura(recepcion, '1020304025', `A${sello}`, '150');
  await expect(recepcion.getByRole('alert')).toContainText('ya fue registrada');

  // El cliente ve sus números de ticket en su tarjeta.
  await cliente.reload();
  await expect(cliente.getByRole('list', { name: 'Tus números de ticket' }).getByRole('listitem').first())
    .toHaveText(/^[A-Z]{1,3}-\d{6}$/);
  const ticket = (await cliente.getByRole('list', { name: 'Tus números de ticket' }).getByRole('listitem').first().textContent())!.trim();
  await expect.poll(() => readdirSync(CARPETA_CORREOS).some((archivo) => {
    const mensaje = readFileSync(path.join(CARPETA_CORREOS, archivo), 'utf8');
    return mensaje.includes(ticket) && mensaje.includes('Content-Type: application/pdf');
  })).toBe(true);
});

test('atención en persona: recepción registra con el carnet, la encuentra por cédula e imprime tarjeta y tickets', async ({ page, browser }) => {
  test.setTimeout(120_000);
  await asegurarSorteo(page);
  // Cada corrida usa otro carnet (la base de e2e persiste entre corridas).
  const cedula = String(3000000 + (Date.now() % 6000000));

  const recepcion = await browser.newPage();
  await iniciarSesion(recepcion, USUARIOS.recepcion);
  // La impresión se cuenta en lugar de abrir el diálogo del navegador.
  await recepcion.evaluate(() => {
    (window as unknown as { impresiones: number }).impresiones = 0;
    window.print = () => { (window as unknown as { impresiones: number }).impresiones++; };
  });
  const impresiones = () => recepcion.evaluate(() => (window as unknown as { impresiones: number }).impresiones);

  await recepcion.getByRole('button', { name: 'No trae su tarjeta o no usa celular' }).click();
  await recepcion.getByRole('tab', { name: 'Registrar aquí' }).click();
  await recepcion.getByLabel('Nombres').fill('Rosa');
  await recepcion.getByLabel('Apellidos').fill('Quispe Mamani');
  await recepcion.getByLabel('Cédula de identidad').fill(cedula);
  await recepcion.getByLabel('Fecha de nacimiento').fill('1954-03-02');
  // Sin los términos explicados y firmados no se registra.
  await recepcion.getByRole('button', { name: 'Registrar y seguir con la factura' }).click();
  await expect(recepcion.getByRole('alert')).toContainText('Explícale los términos');
  await recepcion.getByLabel(/Le expliqué los términos/).check();
  await recepcion.getByLabel(/Firmó el papel/).check();
  await recepcion.getByRole('button', { name: 'Registrar y seguir con la factura' }).click();

  // Sigue directo a la factura, como si se hubiera escaneado su tarjeta.
  await expect(recepcion.getByText('No tiene correo: al validar la factura, imprímele sus tickets.')).toBeVisible();
  await recepcion.getByRole('button', { name: 'Imprimir tarjeta física' }).click();
  await expect.poll(impresiones).toBe(1);
  await expect(recepcion.locator('.impresion-recepcion')).toContainText(/PA-[A-Z0-9]{6}/);

  const sello = String(Date.now()).slice(-6);
  await llenarFactura(recepcion, '1020304025', `P${sello}`, '450');
  await expect(recepcion.getByText('No tiene correo: imprímeselos.')).toBeVisible();
  await recepcion.getByRole('button', { name: 'Imprimir tickets' }).click();
  await expect.poll(impresiones).toBe(2);
  await expect(recepcion.locator('.impresion-recepcion')).toContainText(/[A-Z]{1,3}-\d{6}/);

  // Otro día olvida la tarjeta: recepción la encuentra por el carnet.
  await recepcion.getByRole('button', { name: 'Siguiente cliente' }).click();
  await recepcion.getByRole('button', { name: 'No trae su tarjeta o no usa celular' }).click();
  await recepcion.getByLabel('Cédula de identidad').fill(cedula);
  await recepcion.getByRole('button', { name: 'Buscar tarjeta' }).click();
  const formulario = recepcion.locator('form').filter({ has: recepcion.getByLabel('Monto de la compra (Bs)') });
  await expect(formulario.getByText('Rosa Q. M.', { exact: true })).toBeVisible();
  await expect(recepcion.getByRole('button', { name: 'Imprimir tarjeta física' })).toBeVisible();
});
