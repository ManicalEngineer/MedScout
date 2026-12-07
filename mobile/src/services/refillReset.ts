import { Alert } from 'react-native';
import { updateRefillCountdown } from './refill';
import { localDate } from './refillLogic';

/** After an in-stock report: offer to restart the refill countdown from today.
 * In stock doesn't mean they filled it, so we ask. Resolves once answered. */
export function offerRefillReset(medicationName: string): Promise<void> {
  return new Promise(resolve => {
    const reset = async () => {
      try {
        await updateRefillCountdown(medicationName, { last_fill_date: localDate(Date.now()) });
      } catch {
        Alert.alert('Could not update', 'You can set your fill date under Me.');
      }
      resolve();
    };
    Alert.alert(
      'Did you fill it today?',
      `We can restart your ${medicationName} refill countdown. The fill date stays on this phone.`,
      [
        { text: 'Not yet', style: 'cancel', onPress: () => resolve() },
        { text: 'Yes, reset it', onPress: reset },
      ],
      { cancelable: false },
    );
  });
}
