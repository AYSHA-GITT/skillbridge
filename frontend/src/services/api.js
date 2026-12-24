import axios from 'axios';

const api = axios.create({
  // Production builds talk to the same origin (the reverse proxy forwards /api to Flask).
  baseURL: process.env.REACT_APP_API_URL
    || (process.env.NODE_ENV === 'production' ? '/api' : 'http://localhost:5000/api'),
  withCredentials: true, // sends session cookies automatically
  // Safety net so a request that never answers cannot leave a page loading forever.
  // The backend already bounds Gemini calls (GEMINI_TIMEOUT_SECONDS), so this only
  // fires if the server itself stalls; pages then show their usual error message.
  timeout: 120000,
});

export default api;