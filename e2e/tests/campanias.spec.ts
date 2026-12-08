// Panel del admin › Fidelización › Campañas del sorteo: el ciclo completo de un sorteo desde la web.
import { expect, test, type Page } from '@playwright/test';
import { iniciarSesion, USUARIOS } from '../utilidades/login';

function enDias(n: number) {
  const d = new Date();
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

async function ventana(page: Page, titulo: string) {
  const dialogo = page.getByRole('dialog', { name: titulo });
  await expect(dialogo).toBeVisible();
  return dialogo;
}

test.describe('Campañas del sorteo', () => {
  test('crear, lanzar, pausar, reanudar, extender y cerrar un sorteo', async ({ page }) => {
    const nombre = `Sorteo de prueba ${Date.now()}`;
    await iniciarSesion(page, USUARIOS.admin);
    await page.getByRole('link', { name: 'Campañas del sorteo' }).click();
    await expect(page).toHaveURL(/\/fidelizacion\/campanias/);
    await expect(page.getByRole('heading', { name: 'Campañas del sorteo' })).toBeVisible();
    await expect(page.getByRole('list', { name: 'Ciclo de un sorteo' })).toBeVisible();

    // 1. Borrador con regla nueva (Bs 500 = 1 punto).
    await page.getByRole('button', { name: 'Nueva campaña' }).first().click();
    let dialogo = await ventana(page, 'Nueva campaña');
    await dialogo.getByLabel('Nombre del sorteo').fill(nombre);
    await dialogo.getByLabel('Bs en compras por cada punto').fill('500');
    await expect(dialogo.getByText('Cada Bs 500 en compras aprobadas = 1 punto')).toBeVisible();
    await dialogo.getByLabel('Cierre').fill(enDias(30));
    await dialogo.getByLabel('Fecha del sorteo').fill(enDias(35));
    await dialogo.getByRole('button', { name: 'Crear borrador' }).click();
    await expect(page.getByText('Borrador creado.')).toBeVisible();

    // 2. Lanzar: queda en curso con la regla fija.
    const fila = page.getByRole('listitem').filter({ hasText: nombre });
    await fila.getByRole('button', { name: 'Lanzar' }).click();
    dialogo = await ventana(page, 'Lanzar sorteo');
    await expect(dialogo.getByText('Todos los clientes empiezan este sorteo con 0 puntos.')).toBeVisible();
    await dialogo.getByRole('button', { name: 'Lanzar sorteo' }).click();
    const enCurso = page.getByRole('region', { name: nombre });
    await expect(enCurso).toBeVisible();
    await expect(enCurso.getByText('Bs 500 = 1 punto')).toBeVisible();
    await expect(page.getByRole('listitem').filter({ hasText: 'En curso' }).and(page.locator('[aria-current="step"]'))).toBeVisible();

    // 3. Pausar pide motivo; luego reanudar.
    await enCurso.getByRole('button', { name: 'Pausar' }).click();
    dialogo = await ventana(page, 'Poner en pausa');
    await dialogo.getByLabel('Motivo').fill('Revisión de comprobantes');
    await dialogo.getByRole('button', { name: 'Pausar sorteo' }).click();
    await expect(enCurso.getByText('En pausa: las compras no suman puntos')).toBeVisible();
    await enCurso.getByRole('button', { name: 'Reanudar' }).click();
    dialogo = await ventana(page, 'Reanudar sorteo');
    await dialogo.getByRole('button', { name: 'Reanudar' }).click();
    await expect(page.getByText('Sorteo reanudado.')).toBeVisible();

    // 4. Extender: solo alarga, con motivo.
    await enCurso.getByRole('button', { name: 'Extender fechas' }).click();
    dialogo = await ventana(page, 'Extender fechas');
    await dialogo.getByLabel('Nuevo cierre').fill(enDias(40));
    await dialogo.getByLabel('Nueva fecha del sorteo').fill(enDias(45));
    await dialogo.getByLabel('Motivo').fill('Pedido de los locales');
    await dialogo.getByRole('button', { name: 'Guardar fechas nuevas' }).click();
    await expect(page.getByText('Sorteo extendido.')).toBeVisible();
    await enCurso.getByText(/Ver historial/).click();
    await expect(enCurso.getByText('Pedido de los locales')).toBeVisible();

    // 5. Cerrar antes de tiempo: motivo y confirmación; pasa a «Sorteos anteriores».
    await enCurso.getByRole('button', { name: 'Cerrar sorteo' }).click();
    dialogo = await ventana(page, 'Cerrar sorteo');
    const cerrar = dialogo.getByRole('button', { name: 'Cerrar sorteo' });
    await expect(cerrar).toBeDisabled();
    await dialogo.getByLabel('Motivo').fill('Fin de la prueba');
    await dialogo.getByLabel('Entiendo que este sorteo no se puede volver a abrir.').check();
    await cerrar.click();
    await expect(page.getByRole('heading', { name: 'No hay sorteo en curso' })).toBeVisible();
    const anteriores = page.getByRole('region', { name: 'Sorteos anteriores' });
    await expect(anteriores.getByText(nombre)).toBeVisible();
    await expect(anteriores.getByRole('button', { name: 'Reanudar' })).toHaveCount(0);
  });
});
