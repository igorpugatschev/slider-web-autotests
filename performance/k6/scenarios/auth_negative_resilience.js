import http from 'k6/http';
import { check, sleep } from 'k6';

import { BASE_URL } from '../lib/config.js';
import { jsonHeaders } from '../lib/http.js';

const vus = Number.parseInt(__ENV.K6_VUS || '5', 10);
const duration = __ENV.K6_DURATION || '1m';

export const options = {
  scenarios: {
    auth_negative_resilience: {
      executor: 'constant-vus',
      vus,
      duration,
      gracefulStop: '15s',
    },
  },
  thresholds: {
    'checks{critical:true}': ['rate>0.99'],
    'http_req_failed{endpoint:auth_login_negative}': ['rate<0.01'],
    'http_req_duration{endpoint:auth_login_negative}': ['p(95)<2000'],
  },
};

export default function () {
  const response = http.post(
    `${BASE_URL}/api/v1/auth/login`,
    JSON.stringify({
      email: `invalid-${__VU}-${__ITER}@example.invalid`,
      password: 'invalid-password',
    }),
    {
      ...jsonHeaders(),
      tags: { endpoint: 'auth_login_negative', scenario_part: 'negative_auth' },
    },
  );

  check(response, {
    'invalid login rejected without 5xx': (r) => r.status >= 400 && r.status < 500,
  }, { endpoint: 'auth_login_negative', critical: 'true', scenario_part: 'negative_auth' });

  sleep(1);
}
