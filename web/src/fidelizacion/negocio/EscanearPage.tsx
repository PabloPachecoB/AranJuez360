import { useCallback, useEffect, useRef, useState } from "react";
import { devolverCompra, historialLocal, registrarCompra, resolverCodigo } from "./api";
import { ErrorRed, type ClienteResuelto, type CompraRegistrada, type EstadoWallet, type ModoEscaner } from "./tipos";
import { leerQrFactura } from "./facturaQr";
import { TIPOS_FOTO, prepararFotoTicket } from "./fotoTicket";
import { ACEPTA_FACTURA, avisoLectura, leerArchivoFactura } from "./facturaArchivo";
import { RevisionFactura } from "./RevisionFactura";
import { nuevaClave } from "../clave";
import { useEscanerQR, type EstadoCamara } from "./useEscanerQR";
import { VisorQr } from "./VisorQr";
import { QrRegistroCliente } from "./QrRegistroCliente";
import { AtencionPresencial } from "./AtencionPresencial";
import { ImpresionRecepcion, type ParaImprimir } from "./ImpresionRecepcion";
import { DatosCuponRecepcion } from "./DatosCuponRecepcion";
import { CampoCuf } from "../components/CampoCuf";

type Paso = "buscar" | "formulario" | "confirmar" | "resultado";

const inputClase =
  "h-12 px-4 bg-surface-container-low rounded-lg font-body-md text-body-md text-on-surface focus:outline-none focus:ring-2 focus:ring-primary transition-all";
const labelClase = "flex flex-col gap-1.5 font-label-md text-label-md text-on-surface font-semibold";
const botonPrimario =
  "h-12 px-space-lg rounded-lg bg-primary text-on-primary font-headline-sm text-headline-sm disabled:opacity-60";
const botonSecundario =
  "h-12 px-space-lg rounded-lg border-2 border-outline-variant text-on-surface font-label-md text-label-md";

/** Acepta "150", "150.5" o "150,50" (hasta 2 decimales) y exige un monto mayor que cero. */
function analizarMonto(texto: string): { valor: number | null; error: string | null } {
  const limpio = texto.trim().replace(",", ".");
  if (!limpio) return { valor: null, error: null };
  if (!/^\d{1,7}(\.\d{1,2})?$/.test(limpio)) {
    return { valor: null, error: "Escribe un monto válido en Bs, con hasta 2 decimales. Ej.: 150 o 150,50." };
  }
  const valor = Number(limpio);
  if (valor <= 0) return { valor: null, error: "El monto debe ser mayor a Bs 0." };
  return { valor, error: null };
}

