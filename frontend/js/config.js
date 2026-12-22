// Backend API location. Local development talks to the local backend;
// the deployed frontend talks to the Render backend. Override anytime via
// localStorage 'landRecordApiBase' in the browser console.
(() => {
  let stored = localStorage.getItem('landRecordApiBase');
  // A stale override pointing at a dead/old backend makes every workspace
  // page hang on Loading. Drop known-dead hosts and fall back to default.
  if (stored && /land-record-backend\.onrender\.com/.test(stored)) {
    localStorage.removeItem('landRecordApiBase');
    stored = null;
  }
  window.API_BASE =
    stored ||
    (['localhost', '127.0.0.1'].includes(location.hostname)
      ? 'http://127.0.0.1:8000'
      : 'https://land-record-api-52zd.onrender.com');
})();

// Public demo viewer key (read-only): visitors can see dashboard/records
// without entering a key. Upload/review still need an officer key saved
// in Settings. This key only grants viewer access.
window.DEFAULT_API_KEY = 'RjfnwkP6E88Z8YKST8UD0tCJHZpjVSuY';
