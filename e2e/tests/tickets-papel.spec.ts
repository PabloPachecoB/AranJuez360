// Tickets de papel: quien llenó un ticket a mano entra con el enlace del WhatsApp, crea su tarjeta, registra el número
// y el admin lo confirma comparándolo con el papel. El cliente lo ve confirmado en su tarjeta.
import { expect, test } from '@playwright/test';
import { iniciarSesion, ultimoCodigo, USUARIOS } from '../utilidades/login';
import { asegurarSorteo, cedulaUnica } from '../utilidades/sorteo';

test('el cliente registra su ticket de papel con el enlace y el admin lo confirma', async ({ page, browser }) => {
  test.setTimeout(120_000);
  await asegurarSorteo(page);
  const sello = Date.now();
  const numero = String(sello).slice(-7); // la base e2e se reutiliza: un número nuevo en cada corrida
  const correo = `e2e.papel.${sello}@ejemplo.com`;

  // 1. Cliente sin tarjeta: el enlace le pide crearla y después lo devuelve a registrar su papel.
  const cliente = await browser.newPage();
  await cliente.goto('/tarjeta/papel');
  await expect(cliente.getByRole('heading', { name: 'Tu ticket de papel' })).toBeVisible();
  await cliente.getByRole('link', { name: 'Crear mi tarjeta' }).click();
  await cliente.getByLabel('Nombres').fill('Rosa');
  await cliente.getByLabel('Apellidos').fill('Papel Prueba');
  await cliente.getByLabel('Cédula de identidad').fill(cedulaUnica(sello));
  await cliente.getByLabel('Fecha de nacimiento').fill('1990-02-02');
  await cliente.getByRole('textbox', { name: 'Correo' }).fill(correo);
  await cliente.getByRole('textbox', { name: 'Celular' }).fill(`6${String(sello).slice(-7)}`);
  await cliente.getByText('Acepto los').click();
  const desde = Date.now() - 1000;
  await cliente.getByRole('button', { name: 'Crear mi tarjeta' }).click();
  const codigo = await ultimoCodigo(correo, desde);
  await cliente.getByLabel('Dígito 1').click();
  await cliente.keyboard.type(codigo);

  await expect(cliente).toHaveURL(/\/tarjeta\/papel$/);
  const form = cliente.getByRole('form', { name: 'Registrar ticket de papel' });
  await form.getByLabel('Número de tu ticket de papel').fill(numero);
  await form.getByRole('button', { name: 'Registrar mi ticket' }).click();
  await expect(cliente.getByRole('status')).toContainText(`Recibimos tu ticket N° ${numero}`);
  await expect(cliente.getByRole('list', { name: 'Tus tickets de papel' })).toContainText('Por confirmar');
  await expect(cliente.getByRole('link', { name: 'Ver mi tarjeta y guardarla en Wallet' })).toBeVisible();

  // 2. Admin: lo ve por confirmar con los datos verificados del cliente y lo confirma.
  await page.goto('/tickets-papel');
  await expect(page.getByRole('heading', { name: 'Tickets de papel' })).toBeVisible();
  const fila = page.getByRole('table', { name: 'Tickets de papel' }).getByRole('row').filter({ hasText: correo });
  await expect(fila.getByLabel(/Número de papel de/)).toHaveValue(numero);
  await expect(fila).toContainText('Sin cargar: mira la foto');
  await fila.getByRole('button', { name: 'Confirmar' }).click();
  await expect(page.getByRole('status').filter({ hasText: `Papel N° ${numero} confirmado a Rosa Papel Prueba` })).toBeVisible();

  // 3. El cliente lo ve confirmado en su tarjeta.
  await cliente.goto('/tarjeta/mi');
  await expect(cliente.getByRole('list', { name: 'Tus tickets de papel' })).toContainText(`Papel N° ${numero}`);
  await expect(cliente.getByRole('list', { name: 'Tus tickets de papel' })).toContainText('Confirmado');
});

test('solo el admin entra a Tickets de papel', async ({ page }) => {
  await iniciarSesion(page, USUARIOS.recepcion);
  await page.goto('/tickets-papel');
  await expect(page.getByRole('heading', { name: 'Tickets de papel' })).toHaveCount(0);
});
