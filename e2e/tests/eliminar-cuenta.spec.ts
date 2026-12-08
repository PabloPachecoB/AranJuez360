// Eliminar mi cuenta desde la web (enlace que exige Google Play). Se usa un cliente nuevo: no se tocan los de demo.
import { expect, test } from '@playwright/test';
import { ultimoCodigo } from '../utilidades/login';

const BACKEND = 'http://127.0.0.1:8002/api/v1';

test('un cliente elimina su cuenta desde /eliminar-cuenta y ya no puede entrar', async ({ page, request }) => {
  const sufijo = Date.now();
  const email = `borrar${sufijo}@correo.com`;
  const password = 'UnaClaveLarga-2026';

  // Cliente nuevo registrado por la API y con su correo verificado.
  const desde = Date.now() - 1000;
  const registro = await request.post(`${BACKEND}/auth/registro/`, {
    data: {
      first_name: 'Borra', last_name: 'Prueba', email, celular: '71234567',
      ci: String(sufijo).slice(-8), procedencia: 'CERCADO', fecha_nacimiento: '2000-01-15', ocupacion: 'UNIVERSITARIO', password, password_confirmacion: password,
      acepta_terminos: true,
    },
  });
  expect(registro.ok(), await registro.text()).toBeTruthy();
  const { desafio } = await registro.json();
  const codigoRegistro = await ultimoCodigo(email, desde);
  const verificado = await request.post(`${BACKEND}/auth/verificar-codigo/`, {
    data: { desafio, codigo: codigoRegistro },
  });
  expect(verificado.ok()).toBeTruthy();

  await page.goto('/eliminar-cuenta');
  await expect(page.getByRole('heading', { name: 'Eliminar mi cuenta' })).toBeVisible();
  await page.getByLabel('Correo').fill(email);
  await page.getByLabel('Contraseña').fill(password);
  const desde2 = Date.now();
  await page.getByRole('button', { name: 'Continuar' }).click();
  // El código del login, no el del registro (que se mandó un instante antes y ya se usó).
  let codigoLogin = '';
  await expect.poll(async () => (codigoLogin = await ultimoCodigo(email, desde2)) !== codigoRegistro, { timeout: 10_000 }).toBe(true);
  await page.getByLabel('Código').fill(codigoLogin);
  await page.getByRole('button', { name: 'Verificar' }).click();

  const boton = page.getByRole('button', { name: 'Eliminar mi cuenta para siempre' });
  await expect(boton).toBeDisabled();
  await page.getByLabel('Escribe ELIMINAR para confirmar').fill('eliminar');
  await boton.click();
  await expect(page.getByRole('status')).toContainText('tu cuenta fue eliminada');

  // Ya no puede iniciar sesión con esos datos.
  const login = await request.post(`${BACKEND}/auth/login/`, { data: { email, password } });
  expect(login.ok()).toBeFalsy();
});
