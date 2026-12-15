// Recepción escanea con la cámara el QR de una factura electrónica (SIAT) y se llenan NIT, número y CUF.
// La cámara es falsa: muestra una factura inventada vista por una laptop 720p, con el QR chico y algo
// borroso. Chrome en Windows o Linux no tiene lector nativo de QR, así que se prueba el lector con jsqr,
// el mismo que usan iPhone y las computadoras con Windows.
import { expect, test } from '@playwright/test';
import path from 'node:path';
import { iniciarSesion, USUARIOS } from '../utilidades/login';
import { asegurarSorteo, crearTarjeta } from '../utilidades/sorteo';

test.use({
  launchOptions: {
    args: [
      '--use-fake-ui-for-media-stream',
      '--use-fake-device-for-media-stream',
      `--use-file-for-fake-video-capture=${path.join(__dirname, '..', 'fixtures', 'camara-factura-siat.mjpeg')}`,
    ],
  },
  permissions: ['camera'],
});

test('recepción lee con la cámara el QR de una factura SIAT chica y borrosa', async ({ page, browser }) => {
  test.setTimeout(120_000);
  await asegurarSorteo(page);
  const cliente = await browser.newPage();
  const codigo = await crearTarjeta(cliente);

  const recepcion = await browser.newPage();
  await iniciarSesion(recepcion, USUARIOS.recepcion);
  await recepcion.getByRole('button', { name: 'Escribir código' }).first().click();
  await recepcion.getByLabel('Código del cliente').fill(codigo);
  await recepcion.getByRole('button', { name: 'Buscar cliente' }).click();

  await recepcion.getByRole('button', { name: 'Escanear QR de la factura' }).click();
  // Mientras busca, dice qué hacer.
  await expect(recepcion.getByText('Pon el QR de la factura dentro del cuadro')).toBeVisible();
  await expect(recepcion.getByText('Factura leída. Escribe el monto total de la factura.')).toBeVisible({ timeout: 15_000 });
  await expect(recepcion.getByLabel('NIT de quien emitió la factura')).toHaveValue('1020304025');
  await expect(recepcion.getByLabel('Número de factura')).toHaveValue('4321');
  await expect(recepcion.getByLabel(/CUF/)).toHaveValue('A1B2C3D4E5F60718293A4B5C6D7E8F901A2B3C4D5E6F7A8B9C0D1E2F');
  // La cámara se cierra sola al leer.
  await expect(recepcion.getByRole('button', { name: 'Escanear QR de la factura' })).toBeVisible();
});
