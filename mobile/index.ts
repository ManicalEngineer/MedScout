import { registerRootComponent } from 'expo';

import App from './App';
// Defines the geofence task; the OS can start the app just to run it.
import './src/services/nudge';

// registerRootComponent calls AppRegistry.registerComponent('main', () => App);
// It also ensures that whether you load the app in Expo Go or in a native build,
// the environment is set up appropriately
registerRootComponent(App);
