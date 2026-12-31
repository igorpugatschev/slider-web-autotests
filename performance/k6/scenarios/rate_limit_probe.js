import { check, sleep } from 'k6';

import { login } from '../lib/auth.js';
import { convertPptx } from '../lib/pptx.js';

const vus = Number.parseInt(__ENV.K6_VUS || '1', 10);
const duration = __ENV.K6_DURATION || '2m';

export const options = {
  scenarios: {
    rate_limit_probe: {
      executor: 'constant-vus',
      vus,
      duration,
      gracefulStop: '15s',
    },
  },
  thresholds: {
    'checks{critical:true}': ['rate>0.90'],
    'http_req_failed{endpoint:auth_login}': ['rate<0.01'],
    'http_req_failed{endpoint:pptx_convert}': ['rate<0.20'],
  },
};

export default function () {
  const token = login();
  const response = convertPptx(token, 'small', { scenario_part: 'rate_limit_probe' });

  check(response, {
    'rate-limit probe returns 200 or controlled rejection': (r) => (
      r.status === 200 || r.status === 429 || r.status === 413 || r.status === 422
    ),
    'rate-limit probe has no 5xx': (r) => r.status < 500,
  }, { endpoint: 'pptx_convert', critical: 'true', scenario_part: 'rate_limit_probe' });

  sleep(Number.parseInt(__ENV.K6_RATE_LIMIT_SLEEP_SECONDS || '1', 10));
}
