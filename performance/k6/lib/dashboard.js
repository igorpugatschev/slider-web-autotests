import http from 'k6/http';
import { check } from 'k6';

import { BASE_URL } from './config.js';
import { authHeaders } from './http.js';

export function loadDashboard(token, tags = {}) {
  const response = http.get(
    `${BASE_URL}/api/v1/dashboard/presentation?page=1&limit=12&title=my`,
    {
      headers: authHeaders(token),
      tags: { endpoint: 'dashboard_presentation', ...tags },
    },
  );

  check(response, {
    'dashboard status is 200': (r) => r.status === 200,
    'dashboard success is true': (r) => r.json('success') === true,
  }, { endpoint: 'dashboard_presentation', critical: 'true', ...tags });

  return response;
}
