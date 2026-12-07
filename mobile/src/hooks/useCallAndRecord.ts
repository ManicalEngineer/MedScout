/**
 * Call, then record a spoken summary.
 *
 *  1. startCall() opens the dialer straight away. Nothing is recorded first:
 *     iOS gives the mic to the phone call, and waiting on a recording to start
 *     could keep the dialer from ever opening.
 *  2. Once the app has been to the background and is active again, we start
 *     recording the user's summary of the call.
 *  3. The caller shows a "Done" button that calls finishSummary(), which stops
 *     the recording and invokes onCallReturned(uri).
 *
 * If the user cancels the iOS call prompt the app never reaches the background,
 * so the status stays 'in_call' and the caller lets them tap to dial again.
 */
import { useRef, useState, useEffect, useCallback } from 'react';
import { AppState, AppStateStatus, Linking, Alert } from 'react-native';
import { Audio } from 'expo-av';
import { Recording } from 'expo-av/build/Audio';

// whisper.rn only parses raw PCM WAV (RIFF/WAVE header) — it does not decode
// AAC, so Audio.RecordingOptionsPresets.HIGH_QUALITY (.m4a) fails transcription
// with "Invalid WAV file". iOS can record LPCM WAV directly via MediaRecorder;
// Android's MediaRecorder has no raw-WAV output format, so it stays on AAC here
// (Whisper transcription is a known gap on Android until that's addressed).
const WAV_RECORDING_OPTIONS: Audio.RecordingOptions = {
  isMeteringEnabled: true,
  android: {
    extension: '.m4a',
    outputFormat: Audio.AndroidOutputFormat.MPEG_4,
    audioEncoder: Audio.AndroidAudioEncoder.AAC,
    sampleRate: 16000,
    numberOfChannels: 1,
    bitRate: 64000,
  },
  ios: {
    extension: '.wav',
    outputFormat: Audio.IOSOutputFormat.LINEARPCM,
    audioQuality: Audio.IOSAudioQuality.HIGH,
    sampleRate: 16000,
    numberOfChannels: 1,
    bitRate: 256000,
    linearPCMBitDepth: 16,
    linearPCMIsBigEndian: false,
    linearPCMIsFloat: false,
  },
  web: {},
};

export type CallRecordStatus = 'idle' | 'in_call' | 'summarizing' | 'returning' | 'done' | 'error';

interface UseCallAndRecordOptions {
  onCallReturned: (audioUri: string | null) => void;
}

export function useCallAndRecord({ onCallReturned }: UseCallAndRecordOptions) {
  const [status, setStatus] = useState<CallRecordStatus>('idle');
  const recordingRef = useRef<Recording | null>(null);
  const calledRef = useRef(false);
  const wentToBackgroundRef = useRef(false);

  const stopRecording = async (): Promise<string | null> => {
    if (!recordingRef.current) return null;
    try {
      await recordingRef.current.stopAndUnloadAsync();
      const uri = recordingRef.current.getURI() ?? null;
      recordingRef.current = null;
      return uri;
    } catch {
      recordingRef.current = null;
      return null;
    }
  };

  const startRecording = async (): Promise<boolean> => {
    try {
      const { granted } = await Audio.requestPermissionsAsync();
      if (!granted) return false;
      await Audio.setAudioModeAsync({
        allowsRecordingIOS: true,
        playsInSilentModeIOS: true,
      });
      const { recording } = await Audio.Recording.createAsync(
        WAV_RECORDING_OPTIONS,
      );
      recordingRef.current = recording;
      return true;
    } catch {
      return false;
    }
  };

  // Watch for the app returning to the foreground after a call. iOS can come
  // back as background → inactive → active, so remember that we left rather
  // than comparing with the previous state.
  useEffect(() => {
    const sub = AppState.addEventListener('change', async (next) => {
      if (!calledRef.current) return;
      if (next === 'background') {
        wentToBackgroundRef.current = true;
      } else if (next === 'active' && wentToBackgroundRef.current) {
        wentToBackgroundRef.current = false;
        calledRef.current = false;
        const started = await startRecording();
        setStatus(started ? 'summarizing' : 'error');
      }
    });
    return () => sub.remove();
  }, []);

  const startCall = useCallback(async (phoneNumber: string) => {
    const num = phoneNumber.replace(/[^\d+]/g, '');
    if (!num) { Alert.alert('No phone number', 'This pharmacy has no phone number saved.'); return; }

    calledRef.current = true;
    wentToBackgroundRef.current = false;
    setStatus('in_call');
    try {
      await Linking.openURL(`tel:${num}`);
    } catch {
      calledRef.current = false;
      setStatus('idle');
      Alert.alert('Could not open dialer', phoneNumber);
    }
  }, []);

  const finishSummary = useCallback(async () => {
    calledRef.current = false;
    setStatus('returning');
    const uri = await stopRecording();
    await Audio.setAudioModeAsync({ allowsRecordingIOS: false });
    setStatus('done');
    onCallReturned(uri);
  }, [onCallReturned]);

  const cancel = useCallback(async () => {
    calledRef.current = false;
    await stopRecording();
    await Audio.setAudioModeAsync({ allowsRecordingIOS: false });
    setStatus('idle');
  }, []);

  return { status, startCall, finishSummary, cancel };
}
