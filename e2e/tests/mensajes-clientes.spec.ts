// «Mensajes a clientes» del admin: escribir un aviso para todas las tarjetas de Wallet, con vista previa y confirmación.
import { expect, test } from '@playwright/test';
import { iniciarSesion, USUARIOS } from '../utilidades/login';

test('el admin abre Mensajes a clientes y ve la vista previa mientras escribe', async ({ page }) => {
  await iniciarSesion(page, USUARIOS.admin);
  await page.getByRole('link', { name: 'Mensajes a clientes' }).click();
  await expect(page).toHaveURL(/\/fidelizacion\/mensajes/);
  await expect(page.getByRole('heading', { name: 'Mensajes a clientes', level: 1 })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Mensajes a clientes' })).toHaveAttribute('aria-current', 'page');
  await expect(page.getByRole('link', { name: 'Participantes', exact: true })).not.toHaveAttribute('aria-current', 'page');

  const formulario = page.getByRole('form', { name: 'Nuevo mensaje' });
  await formulario.getByLabel('Título').fill('¡Faltan 3 días!');
  await formulario.getByLabel('Mensaje').fill('El sorteo es el sábado 20 a las 18:00.');
  const previa = page.getByRole('region', { name: 'Vista previa' });
  await expect(previa.getByText('¡Faltan 3 días!')).toBeVisible();
  await expect(previa.getByText('El sorteo es el sábado 20 a las 18:00.')).toBeVisible();
});

test('enviar pide confirmar a cuántas tarjetas llega', async ({ page }) => {
  // En el entorno de prueba nadie guardó su tarjeta en Wallet: se simula la respuesta del servidor para ver la
  // confirmación (el envío real está cubierto en backend/sorteo/tests/test_avisos_wallet.py).
  let enviado: unknown = null;
  const listado = { alcance: { google: 12, apple: 3 }, limites: { titulo: 40, texto: 300 }, mensajes: [] as unknown[] };
  await page.route('**/api/v1/sorteo/admin/mensajes/', async (ruta) => {
    if (ruta.request().method() === 'POST') {
      enviado = ruta.request().postDataJSON();
      listado.mensajes = [{ id: 1, titulo: 'Hola', texto: 'Mensaje de prueba', estado: 'TERMINADO', creado_en: new Date().toISOString(),
        terminado_en: new Date().toISOString(), creado_por: 'Administración', total: 12, enviados: 12, con_aviso: 11, errores: 0 }];
      await ruta.fulfill({ status: 201, json: listado.mensajes[0] });
    } else {
      await ruta.fulfill({ json: listado });
    }
  });
  await iniciarSesion(page, USUARIOS.admin);
  await page.getByRole('link', { name: 'Mensajes a clientes' }).click();
  const formulario = page.getByRole('form', { name: 'Nuevo mensaje' });
  const revisar = formulario.getByRole('button', { name: 'Revisar y enviar' });
  await expect(revisar).toBeDisabled();
  await formulario.getByLabel('Título').fill('Hola');
  await formulario.getByLabel('Mensaje').fill('Mensaje de prueba');
  await revisar.click();
  const confirmar = page.getByRole('alertdialog', { name: 'Confirmar envío' });
  await expect(confirmar).toContainText('15 tarjeta(s)');
  await confirmar.getByRole('button', { name: 'Sí, enviar a todos' }).click();
  await expect(page.getByText('Mensaje en camino', { exact: false })).toBeVisible();
  expect(enviado).toEqual({ titulo: 'Hola', texto: 'Mensaje de prueba' });
  await expect(page.getByRole('region', { name: 'Mensajes enviados' })).toContainText('12 de 12 · 11 con aviso');
});
