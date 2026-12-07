import React, { useEffect, useState } from 'react';
import { Alert, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { RouteProp, useNavigation, useRoute } from '@react-navigation/native';
import { Button } from '../../components/Button';
import { BadgeCelebration } from '../../components/BadgeCelebration';
import { TOK } from '../../theme/tokens';
import { submitReport } from '../../api/availability';
import type { EarnedBadge } from '../../api/gamification';
import { listProfiles, MedicationProfile } from '../../storage/medicationProfiles';
import { track } from '../../services/metrics';
import { markWrongPlace } from '../../services/nudge';
import { reportTimeBucket } from '../../services/nudgeLogic';
import { offerRefillReset } from '../../services/refillReset';
import type { RootStackParamList } from '../../navigation/AppNavigator';

/** One tap from the reminder to a community report. */
export function NudgeReportScreen() {
  const navigation = useNavigation();
  const { pharmacy, firedAt } = useRoute<RouteProp<RootStackParamList, 'NudgeReport'>>().params;
  const [profiles, setProfiles] = useState<MedicationProfile[]>([]);
  const [profile, setProfile] = useState<MedicationProfile | null>(null);
  const [saving, setSaving] = useState(false);
  const [badges, setBadges] = useState<EarnedBadge[]>([]);

  useEffect(() => {
    track('report_started', 'nudge');
    listProfiles().then(list => { setProfiles(list); setProfile(list[0] ?? null); }).catch(() => {});
  }, []);

  const send = async (status: 'in_stock' | 'out_of_stock') => {
    if (!profile) return;
    setSaving(true);
    try {
      const saved = await submitReport({
        pharmacy_name: pharmacy.name,
        pharmacy_address: pharmacy.address,
        latitude: pharmacy.latitude,
        longitude: pharmacy.longitude,
        medication_name: profile.medication_name,
        strength: profile.strength,
        status,
        entry_method: 'nudge',
      });
      track('report_completed', 'nudge');
      track('nudge_report_time', reportTimeBucket(Date.now() - firedAt));
      if (status === 'in_stock') await offerRefillReset(profile.medication_name);
      if (saved.new_badges?.length) setBadges(saved.new_badges);
      else {
        Alert.alert('Thank you', 'Your report will help someone nearby.');
        navigation.goBack();
      }
    } catch (e: any) {
      Alert.alert('Could not send report', e?.message ?? 'Try again in a moment.');
      setSaving(false);
    }
  };

  const wrongPlace = () => {
    track('nudge_wrong_place');
    markWrongPlace(pharmacy.place_id).catch(() => {});
    navigation.goBack();
  };

  return (
    <SafeAreaView style={styles.root} edges={['top', 'bottom']}>
      <View style={styles.body}>
        <Text style={styles.title}>{pharmacy.name}</Text>
        <Text style={styles.sub}>{pharmacy.address}</Text>
        <Text style={styles.question}>
          Do they have {profile ? `${profile.medication_name} ${profile.strength}` : 'your medication'}?
        </Text>
        {profiles.length > 1 && (
          <View style={styles.chips}>
            {profiles.map(p => (
              <TouchableOpacity
                key={p.id}
                style={[styles.chip, profile?.id === p.id && styles.chipActive]}
                onPress={() => setProfile(p)}
                accessibilityRole="button"
              >
                <Text style={styles.chipText}>{p.medication_name} · {p.strength}</Text>
              </TouchableOpacity>
            ))}
          </View>
        )}
        <Button variant="success" size="lg" disabled={saving || !profile} onPress={() => send('in_stock')}>In stock</Button>
        <Button variant="dark" size="lg" disabled={saving || !profile} onPress={() => send('out_of_stock')}>Out of stock</Button>
        <Text style={styles.sub}>Shared anonymously with the community.</Text>
      </View>
      <TouchableOpacity onPress={wrongPlace} style={styles.link} accessibilityRole="button">
        <Text style={styles.sub}>I wasn't at this pharmacy</Text>
      </TouchableOpacity>
      <TouchableOpacity onPress={() => navigation.goBack()} style={styles.link} accessibilityRole="button">
        <Text style={styles.sub}>Not now</Text>
      </TouchableOpacity>
      <BadgeCelebration badges={badges} onClose={() => { setBadges([]); navigation.goBack(); }} />
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: TOK.bg, padding: 20 },
  body: { flex: 1, justifyContent: 'center', gap: 12 },
  title: { fontSize: 24, fontWeight: '700', color: TOK.text },
  question: { fontSize: 17, color: TOK.text, marginTop: 12 },
  sub: { fontSize: 13, color: TOK.textMuted },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  chip: { paddingHorizontal: 12, paddingVertical: 6, borderWidth: 1, borderColor: TOK.border, borderRadius: 999 },
  chipActive: { borderColor: TOK.primary, backgroundColor: TOK.primaryDim },
  chipText: { fontSize: 13, color: TOK.text },
  link: { alignItems: 'center', paddingVertical: 12 },
});
