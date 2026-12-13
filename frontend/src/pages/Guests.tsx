import { useEffect, useState } from "react";
import { api } from "../api";
import type { Draft, Guest, Validation } from "../types";
import { INVITE_LABEL } from "../types";

export default function Guests({
  draft,
  validation,
  eventId,
}: {
  draft: Draft;
  validation: Validation;
  eventId: string;
}) {
  const [guests, setGuests] = useState<Guest[]>([]);
  const [tag, setTag] = useState("");
  const [status, setStatus] = useState("");

  const allTags = Array.from(new Set(guests.flatMap((g) => g.tags)));

  useEffect(() => {
    (async () => {
      setGuests(await api.guests(eventId, tag || undefined, status || undefined));
    })();
  }, [eventId, tag, status]);

  const missingOf = (id: string) =>
    validation.guest_display_warnings.find((m) => m.guest_id === id);

  return (
    <div className="guests-page">
      <div className="section-head">
        <h2>嘉宾与档案</h2>
        <p>
          对接人维护邀请状态与可出席时间；带「演讲」等标签，可按标签筛选。当前活动共{" "}
          {draft.event.day_dates.length} 天，时区 {draft.event.timezone}。
        </p>
      </div>

      <div className="filters">
        <label>
          标签
          <select value={tag} onChange={(e) => setTag(e.target.value)}>
            <option value="">全部</option>
            {allTags.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </label>
        <label>
          邀请状态
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">全部</option>
            <option value="invited">邀请中</option>
            <option value="confirmed">已确认</option>
            <option value="withdrawn">退出</option>
          </select>
        </label>
      </div>

      <div className="guest-grid">
        {guests.map((g) => {
          const missing = missingOf(g.id);
          return (
            <article key={g.id} className="guest-card">
              <header>
                <h3>{g.display_name || "（未填姓名）"}</h3>
                <span className={`chip status-${g.invite_status}`}>
                  {INVITE_LABEL[g.invite_status] ?? g.invite_status}
                </span>
              </header>
              <p className="muted">
                {g.job_title || "缺职务"} · {g.organization || "缺机构"}
              </p>
              <p className="muted small">
                照片版本：{g.photo_version || "缺"} · {g.is_public ? "可公开" : "不公开"}
              </p>
              <div className="tags">
                {g.tags.map((t) => (
                  <span key={t} className="chip">
                    {t}
                  </span>
                ))}
              </div>
              <h4>可出席时间</h4>
              <ul className="windows">
                {g.availability.map((w) => (
                  <li key={w.id}>
                    {w.date} {w.start_local}-{w.end_local} {w.label && `· ${w.label}`}
                  </li>
                ))}
                {g.availability.length === 0 && <li className="muted">未登记</li>}
              </ul>
              {missing && (
                <p className="warn small">发布前提示：缺 {missing.missing.join("、")}</p>
              )}
            </article>
          );
        })}
        {guests.length === 0 && <p className="muted">没有匹配的嘉宾</p>}
      </div>
    </div>
  );
}
