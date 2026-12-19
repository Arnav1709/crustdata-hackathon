import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { api, getShopId, setShopId as storeShopId } from '../lib/api'

const ShopContext = createContext(null)

function pickDefault(shops, wanted) {
  return (
    shops.find((s) => String(s.id) === String(wanted)) || shops.find((s) => s.is_demo) || shops[0] || null
  )
}

export function ShopProvider({ children }) {
  const [shops, setShops] = useState([])
  const [shopId, setShopIdState] = useState(getShopId())
  const [ready, setReady] = useState(false)
  const [online, setOnline] = useState(true)
  const [tick, setTick] = useState(0)

  useEffect(() => {
    let cancelled = false
    api
      .get('/shops')
      .then((list) => {
        if (cancelled) return
        const rows = Array.isArray(list) ? list : []
        const chosen = pickDefault(rows, getShopId())
        storeShopId(chosen?.id)
        setShops(rows)
        setShopIdState(chosen ? String(chosen.id) : '')
        setOnline(true)
      })
      .catch(() => !cancelled && setOnline(false))
      .finally(() => !cancelled && setReady(true))
    return () => {
      cancelled = true
    }
  }, [tick])

  const refresh = useCallback(() => setTick((n) => n + 1), [])

  const setShopId = useCallback((id) => {
    storeShopId(id)
    setShopIdState(id ? String(id) : '')
  }, [])

  const value = useMemo(() => {
    const shop = shops.find((s) => String(s.id) === shopId) || null
    return { shop, shops, shopId, setShopId, refresh, ready, online }
  }, [shops, shopId, setShopId, refresh, ready, online])

  return <ShopContext.Provider value={value}>{children}</ShopContext.Provider>
}

export function useShop() {
  return useContext(ShopContext)
}
