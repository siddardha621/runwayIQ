const BASE_URL = '/api/v1';
const TOKEN_KEY = 'runwayiq_token';

export function getAuthToken() {
  return localStorage.getItem(TOKEN_KEY);
}

export function setAuthToken(token) {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_KEY);
  }
}

function authHeaders(extra = {}) {
  const token = getAuthToken();
  return token ? { ...extra, Authorization: `Bearer ${token}` } : extra;
}

export async function fetchMerchants() {
  const res = await fetch(`${BASE_URL}/merchants`, { headers: authHeaders() });
  if (!res.ok) throw new Error('Failed to fetch merchants');
  return res.json();
}

export async function fetchMerchantSummary(merchantId) {
  const res = await fetch(`${BASE_URL}/merchants/${merchantId}/summary`, { headers: authHeaders() });
  if (!res.ok) throw new Error('Failed to fetch summary');
  return res.json();
}

export async function fetchCashflow(merchantId) {
  const res = await fetch(`${BASE_URL}/merchants/${merchantId}/cashflow`, { headers: authHeaders() });
  if (!res.ok) throw new Error('Failed to fetch cashflow ledger');
  return res.json();
}

export async function fetchForecast(merchantId, horizonDays = 30) {
  const res = await fetch(`${BASE_URL}/merchants/${merchantId}/forecast?horizon_days=${horizonDays}`, {
    headers: authHeaders(),
  });
  if (!res.ok) throw new Error('Failed to fetch forecast');
  return res.json();
}

export async function fetchAnomalies(merchantId) {
  const res = await fetch(`${BASE_URL}/merchants/${merchantId}/anomalies`, { headers: authHeaders() });
  if (!res.ok) throw new Error('Failed to fetch anomalies');
  return res.json();
}

export async function fetchObligations(merchantId) {
  const res = await fetch(`${BASE_URL}/merchants/${merchantId}/obligations`, { headers: authHeaders() });
  if (!res.ok) throw new Error('Failed to fetch obligations');
  return res.json();
}

export async function createObligation(merchantId, data) {
  const res = await fetch(`${BASE_URL}/merchants/${merchantId}/obligations`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Failed to create obligation');
  }
  return res.json();
}

export async function updateObligation(merchantId, obligationId, data) {
  const res = await fetch(`${BASE_URL}/merchants/${merchantId}/obligations/${obligationId}`, {
    method: 'PUT',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Failed to update obligation');
  }
  return res.json();
}

export async function deleteObligation(merchantId, obligationId) {
  const res = await fetch(`${BASE_URL}/merchants/${merchantId}/obligations/${obligationId}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  if (!res.ok) throw new Error('Failed to delete obligation');
  return res.json();
}

export async function fetchRecentTransactions(merchantId, limit = 20) {
  const res = await fetch(`${BASE_URL}/merchants/${merchantId}/transactions?limit=${limit}`, {
    headers: authHeaders(),
  });
  if (!res.ok) throw new Error('Failed to fetch transactions');
  return res.json();
}

export async function simulateScenario(merchantId, params) {
  const res = await fetch(`${BASE_URL}/merchants/${merchantId}/scenario`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(params),
  });
  if (!res.ok) throw new Error('Failed to run scenario');
  return res.json();
}

export async function evaluateDecision(merchantId, params) {
  const res = await fetch(`${BASE_URL}/merchants/${merchantId}/decision`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(params),
  });
  if (!res.ok) throw new Error('Failed to evaluate decision');
  return res.json();
}

export async function queryCopilot(merchantId, question) {
  const res = await fetch(`${BASE_URL}/merchants/${merchantId}/copilot`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ question }),
  });
  if (!res.ok) throw new Error('Failed to query copilot');
  return res.json();
}

export async function fetchDataQuality(merchantId) {
  const res = await fetch(`${BASE_URL}/merchants/${merchantId}/data-quality`, { headers: authHeaders() });
  if (!res.ok) throw new Error('Failed to fetch data quality');
  return res.json();
}

export async function fetchModelEvaluation() {
  const res = await fetch(`${BASE_URL}/models/evaluation`);
  if (!res.ok) throw new Error('Failed to fetch evaluations');
  return res.json();
}

export async function fetchStatementHistory(merchantId, limit = 250) {
  const res = await fetch(`${BASE_URL}/merchants/${merchantId}/statement-history?limit=${limit}`, {
    headers: authHeaders(),
  });
  if (!res.ok) throw new Error('Failed to fetch statement history');
  return res.json();
}

export async function uploadStatement(merchantId, file, closingBalance = null, replaceMode = false) {
  const formData = new FormData();
  formData.append('file', file);
  if (closingBalance !== null && closingBalance !== undefined && closingBalance !== '') {
    formData.append('closing_balance', String(closingBalance));
  }
  if (replaceMode) {
    formData.append('replace_mode', 'true');
  }
  const res = await fetch(`${BASE_URL}/merchants/${merchantId}/upload-statement`, {
    method: 'POST',
    headers: authHeaders(),
    body: formData,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Failed to upload statement');
  }
  return res.json();
}

export async function loginOrRegister(email, password, businessName = null, initialBalance = 2000.0) {
  const res = await fetch(`${BASE_URL}/merchants/login-or-register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      email,
      password,
      business_name: businessName,
      initial_balance: initialBalance,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Authentication failed');
  }
  const data = await res.json();
  if (data.access_token) {
    setAuthToken(data.access_token);
  }
  return data;
}

export async function requestPasswordReset(email) {
  const res = await fetch(`${BASE_URL}/merchants/reset-password/request`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Could not request a password reset');
  }
  return res.json();
}

export async function resetPassword(email, code, newPassword) {
  const res = await fetch(`${BASE_URL}/merchants/reset-password`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      email,
      code,
      new_password: newPassword,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Password reset failed');
  }
  return res.json();
}

export async function updateMerchantBalance(merchantId, newBalance) {
  const res = await fetch(`${BASE_URL}/merchants/${merchantId}/update-balance`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({
      new_balance: parseFloat(newBalance),
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Balance update failed');
  }
  return res.json();
}


