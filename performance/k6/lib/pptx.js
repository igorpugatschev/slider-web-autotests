import http from 'k6/http';
import { check, sleep } from 'k6';

import { BASE_URL, intEnv } from './config.js';
import { authHeaders, pptxHeaders } from './http.js';

export const PPTX_FILES = {
  small: open('../../data/pptx_test_files/small.pptx', 'b'),
  dummy: open('../../data/pptx_test_files/dummy.pptx', 'b'),
  medium: open('../../data/pptx_test_files/medium.pptx', 'b'),
  large: open('../../data/pptx_test_files/large.pptx', 'b'),
  oversized: open('../../data/pptx_test_files/oversized.pptx', 'b'),
  corrupted_tiny: open('../../data/pptx_test_files/corrupted_tiny.pptx', 'b'),
  fake: open('../../data/pptx_test_files/fake.pptx', 'b'),
  empty: open('../../data/pptx_test_files/empty.pptx', 'b'),
};

export function convertPptx(token, fileKey, tags = {}) {
  const response = http.post(
    `${BASE_URL}/pptx_to_web/api/convert`,
    PPTX_FILES[fileKey],
    {
      headers: pptxHeaders(token, fileKey),
      tags: { endpoint: 'pptx_convert', file_key: fileKey, ...tags },
      timeout: __ENV.K6_CONVERT_TIMEOUT || '120s',
    },
  );

  check(response, {
    'pptx convert returns non-5xx': (r) => r.status < 500,
  }, { endpoint: 'pptx_convert', file_key: fileKey, ...tags });

  return response;
}

export function waitForPptxDone(token, uid, tags = {}) {
  const maxAttempts = intEnv('K6_PPTX_POLL_MAX_ATTEMPTS', 60);
  const delaySeconds = intEnv('K6_PPTX_POLL_DELAY_SECONDS', 2);

  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    const response = http.get(
      `${BASE_URL}/pptx_to_web/api/status`,
      {
        headers: authHeaders(token, { 'x-upload-uid': uid }),
        tags: { endpoint: 'pptx_status', ...tags },
      },
    );

    if (response.status === 200) {
      const status = response.json('data.status');
      if (status === 'done') return { status, response };
      if (status === 'failed' || status === 'not-found' || status === 'outdated') {
        return { status, response };
      }
    }

    sleep(delaySeconds);
  }

  return { status: 'timeout', response: null };
}

export function confirmRead(token, uid, tags = {}) {
  return http.post(
    `${BASE_URL}/pptx_to_web/api/confirm-read`,
    null,
    {
      headers: authHeaders(token, { 'x-upload-uid': uid }),
      tags: { endpoint: 'pptx_confirm_read', ...tags },
    },
  );
}
