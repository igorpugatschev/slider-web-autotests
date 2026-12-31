import http from 'k6/http';
import { check } from 'k6';

import { BASE_URL, VALID_EMAIL, VALID_PASSWORD, requiredEnv } from './config.js';
import { jsonHeaders } from './http.js';

export function login() {
  const email = requiredEnv('VALID_EMAIL', VALID_EMAIL);
  const password = requiredEnv('VALID_PASSWORD', VALID_PASSWORD);
  const response = http.post(
    `${BASE_URL}/api/v1/auth/login`,
    JSON.stringify({ email, password }),
    jsonHeaders(),
  );

  check(response, {
    'auth login status is 200': (r) => r.status === 200,
    'auth login success is true': (r) => r.json('success') === true,
    'auth login has access token': (r) => Boolean(r.json('data.access_token')),
  }, { endpoint: 'auth_login', critical: 'true' });

  if (response.status !== 200 || response.json('success') !== true) {
    throw new Error(`Login failed: status=${response.status}`);
  }

  return response.json('data.access_token');
}
