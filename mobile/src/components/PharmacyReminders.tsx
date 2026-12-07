import React, { useCallback, useState } from 'react';
import { Linking, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { useFocusEffect } from '@react-navigation/native';
import { TOK } from '../theme/tokens';
import { Card } from './Card';
import { Toggle } from './Toggle';
import * as nudge from '../services/nudge';

/** The on/off setting for pharmacy report reminders, under Me. */
export function PharmacyReminders() {
  const [enabled, setEnabled] = useState(true);
  const [allowed, setAllowed] = useState(true);

  const load = useCallback(() => {
    nudge.readState().then(s => setEnabled(s.enabled));
    nudge.hasPermissions().then(setAllowed).catch(() => {});
  }, []);
  useFocusEffect(load);

  const change = async (value: boolean) => {
    setEnabled(value);
    if (value && !(await nudge.hasPermissions())) await nudge.requestNudgePermissions().catch(() => {});
    await nudge.setEnabled(value);
    load();
  };

  return (
    <>
      <Text style={styles.label}>PHARMACY REMINDERS</Text>
      <Card style={styles.card}>
        <View style={styles.row}>
          <View style={styles.flex}>
            <Text style={styles.title}>Remind me to share stock</Text>
            <Text style={styles.sub}>A nudge after a few minutes at a pharmacy, so you can help others.</Text>
          </View>
          <Toggle value={enabled} onValueChange={change} accessibilityLabel="Pharmacy reminders" />
        </View>
        {enabled && !allowed && (
          <TouchableOpacity onPress={() => Linking.openSettings()} accessibilityRole="button">
            <Text style={styles.warn}>Off until you allow notifications and "Always" location. Open settings</Text>
          </TouchableOpacity>
        )}
      </Card>
    </>
  );
}

const styles = StyleSheet.create({
  label: { fontSize: 11, color: TOK.textDim, fontWeight: '600', letterSpacing: 0.6, marginBottom: 8 },
  card: { marginBottom: 16, gap: 10 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  flex: { flex: 1 },
  title: { fontSize: 13, fontWeight: '600', color: TOK.text, marginBottom: 2 },
  sub: { fontSize: 11, color: TOK.textMuted },
  warn: { fontSize: 12, color: TOK.primary },
});
