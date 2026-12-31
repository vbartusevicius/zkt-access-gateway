const DEVICE_TIMEOUT_MS = 90000;
const QUERY_TIMEOUT_MS = 15000;

let onLoginRequired = () => {};
export const setLoginHandler = (handler) => { onLoginRequired = handler; };

// Every call goes through here: the custom header proves to the gateway that the
// request comes from this page, and an expired session brings up the login.
async function apiFetch(path, options) {
  let response;
  try {
    response = await fetch(`/api${path}`, {
      ...options, headers: { ...options.headers, 'X-Requested-With': 'zkt-gateway' },
    });
  } catch (error) {
    throw new Error(error.name === 'TimeoutError' ? 'No answer in time' : 'The gateway cannot be reached');
  }
  if (response.status === 401 && path !== '/login') {
    onLoginRequired();
    throw new Error('Login required');
  }
  return response;
}

export async function get(path, timeout = QUERY_TIMEOUT_MS) {
  const response = await apiFetch(path, { signal: AbortSignal.timeout(timeout) });
  if (!response.ok) throw new Error(`The gateway answered ${response.status}`);
  return response.json();
}

// Resolves with the answer of a successful command, throws its reason otherwise
export async function send(path, body = null, method = 'POST') {
  const response = await apiFetch(path, {
    method,
    signal: AbortSignal.timeout(DEVICE_TIMEOUT_MS),
    ...(body && { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
  });
  const answer = await response.json();
  if (!answer.success) {
    throw new Error(typeof answer.detail === 'string' ? answer.detail : 'The gateway refused the values');
  }
  return answer;
}

// Controller requests take seconds and the gateway runs them one by one. They
// queue here too: browsers allow about 6 connections per host, and waiting
// requests would block the fast ones.
let chain = Promise.resolve();

function queued(task) {
  const result = chain.then(task);
  chain = result.catch(() => {});
  return result;
}

export const sendDevice = (...args) => queued(() => send(...args));

// Served from the gateway cache unless refresh is set
export async function readDevice(path, refresh = false) {
  const read = () => get(refresh ? `${path}?refresh=1` : path, DEVICE_TIMEOUT_MS);
  const answer = await (refresh ? queued(read) : read());
  if (!answer.success) throw new Error(answer.detail || 'The controller could not be read');
  return answer;
}
