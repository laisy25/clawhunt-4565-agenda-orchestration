import { useEffect, useState } from "react";
import { api } from "../api";
import type { Draft, Session } from "../types";

export default function DayPage({
  draft,
  eventId,
  day,
  onDayChange,
  onChanged,
}: {
  draft: Draft;
  eventId: string;
  day: string;
  onDayChange: (day: string) => void;
  onChanged: (message: string) => Promise<void>;
}) {
  const [rows, setRows] = useState<Session[]>([]);
  const [editing, setEditing] = useState<string | null>(null);
  const [host, setHost] = useState("");
  const [topic, setTopic] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!day) return;
    (async () => {
      const view = await api.day(eventId, day);
      setRows(view.sessions);
    })();
  }, [day, eventId, draft]);

  const begin = (s: Session) => {
    setEditing(s.id);
    setHost(s.host_text);
    setTopic(s.topic);
  };

  const save = async (s: Session) => {
    setBusy(true);
    try {
      await api.patchSession(eventId, s.id, { host_text: host, topic });
      setEditing(null);
      await onChanged("逐日页已保存，总议程读到同一份内容");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="day-page">
      <div className="section-head">
        <h2>逐日页</h2>
        <p>按实际日期切换；跨周择日的活动也会在这里列出实际日期。</p>
      </div>

      <div className="day-tabs">
        {draft.event.day_dates.map((d) => (
          <button key={d} className={d === day ? "active" : ""} onClick={() => onDayChange(d)}>
            {d}
          </button>
        ))}
      </div>

      <section className="day-block">
        <h3>
          {day}
          <span className="muted"> · {rows.length} 个环节</span>
        </h3>
        <ul className="day-list">
          {rows.map((s) => (
            <li key={s.id}>
              <div className="time mono">{s.time_range_local}</div>
              <div className="body">
                <div className="row">
                  <span className="mono">{s.code}</span>
                  <span className="chip">{s.area_name}</span>
                  <span className="chip">{s.status === "published" ? "已发布" : "草稿"}</span>
                </div>
                {editing === s.id ? (
                  <div className="editor inline">
                    <label>
                      主题
                      <input value={topic} onChange={(e) => setTopic(e.target.value)} />
                    </label>
                    <label>
                      主持人
                      <input value={host} onChange={(e) => setHost(e.target.value)} />
                    </label>
                    <button onClick={() => save(s)} disabled={busy}>
                      保存
                    </button>
                    <button className="ghost" onClick={() => setEditing(null)}>
                      取消
                    </button>
                  </div>
                ) : (
                  <>
                    <h4>{s.topic}</h4>
                    <p className="muted">
                      主持人：{s.host_text || "—"} · 负责人：{s.owner || "—"} · 嘉宾{" "}
                      {s.guest_ids.length} 位
                    </p>
                    <button className="ghost" onClick={() => begin(s)}>
                      改主题 / 主持人
                    </button>
                  </>
                )}
              </div>
            </li>
          ))}
          {rows.length === 0 && <li className="muted">这一天没有环节</li>}
        </ul>
      </section>
      <p className="muted small">
        提示：这里的时间按活动时区（{draft.event.timezone}）显示，库里存的是 UTC。
      </p>
    </div>
  );
}
