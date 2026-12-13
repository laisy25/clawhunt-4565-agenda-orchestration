import { useEffect, useState } from "react";
import { api } from "../api";
import type { Draft, Timeline as TimelineData } from "../types";

export default function Timeline({
  draft,
  eventId,
  day,
  onDayChange,
}: {
  draft: Draft;
  eventId: string;
  day: string;
  onDayChange: (day: string) => void;
}) {
  const [data, setData] = useState<TimelineData | null>(null);

  useEffect(() => {
    if (!day) return;
    (async () => {
      setData(await api.timeline(eventId, day));
    })();
  }, [day, eventId, draft]);

  return (
    <div className="timeline-page">
      <div className="section-head">
        <h2>分区时间轴</h2>
        <p>按场区并排看当天时间轴；不同场区的环节可以并行。</p>
      </div>

      <div className="day-tabs">
        {draft.event.day_dates.map((d) => (
          <button key={d} className={d === day ? "active" : ""} onClick={() => onDayChange(d)}>
            {d}
          </button>
        ))}
      </div>

      <div className="columns">
        {(data?.columns ?? []).map((col) => (
          <section key={col.area.id} className="column">
            <header>
              <h3>{col.area.name}</h3>
              <span className={`chip ${col.area.exclusive ? "exclusive" : ""}`}>
                {col.area.exclusive ? "独占场区" : "开放场区"}
              </span>
              {col.overlaps > 0 && (
                <span className={`chip ${col.area.exclusive ? "bad" : ""}`}>
                  重叠 {col.overlaps}
                </span>
              )}
            </header>
            <ul>
              {col.sessions.map((s) => (
                <li key={s.id} className="card">
                  <div className="mono card-time">{s.time_range_local}</div>
                  <div className="card-topic">{s.topic}</div>
                  <div className="muted small">
                    {s.code} · 主持人 {s.host_text || "—"} · 嘉宾 {s.guest_ids.length}
                  </div>
                </li>
              ))}
              {col.sessions.length === 0 && <li className="muted small">当天没有排期</li>}
            </ul>
          </section>
        ))}
      </div>
    </div>
  );
}
