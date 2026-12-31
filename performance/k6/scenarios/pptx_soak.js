import { check, sleep } from 'k6';

import { login } from '../lib/auth.js';
import { checkConfirmRead, checkSuccessfulConvert } from '../lib/checks.js';
import { convertPptx, confirmRead, waitForPptxDone } from '../lib/pptx.js';
import { loadDashboard } from '../lib/dashboard.js';

const vus = Number.parseInt(__ENV.K6_VUS || '5', 10);
const duration = __ENV.K6_DURATION || '30m';

export const options = {
  scenarios: {
    pptx_soak: {
      executor: 'constant-vus',
      vus,
      duration,
      gracefulStop: '60s',
    },
  },
  thresholds: {
    'checks{critical:true}': ['rate>0.99'],
    'http_req_failed{endpoint:auth_login}': ['rate<0.01'],
    'http_req_failed{endpoint:pptx_convert}': ['rate<0.03'],
    'http_req_failed{endpoint:pptx_confirm_read}': ['rate<0.03'],
    'http_req_failed{endpoint:dashboard_presentation}': ['rate<0.01'],
    'http_req_duration{endpoint:auth_login}': ['p(95)<2500'],
    'http_req_duration{endpoint:dashboard_presentation}': ['p(95)<2500'],
  },
};

export default function () {
  const token = login();

  const convertResponse = convertPptx(token, 'medium', { scenario_part: 'soak' });
  if (checkSuccessfulConvert(convertResponse, { scenario_part: 'soak' })) {
    const uid = convertResponse.json('data.uid');
    const finalStatus = waitForPptxDone(token, uid, { scenario_part: 'soak' });
    check(finalStatus, {
      'pptx soak conversion reaches done': (result) => result.status === 'done',
    }, { endpoint: 'pptx_status', critical: 'true', scenario_part: 'soak' });

    if (finalStatus.status === 'done') {
      checkConfirmRead(confirmRead(token, uid, { scenario_part: 'soak' }), { scenario_part: 'soak' });
    }
  }

  loadDashboard(token, { scenario_part: 'soak' });
  sleep(Number.parseInt(__ENV.K6_SOAK_SLEEP_SECONDS || '10', 10));
}
