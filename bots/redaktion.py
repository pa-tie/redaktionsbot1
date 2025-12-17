"""Weekly status comparison bot."""

from __future__ import annotations

import os
from datetime import date, timedelta
from decimal import Decimal

import psycopg
import requests

from .base import BotError, BotResponse

DESCRIPTION = "Wochenvergleich Registrierung"
ENV_PREFIX = "REDAKTIONSBOT_"


def env(name: str, default: str | None = None) -> str | None:
    """Read prefixed env vars first, then global fallback."""
    return os.environ.get(f"{ENV_PREFIX}{name}", os.environ.get(name, default))


DB_DSN = env("DB_DSN")
SLACK_WEBHOOK = env("SLACK_WEBHOOK")
STATUS_LIMIT = int(env("STATUS_LIMIT", "10"))
CONNECT_TIMEOUT = int(env("CONNECT_TIMEOUT", "5"))
USE_BLOCKS = env("SLACK_BLOCKS", "0") == "1"

SQL_WEEKLY = r"""
WITH params AS (
  SELECT 
    date_trunc('week', current_date)::date                           AS this_week_start,   -- Mo dieser Woche
    (date_trunc('week', current_date) - interval '1 week')::date     AS last_week_start,   -- Mo letzte Woche
    (date_trunc('week', current_date) - interval '2 week')::date     AS prev_week_start    -- Mo vorletzte Woche
),

-- Vergleichsfenster:
-- letzte Woche  : [last_week_start, this_week_start)
-- vorletzte Woche: [prev_week_start, last_week_start)

status_list AS (
  SELECT * FROM (
    VALUES 
      (1, 'Erstellt',               'Reg. ohne Empfehlung (Erstellt)'),
      (2, 'Mandant registriert',    'Reg. mit Empfehlung (Mandant registriert)'),
      (5, 'An Kanzlei übertragen',  'An Kanzlei übertragen'),
      (3, 'Nicht möglich',          'Reg. kein Einspruch empfohlen (Nicht möglich)'),
      (6, 'Beendet',                'Beendet')
  ) AS s(ordering, past_status, "Statusübergänge")
),

-- letzte Woche
deal_status_last_week AS (
  SELECT d.deals_id, d.past_status
  FROM prod_stg_zoho_crm.stg_deals_history d
  CROSS JOIN params p
  WHERE d.updated_at >= p.last_week_start
    AND d.updated_at <  p.this_week_start
),
mandate_status_last_week AS (
  SELECT m.deals_id
  FROM prod_stg_zoho_crm.stg_mandatierung_history m
  CROSS JOIN params p
  WHERE m.updated_at >= p.last_week_start
    AND m.updated_at <  p.this_week_start
    AND m.past_status = 'Mandat erteilt'
),
only_mandant_registriert_deals_lw AS (
  SELECT deals_id
  FROM deal_status_last_week
  GROUP BY deals_id
  HAVING COUNT(*) FILTER (WHERE past_status <> 'Mandant registriert') = 0
),
valid_mandat_erhalten_lw AS (
  SELECT 
    COUNT(*) AS count,
    'Mandatiert (Mandant registriert + erteilt)' AS "Statusübergänge",
    4 AS ordering
  FROM mandate_status_last_week m
  INNER JOIN only_mandant_registriert_deals_lw o ON m.deals_id = o.deals_id
),
status_counts_lw AS (
  SELECT
    s."Statusübergänge",
    COUNT(f.past_status) AS count,
    s.ordering
  FROM status_list s
  LEFT JOIN deal_status_last_week f 
    ON f.past_status = s.past_status
  GROUP BY s.ordering, s."Statusübergänge"
),

-- vorletzte Woche
deal_status_prev_week AS (
  SELECT d.deals_id, d.past_status
  FROM prod_stg_zoho_crm.stg_deals_history d
  CROSS JOIN params p
  WHERE d.updated_at >= p.prev_week_start
    AND d.updated_at <  p.last_week_start
),
mandate_status_prev_week AS (
  SELECT m.deals_id
  FROM prod_stg_zoho_crm.stg_mandatierung_history m
  CROSS JOIN params p
  WHERE m.updated_at >= p.prev_week_start
    AND m.updated_at <  p.last_week_start
    AND m.past_status = 'Mandat erteilt'
),
only_mandant_registriert_deals_pw AS (
  SELECT deals_id
  FROM deal_status_prev_week
  GROUP BY deals_id
  HAVING COUNT(*) FILTER (WHERE past_status <> 'Mandant registriert') = 0
),
valid_mandat_erhalten_pw AS (
  SELECT 
    COUNT(*) AS count,
    'Mandatiert (Mandant registriert + erteilt)' AS "Statusübergänge",
    4 AS ordering
  FROM mandate_status_prev_week m
  INNER JOIN only_mandant_registriert_deals_pw o ON m.deals_id = o.deals_id
),
status_counts_pw AS (
  SELECT
    s."Statusübergänge",
    COUNT(f.past_status) AS count,
    s.ordering
  FROM status_list s
  LEFT JOIN deal_status_prev_week f 
    ON f.past_status = s.past_status
  GROUP BY s.ordering, s."Statusübergänge"
),

-- Union je Woche und Join
last_week_union AS (
  SELECT "Statusübergänge", count, ordering FROM status_counts_lw
  UNION ALL
  SELECT "Statusübergänge", count, ordering FROM valid_mandat_erhalten_lw
),
prev_week_union AS (
  SELECT "Statusübergänge", count, ordering FROM status_counts_pw
  UNION ALL
  SELECT "Statusübergänge", count, ordering FROM valid_mandat_erhalten_pw
)

SELECT
  y.ordering,
  y."Statusübergänge",
  COALESCE(y.count, 0) AS count_last_week,
  COALESCE(w.count, 0) AS count_prev_week,
  COALESCE(y.count,0) - COALESCE(w.count,0) AS delta_abs,
  CASE 
    WHEN COALESCE(w.count,0) = 0 THEN NULL
    ELSE ROUND( ((COALESCE(y.count,0) - COALESCE(w.count,0))::numeric / NULLIF(w.count,0)) * 100, 1)
  END AS delta_pct
FROM last_week_union y
LEFT JOIN prev_week_union w
  ON y."Statusübergänge" = w."Statusübergänge"
ORDER BY y.ordering;
"""


