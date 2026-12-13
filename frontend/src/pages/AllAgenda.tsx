import { Fragment, useState } from "react";
import { api } from "../api";
import type { Draft } from "../types";

type Edit = {
  id: string;
  date: string;
  start: string;
  end: string;
  area_id: string;
  topic: string;
  host_text: string;
};

export function clockOf(local: string): string {
  return local.slice(11, 16);
}

export default function AllAgenda({
  draft,
  eventId,
  onChanged,
}: {
  draft: Draft;
  eventId: string;
  onChanged: (message: string) => Promise<void>;
}) {
  const [edit, setEdit] = useState<Edit | null>(null);
  const [swapTarget, setSwapTarget] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const startEdit = (sessionId: string) => {
    const s = draft.sessions.find((x) => x.id === sessionId);
    if (!s) return;
    setEdit({
      id: s.id,
      date: s.date,
      start: clockOf(s.start_local),
      end: clockOf(s.end_local),
      area_id: s.area_id,
      topic: s.topic,
      host_text: s.host_text,
    });
  };

  const save = async () => {
    if (!edit) return;
    setBusy(true);
    setError(null);
    try {
      await api.patchSession(eventId, edit.id, {
        date: edit.date,
        start: edit.start,
        end: edit.end,
        area_id: edit.area_id,
        topic: edit.topic,
        host_text: edit.host_text,
      });
      setEdit(null);
      await onChanged("已保存到草稿（同一条环节记录）");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const doSwap = async (a: string) => {
    const b = swapTarget[a];
    if (!b) return;
    setBusy(true);
    setError(null);
    try {
      await api.swap(eventId, a, b);
      await onChanged("两个环节已对调（时间与场区互换，只做一次整体校验）");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="agenda-all">
      <div className="section-head">
        <h2>总议程</h2>
        <p>
          全部 {draft.event.day_dates.length} 天、{draft.sessions.length} 个环节；与逐日页编辑的是同一条记录。
        </p>
      </div>
      {error && <div className="notice bad">{error}</div>}

      {draft.days.map((day) => {
        const rows = draft.sessions.filter((s) => s.date === day.date);
        return (
          <section key={day.date} className="day-block">
            <h3>
              {day.date}
              <span className="muted"> · {rows.length} 个环节</span>
            </h3>
            <table className="grid">
              <thead>
                <tr>
                  <th>编号</th>
                  <th>时间</th>
                  <th>场区</th>
                  <th>主题</th>
                  <th>主持人</th>
                  <th>负责人</th>
                  <th>嘉宾</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((s) => (
                  <Fragment key={s.id}>
                    <tr>
                      <td className="mono">{s.code}</td>
                      <td className="mono">{s.time_range_local}</td>
                      <td>
                        {s.area_name}
                        {s.area_exclusive && <span className="chip exclusive">独占</span>}
                      </td>
                      <td>{s.topic}</td>
                      <td>{s.host_text || "—"}</td>
                      <td>{s.owner || "—"}</td>
                      <td className="mono">{s.guest_ids.length}</td>
                      <td className="actions">
                        <button className="ghost" disabled={busy} onClick={() => startEdit(s.id)}>
                          编辑
                        </button>
                        <select
                          value={swapTarget[s.id] ?? ""}
                          onChange={(e) => setSwapTarget({ ...swapTarget, [s.id]: e.target.value })}
                        >
                          <option value="">与他项对调…</option>
                          {draft.sessions
                            .filter((o) => o.id !== s.id)
                            .map((o) => (
                              <option key={o.id} value={o.id}>
                                {o.code} {o.date.slice(5)}
                              </option>
                            ))}
                        </select>
                        <button
                          className="ghost"
                          disabled={busy || !swapTarget[s.id]}
                          onClick={() => doSwap(s.id)}
                        >
                          对调
                        </button>
                      </td>
                    </tr>
                    {edit?.id === s.id && (
                      <tr className="editor-row">
                        <td colSpan={8}>
                          <div className="editor">
                            <label>
                              日期
                              <select
                                value={edit.date}
                                onChange={(e) => setEdit({ ...edit, date: e.target.value })}
                              >
                                {draft.event.day_dates.map((d) => (
                                  <option key={d} value={d}>
                                    {d}
                                  </option>
                                ))}
                              </select>
                            </label>
                            <label>
                              开始
                              <input
                                value={edit.start}
                                onChange={(e) => setEdit({ ...edit, start: e.target.value })}
                              />
                            </label>
                            <label>
                              结束
                              <input
                                value={edit.end}
                                onChange={(e) => setEdit({ ...edit, end: e.target.value })}
                              />
                            </label>
                            <label>
                              场区
                              <select
                                value={edit.area_id}
                                onChange={(e) => setEdit({ ...edit, area_id: e.target.value })}
                              >
                                {draft.areas.map((a) => (
                                  <option key={a.id} value={a.id}>
                                    {a.name}
                                  </option>
                                ))}
                              </select>
                            </label>
                            <label>
                              主题
                              <input
                                value={edit.topic}
                                onChange={(e) => setEdit({ ...edit, topic: e.target.value })}
                              />
                            </label>
                            <label>
                              主持人
                              <input
                                value={edit.host_text}
                                onChange={(e) => setEdit({ ...edit, host_text: e.target.value })}
                              />
                            </label>
                            <div className="editor-actions">
                              <button onClick={save} disabled={busy}>
                                保存
                              </button>
                              <button className="ghost" onClick={() => setEdit(null)}>
                                取消
                              </button>
                            </div>
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
                {rows.length === 0 && (
                  <tr>
                    <td colSpan={8} className="muted">
                      这一天还没有环节（跨日移动后原时段清空）
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </section>
        );
      })}
    </div>
  );
}
