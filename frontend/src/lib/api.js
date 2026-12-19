const SHOP_KEY = 'ss.shopId'

export class ApiError extends Error {
  constructor(status, message, body) {
    super(message || `HTTP ${status}`)
    this.name = 'ApiError'
    this.status = status
    this.body = body
  }
}

let shopId = localStorage.getItem(SHOP_KEY) || ''

export function getShopId() {
  return shopId
}

export function setShopId(id) {
  shopId = id ? String(id) : ''
  if (shopId) localStorage.setItem(SHOP_KEY, shopId)
  else localStorage.removeItem(SHOP_KEY)
}

export function buildUrl(path, params) {
  const url = new URL(path.startsWith('/api') ? path : `/api${path}`, window.location.origin)
  for (const [k, v] of Object.entries(params || {})) {
    if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, Array.isArray(v) ? v.join(',') : v)
  }
  return url.pathname + url.search
}

async function request(method, path, { params, body, form } = {}) {
  const headers = { Accept: 'application/json' }
  if (shopId) headers['X-Shop-Id'] = shopId
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  let res
  try {
    res = await fetch(buildUrl(path, params), {
      method,
      headers,
      body: form ?? (body !== undefined ? JSON.stringify(body) : undefined),
    })
  } catch (err) {
    throw new ApiError(0, err.message)
  }
  const text = await res.text()
  let data
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    data = text
  }
  if (!res.ok) throw new ApiError(res.status, data?.detail || res.statusText, data)
  return data
}

export const api = {
  get: (path, params) => request('GET', path, { params }),
  post: (path, body) => request('POST', path, { body: body ?? {} }),
  patch: (path, body) => request('PATCH', path, { body: body ?? {} }),
  upload: (path, file, fields = {}) => {
    const form = new FormData()
    form.append('file', file, file.name || 'upload')
    for (const [k, v] of Object.entries(fields)) if (v !== undefined && v !== null) form.append(k, String(v))
    return request('POST', path, { form })
  },
}
