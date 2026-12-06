import { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, FlatList, RefreshControl, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Ionicons } from "@expo/vector-icons";
import { FUENTES, SOMBRA, STITCH } from "../constants/theme";
import { getMovimientos } from "../services/puntosService";

const ICONOS = { COMPRA: "bag-handle", VISITA: "walk", ACTIVIDAD: "game-controller", CANJE: "gift" };
const TITULOS = { COMPRA: "Compra", VISITA: "Visita", ACTIVIDAD: "Actividad", CANJE: "Canje" };

// Las monedas llegan como texto con decimales ("416.75"); negativas si se canjearon.
const monedas = (n) => `${n > 0 ? "+" : ""}${n.toLocaleString("es-BO", { maximumFractionDigits: 2 })}`;
const fecha = (iso) => new Date(iso).toLocaleString("es-BO", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

function Movimiento({ item }) {
  const puntos = Number(item.puntos);
  const titulo = item.descripcion || TITULOS[item.tipo] || "Movimiento";
  return (
    <View style={styles.fila} accessible accessibilityLabel={`${titulo}, ${monedas(puntos)} monedas`}>
      <View style={styles.icono}>
        <Ionicons name={ICONOS[item.tipo] || "ellipse"} size={20} color={STITCH.primary} />
      </View>
      <View style={styles.flex}>
        <Text style={styles.titulo} numberOfLines={2}>{titulo}</Text>
        <Text style={styles.meta} numberOfLines={1}>
          {[item.empresa_nombre, fecha(item.creado_en)].filter(Boolean).join(" · ")}
        </Text>
      </View>
      <Text style={[styles.monto, puntos < 0 ? styles.gasto : styles.ganancia]}>{monedas(puntos)}</Text>
    </View>
  );
}

export default function MovimientosScreen({ navigation }) {
  const [items, setItems] = useState(null);
  const [siguiente, setSiguiente] = useState(null); // número de la próxima página, o null si no hay más
  const [error, setError] = useState(null);
  const [refrescando, setRefrescando] = useState(false);
  const [cargandoMas, setCargandoMas] = useState(false);

  const cargar = useCallback(async (pagina = 1) => {
    try {
      const data = await getMovimientos(pagina);
      const nuevos = data.results ?? data;
      // Si llegó un movimiento mientras se paginaba, la API puede repetir alguno: se descarta.
      setItems((antes) => (pagina === 1 ? nuevos : [...antes, ...nuevos.filter((n) => !antes.some((a) => a.id === n.id))]));
      setSiguiente(data.next ? pagina + 1 : null);
      setError(null);
    } catch (err) {
      setError(err.status === 403 ? "El historial de monedas es solo para cuentas de cliente." : err.message);
    }
  }, []);

  useEffect(() => {
    cargar();
  }, [cargar]);

  const refrescar = async () => {
    setRefrescando(true);
    await cargar();
    setRefrescando(false);
  };

  const cargarMas = async () => {
    if (!siguiente || cargandoMas) return;
    setCargandoMas(true);
    await cargar(siguiente);
    setCargandoMas(false);
  };

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <View style={styles.header}>
        <TouchableOpacity onPress={() => navigation.goBack()} style={styles.iconBtn} accessibilityLabel="Volver">
          <Ionicons name="arrow-back" size={24} color={STITCH.primary} />
        </TouchableOpacity>
        <View style={styles.flex}>
          <Text style={styles.encabezado}>Mis movimientos</Text>
          <Text style={styles.meta}>Monedas ganadas y canjeadas</Text>
        </View>
      </View>

      {items === null && !error ? (
        <ActivityIndicator style={styles.cargando} size="large" color={STITCH.primary} />
      ) : (
        <FlatList
          data={items || []}
          keyExtractor={(m) => String(m.id)}
          renderItem={({ item }) => <Movimiento item={item} />}
          contentContainerStyle={styles.contenido}
          refreshControl={<RefreshControl refreshing={refrescando} onRefresh={refrescar} tintColor={STITCH.primary} />}
          ListHeaderComponent={error ? (
            <View style={styles.aviso}>
              <Text style={styles.avisoTexto}>{error}</Text>
              <TouchableOpacity onPress={refrescar}><Text style={styles.enlace}>Reintentar</Text></TouchableOpacity>
            </View>
          ) : null}
          ListEmptyComponent={error ? null : (
            <Text style={styles.vacio}>Todavía no tienes movimientos. Visita el Paseo o compra en un local para ganar monedas.</Text>
          )}
          ListFooterComponent={siguiente ? (
            <TouchableOpacity style={styles.mas} onPress={cargarMas} disabled={cargandoMas}>
              {cargandoMas ? <ActivityIndicator color={STITCH.primary} /> : <Text style={styles.enlace}>Ver más</Text>}
            </TouchableOpacity>
          ) : null}
        />
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: STITCH.surface },
  flex: { flex: 1 },
  header: { flexDirection: "row", alignItems: "center", gap: 8, paddingHorizontal: 12, paddingVertical: 10 },
  iconBtn: { padding: 6 },
  encabezado: { color: STITCH.primary, fontFamily: FUENTES.titulo, fontSize: 24 },
  cargando: { marginTop: 60 },
  contenido: { padding: 16, paddingBottom: 40, gap: 10 },
  fila: { flexDirection: "row", alignItems: "center", gap: 12, padding: 12, borderRadius: 14,
    backgroundColor: STITCH.surfaceLowest, ...SOMBRA },
  icono: { width: 40, height: 40, borderRadius: 20, alignItems: "center", justifyContent: "center",
    backgroundColor: STITCH.surfaceLow },
  titulo: { color: STITCH.onSurface, fontFamily: FUENTES.textoFuerte, fontSize: 14 },
  meta: { color: STITCH.onSurfaceVariant, fontFamily: FUENTES.texto, fontSize: 12.5 },
  monto: { fontFamily: FUENTES.titulo, fontSize: 17 },
  ganancia: { color: "#166534" },
  gasto: { color: STITCH.error },
  vacio: { color: STITCH.onSurfaceVariant, fontFamily: FUENTES.texto, textAlign: "center", marginTop: 30 },
  aviso: { alignItems: "center", gap: 6, paddingVertical: 10 },
  avisoTexto: { color: STITCH.error, fontFamily: FUENTES.texto, textAlign: "center" },
  enlace: { color: STITCH.primary, fontFamily: FUENTES.textoFuerte },
  mas: { alignItems: "center", paddingVertical: 14 },
});
