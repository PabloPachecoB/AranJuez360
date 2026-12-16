// El cliente sube la foto de su factura sacada con el celular: grande (4032×3024), con el QR chico, torcido y
// algo borroso. Se tiene que leer el QR y llenar NIT y número. Chrome en Windows o Linux no tiene el lector
// nativo de QR (BarcodeDetector), así que se prueba jsqr, el mismo que usa el iPhone.
import path from 'node:path';
import { expect, test } from '@playwright/test';
import { asegurarSorteo, crearTarjeta } from '../utilidades/sorteo';

const FOTOS = ['foto-celular-qr-chico-borroso.jpg', 'foto-celular-qr-torcido-borroso.jpg'];

test('el QR se lee en fotos de celular con el QR chico, torcido y borroso', async ({ page, browser }) => {
  test.setTimeout(180_000);
  await asegurarSorteo(page);
  const cliente = await browser.newPage();
  await crearTarjeta(cliente);
  const seccion = cliente.getByRole('region', { name: 'Sube tus facturas' });
  await seccion.getByRole('button', { name: 'Subir' }).click();
  for (const foto of FOTOS) {
    await seccion.getByLabel(/Elegir fotos o PDF/).setInputFiles(path.join(__dirname, '..', 'fixtures', foto));
    const factura = seccion.getByRole('form').last();
    await expect(factura.getByLabel('NIT de la tienda (arriba, en la factura)')).toHaveValue('1020304025', { timeout: 60_000 });
    await expect(factura.getByLabel('Número de factura')).toHaveValue('4321');
    await factura.getByRole('button', { name: 'Quitar' }).click();
    await expect(seccion.getByRole('form')).toHaveCount(0);
  }
});
