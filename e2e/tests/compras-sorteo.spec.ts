// Sorteo Paseo de punta a punta: el cliente crea su tarjeta, el local aprueba sus compras y el cliente ve su punto.
// Criterio de T1/T2: Bs 150 + Bs 80 aprobados = 1 punto; repetir un comprobante no suma; devolver resta.
import { promises as fs } from 'node:fs';
import path from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { iniciarSesion, ultimoCodigo, USUARIOS } from '../utilidades/login';

// Foto de un ticket de verdad (1200×1700): una foto muy chica se rechaza porque no se leería.
const FOTO = path.join(__dirname, '..', 'fixtures', 'ticket.jpg');

function enDias(n: number) {
  const d = new Date();
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** Deja un sorteo en curso (Bs 200 = 1 punto) desde el panel del admin, si no lo hay. */
async function asegurarSorteo(page: Page) {
  await iniciarSesion(page, USUARIOS.admin);
  await page.getByRole('link', { name: 'Campañas del sorteo' }).click();
  await expect(page.getByRole('list', { name: 'Ciclo de un sorteo' })).toBeVisible();
  if (!(await page.getByRole('heading', { name: 'No hay sorteo en curso' }).isVisible())) return;
  const nombre = `Sorteo compras ${Date.now()}`;
  await page.getByRole('button', { name: 'Nueva campaña' }).first().click();
  const nueva = page.getByRole('dialog', { name: 'Nueva campaña' });
  await nueva.getByLabel('Nombre del sorteo').fill(nombre);
  await nueva.getByLabel('Bs en compras por cada punto').fill('200');
  await nueva.getByLabel('Cierre').fill(enDias(30));
  await nueva.getByLabel('Fecha del sorteo').fill(enDias(35));
  await nueva.getByRole('button', { name: 'Crear borrador' }).click();
  await page.getByRole('listitem').filter({ hasText: nombre }).getByRole('button', { name: 'Lanzar' }).click();
  await page.getByRole('dialog', { name: 'Lanzar sorteo' }).getByRole('button', { name: 'Lanzar sorteo' }).click();
  await expect(page.getByRole('region', { name: nombre })).toBeVisible();
}

/** Registra un cliente nuevo en /tarjeta y devuelve el código de su QR. */
async function crearTarjeta(page: Page): Promise<string> {
  const sello = Date.now();
  const correo = `e2e.compras.${sello}@ejemplo.com`;
  await page.goto('/tarjeta');
  await page.getByLabel('Nombres').fill('Lucía');
  await page.getByLabel('Apellidos').fill('Prueba Compras');
  await page.getByRole('textbox', { name: 'Correo' }).fill(correo);
  await page.getByRole('textbox', { name: 'Celular' }).fill(`7${String(sello).slice(-7)}`);
  await page.getByText('Acepto los').click();
  const desde = Date.now() - 1000;
  await page.getByRole('button', { name: 'Crear mi tarjeta' }).click();
  const codigo = await ultimoCodigo(correo, desde);
  await page.getByLabel('Dígito 1').click();
  await page.keyboard.type(codigo);
  await expect(page.getByRole('region', { name: 'Tu código' })).toBeVisible();
  return (await page.getByRole('region', { name: 'Tu código' }).getByText(/^PA-[A-Z0-9]{6}$/).textContent())!.trim();
}

async function aprobarCompra(page: Page, codigo: string, comprobante: string, monto: string) {
  await page.getByRole('button', { name: 'Escribir código' }).first().click();
  await page.getByLabel('Código del cliente').fill(codigo);
  await page.getByRole('button', { name: 'Buscar cliente' }).click();
  await expect(page.getByLabel('Número de comprobante')).toBeVisible();
  await expect(page.getByText('Lucía P. C.')).toBeVisible(); // la caja solo ve el nombre reducido
  await page.getByLabel('Número de comprobante').fill(comprobante);
  await page.getByLabel('Monto de la compra (Bs)').fill(monto);
  await page.getByLabel(/Foto del comprobante/).setInputFiles(FOTO);
  await page.getByRole('button', { name: 'Continuar' }).click();
  await page.getByRole('button', { name: 'Confirmar aprobación' }).click();
}

test('el local aprueba compras y el cliente ve su punto en la tarjeta', async ({ page, browser }) => {
  test.setTimeout(120_000);
  await asegurarSorteo(page);

  const cliente = await browser.newPage();
  const codigo = await crearTarjeta(cliente);
  await expect(cliente.getByText('Tus puntos', { exact: true })).toBeVisible();

  const caja = await browser.newPage();
  await iniciarSesion(caja, USUARIOS.negocio);
  await expect(caja).toHaveURL(/\/productos/);
  await caja.goto('/fidelizacion/escanear');

  // Bs 150: todavía 0 puntos.
  await aprobarCompra(caja, codigo, 'E2E-150', '150');
  await expect(caja.getByText('Compra aprobada')).toBeVisible();
  await expect(caja.getByText('0 puntos en este sorteo')).toBeVisible();
  await caja.getByRole('button', { name: 'Registrar otra compra' }).click();

  // + Bs 80 = Bs 230: 1 punto y faltan Bs 170 para el siguiente.
  await aprobarCompra(caja, codigo, 'E2E-80', '80');
  await expect(caja.getByText('1 punto en este sorteo')).toBeVisible();
  await expect(caja.getByText('Le faltan Bs 170 para el siguiente punto.')).toBeVisible();
  await caja.getByRole('button', { name: 'Registrar otra compra' }).click();

  // El mismo comprobante otra vez: el servidor lo rechaza.
  await aprobarCompra(caja, codigo, 'e2e-80', '80');
  await expect(caja.getByRole('alert')).toHaveText('El comprobante E2E-80 ya fue registrado en este local.');
  await caja.getByRole('button', { name: 'Cancelar y empezar de nuevo' }).click();

  // El cliente ve su punto.
  await cliente.reload();
  await expect(cliente.getByRole('region', { name: 'Tu progreso' }).getByText('1', { exact: true })).toBeVisible();

  // El admin ve el ranking real: el cliente va primero, con su ficha y la foto del ticket.
  await page.getByRole('link', { name: 'Participantes y ranking' }).click();
  const primero = page.getByRole('region', { name: 'Va primero' });
  await expect(primero.getByText('Lucía Prueba Compras')).toBeVisible();
  await expect(primero.getByText(/^1 punto · Bs/)).toBeVisible();
  await primero.getByRole('link', { name: 'Ver ficha' }).click();
  await expect(page.getByRole('heading', { name: 'Lucía Prueba Compras' })).toBeVisible();
  // El historial se descarga en PDF (compras, quién las registró y las fotos de los tickets).
  const descarga = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Descargar historial en PDF' }).click();
  const pdf = await descarga;
  expect(pdf.suggestedFilename()).toBe(`historial-${codigo}.pdf`);
  const contenido = await fs.readFile((await pdf.path())!);
  expect(contenido.subarray(0, 4).toString()).toBe('%PDF');
  // Bloquear con motivo (queda en el historial de la tarjeta) y desbloquear.
  const tarjeta = page.getByRole('region', { name: 'Tarjeta del sorteo' });
  await expect(tarjeta.getByText('Activa', { exact: true })).toBeVisible();
  await tarjeta.getByRole('button', { name: 'Bloquear' }).click();
  await tarjeta.getByLabel('Motivo (queda en la auditoría)').fill('Prueba de bloqueo e2e');
  await tarjeta.getByRole('button', { name: 'Bloquear' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Tarjeta bloqueada.' })).toBeVisible();
  await expect(tarjeta.getByText('Bloqueada', { exact: true })).toBeVisible();
  await tarjeta.getByText(/Historial de la tarjeta/).click();
  await expect(tarjeta.getByText('Prueba de bloqueo e2e')).toBeVisible();
  await tarjeta.getByRole('button', { name: 'Desbloquear' }).click();
  await tarjeta.getByLabel('Motivo (queda en la auditoría)').fill('Se verificó su identidad');
  await tarjeta.getByRole('button', { name: 'Desbloquear' }).click();
  await expect(tarjeta.getByText('Activa', { exact: true })).toBeVisible();
  await page.getByRole('row').filter({ hasText: 'E2E-150' }).getByRole('link', { name: 'Ver comprobante' }).click();
  await expect(page.getByRole('img', { name: /Comprobante E2E-150/ })).toBeVisible();
  await page.getByRole('link', { name: 'Participantes y ranking' }).click();
  await expect(page.getByRole('region', { name: 'Va primero' })).toBeVisible();
  // Respaldo del día del sorteo: ranking y compras en CSV, sin el correo completo del cliente.
  const exportar = page.getByRole('region', { name: 'Exportar a Excel' });
  const bajaRanking = page.waitForEvent('download');
  await exportar.getByRole('button', { name: 'Ranking (CSV)' }).click();
  const csvRanking = (await fs.readFile((await (await bajaRanking).path())!)).toString('utf-8');
  expect(csvRanking).toContain('Puesto;Código;Nombre');
  expect(csvRanking).toContain(`${codigo};Lucía Prueba Compras`);
  expect(csvRanking).not.toMatch(/e2e\.compras\.\d+@/);
  const bajaCompras = page.waitForEvent('download');
  await exportar.getByRole('button', { name: 'Compras (CSV)' }).click();
  const csvCompras = (await fs.readFile((await (await bajaCompras).path())!)).toString('utf-8');
  expect(csvCompras).toContain('E2E-150');
  await expect(exportar.getByRole('status')).toHaveText('Compras descargadas.');

  // Devolver la compra de Bs 80 deja Bs 150: 0 puntos.
  const historial = caja.getByRole('region', { name: 'Historial de este local' });
  const fila = historial.locator('div').filter({ hasText: 'Comprobante: E2E-80' }).first();
  await fila.getByRole('button', { name: 'Devolver' }).click();
  await fila.getByLabel('Motivo de la devolución').fill('El cliente devolvió el producto');
  await fila.getByRole('button', { name: 'Confirmar devolución' }).click();
  await expect(fila.getByText('Devuelta', { exact: true })).toBeVisible();
  // El ranking del admin se actualiza solo (sin recargar): con 0 puntos ya nadie «va primero».
  await expect(page.getByRole('region', { name: 'Va primero' })).toBeHidden({ timeout: 20_000 });
  await cliente.reload();
  await expect(cliente.getByRole('region', { name: 'Tu progreso' }).getByText('0', { exact: true })).toBeVisible();
});

test('cliente sin tarjeta: la caja muestra el QR de registro y el cartel para imprimir', async ({ page }) => {
  await iniciarSesion(page, USUARIOS.negocio);
  await expect(page).toHaveURL(/\/productos/);
  await page.goto('/fidelizacion/escanear');
  await page.getByRole('button', { name: 'El cliente no tiene tarjeta' }).click();
  const qr = page.getByRole('img', { name: 'Crea tu tarjeta del Sorteo Paseo' });
  await expect(qr).toBeVisible();
  // El QR lleva solo la página pública de registro (sin datos del local ni del cliente).
  await expect(page.getByText(/\/tarjeta$/)).toBeVisible();

  await page.getByRole('link', { name: 'Cartel QR del sorteo' }).first().click();
  await expect(page).toHaveURL(/\/fidelizacion\/cartel/);
  await expect(page.getByRole('img', { name: 'Crea tu tarjeta del Sorteo Paseo' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Imprimir' })).toBeVisible();
});

test('el cliente da de baja su tarjeta y su código deja de valer', async ({ page, browser }) => {
  await asegurarSorteo(page);
  const cliente = await browser.newPage();
  const codigo = await crearTarjeta(cliente);
  const baja = cliente.getByRole('form', { name: 'Dar de baja mi tarjeta' });
  await cliente.getByText('Dar de baja mi tarjeta').click();
  const boton = baja.getByRole('button', { name: 'Dar de baja definitivamente' });
  await expect(boton).toBeDisabled(); // hasta escribir la frase
  await baja.getByLabel('Escribe DAR DE BAJA para confirmar').fill('dar de baja');
  await boton.click();
  await expect(cliente.getByRole('heading', { name: 'Tu tarjeta fue dada de baja' })).toBeVisible();

  // La sesión quedó cerrada: volver a «Mi tarjeta» lleva a recuperar (la caja rechaza el QR: test_baja.py).
  await cliente.goto('/tarjeta/mi');
  await expect(cliente).toHaveURL(/\/tarjeta\/recuperar/);
  expect(codigo).toMatch(/^PA-/);});
