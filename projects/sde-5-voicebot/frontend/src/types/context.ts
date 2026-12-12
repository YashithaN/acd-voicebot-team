export type ContextSourceType =
  | 'course_syllabus'
  | 'lecture_notes'
  | 'academic_calendar'
  | 'screen_capture';

export interface ContextSource {
  id: string;
  title: string;
  type: ContextSourceType;
  excerpt: string;
  active: boolean;
  requiresConsent?: boolean;
  lastUpdatedMs: number;
}

export interface PrivacySettings {
  /** Must default to false; screen context never starts without explicit user consent. */
  screenContextOptIn: boolean;
  retainTranscriptHistory: boolean;
  redactPiiInLogs: boolean;
  telemetryEnabled: boolean;
}