/** «150.5» → «Bs 150,50». */
function formatearMonto(valor: number): string {
  return `Bs ${valor.toLocaleString("es-BO", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

const mensajeError = "font-body-sm text-body-sm text-error";

/** Tras rechazar un QR, se ignora ese mismo código durante este tiempo. */
const PAUSA_TRAS_RECHAZO_MS = 4000;

const botonSobreVideo =
  "h-10 px-space-md rounded-lg border-2 border-white text-white font-label-md text-label-md";

/** Qué decirle al operador según el estado de la cámara. */
const MENSAJES_CAMARA: Partial<Record<EstadoCamara, string>> = {
  "pidiendo-permiso": "Pidiendo permiso de cámara...",
  "permiso-denegado":
    "No diste permiso de cámara. Dale permiso desde el candado junto a la dirección del navegador, o usa \"Escribir código\".",
  "sin-https":
    "La cámara solo funciona en una página segura (https). Usa \"Escribir código\" o abre la página con https.",
  "sin-soporte": "Este navegador no permite usar la cámara. Usa \"Escribir código\".",
  "sin-camara": "No se encontró una cámara en este dispositivo. Usa \"Escribir código\".",
  ocupada: "La cámara está en uso por otra aplicación. Ciérrala y reintenta, o usa \"Escribir código\".",
  error: "No se pudo abrir la cámara. Reintenta o usa \"Escribir código\".",
};

/** Estados en los que volver a intentar puede funcionar (si el permiso está bloqueado, no). */
const CAMARA_REINTENTABLE: EstadoCamara[] = ["sin-camara", "ocupada", "error"];

const TEXTO_WALLET: Record<EstadoWallet, { texto: string; clase: string }> = {
  sincronizado: { texto: "Tarjeta al día", clase: "text-secondary" },
  pendiente: { texto: "La tarjeta Wallet se actualiza sola en unos minutos", clase: "text-on-surface-variant" },
  sin_wallet: { texto: "El cliente ve sus puntos en su tarjeta web", clase: "text-on-surface-variant" },
};

/**
 * Escáner y aprobación de compras del Sorteo Paseo para NEGOCIO y CAJERO (issue #45).
 * Todo es real (api.ts → backend/sorteo/compras.py): el servidor decide si la compra suma
 * (sorteo en curso, dentro de sus fechas, comprobante no repetido en el local).
 */
// `visible` en false = la pantalla está oculta (p. ej. recepción mirando otra pestaña): se conserva lo escrito,
// pero las cámaras se apagan y se reactivan al volver.
export function EscanearPage({ modo = "caja", visible = true }: { modo?: ModoEscaner; visible?: boolean } = {}) {
  // Recepción del Paseo: valida facturas de cualquier local (NIT + número, leídos del QR de la factura)
  // y entrega tickets numerados. La foto es opcional: la factura en papel está en la mano.
  const recepcion = modo === "recepcion";
  const [paso, setPaso] = useState<Paso>("buscar");
  const [modoEntrada, setModoEntrada] = useState<"camara" | "manual">("camara");
  const [verQrRegistro, setVerQrRegistro] = useState(false);
  // Recepción imprime la tarjeta física o los tickets de quien no usa el celular (ver ImpresionRecepcion).
  const [imprimir, setImprimir] = useState<ParaImprimir | null>(null);
  const terminarImpresion = useCallback(() => setImprimir(null), []);
  const [codigoManual, setCodigoManual] = useState("");
  const [buscando, setBuscando] = useState(false);
  const [errorBusqueda, setErrorBusqueda] = useState<string | null>(null);
  const [cliente, setCliente] = useState<ClienteResuelto | null>(null);

  const [comprobante, setComprobante] = useState("");
  const [nit, setNit] = useState("");
  const [cuf, setCuf] = useState("");
  const [fechaFactura, setFechaFactura] = useState("");
  const [leyendoFactura, setLeyendoFactura] = useState(false);
  const [avisoFactura, setAvisoFactura] = useState<{ texto: string; error: boolean } | null>(null);
  const [monto, setMonto] = useState("");
  const [foto, setFoto] = useState<File | null>(null);
  const [fotoUrl, setFotoUrl] = useState<string | null>(null);
  const [errorFoto, setErrorFoto] = useState<string | null>(null);
  const [leyendoArchivo, setLeyendoArchivo] = useState(false);
  const [revisada, setRevisada] = useState(false);

  const [registrando, setRegistrando] = useState(false);
  const [errorRegistro, setErrorRegistro] = useState<string | null>(null);
  // Si el fallo fue de red, la compra pudo guardarse: se reintenta con la misma clave, sin duplicar.
  const [fallaDeRed, setFallaDeRed] = useState(false);
  const [resultado, setResultado] = useState<CompraRegistrada | null>(null);
  const [historial, setHistorial] = useState<CompraRegistrada[]>([]);
  const [errorHistorial, setErrorHistorial] = useState<string | null>(null);
  // Devolución: qué compra se está devolviendo, con su motivo.
  const [devolviendo, setDevolviendo] = useState<number | null>(null);
  const [motivoDevolucion, setMotivoDevolucion] = useState("");
  const [enviandoDevolucion, setEnviandoDevolucion] = useState(false);

  const yaDetectado = useRef(false);
  const rechazado = useRef<{ valor: string; hasta: number }>({ valor: "", hasta: 0 });
  // La misma clave en cada reintento de la misma compra; cambia al corregir datos o empezar otra.
  const claveCompra = useRef(nuevaClave());
  // Candado inmediato contra doble clic: el estado de React tarda un ciclo en reflejarse.
  const enCurso = useRef(false);

  async function buscarCodigo(codigo: string) {
    if (!codigo || buscando) return;
    setBuscando(true);
    setErrorBusqueda(null);
    try {
      const encontrado = await resolverCodigo(codigo.trim());
      setCliente(encontrado);
      setPaso("formulario");
    } catch (err) {
      setErrorBusqueda(err instanceof Error ? err.message : "No se pudo verificar el código.");
      // La cámara puede seguir viendo el mismo QR rechazado: no se vuelve a consultar de inmediato
      // (evita parpadeo del aviso y gastar el límite de consultas del servidor).
      rechazado.current = { valor: codigo.trim(), hasta: Date.now() + PAUSA_TRAS_RECHAZO_MS };
      yaDetectado.current = false; // deja que la cámara vuelva a intentar con otro QR
    } finally {
      setBuscando(false);
    }
  }

  const { videoRef, estado: estadoCamara, reintentar: reintentarCamara, lento, linterna, alternarLinterna } = useEscanerQR(
    visible && paso === "buscar" && modoEntrada === "camara",
    (valor) => {
      if (yaDetectado.current) return;
      if (rechazado.current.valor === valor.trim() && Date.now() < rechazado.current.hasta) return;
      yaDetectado.current = true;
      buscarCodigo(valor);
    },
  );

  // Recepción: la cámara lee el QR impreso en la factura y llena NIT y número (y el monto si viene).
  const camaraFactura = useEscanerQR(
    visible && paso === "formulario" && leyendoFactura,
    (valor) => {
      const datos = leerQrFactura(valor);
      if (!datos) {
        setAvisoFactura({
          texto: "Ese QR no es de una factura (¿es la tarjeta del cliente?). Apunta al QR impreso en la factura, o escribe el NIT y el número a mano.",
          error: true,
        });
        return;
      }
      setNit(datos.nit);
      setCuf(datos.cuf ?? "");
      setComprobante(datos.numero);
      if (datos.monto) setMonto((m) => m || datos.monto!.replace(".", ","));
      if (datos.fecha) setFechaFactura(datos.fecha);
      setLeyendoFactura(false);
      navigator.vibrate?.(80);
      setAvisoFactura({
        texto: datos.monto ? "Factura leída. Revisa que el monto coincida." : "Factura leída. Escribe el monto total de la factura.",
        error: false,
      });
    },
  );

  // Al volver a «buscar» se recarga el historial del local (incluye la compra recién aprobada).
  useEffect(() => {
    if (paso !== "buscar") return;
    yaDetectado.current = false;
    let vigente = true;
    historialLocal(modo)
      .then((lista) => {
        if (!vigente) return;
        setHistorial(lista);
        setErrorHistorial(null);
      })
      .catch((err: unknown) => {
        if (vigente) setErrorHistorial(err instanceof Error ? err.message : "No se pudo cargar el historial.");
      });
    return () => {
      vigente = false;
    };
  }, [paso, modo]);

  async function confirmarDevolucion(id: number) {
    if (enviandoDevolucion) return;
    setEnviandoDevolucion(true);
    setErrorHistorial(null);
    try {
      const devuelta = await devolverCompra(id, motivoDevolucion.trim());
      setHistorial((h) => h.map((c) => (c.id === id ? devuelta : c)));
      setDevolviendo(null);
      setMotivoDevolucion("");
    } catch (err) {
      setErrorHistorial(err instanceof Error ? err.message : "No se pudo devolver la compra.");
    } finally {
      setEnviandoDevolucion(false);
    }
  }

  useEffect(() => {
    return () => {
      if (fotoUrl) URL.revokeObjectURL(fotoUrl);
    };
  }, [fotoUrl]);

  /** Limpia la factura (no el cliente): para validar otra factura de la misma persona. */
  function limpiarFactura() {
    setComprobante("");
    setNit("");
    setCuf("");
    setFechaFactura("");
    setMonto("");
    setFoto(null);
    setFotoUrl(null);
    setErrorFoto(null);
    setErrorRegistro(null);
    setFallaDeRed(false);
    setResultado(null);
    setLeyendoFactura(false);
    setAvisoFactura(null);
    claveCompra.current = nuevaClave();
  }

  function otraFacturaMismoCliente() {
    limpiarFactura();
    setPaso("formulario");
  }

  function reiniciar() {
    setPaso("buscar");
    setImprimir(null);
    setCliente(null);
    setCodigoManual("");
    setNit("");
    setFechaFactura("");
    setLeyendoFactura(false);
    setAvisoFactura(null);
    setComprobante("");
    setMonto("");
    setFoto(null);
    setFotoUrl(null);
    setErrorFoto(null);
    setErrorRegistro(null);
    setFallaDeRed(false);
    setResultado(null);
    claveCompra.current = nuevaClave();
  }

  // Elegir una foto: solo JPG o PNG de hasta 5 MB. Si no cumple, no se guarda y se avisa.
  async function elegirFoto(archivo: File | undefined) {
    setErrorFoto(null);
    if (!archivo) return; // Cancelar el selector no borra la foto ya elegida.
    if (!TIPOS_FOTO.includes(archivo.type)) {
      setErrorFoto("La foto debe ser JPG o PNG.");
      return;
    }
    const lista = await prepararFotoTicket(archivo);
    if ("error" in lista) {
      setErrorFoto(lista.error);
      return;
    }
    setFoto(lista.archivo);
    setFotoUrl(URL.createObjectURL(lista.archivo));
  }

  // Recepción: el PDF de la factura (o una foto guardada) que el cliente trae en el celular o mandó por WhatsApp.
  // Se lee el QR y, en los PDF, también el monto y la fecha; la primera página queda como foto de la factura.
  async function leerArchivo(archivo: File | undefined) {
    setErrorFoto(null);
    if (!archivo) return;
    setLeyendoArchivo(true);
    try {
      const leida = await leerArchivoFactura(archivo);
      if ("error" in leida) {
        setErrorFoto(leida.error);
        return;
      }
      setFoto(leida.imagen);
      setFotoUrl(URL.createObjectURL(leida.imagen));
      if (leida.qr) {
        setNit(leida.qr.nit);
        setCuf(leida.qr.cuf ?? "");
        setComprobante(leida.qr.numero);
      }
      const montoLeido = leida.qr?.monto?.replace(".", ",") ?? leida.monto;
      if (montoLeido) setMonto((m) => m || montoLeido);
      const fechaLeida = leida.qr?.fecha ?? leida.fecha;
      if (fechaLeida) setFechaFactura(fechaLeida);
      setAvisoFactura({ texto: avisoLectura(leida), error: !leida.qr });
    } finally {
      setLeyendoArchivo(false);
    }
  }

  const montoAnalizado = analizarMonto(monto);
  const comprobanteValido = comprobante.trim().length > 0;
  const nitValido = nit.replace(/\D/g, "").length >= 5;
  const formularioListo =
    comprobanteValido && montoAnalizado.valor !== null && (recepcion ? nitValido && !!fechaFactura : foto !== null);

  async function confirmarAprobacion() {
    if (enCurso.current || !cliente || montoAnalizado.valor === null) return;
    enCurso.current = true;
    setRegistrando(true);
    setErrorRegistro(null);
    setFallaDeRed(false);
    try {
      const compra = await registrarCompra({
        codigo: cliente.codigo,
        comprobante: comprobante.trim(),
        cuf,
        monto: montoAnalizado.valor.toFixed(2),
        clave: claveCompra.current,
        foto,
        nitEmisor: recepcion ? nit.replace(/\D/g, "") : undefined,
        fechaFactura: recepcion ? fechaFactura : undefined,
        facturaRevisada: recepcion ? revisada : undefined,
      }, modo);
      setResultado(compra);
      setPaso("resultado");
    } catch (err) {
      setErrorRegistro(err instanceof Error ? err.message : "No se pudo registrar la compra.");
      setFallaDeRed(err instanceof ErrorRed);
    } finally {
      enCurso.current = false;
      setRegistrando(false);
    }
  }

  return (
    <div className="max-w-md mx-auto flex flex-col gap-space-lg">
      {imprimir && visible && <ImpresionRecepcion que={imprimir} alTerminar={terminarImpresion} />}
      <h1 className="font-headline-sm text-headline-sm text-primary">
        {recepcion ? "Sorteo Paseo · validar facturas" : "Sorteo Paseo · registrar compra"}
      </h1>

      {paso === "buscar" && (
        <div className="flex flex-col gap-space-md">
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setModoEntrada("camara")}
              className={`flex-1 h-10 rounded-lg font-label-md text-label-md ${modoEntrada === "camara" ? "bg-primary text-on-primary" : "bg-surface-container-low text-on-surface-variant"}`}
            >
              Escanear QR
            </button>
            <button
              type="button"
              onClick={() => setModoEntrada("manual")}
              className={`flex-1 h-10 rounded-lg font-label-md text-label-md ${modoEntrada === "manual" ? "bg-primary text-on-primary" : "bg-surface-container-low text-on-surface-variant"}`}
            >
              Escribir código
            </button>
          </div>

          {/* Cliente sin tarjeta. En caja: se registra en SU celular con este QR (el cajero no escribe sus datos).
              En recepción, además: buscarla por el carnet o registrarla en el mostrador (atención en persona). */}
          <button
            type="button"
            onClick={() => setVerQrRegistro((v) => !v)}
            aria-expanded={verQrRegistro}
            className="h-10 rounded-lg border border-outline-variant font-label-md text-label-md text-on-surface"
          >
            {verQrRegistro
              ? recepcion ? "Ocultar" : "Ocultar QR de registro"
              : recepcion ? "No trae su tarjeta o no usa celular" : "El cliente no tiene tarjeta"}
          </button>
          {verQrRegistro && recepcion && (
            <AtencionPresencial
              alEncontrar={(tarjeta) => {
                setVerQrRegistro(false);
                buscarCodigo(tarjeta.codigo);
              }}
            />
          )}
          {verQrRegistro && !recepcion && (
            <div className="rounded-xl bg-surface-container-low p-space-md">
              <QrRegistroCliente />
              <p className="mt-space-sm font-body-sm text-body-sm text-on-surface-variant">
                Cuando el cliente ya tenga su tarjeta, escanea su QR y registra la compra como siempre: esta compra
                también le suma.
              </p>
            </div>
          )}

          {modoEntrada === "camara" && (
            <VisorQr
              videoRef={videoRef}
              estado={estadoCamara}
              lento={lento}
              linterna={linterna}
              alternarLinterna={alternarLinterna}
              indicacion="Pon el QR de la tarjeta del cliente dentro del cuadro"
              consejo="¿No lo lee? Sube el brillo del celular del cliente y acércalo o aléjalo un poco. O usa «Escribir código»."
              mensaje={MENSAJES_CAMARA[estadoCamara]}
            >
              {CAMARA_REINTENTABLE.includes(estadoCamara) && (
                <button type="button" onClick={reintentarCamara} className={botonSobreVideo}>
                  Reintentar cámara
                </button>
              )}
              {estadoCamara !== "pidiendo-permiso" && (
                <button type="button" onClick={() => setModoEntrada("manual")} className={botonSobreVideo}>
                  Escribir código
                </button>
              )}
            </VisorQr>
          )}

          {modoEntrada === "manual" && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                buscarCodigo(codigoManual);
              }}
              className="flex flex-col gap-space-md"
            >
              <label className={labelClase}>
                Código del cliente
                <input
                  className={inputClase}
                  required
                  autoFocus
                  placeholder="PA-XXXXXXX"
                  value={codigoManual}
                  onChange={(e) => setCodigoManual(e.target.value.toUpperCase())}
                />
              </label>
              <button type="submit" disabled={buscando} className={botonPrimario}>
                {buscando ? "Verificando..." : "Buscar cliente"}
              </button>
            </form>
          )}

          {buscando && modoEntrada === "camara" && (
            <p className="font-body-sm text-body-sm text-on-surface-variant text-center">Verificando código...</p>
          )}
          {errorBusqueda && <p className="font-body-sm text-body-sm text-error text-center">{errorBusqueda}</p>}

          {errorHistorial && <p role="alert" className={mensajeError}>{errorHistorial}</p>}
          {historial.length > 0 && (
            <section aria-label="Historial de este local" className="flex flex-col gap-2 mt-space-md">
              <h2 className="font-label-md text-label-md text-on-surface-variant uppercase">
                {recepcion ? "Facturas validadas en recepción" : "Historial de este local"}
              </h2>
              {historial.map((c) => (
                <div key={c.id} className="flex flex-col gap-2 p-space-sm bg-surface-container-low rounded-lg">
                  <div className="flex items-start justify-between gap-space-sm">
                    <div className="min-w-0">
                      <p className="font-body-sm text-body-sm text-on-surface">{c.nombreReducido}</p>
                      <p className="font-body-sm text-body-sm text-on-surface-variant break-all">
                        {c.nitEmisor ? `NIT ${c.nitEmisor} · Factura ${c.comprobante}` : `Comprobante: ${c.comprobante}`}
                      </p>
                      <p className="font-body-sm text-body-sm text-on-surface-variant">
                        {new Date(c.fecha).toLocaleString("es-BO")}
                      </p>
                    </div>
                    <div className="text-right">
                      <p className={`font-label-md text-label-md ${c.estado === "DEVUELTA" ? "text-on-surface-variant line-through" : "text-on-surface"}`}>
                        {formatearMonto(c.monto)}
                      </p>
                      {c.estado === "DEVUELTA" ? (
                        <p className="font-body-sm text-body-sm text-error font-semibold">{recepcion ? "Anulada" : "Devuelta"}</p>
                      ) : (
                        <button
                          type="button"
                          onClick={() => {
                            setDevolviendo(c.id);
                            setMotivoDevolucion("");
                          }}
                          className="min-h-10 font-label-md text-label-md text-primary underline"
                        >
                          {recepcion ? "Anular" : "Devolver"}
                        </button>
                      )}
                    </div>
                  </div>
                  {c.estado === "DEVUELTA" && c.motivoDevolucion && (
                    <p className="font-body-sm text-body-sm text-on-surface-variant">Motivo: {c.motivoDevolucion}</p>
                  )}
                  {devolviendo === c.id && (
                    <form
                      className="flex flex-col gap-2"
                      onSubmit={(e) => {
                        e.preventDefault();
                        confirmarDevolucion(c.id);
                      }}
                    >
                      <label className={labelClase}>
                        {recepcion ? "Motivo de la anulación" : "Motivo de la devolución"}
                        <input
                          className={inputClase}
                          required
                          minLength={5}
                          maxLength={250}
                          autoFocus
                          placeholder="Ej.: el cliente devolvió el producto"
                          value={motivoDevolucion}
                          onChange={(e) => setMotivoDevolucion(e.target.value)}
                        />
                      </label>
                      <p className="font-body-sm text-body-sm text-on-surface-variant">
                        {recepcion
                          ? "La factura deja de sumar y, si ya no alcanza, se anula su último ticket. Queda en el historial."
                          : "La compra deja de sumar puntos al cliente. Queda en el historial."}
                      </p>
                      <div className="flex gap-space-sm">
                        <button type="button" onClick={() => setDevolviendo(null)} className={botonSecundario}>
                          Cancelar
                        </button>
                        <button
                          type="submit"
                          disabled={enviandoDevolucion || motivoDevolucion.trim().length < 5}
                          className={botonPrimario}
                        >
                          {enviandoDevolucion ? "Guardando..." : recepcion ? "Confirmar anulación" : "Confirmar devolución"}
                        </button>
                      </div>
                    </form>
                  )}
                </div>
              ))}
            </section>
          )}
        </div>
      )}

      {paso === "formulario" && cliente && recepcion && (cliente.faltanDatosCupon?.length ?? 0) > 0 && (
        <DatosCuponRecepcion
          codigo={cliente.codigo}
          faltan={cliente.faltanDatosCupon!}
          alGuardar={() => setCliente({ ...cliente, faltanDatosCupon: [] })}
        />
      )}

      {paso === "formulario" && cliente && (
        <form
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            if (!formularioListo) return;
            setErrorRegistro(null);
            setPaso("confirmar");
          }}
          className="flex flex-col gap-space-md"
        >
          <div className="p-space-sm bg-primary-fixed/20 rounded-lg">
            <p className="font-label-md text-label-md text-on-surface-variant">Cliente</p>
            <p className="font-headline-sm text-headline-sm text-on-surface">{cliente.nombreReducido}</p>
            {recepcion && cliente.apellidos && (
              <p className="font-body-md text-body-md text-on-surface">Apellidos: <strong>{cliente.apellidos}</strong></p>
            )}
            {recepcion && cliente.sinCorreo && (
              <p className="font-body-sm text-body-sm text-on-surface-variant">
                No tiene correo: al validar la factura, imprímele sus tickets.
              </p>
            )}
            {recepcion && (
              <button type="button"
                onClick={() => setImprimir({ tipo: "tarjeta", codigo: cliente.codigo, nombre: cliente.nombreReducido })}
                className="mt-2 h-10 rounded-lg border border-outline-variant px-space-md font-label-md text-label-md text-on-surface">
                Imprimir tarjeta física
              </button>
            )}
          </div>
          {recepcion && (
            <div className="flex flex-col gap-space-sm">
              <button
                type="button"
                onClick={() => {
                  setAvisoFactura(null);
                  setLeyendoFactura((v) => !v);
                }}
                className={leyendoFactura ? botonSecundario : botonPrimario}
              >
                {leyendoFactura ? "Cerrar cámara" : "Escanear QR de la factura"}
              </button>
              {leyendoFactura && (
                <VisorQr
                  videoRef={camaraFactura.videoRef}
                  estado={camaraFactura.estado}
                  lento={camaraFactura.lento}
                  linterna={camaraFactura.linterna}
                  alternarLinterna={camaraFactura.alternarLinterna}
                  indicacion="Pon el QR de la factura dentro del cuadro"
                  consejo="¿No lo lee? Acerca la factura hasta que el QR llene el cuadro, estírala y evita el reflejo de la luz. Si no, escribe los datos abajo."
                  mensaje={MENSAJES_CAMARA[camaraFactura.estado]?.replace(/"Escribir código"/g, "los campos de abajo")}
                >
                  {CAMARA_REINTENTABLE.includes(camaraFactura.estado) && (
                    <button type="button" onClick={camaraFactura.reintentar} className={botonSobreVideo}>
                      Reintentar cámara
                    </button>
                  )}
                </VisorQr>
              )}
              {avisoFactura && (
                <p role={avisoFactura.error ? "alert" : "status"}
                  className={avisoFactura.error ? mensajeError : "font-body-sm text-body-sm text-secondary"}>
                  {avisoFactura.texto}
                </p>
              )}
              <label className={labelClase}>
                NIT de quien emitió la factura
                <input
                  type="text"
                  inputMode="numeric"
                  required
                  maxLength={20}
                  autoComplete="off"
                  placeholder="Ej.: 1020304025"
                  className={inputClase}
                  value={nit}
                  onChange={(e) => setNit(e.target.value.replace(/\D/g, ""))}
                />
              </label>
            </div>
          )}
          <label className={labelClase}>
            {recepcion ? "Número de factura" : "Número de comprobante"}
            <input
              type="text"
              required
              maxLength={30}
              autoComplete="off"
              placeholder="Ej.: F-0002"
              className={inputClase}
              value={comprobante}
              onChange={(e) => setComprobante(e.target.value)}
            />
          </label>
          {recepcion && (
            <label className={labelClase}>
              Fecha de la factura
              <input
                type="date"
                required
                max={new Date().toLocaleDateString("en-CA")}
                className={inputClase}
                value={fechaFactura}
                onChange={(e) => setFechaFactura(e.target.value)}
              />
            </label>
          )}
          <label className={labelClase}>
            Monto de la compra (Bs)
            <input
              type="text"
              inputMode="decimal"
              required
              autoComplete="off"
              placeholder="Ej.: 150,50"
              aria-invalid={montoAnalizado.error !== null}
              className={inputClase}
              value={monto}
              onChange={(e) => setMonto(e.target.value)}
            />
            {montoAnalizado.error && <span role="alert" className={mensajeError}>{montoAnalizado.error}</span>}
          </label>
          <CampoCuf valor={cuf} cambiar={setCuf} />
          <label className={labelClase}>
            {foto
              ? "Foto del comprobante (puedes cambiarla)"
              : recepcion
                ? "Foto de la factura (opcional)"
                : "Foto del comprobante (que se lea el ticket completo)"}
            <input
              type="file"
              accept="image/jpeg,image/png"
              capture="environment"
              className="peer sr-only"
              onChange={(e) => {
                elegirFoto(e.target.files?.[0]);
                e.target.value = ""; // Permite volver a elegir el mismo archivo.
              }}
            />
            <span
              aria-hidden="true"
              className="flex min-h-12 cursor-pointer items-center justify-center gap-2 rounded-lg border-2 border-dashed border-outline-variant px-space-md font-label-md text-label-md text-primary peer-focus-visible:ring-2 peer-focus-visible:ring-primary"
            >
              <span className="material-symbols-outlined">photo_camera</span>
              {foto ? "Tomar otra foto" : "Tomar foto del ticket"}
            </span>
            <span className="font-body-sm text-body-sm font-normal text-on-surface-variant">
              Que se vea el ticket completo, con buena luz y sin sombras.
            </span>
            {errorFoto && <span role="alert" className={mensajeError}>{errorFoto}</span>}
          </label>
          {recepcion && (
            <label className={labelClase}>
              <span className="sr-only">PDF o foto guardada de la factura</span>
              <input
                type="file"
                accept={ACEPTA_FACTURA}
                className="peer sr-only"
                onChange={(e) => {
                  void leerArchivo(e.target.files?.[0]);
                  e.target.value = "";
                }}
              />
              <span
                aria-hidden="true"
                className="flex min-h-12 cursor-pointer items-center justify-center gap-2 rounded-lg border-2 border-dashed border-outline-variant px-space-md font-label-md text-label-md text-primary peer-focus-visible:ring-2 peer-focus-visible:ring-primary"
              >
                <span className="material-symbols-outlined">upload_file</span>
                {leyendoArchivo ? "Leyendo la factura…" : "Subir PDF o foto guardada (lee el QR)"}
              </span>
              <span className="font-body-sm text-body-sm font-normal text-on-surface-variant">
                Si el cliente tiene la factura en PDF (correo o WhatsApp): se leen el QR, el monto y la fecha.
              </span>
            </label>
          )}
          {foto && fotoUrl && (
            <div className="flex items-center gap-space-sm">
              <img src={fotoUrl} alt="Foto elegida" className="h-16 w-16 rounded-lg object-cover" />
              <span className="font-body-sm text-body-sm text-on-surface-variant break-all">{foto.name}</span>
            </div>
          )}
          <div className="flex gap-space-sm">
            <button type="button" onClick={reiniciar} className={botonSecundario}>
              {recepcion ? "Escanear otro cliente" : "Cancelar"}
            </button>
            <button type="submit" disabled={!formularioListo} className={botonPrimario}>
              Continuar
            </button>
          </div>
        </form>
      )}

      {paso === "confirmar" && cliente && (
        <div className="flex flex-col gap-space-md">
          <h2 className="font-label-md text-label-md text-on-surface-variant uppercase">Confirmar aprobación</h2>
          <div className="p-space-md bg-surface-container-low rounded-lg flex flex-col gap-2">
            <div className="flex justify-between">
              <span className="font-body-md text-body-md text-on-surface-variant">Cliente</span>
              <span className="font-body-md text-body-md text-on-surface font-semibold">{cliente.nombreReducido}</span>
            </div>
            {recepcion && (
              <div className="flex justify-between gap-space-sm">
                <span className="font-body-md text-body-md text-on-surface-variant">NIT emisor</span>
                <span className="font-body-md text-body-md text-on-surface font-semibold">{nit}</span>
              </div>
            )}
            {recepcion && (
              <div className="flex justify-between gap-space-sm">
                <span className="font-body-md text-body-md text-on-surface-variant">Fecha</span>
                <span className="font-body-md text-body-md text-on-surface font-semibold">
                  {fechaFactura.split("-").reverse().join("/")}
                </span>
              </div>
            )}
            <div className="flex justify-between gap-space-sm">
              <span className="font-body-md text-body-md text-on-surface-variant">{recepcion ? "Factura" : "Comprobante"}</span>
              <span className="font-body-md text-body-md text-on-surface font-semibold break-all text-right">
                {comprobante.trim()}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="font-body-md text-body-md text-on-surface-variant">Monto</span>
              <span className="font-body-md text-body-md text-on-surface font-semibold">
                {montoAnalizado.valor !== null && formatearMonto(montoAnalizado.valor)}
              </span>
            </div>
            {fotoUrl && <img src={fotoUrl} alt="Comprobante" className="rounded-lg max-h-48 object-cover self-center" />}
          </div>
          {recepcion && (
            <RevisionFactura fecha={fechaFactura} monto={montoAnalizado.valor !== null ? formatearMonto(montoAnalizado.valor) : ""} nit={nit.replace(/\D/g, "")} cuf={cuf} numero={comprobante.trim()} cambiar={setRevisada} />
          )}
          {errorRegistro && <p role="alert" className={mensajeError}>{errorRegistro}</p>}
          {fallaDeRed && (
            <p className="font-body-sm text-body-sm text-on-surface-variant">
              Puedes reintentar: si la compra ya se guardó, no se registrará dos veces.
            </p>
          )}
          <div className="flex gap-space-sm">
            <button
              type="button"
              onClick={() => {
                // Los datos pueden cambiar: se trata como una compra nueva.
                claveCompra.current = nuevaClave();
                setErrorRegistro(null);
                setFallaDeRed(false);
                setPaso("formulario");
              }}
              disabled={registrando}
              className={botonSecundario}
            >
              Volver a corregir
            </button>
            <button type="button" onClick={confirmarAprobacion} disabled={registrando || (recepcion && !revisada)} className={botonPrimario}>
              {registrando ? "Aprobando..." : fallaDeRed ? "Reintentar" : "Confirmar aprobación"}
            </button>
          </div>
          <button
            type="button"
            onClick={reiniciar}
            disabled={registrando}
            className="self-center font-label-md text-label-md text-on-surface-variant underline"
          >
            Cancelar y empezar de nuevo
          </button>
        </div>
      )}

      {paso === "resultado" && resultado && (
        <div className="flex flex-col items-center gap-space-md text-center">
          <span aria-hidden="true" className="material-symbols-outlined text-primary text-[48px]">
            check_circle
          </span>
          <p className="font-headline-sm text-headline-sm text-on-surface">
            {resultado.yaRegistrada
              ? recepcion ? "Esta factura ya estaba validada" : "Esta compra ya estaba aprobada"
              : recepcion ? "Factura validada" : "Compra aprobada"}
          </p>
          <p className="font-body-md text-body-md text-on-surface-variant">
            {resultado.nombreReducido} — {formatearMonto(resultado.monto)}
          </p>
          <p className="font-body-sm text-body-sm text-on-surface-variant break-all">
            Comprobante: {resultado.comprobante}
          </p>
          {resultado.yaRegistrada && (
            <p className="font-body-sm text-body-sm text-on-surface-variant">No se sumó dos veces.</p>
          )}
          {recepcion && resultado.ticketsNuevos && resultado.ticketsNuevos.length > 0 && (
            <div className="w-full p-space-md rounded-lg bg-primary text-on-primary" role="status">
              <p className="font-label-md text-label-md uppercase">
                {resultado.ticketsNuevos.length === 1 ? "Ticket nuevo" : `${resultado.ticketsNuevos.length} tickets nuevos`}
              </p>
              <p className="font-headline-sm text-headline-sm font-mono tracking-wide">{resultado.ticketsNuevos.join("  ·  ")}</p>
              <p className="font-body-sm text-body-sm opacity-90">
                {cliente?.sinCorreo ? "No tiene correo: imprímeselos." : "También le llegan a su correo."}
              </p>
              <button type="button"
                onClick={() => setImprimir({
                  tipo: "tickets", nombre: resultado.nombreReducido, tickets: resultado.ticketsNuevos ?? [],
                  total: resultado.tickets?.length, comprobante: resultado.comprobante, monto: formatearMonto(resultado.monto),
                  fecha: new Date().toLocaleString("es-BO"),
                })}
                className="mt-2 h-10 w-full rounded-lg bg-on-primary text-primary font-label-md text-label-md">
                Imprimir tickets
              </button>
            </div>
          )}
          {recepcion && resultado.progreso && (
            <div className="w-full p-space-md bg-tertiary-fixed text-on-tertiary-fixed rounded-lg" role="status">
              <p className="font-headline-sm text-headline-sm">
                {resultado.tickets?.length ?? resultado.progreso.puntos} ticket
                {(resultado.tickets?.length ?? resultado.progreso.puntos) === 1 ? "" : "s"} en total
              </p>
              <p className="font-body-sm text-body-sm">
                Le faltan Bs {Number(resultado.progreso.faltan).toLocaleString("es-BO")} para el siguiente ticket.
              </p>
            </div>
          )}
          {!recepcion && resultado.progreso && (
            <div className="w-full p-space-md bg-tertiary-fixed text-on-tertiary-fixed rounded-lg" role="status">
              <p className="font-headline-sm text-headline-sm">
                {resultado.progreso.puntos} punto{resultado.progreso.puntos === 1 ? "" : "s"} en este sorteo
              </p>
              <p className="font-body-sm text-body-sm">
                Le faltan Bs {Number(resultado.progreso.faltan).toLocaleString("es-BO")} para el siguiente punto.
              </p>
            </div>
          )}
          <p className={`font-body-sm text-body-sm ${TEXTO_WALLET[resultado.wallet].clase}`}>
            {TEXTO_WALLET[resultado.wallet].texto}
          </p>
          {recepcion ? (
            <div className="flex w-full flex-col gap-space-sm">
              <button type="button" onClick={otraFacturaMismoCliente} className={botonPrimario}>
                Otra factura de {resultado.nombreReducido}
              </button>
              <button type="button" onClick={reiniciar} className={botonSecundario}>
                Siguiente cliente
              </button>
            </div>
          ) : (
            <button type="button" onClick={reiniciar} className={botonPrimario}>
              Registrar otra compra
            </button>
          )}
        </div>
      )}
    </div>
  );
}
