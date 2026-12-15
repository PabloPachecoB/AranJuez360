// Ayudas compartidas por las pruebas del Sorteo Paseo (caja de un local y recepción).
import { expect, type Page } from '@playwright/test';
import { iniciarSesion, ultimoCodigo, USUARIOS } from './login';

export function enDias(n: number) {
  const d = new Date();
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** Deja un sorteo en curso (Bs 200 = 1 punto) desde el panel del admin, si no lo hay. */
export async function asegurarSorteo(page: Page) {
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

/** Una cédula distinta por persona de prueba: el sistema permite una sola tarjeta por cédula. */
export function cedulaUnica(sello = Date.now()): string {
  return String(1000000 + (sello % 9000000));
}

/** Registra un cliente nuevo en /tarjeta y devuelve el código de su QR. */
export async function crearTarjeta(page: Page, cedula?: string): Promise<string> {
  const sello = Date.now();
  const correo = `e2e.compras.${sello}@ejemplo.com`;
  await page.goto('/tarjeta');
  await page.getByLabel('Nombres').fill('Lucía');
  await page.getByLabel('Apellidos').fill('Prueba Compras');
  await page.getByLabel('Cédula de identidad').fill(cedula ?? cedulaUnica(sello));
  await page.getByLabel('Fecha de nacimiento').fill('1995-01-01');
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

/** Recepción marca la revisión de la factura (fecha, tienda del Paseo y apellido) antes de aprobar. */
export async function marcarRevision(page: Page) {
  const revision = page.getByRole('group', { name: 'Revisa la factura' });
  const casillas = revision.getByRole('checkbox');
  await expect(casillas).toHaveCount(3);
  for (const casilla of await casillas.all()) await casilla.check();
}
