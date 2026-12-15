// Facturas electrónicas en PDF y varias facturas a la vez: el cliente las elige juntas (PDF + foto), se leen
// (QR y, del PDF, también el monto) y las envía con un botón; recepción también puede leer el PDF de la factura.
// La factura PDF es inventada: NIT 1020304025, factura 7788, MONTO A PAGAR Bs 780.00 en otra celda.
import path from 'node:path';
import { expect, test } from '@playwright/test';
import { iniciarSesion, USUARIOS } from '../utilidades/login';
import { asegurarSorteo, crearTarjeta } from '../utilidades/sorteo';

const PDF = path.join(__dirname, '..', 'fixtures', 'factura-electronica.pdf');
const FOTO = path.join(__dirname, '..', 'fixtures', 'ticket.jpg');
const CUF = 'B7C8D9E0F1A2B3C4D5E6F708192A3B4C5D6E7F8091A2B3C4D5E6F7A8';
const hoy = () => new Date().toLocaleDateString('en-CA');

test('el cliente elige un PDF y una foto juntos, revisa las dos y las envía con un botón', async ({ page, browser }) => {
  test.setTimeout(120_000);
  await asegurarSorteo(page);
  const cliente = await browser.newPage();
  await crearTarjeta(cliente);
  const seccion = cliente.getByRole('region', { name: 'Sube tus facturas' });
  await seccion.getByRole('button', { name: 'Subir' }).click();
  await seccion.getByLabel(/Elegir fotos o PDF/).setInputFiles([PDF, FOTO]);

  const pdf = seccion.getByRole('form', { name: 'Factura 1 de 2' });
  const foto = seccion.getByRole('form', { name: 'Factura 2 de 2' });
  await expect(pdf.getByText('Leímos la factura. Revisa que los datos coincidan.')).toBeVisible({ timeout: 20_000 });
  await expect(pdf.getByLabel('NIT de la tienda (arriba, en la factura)')).toHaveValue('1020304025');
  await expect(pdf.getByLabel('Número de factura')).toHaveValue('7788');
  await expect(pdf.getByLabel(/CUF de la factura/)).toHaveValue(CUF);
  await expect(pdf.getByLabel('Monto total (Bs)')).toHaveValue('780,00'); // del texto del PDF
  await expect(pdf.getByLabel('Fecha de la factura')).toHaveValue('2026-12-10');
  await expect(foto.getByText(/No encontramos el QR en la foto/)).toBeVisible();

  // La factura inventada es del 10/12; la campaña de prueba empieza hoy: se corrige la fecha. Y como la base
  // e2e se reutiliza entre corridas, número y CUF únicos (la misma factura dos veces se rechaza, como debe).
  const sello = String(Date.now());
  await pdf.getByLabel('Fecha de la factura').fill(hoy());
  await pdf.getByLabel('Número de factura').fill(`P${sello.slice(-6)}`);
  await pdf.getByLabel(/CUF de la factura/).fill(`B7${Number(sello).toString(16).toUpperCase().padStart(40, '0')}`);
  const numero = `F${sello.slice(-6)}`;
  await foto.getByLabel('NIT de la tienda (arriba, en la factura)').fill('998877665');
  await foto.getByLabel('Número de factura').fill(numero);
  await foto.getByLabel('Fecha de la factura').fill(hoy());
  await foto.getByLabel('Monto total (Bs)').fill('320');

  await seccion.getByRole('button', { name: 'Enviar las 2 facturas' }).click();
  await expect(seccion.getByText(/Enviaste 2 facturas\. Recepción las revisará/)).toBeVisible();
  await expect(seccion.getByRole('form')).toHaveCount(0);
  const enviadas = seccion.getByRole('list', { name: 'Facturas que enviaste' });
  await expect(enviadas.getByRole('listitem').filter({ hasText: `P${sello.slice(-6)}` })).toContainText('Por revisar');
  await expect(enviadas.getByRole('listitem').filter({ hasText: numero })).toContainText('Por revisar');
});

