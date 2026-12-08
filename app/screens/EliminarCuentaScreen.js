import { useState } from "react";
import { KeyboardAvoidingView, Platform, ScrollView, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Ionicons } from "@expo/vector-icons";
import FormField from "../components/FormField";
import PrimaryButton from "../components/PrimaryButton";
import { COLORS } from "../constants/colors";
import { useUserContext } from "../context/UserContext";
import { eliminarCuenta } from "../services/authService";

/** «Eliminar mi cuenta» (Apple y Google Play lo exigen). Pide la contraseña y escribir ELIMINAR. */
export default function EliminarCuentaScreen({ navigation }) {
  const { cerrarSesion } = useUserContext();
  const [password, setPassword] = useState("");
  const [confirmacion, setConfirmacion] = useState("");
  const [error, setError] = useState("");
  const [enviando, setEnviando] = useState(false);
  const listo = password.length > 0 && confirmacion.trim().toUpperCase() === "ELIMINAR";

  const eliminar = async () => {
    setError("");
    setEnviando(true);
    try {
      await eliminarCuenta(password, confirmacion);
      await cerrarSesion(); // la cuenta ya no existe: vuelve al inicio de sesión
    } catch (err) {
      setError(err.message || "No se pudo eliminar la cuenta. Intenta de nuevo.");
      setEnviando(false);
    }
  };

  return (
    <SafeAreaView style={styles.safe}>
      <View style={styles.header}>
        <TouchableOpacity onPress={() => navigation.goBack()} accessibilityLabel="Volver" hitSlop={12}>
          <Ionicons name="arrow-back" size={24} color={COLORS.primary} />
        </TouchableOpacity>
        <Text style={styles.titulo} accessibilityRole="header">Eliminar mi cuenta</Text>
      </View>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
        <ScrollView contentContainerStyle={styles.contenido} keyboardShouldPersistTaps="handled">
          <View style={styles.aviso}>
            <Ionicons name="warning-outline" size={22} color={COLORS.danger} />
            <Text style={styles.avisoTexto}>Esto no se puede deshacer.</Text>
          </View>
          <Text style={styles.parrafo}>Al eliminar tu cuenta:</Text>
          {[
            "Se borran tu nombre, correo, celular, carnet, NIT y fecha de nacimiento.",
            "Pierdes tus monedas, cupones y beneficios.",
            "Se borran tus conversaciones con Jarvis.",
            "Se cierra tu sesión en todos tus teléfonos.",
            "Tus compras y pedidos pasados quedan sin tu nombre, solo para la contabilidad de los locales.",
          ].map((t) => (
            <Text key={t} style={styles.punto}>• {t}</Text>
          ))}
          <Text style={styles.parrafo}>
            La tarjeta del Sorteo Paseo (Wallet) es aparte: para darla de baja escribe a la administración del Paseo.
          </Text>

          <FormField label="Tu contraseña" secure value={password} onChangeText={setPassword}
            autoCapitalize="none" autoComplete="current-password" />
          <FormField label="Escribe ELIMINAR para confirmar" value={confirmacion} onChangeText={setConfirmacion}
            autoCapitalize="characters" autoCorrect={false} />
          {error ? <Text style={styles.error} accessibilityRole="alert">{error}</Text> : null}
          <PrimaryButton title="Eliminar mi cuenta para siempre" onPress={eliminar} loading={enviando}
            disabled={!listo} style={styles.botonPeligro} />
          <PrimaryButton title="Cancelar" variant="outline" onPress={() => navigation.goBack()} />
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: COLORS.bg },
  header: { flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 20, paddingVertical: 12 },
  titulo: { fontSize: 20, fontWeight: "800", color: COLORS.text },
  contenido: { padding: 20, paddingTop: 4 },
  aviso: { flexDirection: "row", alignItems: "center", gap: 8, backgroundColor: "#FEF2F2", borderRadius: 12,
    padding: 12, marginBottom: 14 },
  avisoTexto: { fontSize: 15, fontWeight: "700", color: COLORS.danger },
  parrafo: { fontSize: 14, color: COLORS.text, marginBottom: 8, lineHeight: 20 },
  punto: { fontSize: 14, color: COLORS.muted, marginBottom: 6, lineHeight: 20, paddingLeft: 4 },
  error: { color: COLORS.danger, fontSize: 13, marginBottom: 8 },
  botonPeligro: { backgroundColor: COLORS.danger, marginTop: 8, marginBottom: 6 },
});
