// Same rule as the backend's stockout alert: runs out within the lead time + 1 day.
export function isLow(p) {
  if (p.days_to_stockout != null) return p.days_to_stockout <= (p.lead_time_days ?? 3) + 1
  if (p.reorder_point != null) return p.stock_qty <= p.reorder_point
  return p.stock_qty <= 0
}
