export const BASE_URL = __ENV.BASE_URL || 'https://staging.example.internal';
export const VALID_EMAIL = __ENV.VALID_EMAIL || '';
export const VALID_PASSWORD = __ENV.VALID_PASSWORD || '';
export const PROFILE = __ENV.K6_PROFILE || 'smoke';

export function requiredEnv(name, value) {
  if (!value) {
    throw new Error(`${name} is required`);
  }
  return value;
}

export function intEnv(name, fallback) {
  const raw = __ENV[name];
  if (raw === undefined || raw === '') return fallback;
  const parsed = Number.parseInt(raw, 10);
  if (Number.isNaN(parsed)) {
    throw new Error(`${name} must be an integer, got ${raw}`);
  }
  return parsed;
}

export function stringEnv(name, fallback) {
  const raw = __ENV[name];
  return raw === undefined || raw === '' ? fallback : raw;
}
