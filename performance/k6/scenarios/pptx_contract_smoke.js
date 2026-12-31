import { check } from 'k6';

import { login } from '../lib/auth.js';
import { checkConfirmRead, checkSuccessfulConvert } from '../lib/checks.js';
import { convertPptx, confirmRead, waitForPptxDone } from '../lib/pptx.js';
import { loadDashboard } from '../lib/dashboard.js';

export const options = {
  scenarios: {
    pptx_contract_smoke: {
      executor: 'shared-iterations',
      vus: Number.parseInt(__ENV.K6_VUS || '1', 10),
      iterations: Number.parseInt(__ENV.K6_ITERATIONS || '1', 10),
      maxDuration: '5m',
    },
  },
  thresholds: {
    'checks{critical:true}': ['rate>0.99'],
    'http_req_failed{endpoint:auth_login}': ['rate<0.01'],
    'http_req_failed{endpoint:pptx_convert}': ['rate<0.01'],
    'http_req_failed{endpoint:dashboard_presentation}': ['rate<0.01'],
  },
};

export default function () {
  const token = login();

  const convertResponse = convertPptx(token, 'small', { scenario_part: 'smoke' });
  if (!checkSuccessfulConvert(convertResponse, { scenario_part: 'smoke' })) {
    return;
  }

  const uid = convertResponse.json('data.uid');
  const finalStatus = waitForPptxDone(token, uid, { scenario_part: 'smoke' });
  check(finalStatus, {
    'pptx conversion reaches done': (result) => result.status === 'done',
  }, { endpoint: 'pptx_status', critical: 'true', scenario_part: 'smoke' });

  if (finalStatus.status === 'done') {
    const confirmResponse = confirmRead(token, uid, { scenario_part: 'smoke' });
    checkConfirmRead(confirmResponse, { scenario_part: 'smoke' });
  }

  loadDashboard(token, { scenario_part: 'smoke' });
}
