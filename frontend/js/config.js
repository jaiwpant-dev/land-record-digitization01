// Backend API location. For the Vercel deployment, replace the localhost
// fallback below with the Render backend URL (https://land-record-api.onrender.com
// or your service URL), or set localStorage 'landRecordApiBase' in the
// browser console for a quick override.
window.API_BASE =
  localStorage.getItem('landRecordApiBase') || 'http://127.0.0.1:8000';
