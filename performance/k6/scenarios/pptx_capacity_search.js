import { check, sleep } from 'k6';

import { login } from '../lib/auth.js';
import { checkConfirmRead, checkSuccessfulConvert } from '../lib/checks.js';
import { convertPptx, confirmRead, waitForPptxDone } from '../lib/pptx.js';
import { loadDashboard } from '../lib/dashboard.js';

export const options = {
  scenarios: {
    pptx_capacity_search: {
      executor: 'ramping-vus',
      stages: [
        { duration: __ENV.K6_STAGE_1_DURATION || '5m', target: Number.parseInt(__ENV.K6_STAGE_1_TARGET || '5', 10) },
        { duration: __ENV.K6_STAGE_2_DURATION || '5m', target: Number.parseInt(__ENV.K6_STAGE_2_TARGET || '10', 10) },
        { duration: __ENV.K6_STAGE_3_DURATION || '5m', target: Number.parseInt(__ENV.K6_STAGE_3_TARGET || '15', 10) },
        { duration: __ENV.K6_STAGE_4_DURATION || '5m', target: Number.parseInt(__ENV.K6_STAGE_4_TARGET || '0', 10) },
      ],
      gracefulRampDown: '60s',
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
  const fileKey = __ITER % 3 === 0 ? 'dummy' : 'small';

  const convertResponse = convertPptx(token, fileKey, { scenario_part: 'capacity' });
  if (checkSuccessfulConvert(convertResponse, { scenario_part: 'capacity' })) {
    const uid = convertResponse.json('data.uid');
    const finalStatus = waitForPptxDone(token, uid, { scenario_part: 'capacity' });
    check(finalStatus, {
      'pptx capacity conversion reaches done': (result) => result.status === 'done',
    }, { endpoint: 'pptx_status', critical: 'true', scenario_part: 'capacity' });

    if (finalStatus.status === 'done') {
      checkConfirmRead(confirmRead(token, uid, { scenario_part: 'capacity' }), { scenario_part: 'capacity' });
    }
  }

  loadDashboard(token, { scenario_part: 'capacity' });
  sleep(1);
}
