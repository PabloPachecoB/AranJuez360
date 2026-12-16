// El cliente, con la factura en la mano, escanea su QR con la cámara del celular (como recepción) en vez de
// subir una foto. La cámara es falsa: muestra la misma factura SIAT inventada que usa la prueba de recepción.
// Su CUF es inventado (no cuadra con el NIT y el número), así que el servidor pide la foto: se agrega la opcional.
import { expect, test } from '@playwright/test';
import path from 'node:path';
import { asegurarSorteo, crearTarjeta } from '../utilidades/sorteo';

const FOTO = path.join(__dirname, '..', 'fixtures', 'ticket.jpg');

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

test('el cliente escanea el QR de su factura y la envía (la foto es opcional)', async ({ page, browser }) => {
  test.setTimeout(120_000);
  await asegurarSorteo(page);
  const cliente = await browser.newPage();
  await crearTarjeta(cliente);

  // Como llega desde el botón «Sube tus facturas» del Wallet: la cámara se abre sola.
  await cliente.goto('/tarjeta/mi?escanear=1');
  const seccion = cliente.getByRole('region', { name: 'Sube tus facturas' });
  await expect(seccion.getByText(/Factura 4321 leída/)).toBeVisible({ timeout: 15_000 });
  await expect(seccion.getByLabel('NIT de la tienda (arriba, en la factura)')).toHaveValue('1020304025');
  await expect(seccion.getByLabel('Número de factura')).toHaveValue('4321');
  await expect(seccion.getByLabel('Fecha de la factura')).toHaveValue(new Date().toLocaleDateString('en-CA'));
  // La cámara se cierra sola al leer.
  await expect(seccion.getByRole('button', { name: 'Escanear otra factura' })).toBeVisible();

  // Otro número para poder repetir la prueba en la misma base (la 4321 ya enviada se rechaza como repetida).
  const numero = `E${String(Date.now()).slice(-6)}`;
  await seccion.getByLabel('Número de factura').fill(numero);
  await seccion.getByLabel('Monto total (Bs)').fill('5000');
  await seccion.getByRole('button', { name: 'Enviar factura' }).click();
  await expect(seccion.getByText('Escanea el QR de la factura o sube una foto donde se lea completa.')).toBeVisible();

  await seccion.getByLabel('Agregar foto de la factura (opcional)').setInputFiles(FOTO);
  await expect(seccion.getByRole('img', { name: 'Factura elegida' })).toBeVisible();
  await seccion.getByRole('button', { name: 'Enviar factura' }).click();
  await expect(seccion.getByText('Recepción la revisará')).toBeVisible();
  const enviada = seccion.getByRole('list', { name: 'Facturas que enviaste' }).getByRole('listitem').filter({ hasText: numero });
  await expect(enviada).toContainText('Por revisar');
  // La retira: el CUF de la cámara falsa es siempre el mismo y una factura repetida se rechaza.
  await enviada.getByRole('button', { name: 'Retirar (la subí mal)' }).click();
  await expect(enviada).toHaveCount(0);
});
