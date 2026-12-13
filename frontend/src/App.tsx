import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import type { Draft, Validation } from "./types";
import AllAgenda from "./pages/AllAgenda";
import DayPage from "./pages/DayPage";
import Timeline from "./pages/Timeline";
import Guests from "./pages/Guests";
import ValidationPanel from "./components/ValidationPanel";

type Tab = "all" | "day" | "timeline" | "guests";

const TABS: Array<{ key: Tab; label: string }> = [
  { key: "all", label: "总议程" },
  { key: "day", label: "逐日页" },
  { key: "timeline", label: "分区时间轴" },
  { key: "guests", label: "嘉宾与档案" },
];

function initialTab(): Tab {
  const raw = new URLSearchParams(window.location.search).get("tab");
  return (TABS.find((t) => t.key === raw)?.key ?? "all") as Tab;
}

function initialDay(): string {
  return new URLSearchParams(window.location.search).get("day") ?? "";
}

export default function App() {
  const [eventId, setEventId] = useState<string | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [validation, setValidation] = useState<Validation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>(initialTab);
  const [day, setDay] = useState<string>(initialDay);

  const reload = useCallback(
    async (id: string) => {
      const [d, v] = await Promise.all([api.draft(id), api.validate(id)]);
      setDraft(d);
      setValidation(v);
      setDay((current) => (current && d.days.some((x) => x.date === current) ? current : d.days[0]?.date ?? ""));
    },
    [],
  );

  useEffect(() => {
    (async () => {
      try {
        const events = await api.events();
        if (!events.length) {
          setError("还没有活动，请先载入演示数据（python -m app.seed）");
          return;
        }
        setEventId(events[0].id);
        await reload(events[0].id);
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
      }
    })();
  }, [reload]);

  const afterChange = useCallback(
    async (message: string) => {
      if (!eventId) return;
      await reload(eventId);
      setNotice(message);
      window.setTimeout(() => setNotice(null), 2400);
    },
    [eventId, reload],
  );

  const handleSync = useCallback(async () => {
    if (!eventId) return;
    try {
      const run = (await api.sync(eventId)) as {
        synced?: number;
        failed?: number;
        status?: string;
      };
      await reload(eventId);
      setNotice(`飞书同步：${run.status}，更新 ${run.synced ?? 0} 条，失败 ${run.failed ?? 0} 条`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, [eventId, reload]);

  if (error) {
    return <div className="app shell error">{error}</div>;
  }
  if (!draft || !validation || !eventId) {
    return <div className="app shell">正在读取议程草稿…</div>;
  }

  const blocking = validation.conflicts.filter((c) => c.blocking).length;

  return (
    <div className="app">
      <header className="topbar">
        <div className="title">
          <h1>{draft.event.name}</h1>
          <p>
            活动编号 {draft.event.code} · 时区 {draft.event.timezone} · 共 {draft.event.day_dates.length} 天 ·
            草稿 v{draft.draft_version}
            {draft.last_published_version ? ` · 已发布 v${draft.last_published_version}` : " · 尚未发布"}
          </p>
        </div>
        <div className="topbar-right">
          <span className={`badge ${validation.publishable ? "ok" : "bad"}`}>
            {validation.publishable ? "可发布" : `不可发布 · ${blocking} 条阻断`}
          </span>
          <button className="ghost" onClick={handleSync}>
            从飞书来源表同步
          </button>
        </div>
      </header>

      <nav className="tabs">
        {TABS.map((t) => (
          <button
            key={t.key}
            className={tab === t.key ? "active" : ""}
            onClick={() => setTab(t.key)}
          >
            {t.label}
          </button>
        ))}
      </nav>

      {notice && <div className="notice">{notice}</div>}

      <main className="layout">
        <section className="main-pane">
          {tab === "all" && (
            <AllAgenda draft={draft} eventId={eventId} onChanged={afterChange} />
          )}
          {tab === "day" && (
            <DayPage
              draft={draft}
              eventId={eventId}
              day={day}
              onDayChange={setDay}
              onChanged={afterChange}
            />
          )}
          {tab === "timeline" && (
            <Timeline draft={draft} eventId={eventId} day={day} onDayChange={setDay} />
          )}
          {tab === "guests" && (
            <Guests draft={draft} validation={validation} eventId={eventId} />
          )}
        </section>
        <aside className="side-pane">
          <ValidationPanel validation={validation} draft={draft} />
        </aside>
      </main>
    </div>
  );
}
