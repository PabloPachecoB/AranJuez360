import path from 'node:path';
import { mkdirSync } from 'node:fs';
import { expect, test, type Page } from '@playwright/test';
import { iniciarSesion, USUARIOS } from '../utilidades/login';
import { asegurarSorteo, crearTarjeta, marcarRevision } from '../utilidades/sorteo';

async function abrirHorario(page: Page) {
  await page.getByRole('button', { name: 'Horario de validación' }).first().click();
  return page.getByRole('dialog', { name: 'Horario de validación' });
}

test('admin define franjas; recepción respeta el horario y el cliente conserva su tarjeta', async ({ page, browser }) => {
  test.setTimeout(120_000);
  await asegurarSorteo(page);
  const cliente = await browser.newPage();
  const codigo = await crearTarjeta(cliente);
  let dialogo = await abrirHorario(page);
  await dialogo.getByLabel('Limitar a franjas diarias').check();
  await dialogo.getByLabel('Corte el día del sorteo').fill('19:00');
  await dialogo.getByLabel('Motivo del cambio').fill('Horario de atención de recepción');
  const capturas = path.join(__dirname, '../../tmp/horarios-capturas');
  mkdirSync(capturas, { recursive: true });
  await page.screenshot({ path: path.join(capturas, 'escritorio.png') });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(dialogo.getByRole('button', { name: 'Guardar horario' })).toBeVisible();
  await page.screenshot({ path: path.join(capturas, 'movil.png') });
  await dialogo.getByRole('button', { name: 'Guardar horario' }).click();
  await expect(dialogo).not.toBeVisible();
  await page.reload();
  await expect(page.getByText(/10:00–12:00 y 14:00–23:00/)).toBeVisible();
  await expect(page.getByText(/Corte del sorteo: 19:00/)).toBeVisible();

  try {
    // Una franja que no contiene la hora actual de Bolivia permite probar el cierre sin esperar al reloj.
    const hora = Number(new Intl.DateTimeFormat('en-GB', { hour: '2-digit', hourCycle: 'h23', timeZone: 'America/La_Paz' }).format(new Date()));
    dialogo = await abrirHorario(page);
    await dialogo.getByRole('button', { name: 'Quitar franja 2' }).click();
    await dialogo.getByLabel('Desde · franja 1').fill(hora < 12 ? '14:00' : '10:00');
    await dialogo.getByLabel('Hasta · franja 1').fill(hora < 12 ? '15:00' : '11:00');
    await dialogo.getByLabel('Motivo del cambio').fill('Comprobar cierre fuera de horario');
    await dialogo.getByRole('button', { name: 'Guardar horario' }).click();
    await expect(dialogo).not.toBeVisible();

    const recepcion = await browser.newPage();
    await iniciarSesion(recepcion, USUARIOS.recepcion);
    await recepcion.getByRole('button', { name: 'Escribir código' }).first().click();
    await recepcion.getByLabel('Código del cliente').fill(codigo);
    await recepcion.getByRole('button', { name: 'Buscar cliente' }).click();
    await recepcion.getByLabel('NIT de quien emitió la factura').fill('1020304025');
    await recepcion.getByLabel('Número de factura').fill(`H${Date.now()}`);
    await recepcion.getByLabel('Fecha de la factura').fill(new Date().toLocaleDateString('en-CA'));
    await recepcion.getByLabel('Monto de la compra (Bs)').fill('300');
    await recepcion.getByRole('button', { name: 'Continuar' }).click();
    await marcarRevision(recepcion);
    await recepcion.getByRole('button', { name: 'Confirmar aprobación' }).click();
    await expect(recepcion.getByRole('alert')).toContainText('Recepción valida facturas de');
    await cliente.reload();
    await expect(cliente.getByRole('region', { name: 'Tu código' })).toContainText(codigo);
    await expect(cliente.getByRole('list', { name: 'Tus números de ticket' })).toHaveCount(0);
  } finally {
    dialogo = await abrirHorario(page);
    await dialogo.getByLabel('Limitar a franjas diarias').uncheck();
    await dialogo.getByLabel('Corte el día del sorteo').fill('00:00');
    await dialogo.getByLabel('Motivo del cambio').fill('Restablecer horario para otras pruebas');
    await dialogo.getByRole('button', { name: 'Guardar horario' }).click();
    await expect(dialogo).not.toBeVisible();
  }
});
