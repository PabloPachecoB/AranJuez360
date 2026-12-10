import { expect, test } from '@playwright/test';
import { ultimoCodigo } from '../utilidades/login';
import { asegurarSorteo, crearTarjeta } from '../utilidades/sorteo';

test('el cliente recupera la misma tarjeta del sorteo en otra sesión', async ({ page, browser }) => {
  test.setTimeout(100_000);
  await asegurarSorteo(page);
  const correo = `e2e.recuperacion.${Date.now()}@ejemplo.com`;
  const registro = await browser.newPage();
  const recuperacion = await browser.newPage();

  try {
    const codigoTarjeta = await crearTarjeta(registro, correo);
    await recuperacion.goto('/tarjeta/mi');
    await expect(recuperacion).toHaveURL(/\/tarjeta\/recuperar$/);
    await recuperacion.getByRole('textbox', { name: 'Correo' }).fill(correo);
    // El servidor exige 60 segundos entre los códigos de registro y de recuperación.
    await new Promise<void>((resolver) => setTimeout(resolver, 60_000));
    const desde = Date.now();
    await recuperacion.getByRole('button', { name: 'Enviarme un código' }).click();
    const codigo = await ultimoCodigo(correo, desde);
    await recuperacion.getByLabel('Dígito 1').click();
    await recuperacion.keyboard.type(codigo);

    await expect(recuperacion).toHaveURL(/\/tarjeta\/mi$/);
    const tarjeta = recuperacion.getByRole('region', { name: 'Tu código' });
    await expect(tarjeta.getByText(codigoTarjeta, { exact: true })).toBeVisible();
    await expect(recuperacion.getByRole('region', { name: 'Tu progreso' })).toBeVisible();
  } finally {
    await Promise.all([registro.close(), recuperacion.close()]);
  }
});
