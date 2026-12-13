import type { Validation } from "../types";
import { CONFLICT_LABEL } from "../types";

export default function ValidationPanel({
  validation,
  draft,
}: {
  validation: Validation;
  draft: { sessions: unknown[]; areas: unknown[]; last_published_version: number | null };
}) {
  const blocking = validation.conflicts.filter((c) => c.blocking);
  const advisory = validation.conflicts.filter((c) => !c.blocking);
  return (
    <div className="panel">
      <h2>发布前校验</h2>
      <p className={`verdict ${validation.publishable ? "ok" : "bad"}`}>
        {validation.publishable ? "可以发布" : "存在阻断冲突，不可发布"}
      </p>
      <dl className="stats">
        <div>
          <dt>环节</dt>
          <dd>{validation.stats.sessions}</dd>
        </div>
        <div>
          <dt>场区</dt>
          <dd>{validation.stats.areas}</dd>
        </div>
        <div>
          <dt>阻断</dt>
          <dd>{blocking.length}</dd>
        </div>
        <div>
          <dt>提醒</dt>
          <dd>{advisory.length}</dd>
        </div>
        <div>
          <dt>缺展示信息</dt>
          <dd>{validation.stats.missing_display}</dd>
        </div>
        <div>
          <dt>来源表</dt>
          <dd>{draft.last_published_version ? `已发布 v${draft.last_published_version}` : "—"}</dd>
        </div>
      </dl>

      <h3>冲突清单</h3>
      {validation.conflicts.length === 0 && <p className="muted">没有冲突</p>}
      <ul className="conflicts">
        {validation.conflicts.map((c, idx) => (
          <li key={idx} className={c.blocking ? "blocking" : "advisory"}>
            <span className="tag">{CONFLICT_LABEL[c.kind] ?? c.kind}</span>
            <span>{c.message}</span>
          </li>
        ))}
      </ul>

      <h3>嘉宾展示信息</h3>
      {validation.guest_display_warnings.length === 0 && (
        <p className="muted">展示信息齐全（提示项，不影响发布）</p>
      )}
      <ul className="missing">
        {validation.guest_display_warnings.map((m) => (
          <li key={m.guest_id}>
            <strong>{m.name}</strong>：缺 {m.missing.join("、")}
          </li>
        ))}
      </ul>
    </div>
  );
}
