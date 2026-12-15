import { test, expect } from '@playwright/test';
import { ultimoCodigo } from '../utilidades/login';
import { cedulaUnica } from '../utilidades/sorteo';

test('registro móvil valida identidad y permite verificar la tarjeta', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/tarjeta');
  await page.getByRole('button', { name: 'Crear mi tarjeta' }).click();
  await expect(page.getByText(/^Escribe tu cédula como está en tu carnet/)).toBeVisible();
  await expect(page.getByText('Escribe tu fecha de nacimiento.')).toBeVisible();
  const correo = `identidad.${Date.now()}@ejemplo.com`;
  await page.getByLabel('Nombres').fill('Lucía');
  await page.getByLabel('Apellidos').fill('Cliente Prueba');
  // Con complemento (formato de carnet): se guarda como «1234567-1A».
  await page.getByLabel('Cédula de identidad').fill(`${cedulaUnica()} 1A`);
  await page.getByLabel('Fecha de nacimiento').fill('1995-04-03');
  await page.getByRole('textbox', { name: 'Correo' }).fill(correo);
  await page.getByRole('textbox', { name: 'Celular' }).fill('71234567');
  await page.getByText('Acepto los').click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: test.info().outputPath('registro-identidad-mobile.png'), fullPage: true });
  const desde = Date.now() - 1000;
  await page.getByRole('button', { name: 'Crear mi tarjeta' }).click();
  const codigo = await ultimoCodigo(correo, desde);
  await page.getByLabel('Dígito 1').click();
  await page.keyboard.type(codigo);
  await expect(page.getByRole('region', { name: 'Tu código' })).toBeVisible();
});