test('recepción sube el PDF de la factura y se llenan NIT, número, CUF, monto y fecha', async ({ page, browser }) => {
  test.setTimeout(120_000);
  await asegurarSorteo(page);
  const cliente = await browser.newPage();
  const codigo = await crearTarjeta(cliente);
  const recepcion = await browser.newPage();
  await iniciarSesion(recepcion, USUARIOS.recepcion);
  await recepcion.getByRole('button', { name: 'Escribir código' }).first().click();
  await recepcion.getByLabel('Código del cliente').fill(codigo);
  await recepcion.getByRole('button', { name: 'Buscar cliente' }).click();

  await recepcion.getByLabel('PDF o foto guardada de la factura').setInputFiles(PDF);
  await expect(recepcion.getByText('Leímos la factura. Revisa que los datos coincidan.')).toBeVisible({ timeout: 20_000 });
  await expect(recepcion.getByLabel('NIT de quien emitió la factura')).toHaveValue('1020304025');
  await expect(recepcion.getByLabel('Número de factura')).toHaveValue('7788');
  await expect(recepcion.getByLabel(/CUF/)).toHaveValue(CUF);
  await expect(recepcion.getByLabel('Monto de la compra (Bs)')).toHaveValue('780,00');
  await expect(recepcion.getByLabel('Fecha de la factura')).toHaveValue('2026-12-10');
  await expect(recepcion.getByRole('img', { name: 'Foto elegida' })).toBeVisible(); // la página del PDF queda como foto
});

test('en un celular viejo (sin crypto.randomUUID) las facturas aparecen y no se editan mientras se envían', async ({ page, browser }) => {
  test.setTimeout(120_000);
  await asegurarSorteo(page);
  const cliente = await browser.newPage();
  // Android/Chrome < 92 y Safari < 15.4 no tienen randomUUID (tampoco una página servida por http://).
  await cliente.addInitScript(() => {
    Object.defineProperty(Crypto.prototype, 'randomUUID', { value: undefined, configurable: true });
  });
  await crearTarjeta(cliente);
  expect(await cliente.evaluate(() => typeof crypto.randomUUID)).toBe('undefined');
  const seccion = cliente.getByRole('region', { name: 'Sube tus facturas' });
  await seccion.getByRole('button', { name: 'Subir' }).click();
  await seccion.getByLabel(/Elegir fotos o PDF/).setInputFiles([PDF, FOTO]);
  const pdf = seccion.getByRole('form', { name: 'Factura 1 de 2' });
  const foto = seccion.getByRole('form', { name: 'Factura 2 de 2' });
  await expect(pdf.getByLabel('NIT de la tienda (arriba, en la factura)')).toHaveValue('1020304025', { timeout: 20_000 });

  const sello = String(Date.now());
  await pdf.getByLabel('Fecha de la factura').fill(hoy());
  await pdf.getByLabel('Número de factura').fill(`V${sello.slice(-6)}`);
  await pdf.getByLabel(/CUF de la factura/).fill(`C7${Number(sello).toString(16).toUpperCase().padStart(40, '0')}`);
  await foto.getByLabel('NIT de la tienda (arriba, en la factura)').fill('998877665');
  await foto.getByLabel('Número de factura').fill(`W${sello.slice(-6)}`);
  await foto.getByLabel('Fecha de la factura').fill(hoy());
  await foto.getByLabel('Monto total (Bs)').fill('320');

  // El servidor tarda: mientras tanto, nada se puede editar (se envía exactamente lo que se ve).
  let soltar!: () => void;
  const espera = new Promise<void>((ok) => { soltar = ok; });
  await cliente.route('**/mi-tarjeta/facturas/', async (ruta) => {
    if (ruta.request().method() === 'POST') await espera;
    await ruta.continue();
  });
  await seccion.getByRole('button', { name: 'Enviar las 2 facturas' }).click();
  await expect(foto.getByLabel('Monto total (Bs)')).toBeDisabled();
  await expect(pdf.getByLabel('Monto total (Bs)')).toBeDisabled();
  soltar();
  await expect(seccion.getByText(/Enviaste 2 facturas\. Recepción las revisará/)).toBeVisible();
});
