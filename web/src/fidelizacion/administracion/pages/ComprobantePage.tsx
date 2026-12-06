import { useEffect, useMemo, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { bs, fecha } from "../../../admin/format";
import { apiBlob } from "../../../api/client";
import { cargarComprobante } from "../datos/proveedor";
import type { ResultadoComprobante } from "../datos/tipos";
import { boton, Encabezado, EstadoCompra, Icono, Mensaje, panel } from "../components/elementosPresentacion";

type EstadoCarga = { estado: "cargando" | "error" } | ResultadoComprobante;
type EstadoImagen = "pendiente" | "procesando" | "completado" | "fallido";

function etiquetaOcr(estado: string) {
  switch (estado) {
    case "PENDIENTE": return "Pendiente";
    case "PROCESANDO": return "En proceso";
    case "COMPLETADO": return "Completado";
    case "FALLIDO": return "Error de lectura";
    default: return estado;
  }
}

export default function ComprobantePage() {
  const { id, compraId } = useParams<{ id: string; compraId: string }>();
  const [searchParams] = useSearchParams();
  const campaniaId = searchParams.get("campania") ?? "";
  const [resultado, setResultado] = useState<{ clave: string; estado: EstadoCarga } | null>(null);
  const [imagen, setImagen] = useState<{ compraId: string; estado: EstadoImagen; src: string | null } | null>(null);
  const [zoomGuardado, setZoomGuardado] = useState<{ compraId: string; valor: number } | null>(null);
  const clave = id && compraId ? `${id}/${compraId}` : "";

  useEffect(() => {
    let activo = true;
    if (!id || !compraId) return () => { activo = false; };
    cargarComprobante(id, compraId, campaniaId)
      .then((estado) => activo && setResultado({ clave: `${id}/${compraId}`, estado }))
      .catch(() => activo && setResultado({ clave: `${id}/${compraId}`, estado: { estado: "error" } }));
    return () => { activo = false; };
  }, [id, compraId, campaniaId]);

  const estado = useMemo<EstadoCarga>(() => !clave ? { estado: "no_encontrado" }
    : resultado?.clave === clave ? resultado.estado : { estado: "cargando" }, [clave, resultado]);
  const compra = estado.estado === "disponible" ? estado.compra : null;
  const imagenActual = compra && imagen?.compraId === compra.id
    ? imagen : { compraId: compra?.id ?? "", estado: "pendiente" as const, src: null };
  const zoom = compra && zoomGuardado?.compraId === compra.id ? zoomGuardado.valor : 1;

  useEffect(() => {
    if (estado.estado !== "disponible") return;
    const { compra } = estado;
    let activo = true;
    let url: string | null = null;
    if (!compra.fotoRuta) {
      // Compra registrada sin foto: se muestran los datos igual.
      queueMicrotask(() => activo && setImagen({ compraId: compra.id, estado: "fallido", src: null }));
    } else {
      apiBlob(compra.fotoRuta)
        .then((blob) => {
          if (!activo) return;
          url = URL.createObjectURL(blob);
          setImagen({ compraId: compra.id, estado: "completado", src: url });
        })
        .catch(() => activo && setImagen({ compraId: compra.id, estado: "fallido", src: null }));
    }
    return () => {
      activo = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [estado]);

  const urlHistorial = id ? `/fidelizacion/participantes/${encodeURIComponent(id)}${searchParams.size ? `?${searchParams}` : ""}` : "/fidelizacion";
  function cambiarZoom(delta: number) {
    if (compra) setZoomGuardado({ compraId: compra.id, valor: Math.min(2.5, Math.max(0.5, zoom + delta)) });
  }

  return <>
    <Encabezado titulo={estado.estado === "disponible" ? `Comprobante ${estado.compra.numeroComprobante}` : "Comprobante de compra"} descripcion={estado.estado === "disponible" ? `${estado.participante.nombre} · ${estado.compra.localNombre}` : "Imagen y detalle de la compra seleccionada."} regreso={{ to: urlHistorial, texto: "Volver al historial" }} />
    {estado.estado === "cargando" && <Mensaje titulo="Cargando comprobante…" />}
    {estado.estado === "error" && <Mensaje error titulo="No se pudo cargar el comprobante">Recarga la página para volver a intentarlo.</Mensaje>}
    {estado.estado === "no_encontrado" && <Mensaje titulo="Comprobante no encontrado">No se encontró el comprobante para este participante.</Mensaje>}
    {estado.estado === "disponible" && <div className="grid min-w-0 grid-cols-1 items-start gap-space-md xl:grid-cols-[minmax(0,1.5fr)_minmax(20rem,1fr)]">
      <section aria-labelledby="imagen-comprobante-titulo" className={panel}>
        <div className="flex flex-wrap items-center justify-between gap-space-sm border-b border-outline-variant/40 px-space-md py-space-sm">
          <h2 id="imagen-comprobante-titulo" className="font-headline-sm text-headline-sm text-on-surface">Comprobante</h2>
          <div role="group" aria-label="Controles de zoom" className="flex items-center gap-1">
            <button className={boton} type="button" aria-label="Alejar imagen" title="Alejar" disabled={imagenActual.estado !== "completado" || zoom <= 0.5} onClick={() => cambiarZoom(-0.25)}><Icono nombre="remove" /></button>
            <button className={boton} type="button" aria-label="Restablecer zoom" title="Restablecer tamaño" disabled={imagenActual.estado !== "completado"} onClick={() => compra && setZoomGuardado({ compraId: compra.id, valor: 1 })}>{Math.round(zoom * 100)}%</button>
            <button className={boton} type="button" aria-label="Acercar imagen" title="Acercar" disabled={imagenActual.estado !== "completado" || zoom >= 2.5} onClick={() => cambiarZoom(0.25)}><Icono nombre="add" /></button>
          </div>
        </div>
        <div className="max-h-[75vh] min-h-72 overflow-auto rounded-b-xl bg-surface-container-low p-space-md" tabIndex={0} role="region" aria-label="Imagen ampliable del comprobante">
          {(imagenActual.estado === "pendiente" || imagenActual.estado === "procesando") && <div className="py-space-xl text-center text-body-sm text-on-surface-variant" role="status">Preparando imagen…</div>}
          {imagenActual.estado === "fallido" && (estado.compra.fotoRuta
            ? <Mensaje error titulo="No se pudo cargar la imagen">Los datos de la compra se muestran en esta página.</Mensaje>
            : <Mensaje titulo="Esta compra no tiene foto">El local la registró sin foto del ticket.</Mensaje>)}
          {imagenActual.estado === "completado" && imagenActual.src && <img src={imagenActual.src} alt={`Comprobante ${estado.compra.numeroComprobante} de ${estado.compra.localNombre}`} onError={() => setImagen({ compraId: estado.compra.id, estado: "fallido", src: null })} className="mx-auto h-auto max-w-none rounded shadow-sm" style={{ width: `${640 * zoom}px` }} />}
        </div>
      </section>
      <div className="min-w-0 space-y-space-md">
        <section className={panel} aria-labelledby="datos-compra-titulo">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-outline-variant/40 p-space-md"><h2 id="datos-compra-titulo" className="font-headline-sm text-headline-sm text-on-surface">Datos de la compra</h2><EstadoCompra estado={estado.compra.estado} /></div>
          <dl className="divide-y divide-outline-variant/30 px-space-md">
            {[
              ["Participante", estado.participante.nombre], ["Campaña", estado.campania.nombre],
              ["Local", estado.compra.localNombre], ["Comprobante", estado.compra.numeroComprobante],
              ["Fecha", fecha(estado.compra.fecha)], ["Monto", bs(estado.compra.montoBs)],
              ["Aprobó", estado.compra.operador ?? "—"],
              ...(estado.compra.motivoDevolucion ? [["Motivo de la devolución", estado.compra.motivoDevolucion]] : []),
              ["Fecha de aprobación", estado.compra.fechaAprobacion ? fecha(estado.compra.fechaAprobacion, true) : "Sin aprobación"],
            ].map(([etiqueta, valor]) => <div key={etiqueta} className="grid grid-cols-[6rem_minmax(0,1fr)] items-start gap-3 py-3 text-body-sm"><dt className="text-on-surface-variant">{etiqueta}</dt><dd className={`wrap-break-words text-right text-on-surface ${etiqueta === "Monto" ? "font-semibold" : ""}`}>{valor}</dd></div>)}
          </dl>
        </section>
        <section aria-labelledby="lectura-ocr-titulo" className={panel}>
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-outline-variant/40 p-space-md">
            <h2 id="lectura-ocr-titulo" className="font-headline-sm text-headline-sm text-on-surface">Lectura del comprobante</h2>
            <span className={`rounded-full px-2.5 py-1 font-label-sm text-label-sm ${estado.compra.ocrEstado === "FALLIDO" ? "bg-error-container text-on-error-container" : "bg-surface-container text-on-surface-variant"}`}>{etiquetaOcr(estado.compra.ocrEstado)}</span>
          </div>
          <div className="p-space-md">
            <p className="mb-space-sm text-label-sm text-on-surface-variant">Texto extraído (OCR). Revisa cualquier diferencia con la imagen del comprobante.</p>
            {estado.compra.ocrTexto ? <pre className="max-h-96 overflow-auto whitespace-pre-wrap wrap-break-words rounded-lg bg-surface-container-low p-space-md font-body-sm text-body-sm leading-relaxed text-on-surface">{estado.compra.ocrTexto}</pre> : <div className="rounded-lg bg-surface-container-low p-space-md text-body-sm text-on-surface-variant" role={estado.compra.ocrEstado === "FALLIDO" ? "alert" : "status"}>
              {estado.compra.ocrEstado === "PENDIENTE" && "Lectura pendiente."}
              {estado.compra.ocrEstado === "PROCESANDO" && "Lectura en proceso."}
              {estado.compra.ocrEstado === "FALLIDO" && "No se pudo extraer el texto del comprobante."}
              {estado.compra.ocrEstado === "COMPLETADO" && "Lectura completada sin texto detectado."}
            </div>}
          </div>
        </section>
      </div>
    </div>}
  </>;
}
