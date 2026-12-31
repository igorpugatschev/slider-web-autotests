export function jsonHeaders(extra = {}) {
  return {
    headers: {
      'Content-Type': 'application/json',
      ...extra,
    },
  };
}

export function authHeaders(token, extra = {}) {
  return {
    Authorization: `Bearer ${token}`,
    ...extra,
  };
}

export function pptxHeaders(token, title) {
  return authHeaders(token, {
    'Content-Type': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
    'x-title': title,
  });
}
