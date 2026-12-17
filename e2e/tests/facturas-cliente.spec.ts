// Fase 2: el cliente sube su factura desde la tarjeta (QR del tótem) y recepción la revisa en la bandeja.
import path from 'node:path';
import { expect, test } from '@playwright/test';
import { iniciarSesion, USUARIOS } from '../utilidades/login';
import { asegurarSorteo, crearTarjeta, enDias, marcarRevision } from '../utilidades/sorteo';

const FOTO = path.join(__dirname, '..', 'fixtures', 'ticket.jpg');

for (const cambiarCampania of [false, true]) {
test(cambiarCampania
  ? 'una factura pendiente conserva su campaña aunque el admin cierre y lance otro sorteo'
  : 'el cliente sube su factura, recepción la aprueba y el cliente ve su ticket', async ({ page, browser }) => {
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
  await seccion.getByLabel('Monto total (Bs)').fill('500');
  await seccion.getByRole('button', { name: 'Enviar factura' }).click();
  await expect(seccion.getByText('Recepción la revisará')).toBeVisible();
  const enviada = seccion.getByRole('list', { name: 'Facturas que enviaste' }).getByRole('listitem').filter({ hasText: numero });
  await expect(enviada).toContainText('Por revisar');

  if (cambiarCampania) {
    // La factura ya está registrada. Cerrar y lanzar otra campaña no debe moverla al nuevo sorteo.
    await page.getByRole('button', { name: 'Cerrar sorteo', exact: true }).click();
    const cierre = page.getByRole('dialog', { name: 'Cerrar sorteo' });
    await cierre.getByLabel('Motivo').fill('Terminar la campaña anterior de prueba');
    await cierre.getByLabel('Entiendo que este sorteo no se puede volver a abrir.').check();
    await cierre.getByRole('button', { name: 'Cerrar sorteo' }).click();
    await expect(page.getByRole('heading', { name: 'No hay sorteo en curso' })).toBeVisible();
    await page.getByRole('button', { name: 'Nueva campaña' }).first().click();
    const nombre = `Sorteo siguiente ${Date.now()}`;
    const nueva = page.getByRole('dialog', { name: 'Nueva campaña' });
    await nueva.getByLabel('Nombre del sorteo').fill(nombre);
    await nueva.getByLabel('Bs en compras por cada punto').fill('500');
    await nueva.getByLabel('Cierre').fill(enDias(30));
    await nueva.getByLabel('Fecha del sorteo').fill(enDias(35));
    await nueva.getByRole('button', { name: 'Crear borrador' }).click();
    await page.getByRole('listitem').filter({ hasText: nombre }).getByRole('button', { name: 'Lanzar' }).click();
    await page.getByRole('dialog', { name: 'Lanzar sorteo' }).getByRole('button', { name: 'Lanzar sorteo' }).click();
    await expect(page.getByRole('region', { name: nombre })).toBeVisible();
  }

  const recepcion = await browser.newPage();
  await iniciarSesion(recepcion, USUARIOS.recepcion);
  await recepcion.getByRole('tab', { name: /Subidas por clientes/ }).click();
  await recepcion.getByRole('button', { name: new RegExp(`Factura ${numero}`) }).click();
  await expect(recepcion.getByRole('img', { name: `Factura ${numero}` })).toBeVisible();
  // Recepción no puede cambiar el monto: si no coincide con la factura, la rechaza.
  await expect(recepcion.getByLabel(/Monto total \(Bs\)/)).toHaveAttribute('readonly', '');
  await recepcion.getByRole('button', { name: 'Aprobar factura' }).click();
  // Sin revisar fecha, tienda y monto no se puede aprobar; recepción ve los apellidos completos.
  const confirmar = recepcion.getByRole('button', { name: 'Confirmar aprobación', exact: true });
  await expect(confirmar).toBeDisabled();
  await expect(recepcion.getByText(/Apellidos del cliente:/)).toBeVisible();
  await marcarRevision(recepcion);
  await confirmar.click();
  await expect(recepcion.getByText(/Aprobada\./)).toBeVisible();

  await cliente.reload();
  await expect(enviada).toContainText('Aprobada');
  if (cambiarCampania) {
    await expect(cliente.getByRole('region', { name: 'Tu progreso' }).getByText('0', { exact: true })).toBeVisible();
    await expect(cliente.getByRole('list', { name: 'Tus números de ticket' })).toHaveCount(0);
  } else {
    await expect(cliente.getByRole('list', { name: 'Tus números de ticket' }).getByRole('listitem').first())
      .toHaveText(/^[A-Z]{1,3}-\d{6}$/);
  }
});
}
