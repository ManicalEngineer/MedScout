import React, { useState } from 'react';
import { Platform, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useNavigation } from '@react-navigation/native';
import { Button } from '../../components/Button';
import { TOK } from '../../theme/tokens';
import * as nudge from '../../services/nudge';

/** Shown once, before the system permission prompts. */
export function NudgeOptInScreen() {
  const navigation = useNavigation();
  const [busy, setBusy] = useState(false);

  const proceed = async () => {
    setBusy(true);
    try {
      await nudge.requestNudgePermissions();
      nudge.syncGeofences();
    } finally {
      navigation.goBack();
    }
  };

  const decline = async () => {
    await nudge.setEnabled(false);
    navigation.goBack();
  };

  return (
    <SafeAreaView style={styles.root} edges={['top', 'bottom']}>
      <View style={styles.body}>
        <Text style={styles.title}>Help the next person find their meds</Text>
        <Text style={styles.text}>
          When you've been at a pharmacy for a few minutes, MedScout can remind you to share whether they have it.
        </Text>
        <Text style={styles.text}>
          To do that, MedScout collects location data to detect nearby pharmacies, even when the app is closed or not in use.
          When your phone asks, choose {Platform.OS === 'ios' ? '"Change to Always Allow"' : '"Allow all the time"'}.
        </Text>
        <Text style={styles.sub}>
          Your phone does the watching. We aren't told which pharmacies you visit. You can turn this off under Me.
        </Text>
      </View>
      <Button variant="primary" size="lg" loading={busy} disabled={busy} onPress={proceed}>Continue</Button>
      {/* Apple rejects a skip button ahead of its prompt; Google wants one. */}
      {Platform.OS === 'android' && (
        <TouchableOpacity onPress={decline} accessibilityRole="button" style={styles.decline}>
          <Text style={styles.sub}>No thanks</Text>
        </TouchableOpacity>
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: TOK.bg, padding: 20 },
  body: { flex: 1, justifyContent: 'center', gap: 14 },
  title: { fontSize: 24, fontWeight: '700', color: TOK.text },
  text: { fontSize: 15, lineHeight: 22, color: TOK.text },
  sub: { fontSize: 13, lineHeight: 19, color: TOK.textMuted },
  decline: { alignItems: 'center', paddingVertical: 14 },
});
