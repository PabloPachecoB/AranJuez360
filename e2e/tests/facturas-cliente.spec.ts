// Fase 2: el cliente sube su factura desde la tarjeta (QR del tótem) y recepción la revisa en la bandeja.
import path from 'node:path';
import { expect, test } from '@playwright/test';
import { iniciarSesion, USUARIOS } from '../utilidades/login';
import { asegurarSorteo, crearTarjeta } from '../utilidades/sorteo';

const FOTO = path.join(__dirname, '..', 'fixtures', 'ticket.jpg');

test('el cliente sube su factura, recepción la aprueba y el cliente ve su ticket', async ({ page, browser }) => {
  test.setTimeout(120_000);
  await asegurarSorteo(page);

  const cliente = await browser.newPage();
  await crearTarjeta(cliente);
  const seccion = cliente.getByRole('region', { name: 'Sube tus facturas' });
  await seccion.getByRole('button', { name: 'Subir' }).click();
  await seccion.getByLabel(/Foto de la factura/).setInputFiles(FOTO);
  await expect(seccion.getByRole('img', { name: 'Factura elegida' })).toBeVisible();
  const numero = `C${String(Date.now()).slice(-6)}`;
  await seccion.getByLabel('NIT de la tienda (arriba, en la factura)').fill('1020304025');
  await seccion.getByLabel('Número de factura').fill(numero);
  await seccion.getByLabel('Fecha de la factura').fill(new Date().toLocaleDateString('en-CA'));
  await seccion.getByLabel('Monto total (Bs)').fill('5000');
  await seccion.getByRole('button', { name: 'Enviar factura' }).click();
  await expect(seccion.getByText('Recepción la revisará')).toBeVisible();
  const enviada = seccion.getByRole('list', { name: 'Facturas que enviaste' }).getByRole('listitem').filter({ hasText: numero });
  await expect(enviada).toContainText('Por revisar');

  const recepcion = await browser.newPage();
  await iniciarSesion(recepcion, USUARIOS.recepcion);
  await recepcion.getByRole('tab', { name: /Subidas por clientes/ }).click();
  await recepcion.getByRole('button', { name: new RegExp(`Factura ${numero}`) }).click();
  await expect(recepcion.getByRole('img', { name: `Factura ${numero}` })).toBeVisible();
  await recepcion.getByLabel('Monto total (Bs)').fill('500'); // el cliente escribió un cero de más
  await recepcion.getByRole('button', { name: 'Aprobar factura' }).click();
  await expect(recepcion.getByText(/Aprobada\./)).toBeVisible();

  await cliente.reload();
  await expect(enviada).toContainText('Aprobada');
  await expect(cliente.getByRole('list', { name: 'Tus números de ticket' }).getByRole('listitem').first())
    .toHaveText(/^[A-Z]{1,3}-\d{6}$/);
});
