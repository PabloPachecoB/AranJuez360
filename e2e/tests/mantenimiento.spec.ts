// «Estamos trabajando aquí»: si el servidor responde 503 (se está actualizando), la web muestra la página
// encima sin perder la pantalla, y se cierra sola cuando /api/v1/salud/ vuelve a responder.
import { expect, test } from '@playwright/test';

test('la tarjeta muestra la página de mantenimiento y vuelve sola', async ({ page }) => {
  const caido = { status: 503, contentType: 'application/json', body: '{"mantenimiento":true}' };
  await page.route('**/api/v1/sorteo/campania/**', (r) => r.fulfill(caido));
  await page.route('**/api/v1/salud/**', (r) => r.fulfill(caido));
  await page.goto('/tarjeta');

  const aviso = page.getByRole('dialog', { name: 'Estamos trabajando aquí' });
  await expect(aviso).toBeVisible();
  const marco = page.frameLocator('iframe[title="Estamos trabajando aquí"]');
  await expect(marco.getByRole('heading', { name: '¡Estamos trabajando aquí!' })).toBeVisible();
  await expect(marco.getByText('Mil disculpas por la demora.')).toBeVisible();

  // Todavía caído: sigue la página.
  await marco.getByRole('button', { name: 'Reintentar ahora' }).click();
  await expect(marco.getByText('Todavía estamos en eso.', { exact: false })).toBeVisible();

  // El sistema vuelve: la página se cierra sola y la tarjeta queda donde estaba.
  await page.unroute('**/api/v1/salud/**');
  await page.unroute('**/api/v1/sorteo/campania/**');
  await marco.getByRole('button', { name: 'Reintentar ahora' }).click();
  await expect(aviso).toBeHidden();
});

test('la página de mantenimiento se ve bien en celular', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 740 });
  await page.goto('/mantenimiento.html');
  await expect(page.getByRole('heading', { name: '¡Estamos trabajando aquí!' })).toBeInViewport();
  await expect(page.getByRole('button', { name: 'Reintentar ahora' })).toBeInViewport();
  // Sin desplazamiento horizontal.
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
});
