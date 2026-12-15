// La tarjeta como app (para quien no tiene Google Wallet): manifiesto con ícono, service worker solo en /tarjeta/,
// el cuadro «Tenla como app» y la página sin conexión que muestra el QR guardado en el celular.
import { expect, test } from '@playwright/test';
import { asegurarSorteo, crearTarjeta } from '../utilidades/sorteo';

test('la tarjeta se puede instalar como app y sin internet muestra el QR', async ({ page, context }) => {
  test.setTimeout(120_000);
  await asegurarSorteo(page);
  const cliente = await context.newPage();
  const codigo = await crearTarjeta(cliente);
  await expect(cliente).toHaveURL(/\/tarjeta\/mi/);

  // Manifiesto de la app: nombre, ícono y que abra la tarjeta.
  const href = await cliente.locator('link[rel="manifest"]').getAttribute('href');
  expect(href).toBe('/tarjeta.webmanifest');
  const manifiesto = await (await cliente.request.get(href!)).json();
  expect(manifiesto).toMatchObject({ short_name: 'Paseo 360', display: 'standalone', scope: '/tarjeta/', start_url: '/tarjeta/mi?desde=app' });
  for (const icono of manifiesto.icons) {
    const r = await cliente.request.get(icono.src);
    expect(r.ok(), icono.src).toBeTruthy();
    expect(r.headers()['content-type']).toContain('image/png');
  }

  // Cuadro para instalar: en un navegador sin botón de instalar, muestra los pasos.
  const cuadro = cliente.getByRole('region', { name: 'Tener la tarjeta como app' });
  await expect(cuadro).toBeVisible();
  await cuadro.getByRole('button', { name: /Instalar como app|Agregar a mi pantalla de inicio/ }).click();

  // Service worker solo para /tarjeta/.
  await expect.poll(() => cliente.evaluate(async () => {
    const r = await navigator.serviceWorker.getRegistration('/tarjeta/');
    return r?.active ? new URL(r.scope).pathname : null;
  }), { timeout: 30_000 }).toBe('/tarjeta/');
  expect(await cliente.evaluate(async () => (await navigator.serviceWorker.getRegistration('/admin/'))?.scope ?? null)).toBeNull();

  // Sin internet: la app abre la página «sin conexión» con el QR y el código guardados.
  await cliente.reload(); // el service worker ya controla la página
  await context.setOffline(true);
  await cliente.goto('/tarjeta/mi?desde=app');
  await expect(cliente.getByRole('heading', { name: 'Sin conexión' })).toBeVisible();
  await expect(cliente.getByText(codigo, { exact: true })).toBeVisible();
  await expect(cliente.getByRole('img', { name: 'QR de tu tarjeta' })).toBeVisible();
  await context.setOffline(false);

  // Al cerrar sesión se borra la copia sin conexión.
  await cliente.goto('/tarjeta/mi');
  await cliente.getByRole('button', { name: 'Cerrar sesión' }).click();
  await expect(cliente).toHaveURL(/\/tarjeta$/);
  expect(await cliente.evaluate(() => localStorage.getItem('paseo-tarjeta-sin-conexion'))).toBeNull();
});
