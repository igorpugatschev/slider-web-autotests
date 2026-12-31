import { check, sleep } from 'k6';

import { login } from '../lib/auth.js';
import { checkConfirmRead, checkSuccessfulConvert } from '../lib/checks.js';
import { convertPptx, confirmRead, waitForPptxDone } from '../lib/pptx.js';
import { loadDashboard } from '../lib/dashboard.js';

const rate = Number.parseInt(__ENV.K6_RATE || '2', 10);
const duration = __ENV.K6_DURATION || '2m';
const preAllocatedVUs = Number.parseInt(__ENV.K6_PRE_ALLOCATED_VUS || '5', 10);

export const options = {
  scenarios: {
    pptx_load_baseline: {
      executor: 'constant-arrival-rate',
      rate,
      timeUnit: '1m',
      duration,
      preAllocatedVUs,
      maxVUs: Number.parseInt(__ENV.K6_MAX_VUS || '20', 10),
    },
  },
  thresholds: {
    'checks{critical:true}': ['rate>0.99'],
    'http_req_failed{endpoint:auth_login}': ['rate<0.01'],
    'http_req_failed{endpoint:pptx_convert}': ['rate<0.02'],
    'http_req_failed{endpoint:pptx_confirm_read}': ['rate<0.02'],
    'http_req_failed{endpoint:dashboard_presentation}': ['rate<0.01'],
    'http_req_duration{endpoint:auth_login}': ['p(95)<2000'],
    'http_req_duration{endpoint:dashboard_presentation}': ['p(95)<2000'],
  },
};

export default function () {
  const token = login();

  const convertResponse = convertPptx(token, 'small', { scenario_part: 'baseline' });
  if (checkSuccessfulConvert(convertResponse, { scenario_part: 'baseline' })) {
    const uid = convertResponse.json('data.uid');
    const finalStatus = waitForPptxDone(token, uid, { scenario_part: 'baseline' });
    check(finalStatus, {
      'pptx baseline conversion reaches done': (result) => result.status === 'done',
    }, { endpoint: 'pptx_status', critical: 'true', scenario_part: 'baseline' });

    if (finalStatus.status === 'done') {
      checkConfirmRead(
        confirmRead(token, uid, { scenario_part: 'baseline' }),
        { scenario_part: 'baseline' },
      );
    }
  }

  loadDashboard(token, { scenario_part: 'baseline' });
  sleep(1);
}
