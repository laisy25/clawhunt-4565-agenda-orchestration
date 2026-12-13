export type DaySummary = { date: string; session_count: number; session_codes: string[] };

export type EventInfo = {
  id: string;
  code: string;
  name: string;
  timezone: string;
  day_dates: string[];
  status: string;
  feishu_table_id: string | null;
};

export type Area = {
  id: string;
  name: string;
  exclusive: boolean;
  sort_order: number;
  location: string;
};

export type Session = {
  id: string;
  code: string;
  date: string;
  area_id: string;
  area_name: string | null;
  area_exclusive: boolean | null;
  topic: string;
  host_text: string;
  owner: string;
  planning_url: string | null;
  equipment: string | null;
  prep_notes: string | null;
  cooperation_ref: string | null;
  status: string;
  start_local: string;
  end_local: string;
  time_range_local: string;
  guest_ids: string[];
};

export type Draft = {
  event: EventInfo;
  areas: Area[];
  sessions: Session[];
  days: DaySummary[];
  draft_version: number;
  last_published_version: number | null;
};

export type Conflict = {
  kind: string;
  blocking: boolean;
  message: string;
  session_ids: string[];
  guest_id: string | null;
  area_id: string | null;
  date: string | null;
};

export type MissingDisplay = {
  guest_id: string;
  name: string;
  missing: string[];
  message: string;
};

export type Validation = {
  publishable: boolean;
  conflicts: Conflict[];
  guest_display_warnings: MissingDisplay[];
  stats: Record<string, number>;
  checked_at: string;
};

export type Availability = {
  id: string;
  date: string;
  start_local: string;
  end_local: string;
  kind: string;
  label: string;
};

export type Guest = {
  id: string;
  display_name: string;
  job_title: string;
  organization: string;
  photo_version: string;
  is_public: boolean;
  invite_status: string;
  tags: string[];
  bio: string;
  availability: Availability[];
};

export type TimelineColumn = {
  area: { id: string; name: string; exclusive: boolean };
  sessions: Session[];
  overlaps: number;
};

export type Timeline = { date: string; timezone: string; columns: TimelineColumn[] };

export const INVITE_LABEL: Record<string, string> = {
  invited: "邀请中",
  confirmed: "已确认",
  withdrawn: "退出",
};

export const CONFLICT_LABEL: Record<string, string> = {
  exclusive_area_overlap: "独占场区重叠",
  guest_double_booking: "嘉宾时间重叠",
  guest_unavailable: "可出席时间之外",
  invalid_interval: "时间区间不合法",
  off_calendar: "不在举办日期",
};
