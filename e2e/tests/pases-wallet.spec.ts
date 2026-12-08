// Pantalla «Pases Wallet» del admin: resumen por Wallet, filtros y la opción del menú marcada.
import { expect, test } from '@playwright/test';
import { iniciarSesion, USUARIOS } from '../utilidades/login';

test('el admin abre Pases Wallet desde el menú y ve el resumen por Wallet', async ({ page }) => {
  await iniciarSesion(page, USUARIOS.admin);
  await page.getByRole('link', { name: 'Pases Wallet' }).click();
  await expect(page).toHaveURL(/\/fidelizacion\/pases/);
  await expect(page.getByRole('heading', { name: 'Pases Wallet', level: 1 })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Google Wallet' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Apple Wallet' })).toBeVisible();
  // Solo la opción de esta pantalla queda marcada (no «Participantes y ranking»).
  await expect(page.getByRole('link', { name: 'Pases Wallet' })).toHaveAttribute('aria-current', 'page');
  await expect(page.getByRole('link', { name: 'Participantes y ranking' })).not.toHaveAttribute('aria-current', 'page');
  await page.getByLabel('Estado').selectOption('ERROR');
  await expect(page.getByRole('heading', { name: 'No hay pases con estos filtros' })
    .or(page.getByRole('region', { name: 'Lista de pases' }))).toBeVisible();
});
