import { check, sleep } from 'k6';

import { login } from '../lib/auth.js';
import { checkConfirmRead, checkRejectedWithoutServerError, checkSuccessfulConvert } from '../lib/checks.js';
import { convertPptx, confirmRead, waitForPptxDone } from '../lib/pptx.js';
import { loadDashboard } from '../lib/dashboard.js';

const vus = Number.parseInt(__ENV.K6_VUS || '6', 10);
const duration = __ENV.K6_DURATION || '3m';
const mixedFiles = ['small', 'dummy', 'medium', 'large', 'corrupted_tiny', 'fake', 'empty'];

export const options = {
  scenarios: {
    pptx_resilience_mixed_files: {
      executor: 'constant-vus',
      vus,
      duration,
      gracefulStop: '30s',
    },
  },
  thresholds: {
    'checks{critical:true}': ['rate>0.95'],
    'http_req_failed{endpoint:auth_login}': ['rate<0.01'],
    'http_req_failed{endpoint:dashboard_presentation}': ['rate<0.02'],
    'http_req_failed{endpoint:pptx_convert}': ['rate<0.10'],
    'http_req_duration{endpoint:dashboard_presentation}': ['p(95)<3000'],
  },
};

function isExpectedNegative(fileKey) {
  return fileKey === 'corrupted_tiny' || fileKey === 'fake' || fileKey === 'empty';
}

export default function () {
  const token = login();
  const fileKey = mixedFiles[(__ITER + __VU) % mixedFiles.length];
  const tags = { scenario_part: 'resilience', file_key: fileKey };

  const convertResponse = convertPptx(token, fileKey, tags);

  if (isExpectedNegative(fileKey)) {
    checkRejectedWithoutServerError(convertResponse, { endpoint: 'pptx_convert_negative', ...tags });
    loadDashboard(token, tags);
    sleep(1);
    return;
  }

  if (checkSuccessfulConvert(convertResponse, tags)) {
    const uid = convertResponse.json('data.uid');
    const finalStatus = waitForPptxDone(token, uid, tags);
    check(finalStatus, {
      'pptx resilience conversion reaches terminal state': (result) => (
        result.status === 'done' || result.status === 'failed' || result.status === 'timeout'
      ),
    }, { endpoint: 'pptx_status', critical: 'true', ...tags });

    if (finalStatus.status === 'done') {
      checkConfirmRead(confirmRead(token, uid, tags), tags);
    }
  } else {
    check(convertResponse, {
      'valid file rejection has no 5xx': (r) => r.status < 500,
    }, { endpoint: 'pptx_convert', critical: 'true', ...tags });
  }

  loadDashboard(token, tags);
  sleep(1);
}
