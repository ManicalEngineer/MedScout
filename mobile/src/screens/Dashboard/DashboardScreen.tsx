import React, { useEffect, useState, useCallback } from 'react';
import {
  View, Text, ScrollView, StyleSheet, TouchableOpacity, RefreshControl,
  Platform, BackHandler, ToastAndroid,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import { TOK } from '../../theme/tokens';
import { Card } from '../../components/Card';
import { Button } from '../../components/Button';
import { Status } from '../../components/Status';
import { Ring } from '../../components/Ring';
import { listRefillCountdowns, RefillCountdown } from '../../services/refill';
import { listProfiles, MedicationProfile } from '../../storage/medicationProfiles';
import { listPharmacies, Pharmacy } from '../../api/pharmacies';
import { listCallLogs, CallLog } from '../../api/calls';
import { getShortageStatus, ShortageStatus } from '../../api/availability';
import { getAreaStats, getProgress, AreaStats, Progress } from '../../api/gamification';

const STATUS_DISPLAY: Record<string, { kind: string; label: string }> = {
  in_stock: { kind: 'ok', label: 'In stock' },
  out_of_stock: { kind: 'out', label: 'Out of stock' },
  check_back: { kind: 'soon', label: 'Back soon' },
  unknown: { kind: 'muted', label: 'Unknown' },
};

export function DashboardScreen() {
  const navigation = useNavigation<any>();
  const [countdown, setCountdown] = useState<RefillCountdown | null>(null);
  const [countdownsByMed, setCountdownsByMed] = useState<Record<string, RefillCountdown>>({});
  const [profiles, setProfiles] = useState<MedicationProfile[]>([]);
  const [primaryProfile, setPrimaryProfile] = useState<MedicationProfile | null>(null);
  const [pharmacies, setPharmacies] = useState<Pharmacy[]>([]);
  const [calls, setCalls] = useState<CallLog[]>([]);
  const [refreshing, setRefreshing] = useState(false);
  const [bannerDismissed, setBannerDismissed] = useState(false);
  const [shortage, setShortage] = useState<ShortageStatus | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [area, setArea] = useState<AreaStats | null>(null);

  const load = useCallback(async () => {
    try {
      const [cds, profs, pharms, logs] = await Promise.all([
        listRefillCountdowns(),
        listProfiles(),
        listPharmacies({}),
        listCallLogs(),
      ]);
      setProfiles(profs);
      setCountdownsByMed(Object.fromEntries(cds.map(c => [c.medication_name, c])));
      setPharmacies(pharms);
      setCalls(logs);

      // Non-blocking: neither should hold up the rest of Home.
      getProgress().then(setProgress).catch(() => {});
      // "Your area" = the area of the first saved pharmacy with a ZIP. The ZIP
      // goes to our own API only, to look up an anonymous area total.
      const zip = pharms.find(p => p.zip_code)?.zip_code;
      if (zip) getAreaStats(zip).then(setArea).catch(() => setArea(null));
      else setArea(null);

      // Primary = whichever tracked medication has the most recent
      // last_fill_date — the one you most recently actually refilled, so
      // presumably the one you're focused on right now. Not urgency, not a
      // manually-set flag: it updates itself the next time you log a fill
      // date for a different medication. Falls back to the first profile if
      // nothing has a fill date yet.
      const withFillDates = profs
        .map(p => ({ profile: p, countdown: cds.find(c => c.medication_name === p.medication_name) }))
        .filter((x): x is { profile: MedicationProfile; countdown: RefillCountdown } => !!x.countdown?.last_fill_date);
      const primary = withFillDates.length > 0
        ? withFillDates.reduce((a, b) => (b.countdown.last_fill_date! > a.countdown.last_fill_date! ? b : a))
        : profs[0]
          ? { profile: profs[0], countdown: cds.find(c => c.medication_name === profs[0].medication_name) ?? null }
          : null;

      setPrimaryProfile(primary?.profile ?? null);
      setCountdown(primary?.countdown ?? null);

      const med = primary?.profile;
      setShortage(med ? await getShortageStatus(med.medication_name).catch(() => null) : null);
    } catch { /* silent */ }
  }, []);

  useFocusEffect(useCallback(() => { load(); }, [load]));

  // Android only, and only while Home (the root tab) is focused -- every
  // other screen keeps its normal back behavior. Double-press-to-exit avoids
  // accidentally quitting the app on a single stray back tap.
  useFocusEffect(useCallback(() => {
    if (Platform.OS !== 'android') return;
    const lastPressRef = { current: 0 };
    const sub = BackHandler.addEventListener('hardwareBackPress', () => {
      const now = Date.now();
      if (now - lastPressRef.current < 2000) {
        return false; // let the default behavior (exit) proceed
      }
      lastPressRef.current = now;
      ToastAndroid.show('Press back again to exit', ToastAndroid.SHORT);
      return true; // handled -- don't exit yet
    });
    return () => sub.remove();
  }, []));

  const onRefresh = async () => {
    setRefreshing(true);
    await load();
    setRefreshing(false);
  };

  const activeProfile = primaryProfile;
  const otherProfiles = profiles.filter(p => p.id !== primaryProfile?.id);
  const hasCountdownData = countdown?.days_remaining != null;
  const days = countdown?.days_remaining ?? 0;
  const ringColor = days > 10 ? TOK.success : days >= 5 ? TOK.primary : TOK.danger;

  const insight = pharmacies.find(p => p.insight);
  const calledToday = calls.filter(c => {
    const d = new Date(c.called_at);
    const now = new Date();
    return d.toDateString() === now.toDateString();
  }).length;

  const formatRelative = (iso: string) => {
    const diff = Date.now() - new Date(iso).getTime();
    const h = Math.floor(diff / 3600000);
    if (h < 1) return 'Just now';
    if (h < 24) return `${h}h ago`;
    const d = Math.floor(h / 24);
    if (d === 1) return 'Yesterday';
    return `${d}d ago`;
  };

  return (
    <SafeAreaView style={styles.root} edges={['top']}>
    <ScrollView
      style={styles.flex}
      contentContainerStyle={styles.content}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={TOK.primary} />}
    >
      {/* Shortage banner — real, medication-specific, FDA-sourced. Only shows
          when there's actually something to say, not a canned weekly message. */}
      {shortage && shortage.status !== 'available' && !bannerDismissed && (
        <View style={styles.banner}>
          <Text style={styles.bannerText}>
            {shortage.status === 'unavailable' ? '⚠ National shortage: ' : '⚠ Limited availability: '}
          </Text>
          <Text style={styles.bannerMuted}>
            {shortage.detail || `${shortage.medication_name} is affected nationally. Expect more calls than usual.`}
          </Text>
          <TouchableOpacity
            onPress={() => setBannerDismissed(true)}
            style={styles.bannerDismiss}
            hitSlop={{ top: 16, bottom: 16, left: 16, right: 16 }}
            accessibilityRole="button"
            accessibilityLabel="Dismiss shortage banner"
          >
            <Text style={styles.bannerDismissText}>✕</Text>
          </TouchableOpacity>
        </View>
      )}

      {/* Header */}
      <Text style={styles.med}>
        {activeProfile ? `${activeProfile.medication_name} · ${activeProfile.strength}` : 'No medication set'}
      </Text>
      <Text style={styles.headline}>
        {hasCountdownData
          ? `You're ${days} ${days === 1 ? 'day' : 'days'} ahead`
          : activeProfile
            ? 'Set a refill date to track your supply'
            : "You're 0 days ahead"}
      </Text>

      {/* Ring */}
      <View style={styles.ringWrap}>
        <Ring days={days} color={ringColor} runOutDate={countdown?.run_out_date} />
      </View>

      {/* Other tracked medications — the ring above always shows whichever
          one you most recently refilled; the rest still need attention. */}
      {otherProfiles.length > 0 && (
        <Card style={{ padding: 0, marginBottom: 16 }}>
          {otherProfiles.map((p, i) => {
            const cd = countdownsByMed[p.medication_name];
            const daysLeft = cd?.days_remaining;
            return (
              <View
                key={p.id}
                style={[styles.otherMedRow, i < otherProfiles.length - 1 && styles.callRowBorder]}
              >
                <Text style={styles.otherMedName}>{p.medication_name} · {p.strength}</Text>
                <Text style={styles.otherMedDays}>
                  {daysLeft != null ? `${daysLeft}d left` : 'No fill date'}
                </Text>
              </View>
            );
          })}
        </Card>
      )}

      {/* CTA */}
      <Button
        variant="primary"
        size="lg"
        onPress={() => navigation.navigate('Hunt')}
      >
        Start today's hunt
      </Button>
      <Text style={styles.stats}>
        {pharmacies.length} PHARMAC{pharmacies.length === 1 ? 'Y' : 'IES'} SAVED · {calledToday} CALLED TODAY
      </Text>

      {/* Monthly streak — only once there is one, and never if badges are hidden. */}
      {progress?.gamification_enabled && progress.streak.current_months > 0 && (
        <TouchableOpacity
          style={styles.streakChip}
          onPress={() => navigation.navigate('Me')}
          accessibilityRole="button"
          accessibilityLabel={`${progress.streak.current_months} month reporting streak. Open profile`}
        >
          <Text style={styles.streakText}>
            🔥 {progress.streak.current_months}-month streak
            {!progress.streak.reported_this_month ? ' · share a call this month to keep it' : ''}
          </Text>
        </TouchableOpacity>
      )}

      {/* Community activity in your area (anonymous totals). */}
      {area?.area_name && area.last_30_days && (
        <Card style={styles.areaCard}>
          <Text style={styles.areaLabel}>YOUR AREA</Text>
          <Text style={styles.areaText}>
            {area.last_30_days.count != null ? (
              <>
                <Text style={styles.areaCount}>{area.last_30_days.count.toLocaleString()} reports</Text>
                {` in the ${area.area_name} area in the last 30 days.`}
              </>
            ) : (
              `Fewer than ${area.last_30_days.fewer_than} reports in the ${area.area_name} area in the last 30 days. Share your next call to help people near you.`
            )}
          </Text>
        </Card>
      )}

      {/* Insight card */}
      {insight && (
        <Card accent style={styles.insightCard}>
          <Text style={styles.insightLabel}>✦ INSIGHT</Text>
          <Text style={styles.insightText}>{insight.insight}</Text>
        </Card>
      )}

      {/* Recent calls */}
      {calls.length > 0 && (
        <>
          <Text style={styles.sectionLabel}>RECENT CALLS</Text>
          <Card style={{ padding: 0 }}>
            {calls.slice(0, 9).map((c, i) => {
              const s = STATUS_DISPLAY[c.status] ?? { kind: 'muted', label: c.status };
              const pharm = pharmacies.find(p => p.id === c.pharmacy_id);
              return (
                <View
                  key={c.id}
                  style={[styles.callRow, i < Math.min(calls.length, 9) - 1 && styles.callRowBorder]}
                >
                  <View style={styles.flex}>
                    <Text style={styles.callName}>{pharm?.name ?? `Pharmacy #${c.pharmacy_id}`}</Text>
                    <Text style={styles.callTime}>{formatRelative(c.called_at)}</Text>
                  </View>
                  <Status kind={s.kind} label={s.label} />
                </View>
              );
            })}
          </Card>
        </>
      )}

      {calls.length === 0 && pharmacies.length === 0 && (
        <Card style={styles.emptyCard}>
          <Text style={styles.emptyTitle}>Ready to hunt?</Text>
          <Text style={styles.emptyBody}>Add pharmacies in the Hunt tab to get started.</Text>
          <Button
            variant="outline"
            size="sm"
            onPress={() => navigation.navigate('Hunt')}
            style={{ marginTop: 12 }}
          >
            Go to Hunt
          </Button>
        </Card>
      )}
    </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: TOK.bg },
  content: { padding: 16, paddingTop: 16, gap: 0, paddingBottom: 20 },
  flex: { flex: 1 },
  banner: {
    flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap',
    backgroundColor: TOK.dangerDim,
    borderWidth: 1, borderColor: 'rgba(239,68,68,0.3)',
    borderRadius: 10, padding: 10, marginBottom: 16, gap: 0,
  },
  bannerText: { fontSize: 12, color: TOK.text, fontWeight: '600' },
  bannerMuted: { fontSize: 12, color: TOK.textMuted, flex: 1 },
  bannerDismiss: { padding: 4 },
  bannerDismissText: { fontSize: 13, color: TOK.textMuted },
  med: { fontSize: 13, color: TOK.textMuted, marginBottom: 4 },
  headline: { fontSize: 26, fontWeight: '700', color: TOK.text, letterSpacing: -0.6, marginBottom: 16 },
  ringWrap: { alignItems: 'center', marginBottom: 18 },
  stats: { fontSize: 11, color: TOK.textDim, textAlign: 'center', letterSpacing: 0.3, marginTop: 10, marginBottom: 16 },
  streakChip: {
    alignSelf: 'center', paddingHorizontal: 14, paddingVertical: 8, minHeight: 36, justifyContent: 'center',
    borderRadius: 999, borderWidth: 1, borderColor: 'rgba(249,115,22,0.4)', backgroundColor: TOK.primaryDim,
    marginBottom: 16,
  },
  streakText: { fontSize: 12, fontWeight: '600', color: TOK.text },
  areaCard: { marginBottom: 16 },
  areaLabel: { fontSize: 11, color: TOK.textDim, fontWeight: '600', letterSpacing: 0.6, marginBottom: 6 },
  areaText: { fontSize: 14, lineHeight: 20, color: TOK.text },
  areaCount: { fontWeight: '700', color: TOK.primary },
  insightCard: {
    backgroundColor: TOK.primaryDim,
    borderColor: 'rgba(249,115,22,0.4)',
    marginBottom: 20,
    marginTop: 4,
  },
  insightLabel: {
    fontSize: 11, color: TOK.primary, fontWeight: '600', letterSpacing: 0.6, marginBottom: 6,
  },
  insightText: { fontSize: 14, lineHeight: 20, color: TOK.text },
  sectionLabel: { fontSize: 11, color: TOK.textDim, fontWeight: '600', letterSpacing: 0.6, marginBottom: 8 },
  callRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', padding: 12 },
  callRowBorder: { borderBottomWidth: 0.5, borderBottomColor: TOK.borderSoft },
  otherMedRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', padding: 12 },
  otherMedName: { fontSize: 13, fontWeight: '500', color: TOK.text },
  otherMedDays: { fontSize: 12, color: TOK.textMuted },
  callName: { fontSize: 14, fontWeight: '500', color: TOK.text },
  callTime: { fontSize: 11, color: TOK.textMuted, marginTop: 2 },
  emptyCard: { marginTop: 32, alignItems: 'center' },
  emptyTitle: { fontSize: 16, fontWeight: '700', color: TOK.text, marginBottom: 8 },
  emptyBody: { fontSize: 13, color: TOK.textMuted, textAlign: 'center' },
});