def week_ranges_for_header(today: date):
    this_week_start = today - timedelta(days=today.weekday())
    last_week_start = this_week_start - timedelta(days=7)
    prev_week_start = this_week_start - timedelta(days=14)
    last_week_end = this_week_start - timedelta(days=1)
    prev_week_end = last_week_start - timedelta(days=1)
    return (last_week_start, last_week_end, prev_week_start, prev_week_end)


def fetch_rows():
    if not DB_DSN:
        raise BotError("DB_DSN not set")
    conn = psycopg.connect(DB_DSN, connect_timeout=CONNECT_TIMEOUT)
    try:
        with conn, conn.cursor() as cur:
            cur.execute(SQL_WEEKLY)
            cols = [c.name for c in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        conn.close()
    return rows


def build_text(rows):
    lw_start, lw_end, pw_start, pw_end = week_ranges_for_header(date.today())
    lines = [
        "Guten Morgen! Hier einmal der Vergleich der letzten beiden Wochen als Orientierung 💯",
        f"*Wochenvergleich* (Letzte Woche {lw_start:%d.%m}–{lw_end:%d.%m} vs. Vorletzte {pw_start:%d.%m}–{pw_end:%d.%m})",
    ]

    excluded_for_total = {
        "Beendet",
        "Mandatiert (Mandant registriert + erteilt)",
        "An Kanzlei übertragen",
    }

    total_lw = sum(
        (r.get("count_last_week") or 0)
        for r in rows
        if r["Statusübergänge"] not in excluded_for_total
    )
    total_pw = sum(
        (r.get("count_prev_week") or 0)
        for r in rows
        if r["Statusübergänge"] not in excluded_for_total
    )

    tot_delta = total_lw - total_pw
    tot_pct = None if (total_pw or 0) == 0 else round((tot_delta / total_pw) * 100, 1)
    tot_emoji = "📉" if (total_pw is not None and total_lw < total_pw) else "📈"
    tot_pct_txt = "﹦" if tot_pct is None else f"{tot_pct:+.1f}%"

    lines.append(
        f"Registrierungen (ohne Beendet, Mandatiert, An Kanzlei übertragen): "
        f"*{total_lw}*  | Vorwoche: {total_pw}  | Δ *{tot_pct_txt}* {tot_emoji}"
    )
    lines.append("")

    for r in rows[:STATUS_LIMIT]:
        name = r["Statusübergänge"]
        lw = r["count_last_week"]
        pw = r["count_prev_week"]
        pct = r["delta_pct"]

        if pct is None:
            pct_txt = "—"
        else:
            sign = "+" if pct >= 0 else ""
            pct_txt = f"{sign}{pct:.1f}%"

        emoji = "" if name == "Beendet" else (
            "📉" if (pw is not None and lw is not None and lw < pw) else "📈"
        )
        suffix = f" {emoji}" if emoji else ""

        lines.append(f"• {name}: *{lw}*  (VLW {pw})  *{pct_txt}*{suffix}")

    return "\n".join(lines)


def build_blocks(text: str):
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": text}},
    ]


def run():
    rows = fetch_rows()
    text = build_text(rows)

    if not SLACK_WEBHOOK:
        return BotResponse.preview("redaktion", text)

    payload = {"text": text} if not USE_BLOCKS else {"blocks": build_blocks(text), "text": "Wochenvergleich"}
    resp = requests.post(SLACK_WEBHOOK, json=payload, timeout=20)
    if not resp.ok:
        raise BotError("Slack error", status_code=502, payload={"error": resp.text, "status": resp.status_code})
    return BotResponse.ok("redaktion")
