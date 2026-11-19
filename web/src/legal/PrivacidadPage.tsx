const HOY = "19 de noviembre de 2026";

/**
 * Política de privacidad pública (issue #23, "fase-3 preparar"). La exige tanto
 * Google Play como la App Store para publicar la app. Describe los permisos
 * reales que pide app/app.json (cámara, biometría/huella, micrófono) y los
 * datos que guarda backend/usuarios/models.py (Usuario).
 */
export function PrivacidadPage() {
  return (
    <main className="min-h-screen bg-background text-on-surface px-space-md py-space-lg">
      <div className="max-w-2xl mx-auto flex flex-col gap-space-lg">
        <div className="flex flex-col items-center gap-1 text-center mb-space-sm">
          <img src="/logo-360.svg" alt="Paseo Aranjuez 360" className="w-48 max-w-full" />
          <h1 className="font-headline-sm text-headline-sm text-primary">Política de privacidad</h1>
          <p className="font-body-sm text-body-sm text-on-surface-variant">
            Paseo Aranjuez 360 — última actualización: {HOY}
          </p>
        </div>

        <Seccion titulo="Qué datos guardamos">
          <p>Cuando creas tu cuenta en la app o en la web guardamos:</p>
          <Lista
            items={[
              "Nombre, apellido y correo electrónico.",
              "Celular (si lo registras).",
              "Carnet de identidad (CI), solo si tu cuenta lo requiere, por ejemplo para empresas o cajeros.",
              "Tu saldo de Paseo Points y el historial de compras y canjes validados en los negocios del Paseo.",
              "Procedencia y ocupación, si decides compartirlas; son opcionales.",
            ]}
          />
          <p>No pedimos ni guardamos tu número de tarjeta ni contraseñas de otras cuentas.</p>
        </Seccion>

        <Seccion titulo="Permisos que pide la app y para qué">
          <Lista
            items={[
              <span key="camara"><strong>Cámara:</strong> para escanear el código QR de los negocios y sumar Paseo Points.</span>,
              <span key="bio"><strong>Huella o Face ID:</strong> para que entres a tu cuenta sin escribir tu contraseña cada vez. Se queda en tu celular — nunca nos llega tu huella ni tu cara.</span>,
              <span key="mic"><strong>Micrófono:</strong> para enviarle notas de voz a Jarvis, el asistente del Paseo, si decides usar esa función.</span>,
            ]}
          />
          <p>Puedes usar la app sin dar ninguno de estos permisos; solo no vas a poder usar esa función en particular.</p>
        </Seccion>

        <Seccion titulo="Para qué usamos tus datos">
          <Lista
            items={[
              "Darte acceso a tu cuenta y a tu saldo de puntos.",
              "Validar tus compras y canjes en los negocios del Paseo.",
              "Que Jarvis te recomiende según tus pedidos y tu ánimo, si hablas con él.",
              "Mejorar el servicio del Paseo (por ejemplo, saber de qué zona vienen más visitantes).",
            ]}
          />
          <p>No vendemos tus datos ni se los compartimos a nadie fuera del Paseo Aranjuez.</p>
        </Seccion>

        <Seccion titulo="Con quién se comparte">
          <p>
            Los negocios del Paseo donde haces una compra ven tu nombre reducido y el monto de esa
            compra, para poder aprobarla — nunca tu correo ni tu celular. El equipo administrador del
            Paseo puede auditar las compras y los puntos para evitar fraude.
          </p>
        </Seccion>

        <Seccion titulo="Sorteo Paseo (tarjeta en Wallet)">
          <p>
            Si te unes al Sorteo Paseo, tu tarjeta en Google Wallet o Apple Wallet muestra solo un
            código opaco, tus puntos, participaciones y la fecha del sorteo — nunca tu correo, celular
            ni en qué local compraste.
          </p>
        </Seccion>

        <Seccion titulo="Cuánto tiempo guardamos tus datos">
          <p>
            Mientras tu cuenta esté activa. Si pides que la eliminemos, borramos tus datos personales;
            podemos conservar un registro mínimo de las transacciones ya validadas por temas contables.
          </p>
        </Seccion>

        <Seccion titulo="Tus derechos">
          <Lista
            items={[
              "Pedir que te mostremos qué datos tenemos tuyos.",
              "Pedir que corrijamos algo que esté mal.",
              "Pedir que borremos tu cuenta y tus datos personales.",
            ]}
          />
          <p>
            Para cualquiera de estas opciones, escríbenos a{" "}
            <a className="text-primary underline" href="mailto:soporte@paseo.bo">
              soporte@paseo.bo
            </a>
            .
          </p>
        </Seccion>

        <Seccion titulo="Cambios a esta política">
          <p>
            Si cambiamos algo importante, lo vamos a avisar dentro de la app antes de que entre en
            vigencia.
          </p>
        </Seccion>
      </div>
    </main>
  );
}

function Seccion({ titulo, children }: { titulo: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <h2 className="font-headline-sm text-headline-sm text-on-surface">{titulo}</h2>
      <div className="font-body-md text-body-md text-on-surface-variant flex flex-col gap-2">{children}</div>
    </section>
  );
}

function Lista({ items }: { items: React.ReactNode[] }) {
  return (
    <ul className="list-disc pl-space-md flex flex-col gap-1">
      {items.map((item, i) => (
        <li key={i}>{item}</li>
      ))}
    </ul>
  );
}
