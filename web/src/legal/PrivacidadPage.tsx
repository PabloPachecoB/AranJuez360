import { useEffect } from "react";

const ACTUALIZADA = "11 de diciembre de 2026";
const CORREO_PRIVACIDAD = "paseoaranjuez360@paseoaranjuez.com";

/**
 * Política de privacidad pública (issue #23, "fase-3 preparar"). La exigen Google Play y la App Store.
 * Debe coincidir con lo que el código realmente hace; si cambia algo de esto, actualizar la página:
 * - permisos: app/app.json (cámara, Face ID/huella, micrófono);
 * - cuenta de la app: backend/usuarios/models.py (Usuario);
 * - Sorteo Paseo: backend/sorteo/models.py (CuentaFidelizacion, con cédula y fecha de nacimiento para el
 *   cupón: backend/sorteo/identidad.py y tickets_pdf.py) y el pase de Google Wallet
 *   (backend/fidelizacion/wallet_google.py: código, puntos y solo el primer nombre);
 * - terceros: correo por SMTP (EMAIL_*), Google Wallet, y el modelo de IA de Jarvis (LLM_PROVIDER / QWEN_*).
 */
export function PrivacidadPage() {
  useEffect(() => {
    const anterior = document.title;
    document.title = "Política de privacidad · Paseo Aranjuez 360";
    return () => {
      document.title = anterior;
    };
  }, []);

  return (
    <main className="min-h-screen bg-background text-on-surface px-space-md py-space-lg">
      <div className="max-w-2xl mx-auto flex flex-col gap-space-lg">
        <div className="flex flex-col items-center gap-1 text-center mb-space-sm">
          <img src="/logo-360.svg" alt="Paseo Aranjuez 360" className="w-48 max-w-full" />
          <h1 className="font-headline-sm text-headline-sm text-primary">Política de privacidad</h1>
          <p className="font-body-sm text-body-sm text-on-surface-variant">
            Paseo Aranjuez 360 — última actualización: {ACTUALIZADA}
          </p>
        </div>

        <p className="font-body-md text-body-md text-on-surface-variant">
          Esta política explica qué datos guarda Paseo Aranjuez 360 (la app, la web y la tarjeta del Sorteo Paseo),
          para qué los usa y con quién los comparte.
        </p>

        <Seccion titulo="Qué datos guardamos">
          <p><strong>Si creas una cuenta en la app o en la web:</strong></p>
          <Lista
            items={[
              "Nombre, apellido y correo electrónico.",
              "Celular, si lo registras.",
              "Carnet de identidad (CI), solo si tu cuenta lo requiere, por ejemplo para empresas o cajeros.",
              "NIT y fecha de nacimiento, si decides darlos; son opcionales.",
              "Procedencia y ocupación, si decides compartirlas; son opcionales.",
              "Tu saldo de Paseo Points y el historial de tus compras, pedidos y canjes en los negocios del Paseo.",
              "Tus conversaciones con Jarvis, si lo usas, para que puedas volver a verlas.",
            ]}
          />
          <p>
            <strong>Si te registras para el Sorteo Paseo</strong> (con ese registro creas tu cuenta Paseo Aranjuez 360,
            que luego podrás usar en la app del Paseo sin volver a registrarte):
          </p>
          <Lista
            items={[
              "Nombres, apellidos, correo y celular, y cuándo verificaste cada uno.",
              "Cédula de identidad (con complemento, si tiene) y fecha de nacimiento. Las pedimos al registrarte porque van impresas en tus cupones del sorteo y sirven para comprobar la identidad de quien gane.",
              "Cuándo aceptaste los términos del sorteo.",
              "Tus compras validadas para el sorteo: monto, número y foto del comprobante, en qué negocio y cuándo.",
              "Tus puntos y participaciones, y los tickets numerados que te tocan en cada campaña.",
            ]}
          />
          <p>No pedimos ni guardamos números de tarjeta bancaria ni contraseñas de otras cuentas.</p>
        </Seccion>

        <Seccion titulo="Permisos que pide la app y para qué">
          <Lista
            items={[
              <span key="camara"><strong>Cámara:</strong> para escanear el código QR de los negocios y sumar Paseo Points. Los negocios también la usan para escanear la tarjeta del sorteo.</span>,
              <span key="bio"><strong>Huella o Face ID:</strong> para que entres a tu cuenta sin escribir tu contraseña cada vez. Lo verifica tu celular: nunca nos llega tu huella ni tu cara.</span>,
              <span key="mic"><strong>Micrófono:</strong> para enviarle notas de voz a Jarvis, el asistente del Paseo, si decides usar esa función.</span>,
            ]}
          />
          <p>Puedes usar la app sin dar ninguno de estos permisos; solo no vas a poder usar esa función en particular.</p>
        </Seccion>

        <Seccion titulo="Para qué usamos tus datos">
          <Lista
            items={[
              "Darte acceso a tu cuenta, a tu saldo de puntos y a tu tarjeta del sorteo.",
              "Que, cuando la app del Paseo esté disponible, entres con el mismo correo que verificaste y encuentres tu cuenta ya creada con los datos de tu tarjeta, sin llenarlos de nuevo. Usar la app es opcional.",
              "Enviarte los códigos para verificar tu correo o tu celular y para recuperar tu tarjeta.",
              "Validar tus compras y canjes en los negocios del Paseo, y evitar fraudes o tarjetas repetidas.",
              "Enviarte por correo tus cupones del sorteo en PDF, con tus tickets, tu nombre, tu cédula y tu fecha de nacimiento.",
              "Hacer el sorteo, comprobar con tu cédula que quien gana es el titular de la tarjeta y contactarlo.",
              "Que Jarvis te responda y te recomiende según tus pedidos y lo que le cuentes, si hablas con él.",
              "Mejorar el servicio del Paseo con estadísticas generales (por ejemplo, de qué zona vienen más visitantes).",
            ]}
          />
          <p>No vendemos tus datos.</p>
        </Seccion>

        <Seccion titulo="Con quién se comparten">
          <Lista
            items={[
              <span key="negocios"><strong>Negocios del Paseo:</strong> al escanear tu tarjeta o validar una compra ven solo tu nombre reducido (por ejemplo, «María G.») y el monto de esa compra; nunca tu correo, tu celular, tu cédula ni tu fecha de nacimiento.</span>,
              <span key="admin"><strong>Administración del Paseo:</strong> puede revisar las cuentas, las compras y los puntos para auditar el sorteo y evitar fraudes.</span>,
              <span key="sorteo"><strong>Sistema del sorteo final:</strong> al cerrar la campaña, la administración entrega la lista de tickets válidos (número, nombres, apellidos, cédula y celular) a quien realiza el sorteo, solo para elegir y comprobar a los ganadores. Esa entrega queda registrada.</span>,
              <span key="google"><strong>Google:</strong> si guardas tu tarjeta en Google Wallet, Google recibe lo que se ve en ella: un código opaco, tus puntos, participaciones, cuánto te falta, la fecha del sorteo y tu primer nombre. Nunca tu correo, tu celular, tu cédula, tu fecha de nacimiento ni en qué local compraste. Google trata esos datos según su propia política de privacidad.</span>,
              <span key="correo"><strong>Proveedor de correo:</strong> los códigos de verificación y tus cupones en PDF se envían por un servicio de correo electrónico, que recibe tu correo y el mensaje. El PDF va solo al correo que verificaste, no se guarda en ningún enlace público y nadie más puede descargarlo.</span>,
              <span key="ia"><strong>Proveedor de inteligencia artificial:</strong> los mensajes y las notas de voz que le envías a Jarvis se procesan con un modelo de IA, que puede funcionar en un servicio en la nube. No le envíes datos sensibles.</span>,
            ]}
          />
          <p>Fuera de estos casos, solo compartiríamos datos si una autoridad competente lo exige por ley.</p>
        </Seccion>

        <Seccion titulo="Cuánto tiempo guardamos tus datos">
          <p>
            Mientras tu cuenta o tu tarjeta estén activas. Si das de baja tu tarjeta del sorteo, borramos tus datos
            personales, incluidas tu cédula y tu fecha de nacimiento. Si pides que eliminemos tu cuenta, también;
            podemos conservar un registro mínimo de las compras y transacciones ya validadas por temas contables y
            para la auditoría del sorteo.
          </p>
        </Seccion>

        <Seccion titulo="Cómo los protegemos">
          <p>
            Usamos conexiones cifradas, los códigos de la tarjeta se pueden revocar y los accesos de los negocios y
            del personal del Paseo están limitados a lo que cada uno necesita.
          </p>
        </Seccion>

        <Seccion titulo="Tus derechos">
          <Lista
            items={[
              "Pedir que te mostremos qué datos tenemos tuyos.",
              "Pedir que corrijamos algo que esté mal.",
              "Pedir que borremos tu cuenta, tu tarjeta del sorteo y tus datos personales.",
              "Quitar en cualquier momento los permisos de cámara, micrófono o huella desde los ajustes de tu celular.",
            ]}
          />
          <p>
            Tu cuenta de la app la puedes eliminar tú mismo: en la app (toca tu foto de perfil → «Eliminar mi
            cuenta») o en{" "}
            <a className="text-primary underline" href="/eliminar-cuenta">esta página</a>. Tu tarjeta del sorteo
            también: entra a <a className="text-primary underline" href="/tarjeta/mi">tu tarjeta</a> → «Dar de baja mi
            tarjeta».
          </p>
          <p>
            Para cualquiera de las otras opciones, escríbenos a{" "}
            <a className="text-primary underline" href={`mailto:${CORREO_PRIVACIDAD}`}>
              {CORREO_PRIVACIDAD}
            </a>
            .
          </p>
        </Seccion>

        <Seccion titulo="Menores de edad">
          <p>
            Cada sorteo del Paseo fija en sus bases una edad mínima para participar (por ejemplo, 18 años): la fecha de
            nacimiento se pide para comprobarlo. Si eres
            menor de 18 años, usa la app con el permiso de tu madre, padre o tutor. Si crees que un menor nos dio datos
            sin ese permiso, escríbenos y los borraremos.
          </p>
        </Seccion>

        <Seccion titulo="Cambios a esta política">
          <p>
            Si cambiamos algo importante, lo vamos a avisar en la app y en la web antes de que entre en vigencia, y
            actualizaremos la fecha de arriba.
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
