WITH p AS (SELECT * FROM stg_order_snapshot WHERE snapshot_date = $prior),
     c AS (SELECT * FROM stg_order_snapshot WHERE snapshot_date = $current),
     dq AS (
       SELECT order_id,line_id,bool_or(snapshot_date = $current) AS current_has_rejection
       FROM qa_quarantine WHERE order_id <> '' AND line_id <> '' GROUP BY order_id,line_id
     ),
joined AS (
SELECT coalesce(c.order_id,p.order_id) AS order_id, coalesce(c.line_id,p.line_id) AS line_id,
       coalesce(c.site_id,p.site_id) AS site_id, coalesce(c.part_id,p.part_id) AS part_id,
       coalesce(c.po_id,p.po_id) AS po_id, coalesce(c.po_line_id,p.po_line_id) AS po_line_id,
       p.status AS previous_status, c.status AS current_status,
       p.planned_ship_date AS previous_plan, c.planned_ship_date AS current_plan,
       p.promised_date AS previous_promise, c.promised_date AS current_promise, p.open_qty AS previous_qty, c.open_qty AS current_qty,
       date_diff('day',p.planned_ship_date,c.planned_ship_date) AS delta_days,
       abs(date_diff('day',p.planned_ship_date,c.planned_ship_date)) AS absolute_shift_days,
       p.order_id IS NOT NULL AND c.order_id IS NOT NULL AND p.promised_date IS DISTINCT FROM c.promised_date AS promise_changed,
       p.order_id IS NOT NULL AND c.order_id IS NOT NULL AND p.open_qty <> c.open_qty AS quantity_changed,
       coalesce(p.status IN ('FULFILLED','CANCELLED') AND c.status IN ('OPEN','ON_HOLD'),false) AS reopened,
       coalesce(c.status IN ('OPEN','ON_HOLD') AND c.open_qty>0 AND c.planned_ship_date > c.promised_date,false) AS promise_at_risk,
       coalesce(c.status IN ('OPEN','ON_HOLD') AND c.open_qty>0 AND c.promised_date < $current,false) AS overdue,
       coalesce(c.status IN ('OPEN','ON_HOLD') AND (c.planned_ship_date IS NULL OR c.promised_date IS NULL),false) AS missing_date
FROM p FULL OUTER JOIN c USING(order_id,line_id)
)
SELECT joined.*,
       coalesce(dq.current_has_rejection,false) AS current_has_rejection,
CASE
  WHEN dq.order_id IS NOT NULL THEN 'UNKNOWN'
  WHEN current_status IS NULL THEN 'UNOBSERVED'
  WHEN current_status IN ('FULFILLED','CANCELLED') THEN current_status
  WHEN previous_status IS NULL THEN 'NEW'
  WHEN reopened THEN 'REOPENED'
  WHEN delta_days IS NULL THEN 'UNKNOWN'
  WHEN delta_days > 0 THEN 'DELAYED'
  WHEN delta_days < 0 THEN 'ACCELERATED'
  ELSE 'UNCHANGED' END AS transition
FROM joined LEFT JOIN dq USING(order_id,line_id)
ORDER BY order_id,line_id
