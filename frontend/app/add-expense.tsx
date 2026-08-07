import React, { useState } from "react";
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useRouter } from "expo-router";
import { Ionicons } from "@expo/vector-icons";
import { api } from "@/src/api/client";
import { useToast } from "@/src/components/Toast";
import Input from "@/src/components/Input";
import Button from "@/src/components/Button";
import { colors, fonts, radius, spacing, type } from "@/src/theme/theme";

const EXPENSE_CATEGORIES = ["Rent", "Electricity", "Salary", "Transport", "Maintenance", "Other"];

export default function AddExpense() {
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const toast = useToast();

  const [category, setCategory] = useState(EXPENSE_CATEGORIES[0]);
  const [customCategory, setCustomCategory] = useState("");
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);

  const finalCategory = customCategory.trim() || category;

  const save = async () => {
    if (!finalCategory) { toast.show("Select or enter an expense category", "error"); return; }
    if (!amount || Number(amount) <= 0) { toast.show("Enter a valid amount", "error"); return; }
    setSaving(true);
    try {
      await api("/expenses", {
        method: "POST",
        body: { category: finalCategory, amount: Number(amount), note: note.trim() },
      });
      toast.show("Expense recorded", "success");
      router.back();
    } catch (e: any) {
      toast.show(e.message, "error");
    } finally {
      setSaving(false);
    }
  };

  return (
    <KeyboardAvoidingView style={{ flex: 1, backgroundColor: colors.surface }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <View style={[styles.header, { paddingTop: insets.top + spacing.sm }]}>
        <Text style={styles.title}>Add Expense</Text>
        <Pressable testID="close-add-expense" onPress={() => router.back()} hitSlop={10}>
          <Ionicons name="close" size={26} color={colors.onSurface} />
        </Pressable>
      </View>

      <ScrollView contentContainerStyle={{ padding: spacing.lg, paddingBottom: insets.bottom + 40 }} keyboardShouldPersistTaps="handled" showsVerticalScrollIndicator={false}>
        <Text style={styles.label}>Category</Text>
        <View style={styles.chips}>
          {EXPENSE_CATEGORIES.map((c) => (
            <Pressable
              key={c}
              testID={`expense-cat-${c}`}
              onPress={() => { setCategory(c); setCustomCategory(""); }}
              style={[styles.chip, category === c && !customCategory && styles.chipActive]}
            >
              <Text style={[styles.chipText, category === c && !customCategory && styles.chipTextActive]}>{c}</Text>
            </Pressable>
          ))}
        </View>
        <Input testID="custom-category-input" placeholder="Or type a custom category" value={customCategory} onChangeText={setCustomCategory} />

        <Input
          testID="expense-amount-input"
          label="Amount (₹)"
          placeholder="0"
          keyboardType="numeric"
          value={amount}
          onChangeText={setAmount}
        />
        <Input
          testID="expense-note-input"
          label="Note (optional)"
          placeholder="e.g. August rent"
          value={note}
          onChangeText={setNote}
        />

        <Button testID="save-expense-button" title="Save Expense" onPress={save} loading={saving} />
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", paddingHorizontal: spacing.lg, paddingBottom: spacing.md, borderBottomWidth: 1, borderBottomColor: colors.border },
  title: { fontFamily: fonts.bold, fontSize: type.xl, color: colors.onSurface },
  label: { fontFamily: fonts.medium, fontSize: type.base, color: colors.onSurface3, marginBottom: spacing.sm },
  chips: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm, marginBottom: spacing.lg },
  chip: { paddingHorizontal: spacing.lg, paddingVertical: spacing.sm, borderRadius: radius.pill, backgroundColor: colors.surface2, borderWidth: 1, borderColor: colors.border },
  chipActive: { backgroundColor: colors.brandSoft, borderColor: colors.brand },
  chipText: { fontFamily: fonts.medium, fontSize: type.base, color: colors.onSurface3 },
  chipTextActive: { color: colors.onBrandSoft, fontFamily: fonts.semibold },
});
