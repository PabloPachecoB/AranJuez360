import { useCallback, useEffect, useRef, useState } from "react";
import {
  ActivityIndicator, Image, Modal, RefreshControl, ScrollView, StyleSheet, Text, TouchableOpacity, View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Ionicons } from "@expo/vector-icons";
import QRCode from "react-native-qrcode-svg";
import { FUENTES, SOMBRA, STITCH } from "../constants/theme";
import { cancelarReserva, canjearRecompensa, getMisCupones, getMisReservas, getRecompensas } from "../services/directorioService";
import { getMonedero } from "../services/puntosService";

const PESTANAS = [
  { id: "catalogo", texto: "Catálogo", icono: "gift" },
  { id: "cupones", texto: "Mis cupones", icono: "ticket" },
  { id: "reservas", texto: "Reservas de cine", icono: "film" },
];
const ICONOS = { PARQUEO: "car", CINE: "film", PRODUCTO: "bag-handle", DESCUENTO: "pricetag" };
// El backend permite cancelar una reserva de cine hasta una hora antes de la función.
const CANCELAR_HASTA_MS = 60 * 60 * 1000;

const num = (v) => Number(v || 0).toLocaleString("es-BO", { maximumFractionDigits: 2 });
const fecha = (iso) => new Date(iso).toLocaleString("es-BO", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

/** Por qué no se puede canjear (o null si se puede). El backend vuelve a validarlo. */
function impedimento(r, saldo) {
  if (r.racha_minima_dias && (r.mi_racha ?? 0) < r.racha_minima_dias) {
    return `Ven ${r.racha_minima_dias} días seguidos (llevas ${r.mi_racha ?? 0})`;
  }
  if (saldo != null && Number(r.costo_puntos) > saldo) return `Te faltan ${num(Number(r.costo_puntos) - saldo)} monedas`;
  return null;
}

function Vacio({ texto }) {
  return <Text style={styles.vacio}>{texto}</Text>;
}

function Recompensa({ item, saldo, onCanjear }) {
  const motivo = impedimento(item, saldo);
  return (
    <View style={styles.tarjeta}>
      {item.imagen ? <Image source={{ uri: item.imagen }} style={styles.imagen} /> : (
        <View style={[styles.imagen, styles.imagenVacia]}>
          <Ionicons name={ICONOS[item.categoria] || "gift"} size={24} color={STITCH.primary} />
        </View>
      )}
      <View style={styles.flex}>
        <Text style={styles.nombre}>{item.nombre}</Text>
        <Text style={styles.meta}>{item.empresa_nombre || "Paseo Aranjuez"}</Text>
        {item.descripcion ? <Text style={styles.meta} numberOfLines={2}>{item.descripcion}</Text> : null}
        <Text style={styles.costo}>{num(item.costo_puntos)} monedas</Text>
        {motivo ? <Text style={styles.motivo}>{motivo}</Text> : null}
      </View>
      <TouchableOpacity style={[styles.boton, motivo && styles.botonApagado]} disabled={!!motivo}
        onPress={() => onCanjear(item)} accessibilityLabel={`Canjear ${item.nombre}`}
        accessibilityState={{ disabled: !!motivo }}>
        <Text style={styles.botonTexto}>Canjear</Text>
      </TouchableOpacity>
    </View>
  );
}

function Cupon({ item, onVer }) {
  const activo = item.estado === "ACTIVO";
  return (
    <TouchableOpacity style={[styles.tarjeta, !activo && styles.apagada]} onPress={() => onVer(item)} disabled={!activo}
      accessibilityLabel={activo ? `Ver código de ${item.recompensa_nombre}` : item.recompensa_nombre}>
      <View style={styles.flex}>
        <Text style={styles.nombre}>{item.recompensa_nombre}</Text>
        <Text style={styles.meta}>{item.empresa_nombre || "Paseo Aranjuez"} · {fecha(item.creado_en)}</Text>
        <Text style={[styles.estado, activo && styles.estadoActivo]}>{item.estado_nombre}</Text>
      </View>
      {activo ? <Ionicons name="qr-code" size={28} color={STITCH.primary} /> : null}
    </TouchableOpacity>
  );
}

function Reserva({ item, onCancelar }) {
  const confirmada = item.estado === "CONFIRMADA";
  const aTiempo = new Date(item.inicio).getTime() - Date.now() >= CANCELAR_HASTA_MS;
  return (
    <View style={[styles.tarjeta, !confirmada && styles.apagada]}>
      <View style={styles.flex}>
        <Text style={styles.nombre}>{item.pelicula}</Text>
        <Text style={styles.meta}>{[fecha(item.inicio), item.sala, item.formato].filter(Boolean).join(" · ")}</Text>
        <Text style={styles.meta}>{item.cantidad} {item.cantidad === 1 ? "entrada" : "entradas"} · {item.metodo_nombre}</Text>
        <Text style={styles.costo}>Código {item.codigo}</Text>
        {!confirmada ? <Text style={styles.estado}>Cancelada</Text>
          : !aTiempo ? <Text style={styles.motivo}>Ya no se puede cancelar (hasta 1 hora antes)</Text> : null}
      </View>
      {confirmada && aTiempo ? (
        <TouchableOpacity style={styles.botonBorde} onPress={() => onCancelar(item)} accessibilityLabel={`Cancelar reserva de ${item.pelicula}`}>
          <Text style={styles.botonBordeTexto}>Cancelar</Text>
        </TouchableOpacity>
      ) : null}
    </View>
  );
}

export default function BeneficiosScreen({ navigation, route }) {
  const [pestana, setPestana] = useState(route?.params?.pestana || "catalogo");
  const [saldo, setSaldo] = useState(null);
  const [datos, setDatos] = useState({ catalogo: null, cupones: null, reservas: null });
  const [errores, setErrores] = useState({});
  const [refrescando, setRefrescando] = useState(false);
  const [confirmar, setConfirmar] = useState(null); // { tipo: "canje" | "cancelacion", item }
  const [enviando, setEnviando] = useState(false);
  const [errorAccion, setErrorAccion] = useState(null);
  const [cupon, setCupon] = useState(null); // cupón cuyo QR se está mostrando
  const enCurso = useRef(false); // evita canjear dos veces con un doble toque

  const cargar = useCallback(async () => {
    const pedidos = { catalogo: getRecompensas, cupones: getMisCupones, reservas: getMisReservas };
    await Promise.all([
      getMonedero().then((m) => setSaldo(Number(m.saldo)), () => setSaldo(null)),
      ...Object.entries(pedidos).map(async ([clave, pedir]) => {
        try {
          const lista = await pedir();
          setDatos((d) => ({ ...d, [clave]: lista }));
          setErrores((e) => ({ ...e, [clave]: null }));
        } catch (err) {
          const mensaje = err.status === 403 ? "Los beneficios son solo para cuentas de cliente." : err.message;
          setErrores((e) => ({ ...e, [clave]: mensaje }));
        }
      }),
    ]);
  }, []);

  useEffect(() => {
    cargar();
  }, [cargar]);

  const refrescar = async () => {
    setRefrescando(true);
    await cargar();
    setRefrescando(false);
  };

  const pedirConfirmacion = (tipo, item) => {
    setErrorAccion(null);
    setConfirmar({ tipo, item });
  };

  const ejecutar = async () => {
    if (enCurso.current || !confirmar) return;
    enCurso.current = true;
    setEnviando(true);
    setErrorAccion(null);
    try {
      if (confirmar.tipo === "canje") {
        const nuevo = await canjearRecompensa(confirmar.item.id);
        setConfirmar(null);
        setPestana("cupones");
        setCupon(nuevo);
      } else {
        await cancelarReserva(confirmar.item.id);
        setConfirmar(null);
      }
      await cargar();
    } catch (err) {
      setErrorAccion(err.message);
      cargar(); // el saldo o el estado pudieron cambiar
    } finally {
      enCurso.current = false;
      setEnviando(false);
    }
  };

  const lista = datos[pestana];
  const error = errores[pestana];

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <View style={styles.header}>
        <TouchableOpacity onPress={() => navigation.goBack()} style={styles.iconBtn} accessibilityLabel="Volver">
          <Ionicons name="arrow-back" size={24} color={STITCH.primary} />
        </TouchableOpacity>
        <View style={styles.flex}>
          <Text style={styles.titulo}>Beneficios</Text>
          <Text style={styles.meta}>{saldo == null ? "Canjea tus monedas" : `Tienes ${num(saldo)} monedas`}</Text>
        </View>
        <TouchableOpacity onPress={() => navigation.navigate("Movimientos")} style={styles.iconBtn} accessibilityLabel="Ver mis movimientos">
          <Ionicons name="time-outline" size={24} color={STITCH.primary} />
        </TouchableOpacity>
      </View>

      <View style={styles.pestanas}>
        {PESTANAS.map((p) => (
          <TouchableOpacity key={p.id} onPress={() => setPestana(p.id)} style={[styles.pestana, pestana === p.id && styles.pestanaActiva]}>
            <Ionicons name={p.icono} size={16} color={pestana === p.id ? STITCH.white : STITCH.primary} />
            <Text style={[styles.pestanaTexto, pestana === p.id && styles.blanco]}>{p.texto}</Text>
          </TouchableOpacity>
        ))}
      </View>

      {lista === null && !error ? (
        <ActivityIndicator style={styles.cargando} size="large" color={STITCH.primary} />
      ) : (
        <ScrollView contentContainerStyle={styles.contenido}
          refreshControl={<RefreshControl refreshing={refrescando} onRefresh={refrescar} tintColor={STITCH.primary} />}>
          {error ? (
            <View style={styles.aviso}>
              <Text style={styles.error}>{error}</Text>
              <TouchableOpacity onPress={refrescar}><Text style={styles.enlace}>Reintentar</Text></TouchableOpacity>
            </View>
          ) : null}
          {pestana === "catalogo" && lista ? (
            lista.length ? lista.map((r) => <Recompensa key={r.id} item={r} saldo={saldo} onCanjear={(i) => pedirConfirmacion("canje", i)} />)
              : <Vacio texto="Todavía no hay recompensas disponibles." />
          ) : null}
          {pestana === "cupones" && lista ? (
            lista.length ? lista.map((c) => <Cupon key={c.id} item={c} onVer={setCupon} />)
              : <Vacio texto="Aún no tienes cupones. Canjea una recompensa del catálogo." />
          ) : null}
          {pestana === "reservas" && lista ? (
            lista.length ? lista.map((r) => <Reserva key={r.id} item={r} onCancelar={(i) => pedirConfirmacion("cancelacion", i)} />)
              : (
                <>
                  <Vacio texto="No tienes reservas de cine." />
                  <TouchableOpacity style={styles.aviso} onPress={() => navigation.navigate("Diversion")}>
                    <Text style={styles.enlace}>Ver la cartelera</Text>
                  </TouchableOpacity>
                </>
              )
          ) : null}
        </ScrollView>
      )}

      {/* Confirmación propia: Alert.alert no muestra botones en la versión web. */}
      <Modal visible={!!confirmar} transparent animationType="fade" onRequestClose={() => !enviando && setConfirmar(null)}>
        <View style={styles.fondo}>
          <View style={styles.dialogo}>
            <Text style={styles.nombre}>{confirmar?.tipo === "canje" ? "Confirmar canje" : "Cancelar reserva"}</Text>
            <Text style={styles.dialogoTexto}>
              {confirmar?.tipo === "canje"
                ? `Se descontarán ${num(confirmar.item.costo_puntos)} monedas por "${confirmar.item.nombre}".`
                : `¿Cancelar la reserva de "${confirmar?.item.pelicula}"? Si pagaste con monedas, se devuelven.`}
            </Text>
            {errorAccion ? <Text style={styles.error}>{errorAccion}</Text> : null}
            <View style={styles.acciones}>
              <TouchableOpacity style={styles.botonBorde} onPress={() => setConfirmar(null)} disabled={enviando}>
                <Text style={styles.botonBordeTexto}>Volver</Text>
              </TouchableOpacity>
              <TouchableOpacity style={styles.boton} onPress={ejecutar} disabled={enviando}>
                {enviando ? <ActivityIndicator color={STITCH.white} />
                  : <Text style={styles.botonTexto}>{confirmar?.tipo === "canje" ? "Canjear" : "Sí, cancelar"}</Text>}
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>

      <Modal visible={!!cupon} transparent animationType="fade" onRequestClose={() => setCupon(null)}>
        <View style={styles.fondo}>
          {cupon ? (
            <View style={[styles.dialogo, styles.centrado]}>
              <Text style={styles.nombre}>{cupon.recompensa_nombre}</Text>
              <Text style={styles.meta}>{cupon.empresa_nombre || "Paseo Aranjuez"}</Text>
              <View style={styles.qr}><QRCode value={cupon.codigo} size={180} /></View>
              <Text style={styles.codigo} selectable>{cupon.codigo}</Text>
              <Text style={styles.dialogoTexto}>Muestra este código para recibir tu premio.</Text>
              <TouchableOpacity style={styles.boton} onPress={() => setCupon(null)}>
                <Text style={styles.botonTexto}>Cerrar</Text>
              </TouchableOpacity>
            </View>
          ) : null}
        </View>
      </Modal>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: STITCH.surface },
  flex: { flex: 1 },
  header: { flexDirection: "row", alignItems: "center", gap: 8, paddingHorizontal: 12, paddingVertical: 10 },
  iconBtn: { padding: 6 },
  titulo: { color: STITCH.primary, fontFamily: FUENTES.titulo, fontSize: 24 },
  pestanas: { flexDirection: "row", gap: 8, paddingHorizontal: 16, paddingBottom: 10 },
  pestana: { flex: 1, alignItems: "center", justifyContent: "center", gap: 2, paddingVertical: 8, borderRadius: 14,
    backgroundColor: STITCH.surfaceLowest, ...SOMBRA },
  pestanaActiva: { backgroundColor: STITCH.primary },
  pestanaTexto: { color: STITCH.primary, fontFamily: FUENTES.textoFuerte, fontSize: 12.5, textAlign: "center" },
  blanco: { color: STITCH.white },
  cargando: { marginTop: 60 },
  contenido: { padding: 16, paddingBottom: 40, gap: 10 },
  tarjeta: { flexDirection: "row", alignItems: "center", gap: 12, padding: 12, borderRadius: 14,
    backgroundColor: STITCH.surfaceLowest, ...SOMBRA },
  apagada: { opacity: 0.6 },
  imagen: { width: 56, height: 56, borderRadius: 12 },
  imagenVacia: { alignItems: "center", justifyContent: "center", backgroundColor: STITCH.surfaceLow },
  nombre: { color: STITCH.onSurface, fontFamily: FUENTES.tituloBold, fontSize: 15 },
  meta: { color: STITCH.onSurfaceVariant, fontFamily: FUENTES.texto, fontSize: 12.5 },
  costo: { color: STITCH.primary, fontFamily: FUENTES.titulo, fontSize: 14, marginTop: 2 },
  motivo: { color: STITCH.oroOscuro, fontFamily: FUENTES.textoMedio, fontSize: 12 },
  estado: { color: STITCH.outline, fontFamily: FUENTES.textoFuerte, fontSize: 12.5 },
  estadoActivo: { color: "#166534" },
  boton: { minWidth: 88, alignItems: "center", paddingHorizontal: 14, paddingVertical: 10, borderRadius: 12,
    backgroundColor: STITCH.primary },
  botonApagado: { opacity: 0.35 },
  botonTexto: { color: STITCH.white, fontFamily: FUENTES.textoFuerte, fontSize: 13 },
  botonBorde: { alignItems: "center", paddingHorizontal: 14, paddingVertical: 9, borderRadius: 12, borderWidth: 1,
    borderColor: STITCH.outlineVariant },
  botonBordeTexto: { color: STITCH.primary, fontFamily: FUENTES.textoFuerte, fontSize: 13 },
  vacio: { color: STITCH.onSurfaceVariant, fontFamily: FUENTES.texto, textAlign: "center", marginTop: 30 },
  aviso: { alignItems: "center", gap: 6, paddingVertical: 10 },
  error: { color: STITCH.error, fontFamily: FUENTES.texto, textAlign: "center" },
  enlace: { color: STITCH.primary, fontFamily: FUENTES.textoFuerte },
  fondo: { flex: 1, justifyContent: "center", padding: 24, backgroundColor: "rgba(0,0,0,0.5)" },
  dialogo: { gap: 12, padding: 20, borderRadius: 18, backgroundColor: STITCH.surfaceLowest },
  centrado: { alignItems: "center" },
  dialogoTexto: { color: STITCH.onSurfaceVariant, fontFamily: FUENTES.texto, fontSize: 14, textAlign: "center" },
  acciones: { flexDirection: "row", justifyContent: "flex-end", gap: 10 },
  qr: { padding: 12, backgroundColor: STITCH.white },
  codigo: { color: STITCH.onSurface, fontFamily: FUENTES.titulo, fontSize: 24, letterSpacing: 3 },
});
