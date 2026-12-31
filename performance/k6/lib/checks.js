import { check } from 'k6';

export function checkSuccessfulConvert(response, tags = {}) {
  return check(response, {
    'pptx convert status is 200': (r) => r.status === 200,
    'pptx convert success is true': (r) => r.json('success') === true,
    'pptx convert has uid': (r) => Boolean(r.json('data.uid')),
  }, { endpoint: 'pptx_convert', critical: 'true', ...tags });
}

export function checkConfirmRead(response, tags = {}) {
  return check(response, {
    'confirm-read status is 200': (r) => r.status === 200,
    'confirm-read success is true': (r) => r.json('success') === true,
  }, { endpoint: 'pptx_confirm_read', critical: 'true', ...tags });
}

export function checkRejectedWithoutServerError(response, tags = {}) {
  return check(response, {
    'request has no 5xx': (r) => r.status < 500,
    'request rejected or explicit failure': (r) => (
      (r.status >= 400 && r.status < 500) ||
      (r.status === 200 && r.json('success') === false)
    ),
  }, { critical: 'true', ...tags });
}
