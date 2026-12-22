// Backend API location. Local development talks to the local backend;
// the deployed frontend talks to the Render backend. Override anytime via
// localStorage 'landRecordApiBase' in the browser console.
window.API_BASE =
  localStorage.getItem('landRecordApiBase') ||
  (['localhost', '127.0.0.1'].includes(location.hostname)
    ? 'http://127.0.0.1:8000'
    : 'https://land-record-api-52zd.onrender.com');
