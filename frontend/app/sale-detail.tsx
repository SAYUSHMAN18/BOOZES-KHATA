import React, { useCallback, useMemo, useState } from "react";
import { ActivityIndicator, Alert, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useFocusEffect, useLocalSearchParams, useRouter } from "expo-router";
import { Ionicons } from "@expo/vector-icons";
import { api } from "@/src/api/client";
import { useToast } from "@/src/components/Toast";
import Button from "@/src/components/Button";
import Stepper from "@/src/components/Stepper";
import { formatMoney, prettyTime } from "@/src/utils/format";
import { colors, fonts, radius, spacing, type } from "@/src/theme/theme";

export default function SaleDetail() {
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const toast = useToast();
  const { id } = useLocalSearchParams<{ id: string }>();

  const [sale, setSale] = useState<any>(null);
  const [product, setProduct] = useState<any>(null);
  const [qty, setQty] = useState(1);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [cancelling, setCancelling] = useState(false);

  const load = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    try {
      const [s, products] = await Promise.all([api(`/sales/${id}`), api("/products")]);
      setSale(s);
      setQty(s.quantity);
      setProduct(products.find((p: any) => p.id === s.product_id) || null);
    } catch (e: any) {
      toast.show(e.message, "error");
      router.back();
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  useFocusEffect(useCallback(() => { load(); }, [load]));

  // Stock currently allocated to this sale is available to re-allocate too,
  // so the ceiling is whatever's left on the shelf plus what this sale
  // already took.
  const maxQty = (product?.current_stock || 0) + (sale?.quantity || 0);
  const revenue = sale ? qty * sale.selling_price : 0;
  const profit = sale ? qty * (sale.selling_price - sale.cost_price) : 0;
  const changed = sale && qty !== sale.quantity;

  const save = async () => {
    if (!sale) return;
    setSaving(true);
    try {
      await api(`/sales/${sale.id}`, { method: "PUT", body: { quantity: qty } });
      toast.show("Sale updated", "success");
      router.back();
    } catch (e: any) {
      toast.show(e.message, "error");
    } finally {
      setSaving(false);
    }
  };

  const confirmCancel = () => {
    Alert.alert(
      "Cancel this sale?",
      "The sold quantity will be added back to stock. This can't be undone.",
      [
        { text: "Keep sale", style: "cancel" },
        { text: "Cancel sale", style: "destructive", onPress: doCancel },
      ]
    );
  };

  const doCancel = async () => {
    if (!sale) return;
    setCancelling(true);
    try {
      await api(`/sales/${sale.id}`, { method: "DELETE" });
      toast.show("Sale cancelled, stock restored", "success");
      router.back();
    } catch (e: any) {
      toast.show(e.message, "error");
    } finally {
      setCancelling(false);
    }
  };

  return (
    <View style={{ flex: 1, backgroundColor: colors.surface }}>
      <View style={[styles.header, { paddingTop: insets.top + spacing.sm }]}>
        <Text style={styles.title}>Sale Details</Text>
        <Pressable testID="close-sale-detail" onPress={() => router.back()} hitSlop={10}>
          <Ionicons name="close" size={26} color={colors.onSurface} />
        </Pressable>
      </View>

      {loading || !sale ? (
        <View style={styles.center}><ActivityIndicator color={colors.brand} /></View>
      ) : (
        <ScrollView contentContainerStyle={{ padding: spacing.lg, paddingBottom: insets.bottom + 40 }} showsVerticalScrollIndicator={false}>
          <View style={styles.card}>
            <Text style={styles.pName}>{sale.brand_name} · {sale.size}</Text>
            <Text style={styles.pMeta}>{sale.category} · sold {prettyTime(sale.created_at)}</Text>
          </View>

          <Text style={styles.label}>Quantity</Text>
          <View style={styles.stepBlock}>
            <Stepper testID="edit-qty-stepper" value={qty} onChange={setQty} min={1} max={maxQty} />
            <Text style={styles.stepHint}>Up to {maxQty} available (including what this sale already took)</Text>
          </View>

          <View style={styles.calcRow}>
            <View><Text style={styles.calcLabel}>Total Amount</Text><Text style={styles.calcValue}>{formatMoney(revenue)}</Text></View>
            <View style={{ alignItems: "flex-end" }}><Text style={styles.calcLabel}>Profit</Text><Text style={[styles.calcValue, { color: colors.success }]}>{formatMoney(profit)}</Text></View>
          </View>

          <Button
            testID="save-sale-edit-button"
            title="Save Changes"
            onPress={save}
            loading={saving}
            disabled={!changed || cancelling}
            style={{ marginTop: spacing.md }}
          />
          <Button
            testID="cancel-sale-button"
            title="Cancel Sale"
            variant="danger"
            onPress={confirmCancel}
            loading={cancelling}
            disabled={saving}
            style={{ marginTop: spacing.md }}
          />
        </ScrollView>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", paddingHorizontal: spacing.lg, paddingBottom: spacing.md, borderBottomWidth: 1, borderBottomColor: colors.border },
  title: { fontFamily: fonts.bold, fontSize: type.xl, color: colors.onSurface },
  center: { flex: 1, alignItems: "center", justifyContent: "center" },
  card: { backgroundColor: colors.surface2, borderRadius: radius.md, borderWidth: 1, borderColor: colors.border, padding: spacing.lg, marginBottom: spacing.lg },
  pName: { fontFamily: fonts.semibold, fontSize: type.lg, color: colors.onSurface },
  pMeta: { fontFamily: fonts.regular, fontSize: type.sm, color: colors.onSurfaceMuted, marginTop: 2 },
  label: { fontFamily: fonts.semibold, fontSize: type.base, color: colors.onSurface3, marginBottom: spacing.md },
  stepBlock: { backgroundColor: colors.surface2, borderRadius: radius.md, borderWidth: 1, borderColor: colors.border, padding: spacing.lg, marginBottom: spacing.lg, alignItems: "center" },
  stepHint: { fontFamily: fonts.regular, fontSize: type.sm, color: colors.onSurfaceMuted, marginTop: spacing.md, textAlign: "center" },
  calcRow: { flexDirection: "row", justifyContent: "space-between", backgroundColor: colors.surface2, borderRadius: radius.md, borderWidth: 1, borderColor: colors.border, padding: spacing.lg },
  calcLabel: { fontFamily: fonts.regular, fontSize: type.sm, color: colors.onSurfaceMuted },
  calcValue: { fontFamily: fonts.bold, fontSize: type.xl, color: colors.onSurface, marginTop: 2 },
});
