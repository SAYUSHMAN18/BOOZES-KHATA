import React, { useCallback, useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useFocusEffect, useRouter } from "expo-router";
import { Ionicons } from "@expo/vector-icons";
import { api } from "@/src/api/client";
import { prettyDate, prettyTime } from "@/src/utils/format";
import { colors, fonts, radius, spacing, type } from "@/src/theme/theme";

export default function StockEntryHistory() {
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const [entries, setEntries] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const list = await api("/stock-entries?limit=200");
      setEntries(list);
    } finally {
      setLoading(false);
    }
  }, []);

  useFocusEffect(useCallback(() => { load(); }, [load]));

  return (
    <View style={{ flex: 1, backgroundColor: colors.surface }}>
      <View style={[styles.header, { paddingTop: insets.top + spacing.sm }]}>
        <Text style={styles.title}>Stock Entry History</Text>
        <Pressable testID="close-stock-history" onPress={() => router.back()} hitSlop={10}>
          <Ionicons name="close" size={26} color={colors.onSurface} />
        </Pressable>
      </View>

      {loading ? (
        <View style={styles.center}><ActivityIndicator color={colors.brand} /></View>
      ) : entries.length === 0 ? (
        <View style={styles.center}>
          <Ionicons name="clipboard-outline" size={48} color={colors.borderStrong} />
          <Text style={styles.emptyTitle}>No entries yet</Text>
          <Text style={styles.emptySub}>Daily stock entries you save will show up here.</Text>
        </View>
      ) : (
        <ScrollView contentContainerStyle={{ padding: spacing.lg, paddingBottom: 40 }} showsVerticalScrollIndicator={false}>
          {entries.map((e) => (
            <View key={e.id} style={styles.card}>
              <View style={styles.cardHeader}>
                <Text style={styles.pName}>{e.brand_name} · {e.size}</Text>
                <Text style={styles.when}>{prettyDate(e.entry_date)} · {prettyTime(e.created_at)}</Text>
              </View>
              <Text style={styles.formula}>
                Opening {e.opening_stock} + Added {e.stock_added} − Sold {e.sold_quantity} − Damaged {e.damaged_quantity} = <Text style={styles.closing}>{e.closing_stock}</Text>
              </Text>
            </View>
          ))}
        </ScrollView>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", paddingHorizontal: spacing.lg, paddingBottom: spacing.md, borderBottomWidth: 1, borderBottomColor: colors.border },
  title: { fontFamily: fonts.bold, fontSize: type.xl, color: colors.onSurface },
  center: { flex: 1, alignItems: "center", justifyContent: "center", padding: spacing.xl },
  emptyTitle: { fontFamily: fonts.bold, fontSize: type.lg, color: colors.onSurface, marginTop: spacing.md },
  emptySub: { fontFamily: fonts.regular, fontSize: type.base, color: colors.onSurfaceMuted, marginTop: 4, textAlign: "center" },
  card: { backgroundColor: colors.surface2, borderRadius: radius.md, borderWidth: 1, borderColor: colors.border, padding: spacing.lg, marginBottom: spacing.md },
  cardHeader: { flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start", marginBottom: spacing.sm },
  pName: { fontFamily: fonts.semibold, fontSize: type.base, color: colors.onSurface, flex: 1 },
  when: { fontFamily: fonts.regular, fontSize: type.sm, color: colors.onSurfaceMuted, marginLeft: spacing.md },
  formula: { fontFamily: fonts.regular, fontSize: type.sm, color: colors.onSurfaceMuted },
  closing: { fontFamily: fonts.bold, color: colors.brand },
});
