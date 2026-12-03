export interface CalendarEvent {
  id: string;
  google_event_id: string;
  title: string;
  description: string;
  start_time: string;
  end_time: string;
  timezone: string;
  creator_email: string;
  creator_name: string;
  html_link?: string;
  created_at?: string;
  updated_at?: string;
}

export interface ConflictInfo {
  event_id: string;
  title: string;
  owner_email: string;
  owner_name: string;
  start_utc: string;
  end_utc: string;
  start_local: string;
  end_local: string;
  timezone: string;
}

export interface AlternativeSlot {
  start_utc: string;
  end_utc: string;
  start_local: string;
  end_local: string;
  timezone: string;
  label: string;
}

export interface ConflictErrorResponse {
  error: "TIME_CONFLICT";
  message: string;
  requested_start_local: string;
  requested_end_local: string;
  timezone: string;
  conflicts: ConflictInfo[];
  alternative_slots: AlternativeSlot[];
}
