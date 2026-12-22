// Backend API location. Override per deployment by editing this file or by
// setting localStorage 'landRecordApiBase' in the browser console.
window.API_BASE =
  localStorage.getItem('landRecordApiBase') || 'http://127.0.0.1:8000';
